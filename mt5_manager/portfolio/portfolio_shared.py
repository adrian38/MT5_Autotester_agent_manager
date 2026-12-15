"""La misma estrategia guardada en varios portafolios de un mismo bróker.

Excluir decide sobre la estrategia, no sobre la cartera desde la que se pulsa.
En UBS eso ya ocurría solo, porque la cuarentena va por ruta y todas las
carteras comparten fichero. Una cartera manual, en cambio, guarda su propia
copia del `.set`, así que ahí hace falta reconocer la estrategia por lo que
dicen sus parámetros. Qué cuenta como «la misma» está en
`ai_context/estrategias_compartidas_entre_portafolios.md`.

Aquí sólo se lee. Quien escribe es `portfolio_coordinator_shared`.
"""
from __future__ import annotations

import sqlite3
import threading
from dataclasses import asdict, dataclass, replace
from hashlib import sha256
from pathlib import Path, PureWindowsPath
from typing import TYPE_CHECKING, Any, Iterable

from portfolio_manager.ubs_portfolio import portfolio_symbol_key

from ..common import safe_int
from ..guided_batches import normalized, set_text
from .candidate_verdict import normalize_reason_code
from .portfolio_identity import _resolve_source_path, normalize_portfolio_alias
from .portfolio_manual_files import MANUAL_PORTFOLIOS_DIRNAME
from .portfolio_manual_reports import market_fields_for_set
from .portfolio_saved import _stored_metrics
from .portfolio_schema import packed_rows

if TYPE_CHECKING:
    from .portfolio_source import PortfolioSource


# Lo que puede cambiar entre dos copias sin que dejen de ser la misma
# estrategia. `EA_Comment` y `OnlyUp` los fijó el usuario el 2026-12-15; el
# magic no decide nada nunca, el lote es de cada cartera y el símbolo se
# compara aparte porque un set puede traerlo vacío.
NOT_IDENTITY = frozenset({"ea_comment", "ea_magicnumber", "onlyup", "startlots", "forcesymbol"})
TIMEFRAME_ALIASES = {"DAILY": "D1", "WEEKLY": "W1", "MONTHLY": "MN1", "MN": "MN1"}

_digests: dict[str, tuple[int, int, str]] = {}
_digests_lock = threading.Lock()


@dataclass(frozen=True)
class SavedCopy:
    """Un miembro guardado, con lo justo para reconocerlo y para excluirlo."""

    portfolio_id: int
    label: str
    scope: str
    manual: bool
    set_path: str
    set_name: str
    candidate_id: str
    symbol: str
    timeframe: str
    excluded_since: str
    source_portfolio_id: int
    reason_code: str
    quarantine_key: str
    file_key: str
    file_path: str
    expert: str
    counts: bool = True
    signature: str = ""


def member_file(source: "PortfolioSource", set_path: Any) -> str:
    """Dónde está ese `.set` en este despliegue.

    `_resolve_source_path` no vale para un set manual: corta en la última
    carpeta `sets` y `runtime/…/<uuid>/sets/x.set` acaba en `<proyecto>/sets/x.set`.
    Dos carteras con un fichero homónimo parecerían la misma estrategia.
    """
    parts = PureWindowsPath(str(set_path or "").strip()).parts
    lowered = [part.casefold() for part in parts]
    if MANUAL_PORTFOLIOS_DIRNAME in lowered and "runtime" in lowered:
        return str(source.project.joinpath(*parts[lowered.index("runtime"):]))
    return str(_resolve_source_path(set_path, source.project))


def _parameters_digest(path: Path) -> str:
    """Huella de los parámetros que deciden qué opera la estrategia."""
    stat = path.stat()
    with _digests_lock:
        cached = _digests.get(str(path))
    if cached and cached[:2] == (stat.st_mtime_ns, stat.st_size):
        return cached[2]
    values: dict[str, str] = {}
    for line in set_text(path.read_bytes()).splitlines():
        key, separator, raw = line.partition("=")
        value = raw.split("||", 1)[0].strip()
        # Los rótulos de sección («----- filters -----») cambian con la versión
        # del bot y no configuran nada.
        if not separator or line.lstrip().startswith(";") or value.startswith("---"):
            continue
        if key.strip().casefold() not in NOT_IDENTITY:
            values[key.strip()] = normalized(value)
    digest = sha256(repr(sorted(values.items())).encode()).hexdigest() if values else ""
    with _digests_lock:
        _digests[str(path)] = (stat.st_mtime_ns, stat.st_size, digest)
    return digest


def strategy_signature(path: str, symbol: Any, timeframe: Any, expert: str = "") -> str:
    """Identidad de la estrategia, o vacío si su `.set` no se puede leer."""
    try:
        digest = _parameters_digest(Path(path))
    except (OSError, ValueError):
        return ""
    if not digest:
        return ""
    period = str(timeframe or "").strip().upper()
    return "|".join((
        portfolio_symbol_key(str(symbol or "")), TIMEFRAME_ALIASES.get(period, period),
        expert.casefold(), digest,
    ))


def _label(portfolio_id: int, name: Any, metrics: dict[str, Any]) -> str:
    inputs = metrics.get("inputs") or {}
    alias = normalize_portfolio_alias(inputs.get("portfolio_alias"))
    # El nombre de una cartera UBS es una frase generada; el de una manual lo
    # escribió el usuario.
    text = alias or (str(name or "").strip() if inputs.get("manual_portfolio") else "")
    return f"#{portfolio_id} · {text}" if text else f"#{portfolio_id}"


def portfolio_labels(source: "PortfolioSource", portfolio_ids: Iterable[Any]) -> dict[int, str]:
    """Cómo se nombra cada portafolio; el que ya no existe lo dice."""
    ids = sorted({safe_int(value, 0) for value in portfolio_ids} - {0})
    if not ids:
        return {}
    labels = {portfolio_id: f"#{portfolio_id} (borrado)" for portfolio_id in ids}
    with source.connect() as conn:
        rows = packed_rows(
            conn, "portfolios", ("id", "name", "metrics_json"),
            f"where id in ({','.join('?' * len(ids))})", ids,
        )
    for row in rows:
        labels[row["id"]] = _label(row["id"], row["name"], _stored_metrics(row))
    return labels


def _superseded(inputs: dict[int, dict[str, Any]]) -> dict[int, int]:
    """Por cada portafolio que ya no vale, el último creado de su familia.

    Mejorar o arreglar crea otro portafolio sobre el anterior: son el mismo en
    dos momentos y sólo cuenta el último. Los eslabones borrados también unen,
    porque cada uno guarda el linaje entero.
    """
    family: dict[int, int] = {}

    def root(number: int) -> int:
        while family.setdefault(number, number) != number:
            number = family[number]
        return number

    for portfolio_id, values in inputs.items():
        lineage = values.get("improvement_lineage")
        for parent in (
            values.get("improvement_source_portfolio_id"), values.get("repair_source_portfolio_id"),
            values.get("improvement_root_portfolio_id"),
            *(row.get("portfolio_id") for row in lineage or [] if isinstance(row, dict)),
        ):
            if parent_id := safe_int(parent, 0):
                family[root(parent_id)] = root(portfolio_id)
    latest: dict[int, int] = {}
    for portfolio_id in inputs:
        latest[root(portfolio_id)] = max(portfolio_id, latest.get(root(portfolio_id), 0))
    return {
        portfolio_id: latest[root(portfolio_id)] for portfolio_id in inputs
        if latest[root(portfolio_id)] != portfolio_id
    }


def _family_alias(portfolio_id: int, inputs: dict[int, dict[str, Any]]) -> dict[str, Any]:
    """El alias del descendiente más cercano de un portafolio que no tiene el suyo.

    Al mejorar o arreglar, el alias suele ponerse en el último: el #53 se quedó
    sin él y su arreglo, el #62, es «Port_Prop_ICT».
    """
    level, seen = {portfolio_id}, {portfolio_id}
    while level:
        level = {
            child for child, values in inputs.items()
            if safe_int(values.get("improvement_source_portfolio_id"), 0) in level
        } - seen
        seen |= level
        for child in sorted(level, reverse=True):
            if alias := normalize_portfolio_alias(inputs[child].get("portfolio_alias")):
                return {"family_alias": alias, "family_alias_from": child}
    return {}


def portfolio_notes(source: "PortfolioSource") -> dict[int, dict[str, Any]]:
    """De qué mejora o arreglo sale cada portafolio, y cómo se le conoce."""
    with source.connect() as conn:
        rows = packed_rows(conn, "portfolios", ("id", "name", "metrics_json"))
    inputs = {row["id"]: _stored_metrics(row).get("inputs") or {} for row in rows}
    notes: dict[int, dict[str, Any]] = {}
    for row in rows:
        own = inputs[row["id"]]
        # «Mejora del portafolio #48 | modo Agresivo»: el modo aquí sobra.
        # Manda esta etiqueta y no `repair_*`, que la hereda una mejora posterior.
        detail = str(own.get("improvement_label") or "").split("|", 1)[0].strip()
        named = normalize_portfolio_alias(own.get("portfolio_alias")) or own.get("manual_portfolio")
        notes[row["id"]] = {
            "detail": detail or ("" if named else str(row["name"] or "")),
            **({} if named else _family_alias(row["id"], inputs)),
        }
    return notes


def with_origin_labels(source: "PortfolioSource", rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Añade `source_portfolio` a lo que sabe desde qué portafolio se excluyó."""
    labels = portfolio_labels(source, (row.get("source_portfolio_id") for row in rows))
    for row in rows:
        row["source_portfolio"] = labels.get(safe_int(row.get("source_portfolio_id"), 0), "")
    return rows


def _portfolio_copies(
    source: "PortfolioSource", row: Any, members: list[dict[str, Any]], quarantine: dict[str, Any],
) -> list[SavedCopy]:
    metrics = _stored_metrics(row)
    inputs = metrics.get("inputs") or {}
    manual = bool(inputs.get("manual_portfolio"))
    portfolio_id = int(row["id"])
    dates = inputs.get("manual_audit_exclusions") or {}
    origins = inputs.get("manual_audit_exclusion_sources") or {}
    label = _label(portfolio_id, source._row_value(row, "name"), metrics)
    copies: dict[str, SavedCopy] = {}
    for member in members:
        set_path = str(member.get("set_path") or member.get("set_id") or "")
        path = member_file(source, set_path)
        key = source._path_key(path)
        if not set_path or key in copies:  # A/M/C repiten el mismo fichero
            continue
        excluded = {} if manual else quarantine.get(key) or {}
        since = dates.get(set_path) if manual else excluded.get("quarantined_at")
        origin = origins.get(set_path, portfolio_id) if manual else excluded.get("source_portfolio_id")
        symbol, timeframe = str(member.get("symbol") or ""), str(member.get("timeframe") or "")
        copies[key] = SavedCopy(
            portfolio_id=portfolio_id, label=label, manual=manual,
            scope=str(source._row_value(row, "portfolio_scope") or "full_history"),
            set_path=set_path, set_name=PureWindowsPath(path).name,
            candidate_id=str(member.get("candidate_id") or ""), symbol=symbol, timeframe=timeframe,
            excluded_since=str(since or "")[:10],
            source_portfolio_id=safe_int(origin, 0) if since else 0,
            reason_code=str(excluded.get("reason_code") or ""),
            quarantine_key=str(excluded.get("quarantine_key") or ""),
            file_key=key, file_path=path,
            expert=str(market_fields_for_set(metrics, set_path).get("market_expert", "") or ""),
        )
    return list(copies.values())


def _signed(copies: list[SavedCopy]) -> list[SavedCopy]:
    """Las mismas copias con su huella, leyendo cada `.set` una sola vez.

    Las carteras mensuales repiten los ficheros, y con el manager ocupado cada
    lectura espera su turno del intérprete.
    """
    signatures: dict[tuple[str, ...], str] = {}
    result = []
    for copy in copies:
        key = (copy.file_path, copy.symbol, copy.timeframe, copy.expert)
        if key not in signatures:
            signatures[key] = strategy_signature(*key)
        result.append(replace(copy, signature=signatures[key]))
    return result


def _market(copy: SavedCopy) -> tuple[str, str, str]:
    """Lo que dos copias de la misma estrategia comparten sin abrir el `.set`."""
    period = copy.timeframe.strip().upper()
    return (
        portfolio_symbol_key(copy.symbol), TIMEFRAME_ALIASES.get(period, period),
        copy.expert.casefold(),
    )


def saved_copies(source: "PortfolioSource") -> list[SavedCopy]:
    """Cada estrategia de cada portafolio guardado de ese bróker."""
    return _signed(_unsigned_copies(source))


def _unsigned_copies(source: "PortfolioSource") -> list[SavedCopy]:
    """Lo que dice la memoria, sin abrir ningún `.set`."""
    quarantine = {source._path_key(row["set_path"]): row for row in _quarantine(source)}
    with source.connect() as conn:
        rows = packed_rows(
            conn, "portfolios", ("id", "name", "portfolio_scope", "metrics_json"), "order by id",
        )
        members = _members_by_portfolio(conn)
    superseded = _superseded({row["id"]: _stored_metrics(row).get("inputs") or {} for row in rows})
    return [
        # Para enseñar lo compartido no cuentan ni los superados ni los mensuales.
        replace(copy, counts=copy.portfolio_id not in superseded and copy.scope != "monthly")
        for row in rows
        for copy in _portfolio_copies(source, row, members.get(row["id"], []), quarantine)
    ]


def _members_by_portfolio(conn: sqlite3.Connection) -> dict[int, list[dict[str, Any]]]:
    """Lo mismo que `_saved_member_rows`, de todas las carteras a la vez."""
    members: dict[int, list[dict[str, Any]]] = {}
    for row in packed_rows(
        conn, "portfolio_allocations",
        ("portfolio_id", "set_path", "set_id", "candidate_id", "symbol", "timeframe"),
        "order by portfolio_id,variant_key,set_id,units desc",
    ):
        members.setdefault(row["portfolio_id"], []).append(row)
    # Las carteras viejas sólo tienen la tabla de miembros.
    legacy: dict[int, list[dict[str, Any]]] = {}
    for row in packed_rows(
        conn, "portfolio_members", ("portfolio_id", "set_path", "candidate_id", "symbol", "period"),
        "order by portfolio_id,lot desc",
    ):
        legacy.setdefault(row["portfolio_id"], []).append({**row, "timeframe": row["period"]})
    return {**legacy, **members}


def _quarantine(source: "PortfolioSource") -> list[dict[str, Any]]:
    """Lo que hace falta aquí de `quarantine_rows`, en el mismo orden."""
    result: list[dict[str, Any]] = []
    for account, memory in source.memory_sources:
        with source.connect_memory(memory) as conn:
            rows = packed_rows(conn, "portfolio_quarantine", (
                "id", "set_path", "symbol", "timeframe", "quarantined_at", "reason_code",
                "source_portfolio_id",
            ))
        for row in rows:
            row["quarantine_key"] = f"{account}|{row['id']}"
            row["set_path"] = _resolve_source_path(row["set_path"], source.project)
            row["reason_code"] = normalize_reason_code(row["reason_code"])
            result.append(row)
    return sorted(
        result, key=lambda row: (str(row["quarantined_at"] or ""), row["id"]), reverse=True,
    )


def _pool_signature(source: "PortfolioSource", set_path: str) -> str:
    """La identidad de un candidato que todavía no está en ninguna cartera."""
    try:
        row = source._candidate_to_exclude(set_path)
    except ValueError:
        return ""
    return strategy_signature(
        member_file(source, row.get("set_path")),
        row.get("target_symbol") or row.get("symbol"), row.get("period"),
    )


def shared_copies(
    source: "PortfolioSource", set_paths: Iterable[Any], origin_id: int = 0,
) -> list[dict[str, Any]]:
    """Por cada set pedido, los otros portafolios que tienen esa estrategia.

    `same_file` distingue a quien ya cubre la cuarentena, que va por ruta, de
    la copia a la que hay que escribirle su propia exclusión.
    """
    copies = saved_copies(source)
    result: list[dict[str, Any]] = []
    for set_path in dict.fromkeys(str(value or "").strip() for value in set_paths):
        if not set_path:
            continue
        key = source._path_key(member_file(source, set_path))
        own = next((copy for copy in copies if copy.file_key == key), None)
        signature = own.signature if own else _pool_signature(source, set_path)
        result.append({
            "set_path": set_path, "set_name": PureWindowsPath(set_path).name,
            "symbol": own.symbol if own else "", "timeframe": own.timeframe if own else "",
            "portfolios": [
                {**asdict(copy), "same_file": copy.file_key == key} for copy in copies
                if copy.portfolio_id != origin_id
                and (copy.file_key == key or (signature and copy.signature == signature))
            ],
        })
    return result


def _by_strategy(copies: list[SavedCopy]) -> list[list[SavedCopy]]:
    """Las copias juntas por estrategia: mismo fichero o misma huella."""
    groups: dict[str, list[SavedCopy]] = {}
    key_of_file: dict[str, str] = {}
    for copy in copies:
        key = key_of_file.setdefault(copy.file_key, copy.signature or copy.file_key)
        groups.setdefault(key, []).append(copy)
    return list(groups.values())


def shared_exclusions(source: "PortfolioSource") -> list[dict[str, Any]]:
    """Las estrategias excluidas que están en más de un portafolio vigente.

    De cada familia de mejoras y arreglos sólo cuenta el último: que el #105 la
    comparta con el #100 del que sale no es compartirla. Los mensuales no entran.

    Manda la exclusión más antigua: es la que decidió, y las demás copias
    cayeron detrás. Una copia sin fecha sigue viva en su cartera; pasa con lo
    excluido antes de que la exclusión alcanzara a todas.
    """
    result: list[dict[str, Any]] = []
    copies = [copy for copy in _unsigned_copies(source) if copy.counts]
    notes = portfolio_notes(source)
    # Sólo se abren los `.set` del mercado de alguna excluida: los demás no
    # pueden ser copia suya.
    markets = {_market(copy) for copy in copies if copy.excluded_since}
    for group in _by_strategy(_signed([copy for copy in copies if _market(copy) in markets])):
        excluded = sorted(
            (copy for copy in group if copy.excluded_since), key=lambda copy: copy.excluded_since,
        )
        if not excluded or len({copy.portfolio_id for copy in group}) < 2:
            continue
        first = excluded[0]
        # La manual no guarda motivo: si cayó también en UBS, el de allí.
        reason = next((copy.reason_code for copy in excluded if copy.reason_code), "")
        result.append({
            "source_note": notes.get(first.source_portfolio_id, {}),
            "set_name": first.set_name, "symbol": first.symbol, "timeframe": first.timeframe,
            "excluded_since": first.excluded_since,
            "source_portfolio_id": first.source_portfolio_id, "reason_code": reason,
            "portfolios": [
                {
                    "portfolio_id": copy.portfolio_id, "label": copy.label, "scope": copy.scope,
                    "manual": copy.manual, "excluded_since": copy.excluded_since,
                    **notes.get(copy.portfolio_id, {}),
                }
                for copy in group
            ],
        })
    result.sort(key=lambda row: row["set_name"])
    result.sort(key=lambda row: row["excluded_since"], reverse=True)
    return with_origin_labels(source, result)


def _quarantined_signatures(source: "PortfolioSource") -> dict[str, dict[str, Any]]:
    """Las excluidas de UBS por identidad, estén o no en un portafolio guardado."""
    return {
        signature: {
            "excluded_since": str(row.get("quarantined_at") or "")[:10],
            "source_portfolio_id": safe_int(row.get("source_portfolio_id"), 0),
        }
        for row in _quarantine(source)
        if (signature := strategy_signature(
            str(row.get("set_path") or ""), row.get("symbol"), row.get("timeframe"),
        ))
    }


def excluded_elsewhere(source: "PortfolioSource", portfolio_id: int) -> dict[str, dict[str, Any]]:
    """Los miembros vivos de una cartera que ya están excluidos en otro sitio.

    Pasa al crear una cartera manual o subirle un set: la copia nueva nace sin
    exclusión aunque la estrategia ya la tenga en el bróker.
    """
    copies = saved_copies(source)
    excluded = _quarantined_signatures(source)
    excluded.update({
        copy.signature: {
            "excluded_since": copy.excluded_since, "source_portfolio_id": copy.source_portfolio_id,
        }
        for copy in copies
        if copy.portfolio_id != portfolio_id and copy.excluded_since and copy.signature
    })
    found = {
        copy.set_path: {**excluded[copy.signature], "set_name": copy.set_name}
        for copy in copies
        if copy.portfolio_id == portfolio_id and not copy.excluded_since and copy.signature in excluded
    }
    with_origin_labels(source, list(found.values()))
    return found


def annotate_exclusions(source: "PortfolioSource", portfolio: dict[str, Any]) -> None:
    """Pone en el detalle desde dónde se excluyó cada miembro."""
    members = portfolio.get("members") or []
    manual = bool(portfolio.get("manual_portfolio"))
    for member in members:
        if manual and member.get("excluded_since") and not member.get("source_portfolio_id"):
            # Antes de guardarse el origen sólo se podía excluir desde la propia cartera.
            member["source_portfolio_id"] = portfolio["id"]
    with_origin_labels(source, members)
    if manual:
        elsewhere = excluded_elsewhere(source, int(portfolio["id"]))
        for member in members:
            if found := elsewhere.get(str(member.get("set_path") or "")):
                member["excluded_elsewhere"] = found

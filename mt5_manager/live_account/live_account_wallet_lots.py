"""Lotes observados en la cuenta de la cartera y correcciones de la pantalla."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from math import isfinite
import sqlite3
import sys
from typing import Any

from portfolio_manager.ubs_portfolio.reports import maximal_drawdowns_from_report

from ..common import load_json, safe_float, safe_int, save_json
from ..live_audit.live_audit_archive import LiveAuditArchive, composite
from ..live_audit.live_audit_autolot import rules_by_strategy
from ..live_audit.live_audit_comment_links import comment_key
from ..live_audit.live_audit_core import _member_set_name, _member_strategy_id
from ..live_audit.live_audit_exclusions import current_excluded_members, exclusion_rows
from ..live_audit.live_audit_valleys import _currency_factor, portfolio_valleys
from ..portfolio.portfolio_history_detail import _report_path
from ..portfolio.portfolio_manual_reports import report_for_set
from ..portfolio.portfolio_report_cache import cached_report
from ..portfolio.portfolio_service import PortfolioSource
from ..portfolio.portfolio_shared import with_origin_labels
from . import live_account_wallets
from .live_account_archive import identity
from .live_account_wallet_audits import Ticket, ticket_of
from .live_account_wallet_copy_lots import matched_copies, operation_signature, operation_time

ADJUSTMENTS_FILE = "wallet_strategy_lots.json"
HISTORICAL_RISK_LOT = 0.01
VALLEY_CUTOFF = date(2026, 6, 1)
TARGET_RISK_PERCENT = 3
#: Lotes del bróker de la cuenta que equivalen a un lote del bróker donde se
#: midió el DD, por símbolo. La plata de ICTrading lleva cinco veces el
#: contrato de la de RoboForex: 0,01 de ICTrading son 0,05 de RoboForex (lo
#: dijo el usuario el 2026-12-20). Sin entrada, los lotes valen lo mismo: US500,
#: US30 y DE40 llevan el mismo contrato en los dos (confirmado ese mismo día).
LOT_EQUIVALENCES = {("ICTRADING", "ROBOFOREX", "XAGUSD"): 5.0}
BROKER_NAMES = {"ICTRADING": "ICTrading", "ROBOFOREX": "RoboForex"}


@dataclass(frozen=True)
class AccountPositions:
    identity: tuple[str, str]
    observed: dict[Ticket, dict[str, Any]]
    comment_owners: dict[str, str]
    remainder: str
    balance: float | None
    currency: str
    broker: str = ""


def _moment(entry: dict[str, Any]) -> str:
    return str(entry.get("completed_at") or entry.get("executed_at") or "")


def _executions(archive: LiveAuditArchive, member: dict[str, Any]) -> list[dict[str, Any]]:
    portfolio_id = safe_int(member["portfolio_id"])
    found = sorted(
        (row for row in archive.index(str(member["node_id"]))
         if safe_int(row.get("portfolio_id")) == portfolio_id),
        key=_moment,
    )
    return [row for row in found if row.get("audit_key") == found[-1].get("audit_key")]


def _execution_account(archive: LiveAuditArchive, node: str, entry: dict[str, Any]) -> tuple[str, str]:
    account = identity(entry.get("source_login"), entry.get("source_server"))
    if all(account):
        return account
    raw = archive.raw_payload(node, entry["audit_key"], entry["execution_id"]) or {}
    source = raw.get("account") or {}
    raw_login, raw_server = identity(source.get("login"), source.get("server"))
    return raw_login or account[0], raw_server or account[1]


def _attributed(detail: dict[str, Any]):
    for key in ("operation_comparisons", "unmatched_real_operations", "discarded_real_operations"):
        for row in detail.get(key) or []:
            real = row.get("real") or row.get("real_position_still_open") or {}
            attribution = row.get("attribution") or {}
            strategy = str(row.get("strategy") or attribution.get("strategy") or "")
            if attribution.get("excluded") or key == "discarded_real_operations":
                strategy = ""
            if (ticket := ticket_of(real)) is not None:
                yield ticket, strategy, real


def _legacy_trade_matches(archived, observed):
    """El ticket y la apertura ya coincidieron en la clave del sondeo."""
    signature = operation_signature(archived)
    if not signature or signature != operation_signature(observed):
        return False
    left = operation_time(archived.get("close_time"))
    right = operation_time(observed.get("close_time"))
    return left is None or right is None or left == right


def _source_positions(archive, node, executions, source_account, positions):
    found: dict[Ticket, tuple[str, dict[str, Any]]] = {}
    for entry in executions:
        recorded = _execution_account(archive, node, entry)
        legacy = (
            source_account == positions.identity and not all(recorded)
            and all(not value or value == wanted for value, wanted in zip(recorded, source_account))
        )
        if recorded != source_account and not legacy:
            continue
        for ticket, strategy, real in _attributed(archive.detail(node, entry)):
            if legacy:
                observation = positions.observed.get(ticket)
                if observation is None or not _legacy_trade_matches(real, observation):
                    continue
                real = observation
            previous = found.get(ticket)
            if previous and previous[1].get("close_time") and not real.get("close_time"):
                real = previous[1]
            found[ticket] = strategy, real
    return found


def _account_positions(server: Any, wallet: dict[str, Any]) -> AccountPositions:
    account = live_account_wallets.inventory(server).get(wallet["account"])
    record = live_account_wallets._account_record(server, account) if account else {}
    history = record.get("operations") or {}
    observed = {}
    for status in ("open", "closed"):
        for row in history.get(status, []):
            if (ticket := ticket_of(row)) is not None:
                observed[ticket] = row
    owners = {
        comment_key(member["copy_comment"]): live_account_wallets._portfolio_key(member)
        for member in wallet["portfolios"] if member.get("copy_comment")
    }
    remainder = next(
        (live_account_wallets._portfolio_key(member)
         for member in wallet["portfolios"] if member.get("receives_remainder")), "",
    )
    return AccountPositions(
        identity(wallet["login"], wallet["server"]), observed, owners, remainder,
        _positive_volume(record.get("balance")), str(record.get("currency") or ""),
        _account_broker(server, wallet["server"]),
    )


def _broker_key(value: Any) -> str:
    return "".join(char for char in str(value or "").upper() if char.isalnum())


def _account_broker(server: Any, account_server: Any) -> str:
    """El bróker de la cuenta: el `portfolio_broker` de un nodo que nombra su servidor."""
    host = _broker_key(account_server)
    brokers = (_broker_key(node.get("portfolio_broker")) for node in getattr(server, "nodes", []))
    return next((broker for broker in brokers if broker and broker in host), "")


def _lot_equivalence(server, member, positions, symbol):
    """Cuántos lotes de la cuenta son un lote del bróker donde se midió el DD."""
    node = next((node for node in server.nodes if node["id"] == member["node_id"]), {})
    source, wanted = _broker_key(node.get("portfolio_broker")), _broker_key(symbol)
    for (origin, account, base), factor in LOT_EQUIVALENCES.items():
        if origin == source and account == positions.broker and wanted.startswith(base):
            return {"factor": factor, "symbol": base, "source_broker": BROKER_NAMES.get(origin, origin),
                    "account_broker": BROKER_NAMES.get(account, account)}
    return None


def _wallet_operations(source, source_account, positions, key, member):
    if source_account == positions.identity:
        operations = ((strategy, positions.observed.get(ticket, row)) for ticket, (strategy, row) in source.items())
        return [
            (strategy, row) for strategy, row in operations
            if positions.comment_owners.get(comment_key(row.get("comment")), positions.remainder or key) == key
        ]
    copy_comment = comment_key(member.get("copy_comment"))
    if not copy_comment:
        return []
    copies = {
        ticket: row for ticket, row in positions.observed.items()
        if comment_key(row.get("comment")) == copy_comment
    }
    return matched_copies(source, copies)


def _positive_volume(value: Any) -> float | None:
    try:
        lot = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return lot if isfinite(lot) and lot > 0 else None


def _latest_lots(operations, start_on):
    found = {}
    for strategy, row in operations:
        opened_at = row["open_time"]
        if not strategy or opened_at[:10] < start_on:
            continue
        lot = _positive_volume(row.get("volume"))
        opened = operation_time(opened_at)
        if lot is not None and opened is not None and (strategy not in found or opened > found[strategy][0]):
            found[strategy] = (opened, lot, opened_at, str(row.get("symbol") or ""))
    return found


def _read_current_exclusions(source, portfolio_id, portfolio_type):
    members = current_excluded_members(source.excluded_members(portfolio_id), portfolio_type)
    for member in members:
        if _member_strategy_id(member).startswith("manual:") and not member.get("source_portfolio_id"):
            member["source_portfolio_id"] = portfolio_id
    return {
        _member_strategy_id(member): {
            "set_name": _member_set_name(member), "excluded_since": member["excluded_since"],
            "source_portfolio": member.get("source_portfolio") or "",
        }
        for member in with_origin_labels(source, members)
    }


def _portfolio_exclusions(server, member, latest):
    node_id, portfolio_id = member["node_id"], member["portfolio_id"]
    node = next((node for node in server.nodes if node["id"] == node_id), {})
    if node.get("portfolio_project_dir"):
        try:
            audit_id = latest.get("audit_key")
            profile = (server.live_audit_settings.state(node_id).get("profiles") or {}).get(audit_id, {})
            portfolio_type = str(latest.get("portfolio_type") or profile.get("portfolio_type") or "")
            return _read_current_exclusions(PortfolioSource(node), portfolio_id, portfolio_type)
        except (OSError, ValueError, sqlite3.Error) as exc:
            sys.stderr.write(f"[carteras] exclusiones de {node_id}/#{portfolio_id}: {exc}\n")
    if not latest:
        return {}
    raw = server.live_audit_archive.raw_payload(node_id, latest["audit_key"], latest["execution_id"]) or {}
    return {row["strategy"]: row for row in exclusion_rows(raw)}


def _strategy_sets(latest, exclusions):
    sets = [(candidate, name) for candidate, _, name in (
        str(composite).partition("|") for composite in latest.get("strategies") or []
    )]
    represented = {candidate for candidate, _ in sets}
    sets.extend((candidate, row["set_name"]) for candidate, row in exclusions.items() if candidate not in represented)
    return sets


def _historical_valleys(server, member, latest, positions, include_trades=False):
    """Valle más grande a 0,01: la peor caída de la suma de cierres hasta el corte.

    No es el DD histórico (no ve el flotante). Se enseña al lado, no se usa
    para el riesgo. Con `include_trades` trae también los cierres a 0,01, que
    son los que suma el histórico de Mejorar.
    """
    if not positions.currency:
        return {}
    node_id = member["node_id"]
    node = next((node for node in server.nodes if node["id"] == node_id), {})
    if not node.get("portfolio_project_dir"):
        return {}
    try:
        return portfolio_valleys(
            PortfolioSource(node),
            {"portfolio_id": member["portfolio_id"], "portfolio_type": latest.get("portfolio_type"),
             "account": {"currency": positions.currency}},
            getattr(server, "live_account_scheduler_settings", {}),
            through=VALLEY_CUTOFF, reference_lot=HISTORICAL_RISK_LOT, include_excluded=True,
            include_trades=include_trades,
        )
    except (OSError, ValueError, sqlite3.Error) as exc:
        sys.stderr.write(f"[carteras] valles de {node_id}/#{member['portfolio_id']}: {exc}\n")
        return {}


#: Los reportes de los que sale el DD de un miembro UBS, en el orden en que se
#: enseñan. Con «Final Tick continuo» manda sólo la pasada continua.
UBS_DRAWDOWN_REPORTS = (
    ("Base", "is_report_path"), ("Robustez", "oos_report_path"), ("Final Tick 6M", "final_tick_report_path"),
)
CONTINUOUS_DRAWDOWN_REPORT = (("Final Tick continuo", "full_history_report_path"),)


def _report_equity_drawdown(report, currency, settings):
    """DD de equidad del reporte, a 0,01 lotes y en la moneda de la cuenta."""
    sizes = {round(trade.size, 8) for trade in report.trades if trade.size > 0}
    factor = _currency_factor(report.currency, currency, settings)
    if len(sizes) != 1 or not factor:
        return None
    return round(maximal_drawdowns_from_report(report)[1] * HISTORICAL_RISK_LOT / sizes.pop() * factor, 2)


def _drawdown_segments(source, row, currency, settings):
    """El DD de cada reporte con sus fechas: el histórico es el mayor de ellos.

    No hay una sola pasada de 2020 a hoy salvo que exista el Final Tick
    continuo: son tramos medidos por separado (Base, Robustez y Final Tick 6M)
    y el guardado es el peor. Enseñar sólo el nombre del ganador confundía.
    """
    continuous = str(row.get("floating_dd_source") or "").startswith("Final Tick continuo")
    found = []
    for label, key in CONTINUOUS_DRAWDOWN_REPORT if continuous else UBS_DRAWDOWN_REPORTS:
        path = _report_path(source, row.get(key)) if row.get(key) else None
        report = cached_report(path) if path is not None else None
        amount = _report_equity_drawdown(report, currency, settings) if report else None
        if amount is not None:
            found.append({"label": label, "start": str(report.backtest_start or "")[:10],
                          "end": str(report.backtest_end or "")[:10], "max_drawdown": amount})
    return found


def _equity_drawdown(source, row, portfolio_id, manual, currency, settings):
    """DD histórico a 0,01 lotes: el drawdown máximo de equity del reporte MT5.

    No es el valle de los cierres: incluye el flotante. En un portafolio UBS es
    el `max_equity_dd_001` guardado (peor tramo: Base, Robustez o Final Tick);
    en uno manual, el del reporte del `.set`, pasado de su lote fijo a 0,01.
    """
    if manual:
        path = report_for_set(
            source.project, _member_set_name(row), portfolio_id, market_expert=row.get("market_expert") or "",
        )
        report = cached_report(path) if path else None
        sizes = {round(trade.size, 8) for trade in report.trades if trade.size > 0} if report else set()
        if len(sizes) != 1:
            return None
        amount, period = maximal_drawdowns_from_report(report)[1] * HISTORICAL_RISK_LOT / sizes.pop(), "reporte manual"
    else:
        # `_001` es por unidad, y una unidad es el lote mínimo del símbolo:
        # 0,01 en EURUSD pero 0,10 en el US30 de ICTrading (2 unidades = 0,20).
        units, lot = safe_float(row.get("units"), 0.0), safe_float(row.get("lot"), 0.0)
        unit_lot = lot / units if units > 0 and lot > 0 else HISTORICAL_RISK_LOT
        amount = safe_float(row.get("max_equity_dd_001"), 0.0) * HISTORICAL_RISK_LOT / unit_lot
        path = _report_path(source, row.get("is_report_path") or row.get("full_history_report_path"))
        if not isfinite(amount) or amount <= 0 or path is None:
            return None
        report, period = cached_report(path), str(row.get("floating_dd_source") or "reportes")
    factor = _currency_factor(report.currency, currency, settings)
    return {"max_drawdown": round(amount * factor, 2), "period": period} if factor else None


def _historical_drawdowns(server, member, latest, positions):
    if positions.balance is None or not positions.currency:
        return {}
    node_id, portfolio_id = member["node_id"], member["portfolio_id"]
    node = next((node for node in server.nodes if node["id"] == node_id), {})
    if not node.get("portfolio_project_dir"):
        return {}
    source = PortfolioSource(node)
    try:
        detail = source.saved_portfolio_detail(portfolio_id, "full_history")["portfolio"]
    except (KeyError, OSError, ValueError, sqlite3.Error) as exc:
        sys.stderr.write(f"[carteras] histórico de {node_id}/#{portfolio_id}: {exc}\n")
        return {}
    rows = detail.get("members") or []
    if any(row.get("variant_key") for row in rows):
        rows = [row for row in rows if row.get("variant_key") == str(latest.get("portfolio_type") or "")]
    settings = getattr(server, "live_account_scheduler_settings", {})
    found, manual = {}, bool(detail.get("manual_portfolio"))
    for row in rows:
        try:
            measured = _equity_drawdown(source, row, portfolio_id, manual, positions.currency, settings)
            segments = _drawdown_segments(source, row, positions.currency, settings) if measured and not manual else []
        except (OSError, SyntaxError, TypeError, ValueError) as exc:
            sys.stderr.write(f"[carteras] DD de {_member_set_name(row)} en {node_id}/#{portfolio_id}: {exc}\n")
            measured = None
        if measured:
            found[composite(_member_strategy_id(row), _member_set_name(row))] = {
                **measured, "symbol": str(row.get("symbol") or ""), "segments": segments,
            }
    return found


def _audit_profile(server, member, latest):
    audit_id = latest.get("audit_key")
    if not audit_id:
        return {}
    try:
        return (server.live_audit_settings.state(member["node_id"]).get("profiles") or {}).get(audit_id, {})
    except (OSError, ValueError) as exc:
        sys.stderr.write(f"[carteras] perfil de {member['node_id']}/#{member['portfolio_id']}: {exc}\n")
        return {}


def _autolot_rules(profile, member, sets):
    """`dd_001` y `risk_pct` del Excel de autolote: el HistoricalMaxDD que usa UBS."""
    try:
        return rules_by_strategy(profile.get("autolot"), [
            {"candidate_id": candidate, "set_name": name} for candidate, name in sets
        ])
    except ValueError as exc:
        sys.stderr.write(f"[carteras] autolote de {member['node_id']}/#{member['portfolio_id']}: {exc}\n")
        return {}


def _lot_basis(profile, member, positions):
    """De dónde sale el lote del portafolio, y por qué.

    Sólo cuando el bot opera en la propia cuenta con el Excel de autolote el
    lote es el de la fórmula (`saldo × riesgo × 0,01 / DD`). Una copia de otra
    cuenta no se dimensiona con este saldo: ahí manda el lote leído o el manual.
    """
    autolot = profile.get("autolot") or {}
    observed = "manda el lote leído en la cuenta o el que corriges a mano."
    if copy := str(member.get("copy_comment") or "").strip():
        reason = f"Sus operaciones son copias de otra cuenta (comentario «{copy}»): no se dimensionan con este saldo, así que {observed}"
    elif not autolot.get("enabled") or not autolot.get("rules"):
        reason = f"La auditoría no tiene autolote activo, así que {observed}"
    elif identity(profile.get("source_login"), profile.get("source_server")) != positions.identity:
        reason = f"La auditoría lee otra cuenta, así que {observed}"
    else:
        source = autolot.get("source_name") or "Excel de autolote"
        return {"mode": "autolot", "reason": (
            f"El bot opera en esta cuenta con el autolote de {source}: lote = saldo × riesgo × 0,01 / DD a 0,01 lotes. "
            "El paso del bróker no entra en la fórmula."
        )}
    return {"mode": "observed", "reason": reason}


def _row_lot(candidate, lots, adjustments, positions, basis, rule):
    if basis["mode"] == "autolot" and rule and positions.balance is not None:
        lot = positions.balance * (rule["risk_pct"] / 100) * HISTORICAL_RISK_LOT / rule["dd_001"]
        if isfinite(lot) and lot > 0:
            return lot, "autolot"
    manual = adjustments.get(candidate)
    if manual is not None:
        return manual, "manual"
    return lots.get(candidate, (None, None))[1], "observed"


def _finite(value):
    return value if value is not None and isfinite(value) else None


def _decimal(value):
    """Lote con coma decimal y sin ceros sobrantes: 0,05 · 0,01 · 0,1."""
    return f"{value:.4f}".rstrip("0").rstrip(".").replace(".", ",")


def _equivalence_note(equivalence, lot):
    source, account = equivalence["source_broker"], equivalence["account_broker"]
    factor = equivalence["factor"]
    note = (
        f"{equivalence['symbol']} de {source} en una cuenta de {account}: 0,01 lotes de {source} equivalen a "
        f"{_decimal(HISTORICAL_RISK_LOT * factor)} de {account}. El lote de la fila es de {account} y el DD "
        f"histórico se midió en {source}, así que el riesgo usa lote / {_decimal(factor)}"
    )
    return note + (f" ({_decimal(lot)} de {account} = {_decimal(lot / factor)} de {source})." if lot else ".")


def _risk(drawdown, lot, positions, rule, equivalence=None):
    """Riesgo DD máx. = DD a 0,01 × (lote / 0,01) / saldo, con el lote de la pantalla.

    El lote es el dato: el observado o el que mete el usuario. El paso del
    bróker no entra. El DD es el `dd_001` del Excel de autolote y, si la
    estrategia no figura en él, el DD máximo de equity de sus reportes.

    Si esos reportes son de otro bróker con otro contrato (`LOT_EQUIVALENCES`),
    el lote de la cuenta se pasa al del bróker del DD antes de multiplicar.
    """
    excel = rule.get("dd_001")
    maximum = excel if excel else drawdown.get("max_drawdown")
    if maximum is None or maximum <= 0 or positions.balance is None:
        return None
    factor = equivalence["factor"] if equivalence and not excel else 1.0
    target = rule.get("risk_pct") or TARGET_RISK_PERCENT
    measured_lot = lot / factor if lot is not None else None
    percent = maximum * (measured_lot / HISTORICAL_RISK_LOT) / positions.balance * 100 if lot is not None else None
    risk = {
        "percent": _finite(percent), "max_drawdown_at_001": maximum,
        "drawdown_source": "autolot" if excel else "reports",
        "target_percent": target,
        "target_lot": _finite(positions.balance * (target / 100) * HISTORICAL_RISK_LOT / maximum * factor),
        "report_period": "" if excel else drawdown.get("period") or "",
    }
    if factor != 1.0:
        risk["lot_equivalence"] = {**equivalence, "measured_lot": _finite(measured_lot),
                                   "note": _equivalence_note(equivalence, lot)}
    return risk


def _strategies(sets, lots, adjustments, exclusions, drawdowns, positions, rules, basis, equivalent):
    rows = []
    for candidate, set_name in sets:
        name = set_name or candidate
        _, _, opened_at, symbol = lots.get(candidate, (None, None, "", ""))
        rule = rules.get(candidate, {})
        lot, lot_source = _row_lot(candidate, lots, adjustments, positions, basis, rule)
        key = composite(candidate, set_name)
        historical, valley = drawdowns[0].get(key, {}), drawdowns[1].get(key, {})
        equivalence = equivalent(historical.get("symbol") or symbol)
        rows.append({
            "candidate_id": candidate, "name": name[:-4] if name.casefold().endswith(".set") else name,
            "lot": lot, "lot_source": lot_source, "lot_is_manual": lot_source == "manual",
            "opened_at": opened_at, "symbol": symbol,
            "historical_dd_001": historical.get("max_drawdown"), "historical_dd_period": historical.get("period") or "",
            "historical_dd_segments": historical.get("segments") or [],
            "valley_001": valley.get("max_drawdown"), "valley_through": valley.get("history_through") or "",
            "historical_risk": _risk(historical, lot, positions, rule, equivalence),
            # Lo que necesita Mejorar para sumar el backtest con este lote.
            "history_key": key, "lot_factor": equivalence["factor"] if equivalence else 1.0,
        })
        if exclusion := exclusions.get(candidate):
            rows[-1]["exclusion"] = exclusion
    return sorted(rows, key=lambda row: row["name"].casefold())


def portfolio_lots(server, member, positions, adjustments):
    archive = server.live_audit_archive
    key = live_account_wallets._portfolio_key(member)
    executions = _executions(archive, member)
    latest = executions[-1] if executions else {}
    lots = {}
    if latest:
        node = str(member["node_id"])
        source_account = _execution_account(archive, node, latest)
        if all(source_account):
            source = _source_positions(archive, node, executions, source_account, positions)
            operations = _wallet_operations(source, source_account, positions, key, member)
            lots = _latest_lots(operations, member.get("start_on") or "")
    exclusions = _portfolio_exclusions(server, member, latest)
    sets = _strategy_sets(latest, exclusions)
    profile = _audit_profile(server, member, latest)
    basis = _lot_basis(profile, member, positions)
    return {
        "key": key, "node_id": member["node_id"], "portfolio_id": member["portfolio_id"],
        "name": member.get("name") or "", "audit_id": str(latest.get("audit_key") or ""),
        "audited_at": _moment(latest), "lot_basis": basis,
        "strategies": _strategies(
            sets, lots, adjustments.get(key, {}), exclusions,
            (_historical_drawdowns(server, member, latest, positions),
             _historical_valleys(server, member, latest, positions)), positions,
            _autolot_rules(profile, member, sets), basis,
            lambda symbol: _lot_equivalence(server, member, positions, symbol),
        ),
    }


def _adjustments(path):
    return load_json(path) if path.is_file() else {}


def wallet_strategy_lots(server: Any, wallet: dict[str, Any]) -> dict[str, Any]:
    path = server.live_accounts.directory / ADJUSTMENTS_FILE
    adjustments = _adjustments(path).get(wallet["id"], {}).get(wallet["account"], {})
    positions = _account_positions(server, wallet)
    return {
        "calculated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "account": wallet["account"], "login": wallet["login"], "server": wallet["server"],
        "balance": positions.balance, "currency": positions.currency,
        "portfolios": [
            {**portfolio_lots(server, member, positions, adjustments),
             "login": wallet["login"], "server": wallet["server"]}
            for member in wallet["portfolios"]
        ],
    }


def save_strategy_lot(server: Any, wallet: dict[str, Any], body: dict[str, Any]) -> None:
    if body.get("account") != wallet["account"]:
        raise ValueError("Ha cambiado la cuenta de la cartera. Vuelve a abrir la estrategia.")
    key = str(body.get("portfolio") or "")
    candidate = str(body.get("candidate_id") or "")
    member = next((row for row in wallet["portfolios"] if live_account_wallets._portfolio_key(row) == key), None)
    executions = _executions(server.live_audit_archive, member) if member else []
    latest = executions[-1] if executions else {}
    registered = any(name == candidate for name, _ in _strategy_sets(latest, {}))
    if not candidate or not (registered or member and candidate in _portfolio_exclusions(server, member, latest)):
        raise KeyError("La estrategia ya no está disponible en este portafolio")
    value = body.get("lot")
    lot = _positive_volume(value)
    if "lot" not in body or value is not None and (type(value) not in (int, float) or lot is None):
        raise ValueError("Introduce un lote mayor que cero.")
    path = server.live_accounts.directory / ADJUSTMENTS_FILE
    with server.live_accounts.lock:
        adjustments = _adjustments(path)
        rows = adjustments.setdefault(wallet["id"], {}).setdefault(wallet["account"], {}).setdefault(key, {})
        if lot is None:
            rows.pop(candidate, None)
        else:
            rows[candidate] = lot
        save_json(path, adjustments)

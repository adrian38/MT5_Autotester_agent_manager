"""Quitar del pool lo excluido en el bróker y a sus familiares.

La casilla «No usar excluidas ni sus familiares» de Crear, Mejorar y Arreglar.
La cuarentena UBS ya saca del pool el fichero excluido, pero deja pasar:

- **los hermanos**: otros candidatos de la misma semilla y el mismo símbolo
  (`candidates.seed_path`), las variantes `v###` de un mismo `g###_s###`; es la
  misma familia que enseña `sibling_candidates` al excluir;
- **las copias**: la misma estrategia guardada con otro fichero, sobre todo la
  que se excluyó en una cartera manual, que no pasa por la cuarentena. Qué es
  «la misma» lo decide `portfolio_shared.strategy_signature`.

Todo es del mismo bróker: la memoria y las carteras de este `PortfolioSource`.
Qué cuenta y por qué está en `ai_context/no_usar_excluidas_ni_familiares.md`.
"""
from __future__ import annotations

from pathlib import PureWindowsPath
from typing import Any

from portfolio_manager.ubs_portfolio import portfolio_display_symbol, portfolio_symbol_key

from .portfolio_identity import _resolve_source_path
from .portfolio_schema import _has_column, _table_exists, packed_rows
from .portfolio_shared import (
    TIMEFRAME_ALIASES,
    _quarantined_signatures,
    _signed,
    _unsigned_copies,
    member_file,
    strategy_signature,
)


def _without_expert(signature: str) -> str:
    """La huella sin el bot: la manual lo guarda y la cuarentena UBS no."""
    parts = signature.split("|")
    return "|".join(parts[:2] + parts[3:]) if len(parts) == 4 else signature


def _market(symbol: Any, timeframe: Any) -> tuple[str, str]:
    period = str(timeframe or "").strip().upper()
    return portfolio_symbol_key(str(symbol or "")), TIMEFRAME_ALIASES.get(period, period)


class PortfolioSourceFamiliesMixin:
    """Las excluidas de este bróker, por fichero, por huella y por semilla."""

    def _family_key(self, row: dict[str, Any], seed: Any) -> tuple[str, str] | None:
        seed_key = self._path_key(seed) if str(seed or "").strip() else ""
        if not seed_key:
            return None
        display = portfolio_display_symbol(
            str(row.get("target_symbol") or row.get("symbol") or ""),
            universe_files=[self.universe],
        )
        return seed_key, portfolio_symbol_key(display)

    def _excluded_strategies(self) -> tuple[set[str], set[str]]:
        """Ficheros y huellas excluidos, por cualquier motivo y en cualquier cartera."""
        paths = {self._path_key(row.get("set_path")) for row in self.quarantine_rows()}
        excluded_copies = [copy for copy in _unsigned_copies(self) if copy.excluded_since]
        paths.update(copy.file_key for copy in excluded_copies)
        signatures = {_without_expert(value) for value in _quarantined_signatures(self)}
        signatures.update(
            _without_expert(copy.signature) for copy in _signed(excluded_copies) if copy.signature
        )
        return paths, signatures

    def _seed_families(self, paths: set[str]) -> set[tuple[str, str]]:
        """Semilla y símbolo de cada excluida, leídos de `candidates`.

        No sale de `candidate_rows`: una excluida con veredicto perdió sus
        etapas y ya no está ahí, pero su semilla sigue en `candidates`.
        """
        families: set[tuple[str, str]] = set()
        # Resolver la ruta de cada candidato con semilla costaba 3 s en
        # RoboForex: antes se descarta por nombre de fichero.
        names = {PureWindowsPath(path).name for path in paths}
        for _account, memory in self.memory_sources:
            with self.connect_memory(memory) as conn:
                if not _table_exists(conn, "candidates") or not _has_column(conn, "candidates", "seed_path"):
                    continue
                symbols = ["symbol"] + (["target_symbol"] if _has_column(conn, "candidates", "target_symbol") else [])
                rows = packed_rows(
                    conn, "candidates", ("set_path", "seed_path", *symbols),
                    "where coalesce(seed_path, '') != ''",
                )
            for row in rows:
                if PureWindowsPath(str(row.get("set_path") or "")).name.casefold() not in names:
                    continue
                key = self._path_key(_resolve_source_path(row.get("set_path"), self.project))
                if key in paths and (family := self._family_key(row, row.get("seed_path"))):
                    families.add(family)
        return families

    def _same_strategy(self, row: dict[str, Any], signatures: set[str], markets: set[tuple[str, str]]) -> bool:
        symbol = row.get("target_symbol") or row.get("symbol")
        # Sólo se abre el `.set` si comparte mercado con alguna excluida.
        if _market(symbol, row.get("period")) not in markets:
            return False
        signature = strategy_signature(member_file(self, row.get("set_path")), symbol, row.get("period"))
        return bool(signature) and _without_expert(signature) in signatures

    def without_excluded_families(
        self, rows: list[dict[str, Any]], warnings: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """El pool sin las excluidas del bróker, sus copias ni sus hermanos."""
        paths, signatures = self._excluded_strategies()
        if not paths and not signatures:
            return rows
        families = self._seed_families(paths)
        markets = {tuple(value.split("|")[:2]) for value in signatures}
        copies = {
            id(row) for row in rows
            if self._path_key(row.get("set_path")) not in paths
            and self._same_strategy(row, signatures, markets)
        }
        # Una copia arrastra también a sus hermanos.
        for row in rows:
            if id(row) in copies and (family := self._family_key(row, row.get("source_seed_path"))):
                families.add(family)
        kept = [
            row for row in rows
            if id(row) not in copies
            and self._path_key(row.get("set_path")) not in paths
            and self._family_key(row, row.get("source_seed_path")) not in families
        ]
        if warnings is not None and len(kept) < len(rows):
            warnings.append(
                f"{len(rows) - len(kept)} candidata(s) fuera del pool por estar excluidas "
                "en este bróker o ser familiares de una excluida"
            )
        return kept

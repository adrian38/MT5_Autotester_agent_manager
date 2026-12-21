"""Seeds UBS con su Final Tick 6M aceptado, como filas del pool.

La casilla «Usar seeds aceptadas en Final Tick 6M» de Crear, Mejorar y
Arreglar. El criterio de aceptación es el de Experimenta Prop
(`experiment_seed_sets.accepted_seed_rows(require_final_tick_6m=True)`): seed
activa y aceptada, su sonda Final Tick aceptada o sin operaciones OHLC, y su
Final Tick 6M aceptado sobre el mismo fichero (`seed_mtime` y `seed_size`).
Una prueba compara los dos conjuntos.

Una seed no tiene el par IS/OOS de un candidato: su informe propio es una
pasada 2020→hoy, que viaja en `single_pass_report_path` y el cargador UBS parte
por año igual que la de un set manual. Su Final Tick 6M ocupa el sitio del de
un candidato, así que los filtros de 6M la miden igual.

Todo es del bróker de este `PortfolioSource`. Detalle en
`ai_context/seeds_aceptadas_en_el_pool_ubs.md`.
"""
from __future__ import annotations

import re
import sqlite3
from pathlib import PureWindowsPath
from typing import Any

from .portfolio_identity import _normalize_memory_row, _resolve_source_path
from .portfolio_schema import _has_column, _table_exists

SEED_TABLES = ("seed_scores", "seed_final_tick", "seed_final_tick_6m")


def _accepted_seed_sql(conn: sqlite3.Connection) -> str | None:
    """Las seeds que Experimenta Prop acepta, con las columnas de una candidata."""
    if not all(_table_exists(conn, table) for table in SEED_TABLES):
        return None
    metrics = (
        "six.real_tick_metrics_json"
        if _has_column(conn, "seed_final_tick_6m", "real_tick_metrics_json") else "null"
    )
    return f"""
        select ? as account_type, 'seed:' || ? || ':' || s.id as candidate_id,
               s.seed_path as set_path, s.symbol, s.symbol as target_symbol,
               s.seed_path as source_seed_path, s.period, s.family,
               s.report_path as single_pass_report_path,
               six.ohlc_report_path as final_ohlc_report_path,
               six.real_tick_report_path as final_tick_report_path,
               six.from_date as final_tick_from_date, six.to_date as final_tick_to_date,
               {metrics} as final_tick_metrics_json
          from seed_scores s
          join seed_final_tick probe on probe.seed_id = s.id
          join seed_final_tick_6m six on six.seed_id = s.id
           and six.seed_mtime = probe.seed_mtime and six.seed_size = probe.seed_size
         where s.active=1 and s.accepted=1 and s.status='accepted'
           and probe.status in ('accepted', 'pending_ohlc_trades')
           and six.status = 'accepted' and six.accepted = 1
         order by s.id
    """


def _logical_name(value: Any) -> str:
    """El nombre con el que Experimenta Prop deja ganar a la candidata."""
    name = PureWindowsPath(str(value or "")).name.casefold()
    return re.sub(r"^robust_\d{6}_", "", name)


class PortfolioSourceSeedsMixin:
    """Las seeds aceptadas del bróker, listas para el embudo UBS."""

    def accepted_seed_candidate_rows(self) -> list[dict[str, Any]]:
        """Las seeds aceptadas en 6M, sin las que están en cuarentena."""
        result: list[dict[str, Any]] = []
        for account_label, memory in self.memory_sources:
            with self.connect_memory(memory) as conn:
                sql = _accepted_seed_sql(conn)
                if sql is None:
                    continue
                rows = conn.execute(sql, (account_label, account_label)).fetchall()
            for db_row in rows:
                row = _normalize_memory_row(dict(db_row), memory, self.project)
                row["single_pass_report_path"] = _resolve_source_path(
                    row.get("single_pass_report_path"), self.project,
                )
                row["seed_strategy"] = True
                result.append(row)
        return self._without_quarantined(result)

    def with_accepted_seeds(
        self, rows: list[dict[str, Any]], warnings: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """El pool de candidatas con las seeds aceptadas detrás.

        Como en Experimenta Prop, una seed que ya está como candidata
        (`robust_AAAAMM_<seed>`) no entra dos veces: gana la candidata.
        """
        names = {_logical_name(row.get("set_path")) for row in rows}
        seeds = [
            row for row in self.accepted_seed_candidate_rows()
            if _logical_name(row.get("set_path")) not in names
        ]
        if warnings is not None and seeds:
            warnings.append(
                f"{len(seeds)} seed(s) con Final Tick 6M aceptado en el pool. Su histórico "
                "es una sola pasada: el tramo 2025-2026 no es un fuera de muestra reservado."
            )
        return [*rows, *seeds]

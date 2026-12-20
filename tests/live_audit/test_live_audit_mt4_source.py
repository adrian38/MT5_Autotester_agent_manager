"""La cuenta real de una cartera manual leída desde una MT4 (`source_terminal`).

El gecko de `axi_select_1`, cartera manual de RoboForex, opera en una MT4. El
agente exporta el Statement nativo de esa terminal y el manager tiene que
entenderlo en los tres sitios donde vuelve a leer el informe de la cuenta real:
el reanálisis de las reales, el saldo del autolote y el perfil del uso.
"""
from __future__ import annotations

import hashlib
import tempfile
import unittest
import unittest.mock
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from mt5_manager.live_audit import live_audit_autolot, live_audit_executions
from mt5_manager.live_audit.live_audit_settings_schema import normalize_live_audit_settings
from mt5_manager.manager import manager_http, manager_live_audit_routes
from portfolio_manager.mt4_account_history import (
    is_mt4_statement, read_native_mt4_history, read_native_mt4_history_bytes,
)

PERIOD = (
    datetime(2026, 12, 14, tzinfo=timezone.utc),
    datetime(2026, 12, 20, 23, 59, 59, tzinfo=timezone.utc),
)
HEADER = "".join(
    f"<td>{name}</td>" for name in (
        "Ticket", "Open Time", "Type", "Size", "Item", "Price", "S / L", "T / P",
        "Close Time", "Price", "Commission", "Taxes", "Swap", "Profit",
    )
)
NODE = {"id": "roboforex", "url": "http://node", "token": "t"}


def _row(title: str, *cells: str) -> str:
    return f'<tr align=right><td title="{title}">' + "</td><td>".join(cells) + "</td></tr>"


def mt4_statement() -> str:
    """La forma real del Statement: el comentario va en el title del ticket."""
    return "\n".join((
        "<html><body><table>",
        "<tr align=left><td colspan=2><b>Account: 67187867</b></td>"
        "<td colspan=2><b>Currency: USD</b></td></tr>",
        "<tr align=left><td colspan=14><b>Closed Transactions:</b></td></tr>",
        f"<tr>{HEADER}</tr>",
        _row("gecko_xau[sl]", "1001", "2026.12.15 09:09:17", "buy", "0.05", "xauusd",
             "3642.49", "3637.85", "3700.00", "2026.12.16 15:45:54", "3637.85",
             "-0.30", "0.00", "-0.10", "-23.20"),
        '<tr><td title="cancelled">1002</td><td>2026.12.14 01:05:01</td><td>buy stop</td>'
        "<td>0.01</td><td>xauusd</td><td>3858.15</td><td>3823.95</td><td>3937.07</td>"
        "<td>2026.12.18 01:05:01</td><td>3695.57</td><td colspan=4>cancelled</td></tr>",
        '<tr><td title="DEP">1003</td><td>2026.12.01 10:00:00</td><td>balance</td>'
        "<td colspan=10>DEP</td><td>600.00</td></tr>",
        _row("gecko_jpy", "1004", "2026.12.10 10:00:00", "sell", "0.10", "usdjpy",
             "160.737", "160.877", "159.737", "2026.12.21 12:00:00", "160.100",
             "0.00", "0.00", "0.00", "39.80"),
        "<tr align=left><td colspan=14><b>Open Trades:</b></td></tr>",
        f"<tr>{HEADER}</tr>",
        _row("gecko_eur", "1005", "2026.12.17 04:27:08", "sell", "0.02", "eurusd",
             "1.16541", "0.00000", "0.00000", "&nbsp;", "1.16612",
             "0.00", "0.00", "0.00", "-1.42"),
        "<tr align=left><td colspan=14><b>Working Orders:</b></td></tr>",
        "<tr align=left><td colspan=14><b>Summary:</b></td></tr>",
        "<tr><td colspan=2><b>Balance:</b></td><td colspan=2><b>5 034.33</b></td></tr>",
        "</table></body></html>",
    ))


CONTENT = mt4_statement().encode("utf-8")


class Mt4StatementReaderTests(unittest.TestCase):
    def test_the_statement_is_told_apart_from_the_mt5_report(self) -> None:
        self.assertTrue(is_mt4_statement(CONTENT))
        self.assertFalse(is_mt4_statement(b"<html><th>Posiciones</th></html>"))

    def test_only_market_closes_inside_the_period_count_and_keep_their_comment(self) -> None:
        history = read_native_mt4_history_bytes(CONTENT, *PERIOD)
        self.assertEqual([trade["position_id"] for trade in history.closed], [1001])
        trade = history.closed[0]
        self.assertEqual((trade["symbol"], trade["side"], trade["comment"]),
                         ("XAUUSD", "buy", "gecko_xau"))
        self.assertAlmostEqual(trade["profit"], -23.60)
        self.assertEqual((trade["sl"], trade["tp"]), (3637.85, 3700.0))

    def test_what_was_still_open_at_the_end_includes_what_closed_later(self) -> None:
        history = read_native_mt4_history_bytes(CONTENT, *PERIOD)
        self.assertEqual([row["position_id"] for row in history.open_at_end], [1004, 1005])

    def test_points_come_from_the_digits_mt4_prints(self) -> None:
        history = read_native_mt4_history_bytes(CONTENT, *PERIOD)
        self.assertEqual(history.points, {"XAUUSD": .01, "USDJPY": .001, "EURUSD": .00001})
        self.assertEqual(history.currency, "USD")

    def test_a_file_and_the_same_bytes_read_alike(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "statement.html"
            path.write_bytes(CONTENT)
            self.assertEqual(read_native_mt4_history(path, *PERIOD),
                             read_native_mt4_history_bytes(CONTENT, *PERIOD))


class ProfileTests(unittest.TestCase):
    def test_the_real_account_terminal_defaults_to_mt5(self) -> None:
        self.assertEqual(normalize_live_audit_settings({})["source_terminal"], "mt5")
        self.assertEqual(
            normalize_live_audit_settings({"source_terminal": "MT4"})["source_terminal"], "mt4",
        )

    def test_an_unknown_terminal_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "source_terminal"):
            normalize_live_audit_settings({"source_terminal": "ctrader"})


class RereadTests(unittest.TestCase):
    def setUp(self) -> None:
        live_audit_executions._NATIVE_CACHE.clear()

    def test_saved_mt4_trades_are_reread_from_their_statement(self) -> None:
        state = {"last_payload": {
            "audit_id": "20261220_100000_000001", "audit_key": "audit-301-gecko",
            "period_start": PERIOD[0].isoformat(), "period_end": PERIOD[1].isoformat(),
            "real_trades": [{"symbol": "XAUUSD", "position_id": 1001, "comment": "viejo"}],
            "real_history_detail": {
                "real_trades_source": "native_terminal_report", "source_terminal": "mt4",
            },
            "real_account_report": {
                "filename": "real_account_mt4_report.html", "native_terminal_report": True,
                "sha256": hashlib.sha256(CONTENT).hexdigest(),
            },
        }}
        with unittest.mock.patch.object(
            manager_http, "node_artifact_request", return_value=(200, CONTENT, "text/html"),
        ):
            recovered = live_audit_executions.recover_real_trades(NODE, state)
        payload = state["last_payload"]
        self.assertEqual(recovered, 1)
        self.assertEqual(payload["real_trades"][0]["comment"], "gecko_xau")
        self.assertEqual(
            [row["position_id"] for row in payload["open_positions_at_period_end"]], [1004, 1005],
        )

    def test_the_autolot_reads_the_balance_of_an_mt4_statement(self) -> None:
        history = live_audit_autolot.balance_history_from_html(CONTENT)
        self.assertEqual(history[-1]["balance"], 5034.33)
        self.assertAlmostEqual(history[0]["balance"], 5034.33 - 39.80 + 23.60)


class LaunchTests(unittest.TestCase):
    def test_an_agent_without_the_capability_is_not_asked_for_mt4(self) -> None:
        settings = unittest.mock.Mock()
        settings.state.return_value = {
            "configured_audit_ids": ["7"],
            "profiles": {"7": {"portfolio_id": 301, "source_terminal": "mt4"}},
        }
        handler = SimpleNamespace(server=SimpleNamespace(live_audit_settings=settings))
        status = {"capabilities": {"live_audit_restore_account": True}}
        with unittest.mock.patch.object(manager_http, "node_request", return_value=(200, status)):
            with self.assertRaisesRegex(ValueError, "MT4"):
                manager_live_audit_routes.run_payload(handler, "roboforex", NODE, "7")
        settings.credentials.assert_not_called()


if __name__ == "__main__":
    unittest.main()

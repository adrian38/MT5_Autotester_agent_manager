"""Las estrategias de una cartera manual cuyas reales salen de una cuenta MT4.

El Gecko (`GA_01.set`) del uso #177 de RoboForex opera en una MT4 con su propio
login; las otras siete estrategias, en la cuenta MT5 del uso. El agente lee la
MT4 de su Statement nativo y publica esas reales aparte (`mt4_source`); el
manager las junta y no deja que una real cruce de cuenta al emparejar.
"""
from __future__ import annotations

import tempfile
import unittest
import unittest.mock
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from mt5_manager.live_audit.live_audit_mt4_trades import merge_mt4_trades
from mt5_manager.live_audit.live_audit_pairing import _may_pair
from mt5_manager.live_audit.live_audit_settings import LiveAuditSettingsStore
from mt5_manager.live_audit.live_audit_settings_schema import (
    DEFAULT_LIVE_AUDIT_PROFILE, normalize_live_audit_settings,
)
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


def _use(**changes: object) -> dict[str, object]:
    return {
        **DEFAULT_LIVE_AUDIT_PROFILE, "portfolio_id": 177, "portfolio_type": "balanced",
        "source_login": "67187867", "source_server": "RoboForex-ECN",
        "tester_login": "1", "tester_server": "RoboForex-Demo",
        "source_password": "real", "tester_password": "test", **changes,
    }


class ProfileTests(unittest.TestCase):
    def test_no_strategy_reads_from_mt4_by_default(self) -> None:
        profile = normalize_live_audit_settings({})
        self.assertEqual(
            (profile["mt4_strategies"], profile["mt4_login"], profile["mt4_server"]), ([], "", ""),
        )

    def test_marked_strategies_are_kept_once_each(self) -> None:
        profile = normalize_live_audit_settings(
            {"mt4_strategies": ["manual:13", " manual:13 ", ""], "mt4_login": " 5001 "},
        )
        self.assertEqual((profile["mt4_strategies"], profile["mt4_login"]), (["manual:13"], "5001"))

    def test_a_login_with_letters_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "mt4_login"):
            normalize_live_audit_settings({"mt4_login": "gecko"})

    def test_the_retired_whole_use_terminal_is_dropped(self) -> None:
        self.assertNotIn("source_terminal", normalize_live_audit_settings({"source_terminal": "mt4"}))


class StoreTests(unittest.TestCase):
    def test_a_marked_strategy_needs_the_whole_mt4_account(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            store = LiveAuditSettingsStore(Path(folder) / "live_audit_settings.json")
            changes = {"selected_audit_ids": ["u"], "profiles": {"u": _use(
                mt4_strategies=["manual:13"], mt4_login="5001", mt4_server="RoboForex-Pro",
            )}}
            with self.assertRaisesRegex(ValueError, "contraseña de la cuenta MT4"):
                store.update("roboforex", changes)
            changes["profiles"]["u"]["mt4_password"] = "gecko-secret"
            state = store.update("roboforex", changes)
            self.assertEqual(state["configured_audit_ids"], ["u"])
            self.assertTrue(state["credential_state"]["u"]["mt4_password_saved"])
            self.assertEqual(store.credentials("roboforex", "u")["mt4_password"], "gecko-secret")
            self.assertNotIn("gecko-secret", (Path(folder) / "live_audit_credentials.json").read_text())

    def test_a_use_without_mt4_strategies_needs_no_third_password(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            store = LiveAuditSettingsStore(Path(folder) / "live_audit_settings.json")
            state = store.update("roboforex", {"selected_audit_ids": ["u"], "profiles": {"u": _use()}})
            self.assertEqual(state["configured_audit_ids"], ["u"])
            self.assertNotIn("mt4_password", store.credentials("roboforex", "u"))


def _payload() -> dict[str, object]:
    return {
        "request": {"audit_key": "audit-177"},
        "real_trades": [{"symbol": "XAUUSD", "position_id": 7, "side": "buy"}],
        "open_positions_at_period_end": [],
        "symbol_points": {"XAUUSD": 0.01},
        "real_history_detail": {},
        "mt4_source": {
            "login": "5001", "server": "RoboForex-Pro", "strategies": ["manual:13"],
            "real_trades": [{"symbol": "USDJPY", "position_id": 1004, "side": "sell"}],
            "open_positions_at_period_end": [{"symbol": "USDJPY", "position_id": 1005}],
            "symbol_points": {"USDJPY": 0.001, "XAUUSD": 99.0},
        },
    }


class MergeTests(unittest.TestCase):
    def test_mt4_reals_join_the_use_reals_marked_with_their_account(self) -> None:
        payload = _payload()
        self.assertEqual(merge_mt4_trades(payload), 1)
        self.assertEqual(
            [(trade["position_id"], trade.get("account_source")) for trade in payload["real_trades"]],
            [(7, None), (1004, "mt4")],
        )
        self.assertEqual(payload["open_positions_at_period_end"][0]["account_source"], "mt4")
        self.assertEqual(payload["request"]["mt4_strategies"], ["manual:13"])
        self.assertEqual(payload["symbol_points"], {"XAUUSD": 0.01, "USDJPY": 0.001})
        self.assertEqual(payload["real_history_detail"]["mt4_source"]["closed_positions"], 1)

    def test_merging_twice_does_not_duplicate(self) -> None:
        payload = _payload()
        merge_mt4_trades(payload)
        merge_mt4_trades(payload)
        self.assertEqual(len(payload["real_trades"]), 2)
        self.assertEqual(len(payload["open_positions_at_period_end"]), 1)

    def test_a_payload_without_mt4_is_left_alone(self) -> None:
        payload = _payload()
        del payload["mt4_source"]
        self.assertEqual(merge_mt4_trades(payload), 0)
        self.assertNotIn("mt4_strategies", payload["request"])


class PairingTests(unittest.TestCase):
    REQUEST = {"mt4_strategies": ["manual:13"]}
    GECKO = {"strategy": "manual:13", "symbol": "USDJPY", "side": "sell"}
    OTHER = {"strategy": "manual:14", "symbol": "USDJPY", "side": "sell"}
    FROM_MT4 = {"symbol": "USDJPY", "side": "sell", "account_source": "mt4", "position_id": 1}
    FROM_USE = {"symbol": "USDJPY", "side": "sell", "position_id": 2}

    def test_an_mt4_strategy_only_takes_mt4_reals(self) -> None:
        self.assertTrue(_may_pair(self.GECKO, self.FROM_MT4, self.REQUEST))
        self.assertFalse(_may_pair(self.GECKO, self.FROM_USE, self.REQUEST))

    def test_the_rest_never_takes_an_mt4_real(self) -> None:
        self.assertTrue(_may_pair(self.OTHER, self.FROM_USE, self.REQUEST))
        self.assertFalse(_may_pair(self.OTHER, self.FROM_MT4, self.REQUEST))

    def test_without_mt4_strategies_nothing_changes(self) -> None:
        self.assertTrue(_may_pair(self.GECKO, self.FROM_USE, {}))


class LaunchTests(unittest.TestCase):
    def test_an_agent_without_the_capability_is_not_asked_for_mt4(self) -> None:
        settings = unittest.mock.Mock()
        settings.state.return_value = {
            "configured_audit_ids": ["7"],
            "profiles": {"7": {"portfolio_id": 177, "mt4_strategies": ["manual:13"]}},
        }
        handler = SimpleNamespace(server=SimpleNamespace(live_audit_settings=settings))
        status = {"capabilities": {"live_audit_restore_account": True}}
        with unittest.mock.patch.object(manager_http, "node_request", return_value=(200, status)):
            with self.assertRaisesRegex(ValueError, "MT4"):
                manager_live_audit_routes.run_payload(handler, "roboforex", NODE, "7")
        settings.credentials.assert_not_called()


if __name__ == "__main__":
    unittest.main()

"""Las rutas y las pantallas de una exclusión que alcanza a más de un portafolio."""
from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest import mock

from mt5_manager.manager import manager_portfolio_routes
from tools.package_layout import static_source


NODE = {"id": "axi", "url": "http://axi"}
OUTCOME = {"applied": ["#9 · Otra"], "failed": [], "error": ""}
NOTHING = {"applied": [], "failed": [], "error": ""}


def handler_with(profiles: dict | None = None, **portfolios: object) -> SimpleNamespace:
    handler = SimpleNamespace(_send_json=lambda status, value: setattr(handler, "sent", (status, value)))
    handler.server = SimpleNamespace(
        portfolios=mock.Mock(**portfolios),
        live_audit_settings=SimpleNamespace(state=lambda node_id: {"profiles": profiles or {}}),
        live_accounts=mock.Mock(),
    )
    return handler


class SharedExclusionRouteTests(unittest.TestCase):
    def action(self, handler: SimpleNamespace, action: str, body: dict) -> None:
        manager_portfolio_routes.action_route(handler, action, NODE, "axi", "full_history", body)

    def test_the_question_marks_the_portfolios_trading_with_real_money(self) -> None:
        strategies = [{"set_path": "a.set", "portfolios": [{"portfolio_id": 7}, {"portfolio_id": 9}]}]
        handler = handler_with(
            {"7-balanced": {"portfolio_id": 7, "live_trading": True}},
            **{"shared_strategies.return_value": strategies},
        )
        self.action(handler, "shared-strategies", {"set_paths": ["a.set"], "portfolio_id": 5})
        status, value = handler.sent
        self.assertEqual(status, 200)
        self.assertEqual(
            [(copy["portfolio_id"], copy["live"]) for copy in value["strategies"][0]["portfolios"]],
            [(7, True), (9, False)],
        )

    def test_the_plan_is_read_before_excluding(self) -> None:
        # Leído después, quien acaba de caer no se distingue de quien ya estaba.
        handler = handler_with(**{"exclude.return_value": 4, "propagate_exclusion.return_value": OUTCOME})
        portfolios = handler.server.portfolios
        body = {"set_path": "a.set", "reason_code": "degradation", "source_portfolio_id": 5}
        self.action(handler, "exclude", body)
        self.assertEqual(
            [call[0] for call in portfolios.method_calls],
            ["shared_plan", "exclude", "propagate_exclusion"],
        )
        portfolios.propagate_exclusion.assert_called_once_with(
            "axi", portfolios.shared_plan.return_value, "degradation",
        )
        self.assertEqual(handler.sent, (201, {"quarantine_id": 4, "shared": OUTCOME}))

    def test_an_exclusion_that_reaches_nobody_answers_as_always(self) -> None:
        handler = handler_with(**{"exclude.return_value": 4, "propagate_exclusion.return_value": NOTHING})
        self.action(handler, "exclude", {"set_path": "a.set"})
        self.assertEqual(handler.sent, (201, {"quarantine_id": 4}))

    def test_a_rejected_exclusion_is_not_spread(self) -> None:
        handler = handler_with(**{"exclude.side_effect": ValueError("no")})
        with self.assertRaises(ValueError):
            self.action(handler, "exclude", {"set_path": "a.set"})
        handler.server.portfolios.propagate_exclusion.assert_not_called()

    def test_only_going_back_to_the_pool_reinstates_the_copies(self) -> None:
        handler = handler_with(**{
            "requalify.return_value": "pool", "propagate_reinstatement.return_value": OUTCOME,
        })
        self.action(handler, "requalify", {"quarantine_id": "A|1", "reason_code": "pool"})
        self.assertEqual(handler.sent, (200, {"reason_code": "pool", "shared": OUTCOME}))

        handler = handler_with(**{"requalify.return_value": "degradation"})
        self.action(handler, "requalify", {"quarantine_id": "A|1", "reason_code": "degradation"})
        self.assertEqual(handler.sent, (200, {"reason_code": "degradation"}))
        handler.server.portfolios.propagate_reinstatement.assert_not_called()

    def manual(self, operation: str, answer: tuple[int, dict], **portfolios: object) -> SimpleNamespace:
        handler = handler_with(**portfolios)
        with mock.patch.object(
            manager_portfolio_routes.manager_http, "node_request", return_value=answer,
        ):
            manager_portfolio_routes.manual_portfolio_action(handler, NODE, "manual-members", {
                "operation": operation, "portfolio_id": 7, "set_path": "a.set",
            })
        return handler

    def test_a_manual_change_is_spread_in_both_directions(self) -> None:
        for operation, method in (
            ("exclude", "propagate_exclusion"), ("reinstate", "propagate_reinstatement"),
        ):
            with self.subTest(operation=operation):
                handler = self.manual(
                    operation, (200, {"portfolio_id": 7}), **{f"{method}.return_value": OUTCOME},
                )
                self.assertEqual(handler.sent, (200, {"portfolio_id": 7, "shared": OUTCOME}))

    def test_a_busy_node_spreads_nothing(self) -> None:
        handler = self.manual("exclude", (409, {"error": "auditando"}))
        handler.server.portfolios.propagate_exclusion.assert_not_called()
        self.assertEqual(handler.sent, (409, {"error": "auditando"}))

    def test_adding_a_set_says_if_the_broker_had_it_excluded(self) -> None:
        found = [{"set_name": "a.set", "excluded_since": "2026-12-15"}]
        handler = self.manual("add", (200, {"added": 1}), **{"already_excluded.return_value": found})
        self.assertEqual(handler.sent, (200, {"added": 1, "already_excluded": found}))


class SharedExclusionScreenTests(unittest.TestCase):
    def test_every_exclusion_asks_about_the_other_portfolios(self) -> None:
        shared = static_source("exclusion_reason.js")
        self.assertIn("'shared-strategies'", shared)
        # Los familiares marcados entran en la misma pregunta que el elegido.
        plan = shared.split("async function planExclusion(")[1].split(chr(10) + "}")[0]
        self.assertIn("plan.siblings", plan)
        self.assertIn("source_portfolio_id", shared.split("async function runExclusion(")[1])
        for name in ("portfolios.js", "portfolios_monthly.js", "portfolios_grid.js"):
            with self.subTest(script=name):
                self.assertIn("portfolioId: saved ? selectedId : null", static_source(name))
        for name in ("portfolios.js", "portfolios_monthly.js"):
            with self.subTest(script=name):
                self.assertIn("confirmSharedMembers(members, selectedId)", static_source(name))
        # Desde 7318783 la cartera manual excluye y reintegra por lotes de sets:
        # pregunta en las dos operaciones, y eliminar no toca las demás copias.
        batch = static_source("manual_portfolios.js").split("async function applyMemberBatch(")[1].split(chr(10) + "}")[0]
        guarded = batch.split("if (!remove) {")[1].split(chr(10) + "    }")[0]
        self.assertIn("sharedStrategies(postNode, members.map(member => member.set_path), portfolioId)", guarded)
        self.assertIn("confirmSharedStrategies(strategies, {exclude: operation === 'exclude'})", guarded)

    def test_the_manual_screens_load_the_shared_dialog_before_using_it(self) -> None:
        for page, script in (
            ("manual_portfolios.html", "manual_portfolios.js"),
            ("portfolio_manual.html", "portfolio_manual.js"),
        ):
            with self.subTest(page=page):
                source = static_source(page)
                self.assertLess(
                    source.index('src="/exclusion_reason.js"'), source.index(f'src="/{script}"'),
                )
        self.assertIn('id="manual-already-excluded"', static_source("portfolio_manual.html"))

    def test_analysis_names_the_portfolio_next_to_the_date(self) -> None:
        self.assertIn(
            "desde el portafolio ${row.source_portfolio}", static_source("live_audit_reproduction.js"),
        )
        page = static_source("live_audit.html")
        self.assertLess(
            page.index('src="/live_audit_reproduction.js"'), page.index('src="/live_audit.js"'),
        )


if __name__ == "__main__":
    unittest.main()

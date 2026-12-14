"""Enlazar las reales por el comentario que el EA escribió en la orden.

Cuando el EA escribe en el comentario de la orden de apertura un código
—por ejemplo, `TESLA_M15_006`— éste puede nombrar el `.set` que la abrió. No es
una conjetura como el reparto por tiempo y lote, ni trabajo a mano como el Excel
de atribución: lo escribió el programa que operó.

Aquí se comprueban las cuatro mitades: lo que el lector saca del `.docx`, lo que
el módulo valida, lo que el análisis hace con la tabla guardada y que cualquier
broker puede subirla.
"""
from __future__ import annotations

import base64
import io
import unittest
import zipfile
from datetime import datetime, timezone

from mt5_manager.live_audit.live_audit_analysis import analyze
from mt5_manager.live_audit.live_audit_comment_links import (
    MAX_COMMENT_LINKS,
    comment_links_supported,
    import_document,
    links_by_comment,
    normalize_comment_links,
)
from tests.live_audit.test_live_audit_attribution import (
    MEMBER, SET_STEM, STRATEGY, audit_payload, profile, trade,
)
from tests.live_audit.test_live_audit_attribution import imported as excel
from tools.package_layout import static_source

COMMENT = "TESLA_M15_006"
# La celda de mercado que la pantalla exporta para la real huérfana.
ATTRIBUTED_REAL = (
    "XAUUSD · 0,02 lotes; sell; Sin estrategia del tester; magic 111; ticket 111"
)
_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def document_bytes(rows: list[tuple[str, str]], header: bool = True) -> bytes:
    """Un `.docx` con la tabla de dos columnas del documento del usuario."""
    body = "".join(
        "<w:tr>" + "".join(
            f"<w:tc><w:p><w:r><w:t>{cell}</w:t></w:r></w:p></w:tc>" for cell in row
        ) + "</w:tr>"
        for row in ([("Nombre del setfile", "EA_Comment")] if header else []) + rows
    )
    document = (
        f'<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="{_W}">'
        f"<w:body><w:tbl>{body}</w:tbl></w:body></w:document>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types/>')
        archive.writestr("word/document.xml", document)
    return buffer.getvalue()


def imported(rows: list[tuple[str, str]], **changes) -> dict:
    return import_document({
        "filename": "estrategia_comentario_tesla.docx",
        "content_base64": base64.b64encode(document_bytes(rows, **changes)).decode("ascii"),
    })


class DocumentReadingTests(unittest.TestCase):
    def test_the_two_columns_become_comment_to_setfile(self) -> None:
        links = imported([(f"{SET_STEM}.set", COMMENT)])
        self.assertEqual(links["rules"], {COMMENT.casefold(): f"{SET_STEM}.set"})
        self.assertEqual(links["source_name"], "estrategia_comentario_tesla.docx")
        self.assertEqual(len(links["source_sha256"]), 64)

    def test_the_cell_decides_which_column_is_the_setfile(self) -> None:
        # Invertir las columnas enlazaría cada comentario a un `.set` que no
        # existe, y el error sería silencioso: la tabla diría que no enlaza
        # nada. La celda que nombra un `.set` se reconoce sola.
        self.assertEqual(
            imported([(COMMENT, f"{SET_STEM}.set")])["rules"],
            imported([(f"{SET_STEM}.set", COMMENT)])["rules"],
        )

    def test_the_header_row_is_not_a_rule(self) -> None:
        self.assertEqual(len(imported([(f"{SET_STEM}.set", COMMENT)])["rules"]), 1)

    def test_the_comment_is_compared_without_case_or_spare_spaces(self) -> None:
        # MT5 recorta el comentario y el usuario lo escribe en mayúsculas.
        links = imported([(f"{SET_STEM}.set", "  tesla m15 006  ")])
        self.assertEqual(list(links["rules"]), ["tesla m15 006"])

    def test_one_comment_naming_two_setfiles_is_refused(self) -> None:
        # Las reglas son un diccionario por comentario: la segunda fila pisaba
        # a la primera en silencio y la tabla quedaba guardada con un enlace
        # que el usuario no escribió. Así acabaron las reales de
        # `Gold_Phantom_strat5` sumando en `strat8` en el portafolio #186.
        with self.assertRaises(ValueError) as raised:
            imported([("Gold_Phantom_strat5.set", COMMENT),
                      ("Gold_Phantom_strat8.set", COMMENT)])
        self.assertIn(COMMENT, str(raised.exception))
        self.assertIn("Gold_Phantom_strat5.set", str(raised.exception))
        self.assertIn("Gold_Phantom_strat8.set", str(raised.exception))

    def test_the_same_pair_repeated_is_not_a_contradiction(self) -> None:
        # Repetir la fila entera no dice dos cosas distintas, y la extensión
        # no cuenta: el `.set` se compara con el mismo criterio que el autolote.
        links = imported([(f"{SET_STEM}.set", COMMENT), (SET_STEM, COMMENT)])
        self.assertEqual(list(links["rules"]), [COMMENT.casefold()])

    def test_a_document_without_the_table_says_what_se_espera(self) -> None:
        with self.assertRaises(ValueError) as raised:
            imported([])
        self.assertIn("dos columnas", str(raised.exception))

    def test_what_is_not_a_docx_is_refused(self) -> None:
        for broken in (
            {"filename": "tabla.xlsx", "content_base64": ""},
            {"filename": "tabla.docx", "content_base64": "no-es-base64!"},
            {"filename": "tabla.docx", "content_base64": ""},
            {"filename": "tabla.docx",
             "content_base64": base64.b64encode(b"esto no es un zip").decode("ascii")},
        ):
            with self.assertRaises(ValueError):
                import_document(broken)


class NormalizationTests(unittest.TestCase):
    def test_nothing_saved_is_an_empty_table(self) -> None:
        self.assertEqual(
            normalize_comment_links(None),
            {"source_name": "", "source_sha256": "", "rules": {}},
        )

    def test_a_comment_without_setfile_is_refused(self) -> None:
        for broken in ({"rules": {COMMENT: ""}}, {"rules": {"": "x.set"}},
                       {"rules": {"c" * 200: "x.set"}}, {"inventado": 1},
                       {"source_sha256": "no-es-una-huella"}):
            with self.assertRaises(ValueError):
                normalize_comment_links(broken)
        with self.assertRaises(ValueError):
            normalize_comment_links(
                {"rules": {f"c{index}": "x.set" for index in range(MAX_COMMENT_LINKS + 1)}},
            )

    def test_a_setfile_outside_this_portfolio_is_dropped_not_excluded(self) -> None:
        # La tabla es una sola para todos los usos: nombrar el `.set` de otro
        # portafolio no dice nada de éste, y marcarlo como ajeno sacaría de la
        # curva reales que sí son suyas.
        links = imported([(f"{SET_STEM}.set", COMMENT), ("de_otro_portafolio.set", "X_1")])
        resolved = links_by_comment(links, [MEMBER])
        self.assertEqual(list(resolved), [COMMENT.casefold()])
        self.assertEqual(resolved[COMMENT.casefold()]["strategy"], STRATEGY)


class BrokerTests(unittest.TestCase):
    def test_every_broker_can_use_a_user_supplied_comment_table(self) -> None:
        for node in (
            {"portfolio_broker": "AXI"},
            {"portfolio_broker": "ICTRADING"}, {"portfolio_broker": "ROBOFOREX"},
            {"broker": "ROBOFOREX"}, {"id": "axi-standard-192-168-1-152"}, {}, None,
        ):
            self.assertTrue(comment_links_supported(node))


def commented_payload() -> dict:
    """Una real con comentario que ninguna fila del tester reclamó, y una que sí.

    El `audit-109` de `Christmas_Axi` reducido: la real huérfana abre un día
    antes que la operación del tester, fuera de la tolerancia de 120 s, así que
    el reparto no las junta y sólo el comentario las ata. Sigue viva cuando el
    tester entra: si hubiera cerrado antes no podría ser la misma operación.
    """
    base = audit_payload()
    missed = datetime(2026, 9, 24, 9, 0, tzinfo=timezone.utc)
    base["tester_trades"] = [
        {**row, "strategy": STRATEGY} for row in base["tester_trades"]
    ] + [{**trade(missed, 0.02, 7.0, 2), "strategy": STRATEGY}]
    base["real_trades"] = [
        {**row, "comment": COMMENT if row["position_id"] == 111 else "[sl 4133.78]"}
        for row in base["real_trades"]
    ]
    base["real_trades"][-1]["close_time"] = missed.replace(hour=10).isoformat()
    base["period_end"] = "2026-09-24T23:59:59+00:00"
    base["request"]["period_end_date"] = "2026-09-24"
    base["strategies"] = {STRATEGY: 2}
    return base


class AnalysisTests(unittest.TestCase):
    def analysed(self, **changes) -> dict:
        links = imported([(f"{SET_STEM}.set", COMMENT)])
        return analyze(commented_payload(), profile(comment_links=links, **changes))

    def test_the_comment_names_the_owner_of_a_real_without_a_pair(self) -> None:
        detail = analyze(
            commented_payload(), profile(),
        )["comparison_detail"]
        self.assertNotIn("attribution", detail["unmatched_real_operations"][0])
        self.assertEqual(detail["operation_comparisons"][1]["status"], "missing")

    def test_with_the_table_it_pairs_the_row_that_had_no_real(self) -> None:
        detail = self.analysed()["comparison_detail"]
        row = detail["operation_comparisons"][1]
        self.assertEqual(str(row["real"]["position_id"]), "111")
        # La fila dice de qué prueba salió: el EA, no el Excel.
        self.assertEqual(row["attributed_pair"], "comment")
        self.assertEqual(detail["attributed_pairs"], 1)
        self.assertEqual(detail["unmatched_real_operations"], [])

    def test_it_does_not_loosen_any_tolerance(self) -> None:
        # La real abrió un día antes y perdió 11,00 contra los 7,00 del tester.
        result = self.analysed()
        row = result["comparison_detail"]["operation_comparisons"][1]
        self.assertEqual(row["status"], "deviation")
        self.assertIn("open_time", row["reasons"])
        self.assertEqual(result["missing_real_trades"], 0)

    def test_the_comment_does_not_pair_a_real_that_closed_days_before(self) -> None:
        # El comentario dice de qué `.set` es la real, no a qué fila corresponde.
        base = commented_payload()
        base["real_trades"][-1]["close_time"] = "2026-09-23T09:30:00+00:00"
        links = imported([(f"{SET_STEM}.set", COMMENT)])
        detail = analyze(base, profile(comment_links=links))["comparison_detail"]
        self.assertEqual(detail["operation_comparisons"][1]["status"], "missing")
        orphan, = detail["unmatched_real_operations"]
        self.assertEqual(orphan["attribution"]["strategy"], STRATEGY)

    def test_it_never_pairs_a_real_of_the_opposite_side(self) -> None:
        # `_pair_cost` exige mismo lado, así que la fila emparejada no vuelve a
        # compararlo: un `buy` contra un `sell` salía DESVIACIÓN con desviación
        # de tiempo y PnL, como si fuera la misma operación medida con holgura,
        # y metía en la curva Real el resultado de la operación contraria.
        base = commented_payload()
        base["tester_trades"][1] = {**base["tester_trades"][1], "side": "buy"}
        links = imported([(f"{SET_STEM}.set", COMMENT)])
        detail = analyze(base, profile(comment_links=links))["comparison_detail"]
        row = detail["operation_comparisons"][1]
        self.assertEqual(row["status"], "missing")
        self.assertEqual(row["reasons"], ["no_real_same_symbol_and_side"])
        self.assertEqual(detail["attributed_pairs"], 0)

    def test_it_never_pairs_a_real_of_another_instrument(self) -> None:
        # Un comentario compartido por varias estrategias —`p_xmas` nombra 47
        # reales de cinco símbolos en `Christmas_Axi`— emparejaba una fila
        # XAUUSD con una real GOOGL y salía DESVIACIÓN, sin que ningún motivo
        # dijera que son instrumentos distintos. Para cuando esto corre, los
        # alias ya están aplicados, así que exigir el símbolo no cierra nada.
        other = {**MEMBER, "candidate_id": "otro", "symbol": "GOOGL",
                 "set_name": "otro.set", "set_id": "/runs/otro.set"}
        base = commented_payload()
        base["selected_members"] = [MEMBER, other]
        base["volume_rules"]["googl"] = {"volume_min": 0.01, "volume_step": 0.01}
        base["real_trades"] = [
            {**row, **({"symbol": "GOOGL"} if row["position_id"] == 111 else {})}
            for row in base["real_trades"]
        ]
        links = imported([(f"{SET_STEM}.set", COMMENT)])
        detail = analyze(base, profile(comment_links=links))["comparison_detail"]
        self.assertEqual(detail["operation_comparisons"][1]["status"], "missing")
        self.assertEqual(detail["attributed_pairs"], 0)

    def test_a_comment_that_no_rule_names_leaves_the_real_as_it_was(self) -> None:
        links = imported([(f"{SET_STEM}.set", "TESLA_M15_999")])
        detail = analyze(
            commented_payload(), profile(comment_links=links),
        )["comparison_detail"]
        self.assertEqual(detail["operation_comparisons"][1]["status"], "missing")
        self.assertEqual(detail["attributed_pairs"], 0)

    def test_the_comment_wins_over_an_excel_that_names_another_owner(self) -> None:
        # El comentario lo escribió el programa que operó; el Excel lo tecleó
        # el usuario cuando no tenía esa señal. Así, subir el documento retira
        # solo lo viejo que lo contradiga.
        # Nombra un `.set`, aunque ya no sea miembro: eso es una
        # atribución vieja, no una exclusión deliberada.
        mistaken = excel([(ATTRIBUTED_REAL, "ubs-tsla.nas-h1-tsv99.set")])
        detail = self.analysed(real_attribution=mistaken)["comparison_detail"]
        self.assertEqual(detail["operation_comparisons"][1]["attributed_pair"], "comment")
        self.assertEqual(detail["attributed_pairs"], 1)
        # Y sin el documento, el Excel sigue mandando: la real queda excluida.
        alone = analyze(
            commented_payload(), profile(real_attribution=mistaken),
        )["comparison_detail"]
        self.assertTrue(alone["unmatched_real_operations"][0]["attribution"]["excluded"])

    def test_the_comment_does_not_overrule_an_exclusion(self) -> None:
        # «No contabiliza en este portafolio» no es una conjetura sobre el
        # dueño sino una afirmación sobre pertenencia, y el comentario sólo
        # nombra el `.set`: la misma estrategia puede estar operando fuera de
        # este portafolio. Dejar que ganara devolvía a la curva Real 15
        # operaciones y −31,01 € que el usuario había sacado a mano.
        foreign = excel([
            (ATTRIBUTED_REAL, "no contabiliza en este portafolio"),
        ])
        detail = self.analysed(real_attribution=foreign)["comparison_detail"]
        loose = detail["unmatched_real_operations"]
        self.assertEqual(len(loose), 1)
        self.assertTrue(loose[0]["attribution"]["excluded"])
        self.assertEqual(loose[0]["attribution"]["source"], "manual")
        self.assertEqual(detail["attributed_pairs"], 0)
        self.assertEqual(detail["real_attribution"]["excluded"], 1)

    def _two_strategies_one_real(self) -> dict:
        """Una sola real, que el comentario da a `STRATEGY` y la geometría a otra.

        Es el `audit-109` de `Christmas_Axi` en pequeño: varias estrategias del
        mismo símbolo y un comentario que nombra a una de ellas. Sin el
        documento, la real se va con la fila que mejor encaja; de las 55 reales
        con comentario `TESLA_M15_*` el documento sólo decidía el dueño de la
        única que se quedaba suelta.
        """
        opened = datetime(2026, 9, 22, 9, 0, tzinfo=timezone.utc)
        other = {**MEMBER, "candidate_id": "otro", "set_name": "otro.set",
                 "set_id": "/runs/otro.set"}
        base = audit_payload()
        base["selected_members"] = [MEMBER, other]
        base["strategies"] = {"otro": 1}
        base["tester_trades"] = [{**trade(opened, 0.02, 5.0, 1), "strategy": "otro"}]
        base["real_trades"] = [{**trade(opened, 0.02, 4.0, 900), "comment": COMMENT}]
        return base

    def test_the_comment_keeps_the_real_away_from_another_strategy(self) -> None:
        base = self._two_strategies_one_real()
        # Sin el documento manda la geometría y la real acaba en «otro».
        loose = analyze(base, profile())["comparison_detail"]
        self.assertEqual(loose["operation_comparisons"][0]["status"], "matched")
        # Con él, la real sólo puede ir a la estrategia que su comentario
        # nombra: la fila de «otro» se queda sin real y la real sin pareja.
        links = imported([(f"{SET_STEM}.set", COMMENT)])
        detail = analyze(base, profile(comment_links=links))["comparison_detail"]
        row = detail["operation_comparisons"][0]
        self.assertIsNone(row["real"])
        self.assertEqual(row["status"], "missing")
        self.assertEqual(len(detail["unmatched_real_operations"]), 1)
        self.assertEqual(
            detail["unmatched_real_operations"][0]["attribution"]["source"], "comment",
        )
        self.assertEqual(detail["commented_reals"], 1)

    def test_the_row_without_real_says_the_comment_gave_it_to_another(self) -> None:
        # La real libre está a 0 s y el motivo acusaba a la tolerancia de
        # apertura, así que la fila mandaba a mirar el emparejamiento cuando lo
        # que había que corregir era el documento. Visto en el portafolio #186.
        base = self._two_strategies_one_real()
        links = imported([(f"{SET_STEM}.set", COMMENT)])
        row = analyze(base, profile(comment_links=links))["comparison_detail"][
            "operation_comparisons"
        ][0]
        self.assertEqual(row["measurements"]["nearest_open_time_delta_seconds"], 0.0)
        self.assertEqual(row["reasons"], ["claimed_by_comment_owner"])
        self.assertEqual(row["nearest_unused_real_owner"]["strategy"], STRATEGY)
        self.assertEqual(
            row["nearest_unused_real_owner"]["strategy_set"], f"{SET_STEM}.set",
        )

    def test_without_the_table_the_reason_keeps_blaming_the_tolerance(self) -> None:
        # El motivo nuevo no puede comerse al viejo: sin dueño declarado la
        # real más cercana sigue estando fuera de tolerancia y eso es cierto.
        base = self._two_strategies_one_real()
        base["real_trades"][0] = {
            **trade(datetime(2026, 9, 22, 12, 0, tzinfo=timezone.utc), 0.02, 4.0, 900),
            "comment": COMMENT,
        }
        row = analyze(base, profile())["comparison_detail"]["operation_comparisons"][0]
        self.assertEqual(row["reasons"], ["open_time_outside_tolerance"])
        self.assertIsNone(row["nearest_unused_real_owner"])

    def test_the_table_travels_in_the_analysis_so_the_screen_can_show_it(self) -> None:
        analysis = self.analysed()["analysis"]
        self.assertEqual(list(analysis["tolerances"]["comment_links"]["rules"]), [COMMENT.casefold()])
        self.assertTrue(analysis["comment_links_supported"])
        self.assertTrue(
            analyze(commented_payload(), profile(_comment_links_supported=True))
            ["analysis"]["comment_links_supported"],
        )


class ScreenTests(unittest.TestCase):
    def setUp(self) -> None:
        self.page = static_source("live_audit_analysis.html")
        self.script = static_source("live_audit_analysis.js")
        self.result = static_source("live_audit_result.js")

    def test_the_button_is_visible_without_waiting_for_a_broker_capability(self) -> None:
        self.assertIn('id="comment-links-upload"', self.page)
        label = self.page.split('id="comment-links-upload"', 1)[1].split(">", 1)[0]
        self.assertNotIn("hidden", label)
        self.assertIn("querySelector('#comment-links-upload').hidden = false", self.script)

    def test_the_upload_goes_to_the_route_and_saves_the_criterion(self) -> None:
        self.assertIn("live-audit-comment-links-import", self.script)
        self.assertIn("changeCriterion('comment-links'", self.script)

    def test_the_row_does_not_present_the_two_sources_alike(self) -> None:
        self.assertIn("comentario del EA", self.result)
        self.assertIn("Excel de atribución", self.result)

    def test_the_row_says_the_attribution_came_from_the_comment(self) -> None:
        # Decir «atribuidas a mano» de lo que decidió el documento hacía que el
        # usuario descartara la única explicación de que el importe Real no
        # cuadre con la suma del detalle de operaciones.
        self.assertIn("attributed_source", self.script)
        self.assertIn("por el comentario del EA", self.script)
        self.assertIn("detalle de operaciones", self.script)

    def test_both_screens_name_the_strategy_that_claimed_the_candidate(self) -> None:
        # El motivo lo calcula el manager; si una de las dos pantallas no lo
        # sabe leer, la fila vuelve a dejar al usuario sin saber qué corregir.
        for script in (self.script, self.result):
            self.assertIn("nearest_unused_real_owner", script)
        self.assertIn("claimed_by_comment_owner", self.result)


if __name__ == "__main__":
    unittest.main()

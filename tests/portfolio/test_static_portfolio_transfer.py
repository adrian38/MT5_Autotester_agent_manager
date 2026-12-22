from __future__ import annotations

import unittest
from pathlib import Path

from lxml import html
from tools.package_layout import static_source


class PortfolioImportScreenTests(unittest.TestCase):
    """Importar existe en los tres ámbitos y hereda el transporte de exportar."""

    PAGES = ("portfolios", "portfolios_monthly", "portfolios_grid")

    def static(self, name: str) -> str:
        return static_source(name)

    def test_every_scope_offers_the_import_button(self) -> None:
        for name in self.PAGES:
            page, script = self.static(f"{name}.html"), self.static(f"{name}.js")
            with self.subTest(page=name):
                self.assertIn('id="portfolio-import"', page)
                self.assertIn('src="/portfolio_transfer.js"', page)
                self.assertIn("pickPortfolioImportSource(", script)
                self.assertIn("describePortfolioImport(data)", script)
                # El velo cubre la reconstruccion, nunca el selector de origen.
                self.assertLess(
                    script.index("pickPortfolioImportSource("),
                    script.index("portfolioImportProgress(label)"),
                )
                self.assertIn("portfolioImportProgress(label)", script)

    def test_the_import_mirrors_the_export_transport(self) -> None:
        # Con `export_mode=folder` el manager abre su selector nativo; con
        # `download` el ZIP viaja desde el navegador. Si la importación solo
        # cubriera uno, quedaría inservible en el otro despliegue.
        transfer = self.static("portfolio_transfer.js")
        self.assertIn("exportMode === 'download'", transfer)
        self.assertIn("'choose-import-folder'", transfer)
        self.assertIn("readAsDataURL", transfer)


class ExclusionReasonScreenTests(unittest.TestCase):
    """Las tres pantallas piden el motivo y reparten la cuarentena en cuatro tablas.

    Los tres ámbitos tienen interfaz separada a propósito, así que sin una prueba
    que los recorra a los tres una mejora se queda en la pantalla donde nació.
    """

    PAGES = ("portfolios", "portfolios_monthly", "portfolios_grid")

    def static(self, name: str) -> str:
        return static_source(name)

    def test_every_scope_has_the_three_verdict_tables(self) -> None:
        for name in self.PAGES:
            page = self.static(f"{name}.html")
            with self.subTest(page=name):
                self.assertIn('id="quarantine-rows"', page)
                self.assertIn('id="quarantine-degradation-rows"', page)
                self.assertIn('id="quarantine-ohlc-rows"', page)
                self.assertIn('id="quarantine-live-rows"', page)
                self.assertIn('src="/exclusion_reason.js"', page)

    def test_the_verdict_panels_share_a_row_of_equal_columns(self) -> None:
        # Sueltos caían en las columnas 1fr/1.3fr del inventario y el de la
        # izquierda salía estrecho, partiendo la fecha en dos líneas. El número
        # de columnas no se fija: con el tercer panel, dos fijas dejaban uno
        # solo en una fila a media anchura.
        styles = self.static("styles.css")
        self.assertIn(".portfolio-inventory-verdicts{grid-column:1/-1", styles)
        self.assertIn("grid-template-columns:repeat(auto-fit,minmax(330px,1fr))", styles)
        for name in self.PAGES:
            page = html.fromstring(self.static(f"{name}.html"))
            with self.subTest(page=name):
                wrappers = page.xpath('//div[@class="portfolio-inventory-verdicts"]')
                self.assertEqual(len(wrappers), 1)
                self.assertEqual(
                    [child.get("class") for child in wrappers[0]],
                    ["inventory-panel"] * 3,
                )

    def test_the_radio_of_each_option_escapes_the_global_input_rule(self) -> None:
        # `input,select{width:100%;padding:10px;border:...}` alcanza también a
        # los radios: cada uno era una caja ancha con el punto centrado dentro,
        # así que caía en una x distinta en cada fila según su texto.
        styles = self.static("styles.css")
        self.assertIn(".reason-option input{width:auto", styles)
        self.assertIn("padding:0;border:0", styles)

    def test_the_toast_wraps_long_windows_paths(self) -> None:
        # Los avisos llevan rutas de Windows, que no tienen espacios: sin
        # permitir el corte dentro de la palabra el texto se salía del recuadro.
        styles = self.static("styles.css")
        self.assertIn("overflow-wrap:anywhere", styles)
        self.assertIn("max-width:min(420px,calc(100vw - 48px))", styles)

    def test_the_panel_note_lives_inside_the_panel_padding(self) -> None:
        # El panel no tiene padding propio: lo pone .panel-title. Sin esto la
        # nota salía pegada al borde y desalineada con el título.
        self.assertIn(".quarantine-verdict-note{margin:0;padding:11px 15px 0", self.static("styles.css"))

    def test_every_scope_asks_for_the_reason_and_sends_its_code(self) -> None:
        for name in self.PAGES:
            script = self.static(f"{name}.js")
            with self.subTest(script=name):
                # UBS normal añade la acción por set de la ventana de símbolo;
                # las otras pantallas tienen una sola exclusión individual.
                singles = 2 if name == "portfolios" else 1
                # La individual pasa por `planExclusion`, que pide el motivo y
                # además ofrece los hermanos. La múltiple se queda con el motivo
                # a secas: con N estrategias marcadas no hay una sola de la que
                # colgar el parentesco, y unir los hermanos de todas convertiría
                # una selección explícita en una lista sorpresa.
                self.assertEqual(script.count("await planExclusion("), singles)
                self.assertEqual(script.count("await runExclusion("), singles)
                self.assertEqual(script.count("await askExclusionReason("), 1)
                self.assertEqual(script.count("reason_code: reasonCode"), 1)
                self.assertIn("renderQuarantineTables(quarantine);", script)

    def test_every_scope_paints_an_excluded_member_red_and_flips_its_button(self) -> None:
        # Un portafolio guardado puede contener una estrategia que ya no es
        # candidata: excluir dejó de tocar el resultado guardado. Sin marcarla,
        # la tabla ofrecía «Excluir» sobre algo ya excluido.
        for name in self.PAGES:
            script = self.static(f"{name}.js")
            with self.subTest(script=name):
                self.assertIn("excludedRowClass(member)", script)
                self.assertIn("excludedMemberChip(member)", script)
                self.assertIn("memberExclusionButton(member, 'detail', index)", script)
                self.assertIn("async function reinstateStrategy(", script)
                # Ya excluida no se vuelve a marcar para excluirla en lote.
                self.assertIn("memberIsExcluded(member) ? ' disabled' : ''", script)
        shared = self.static("exclusion_reason.js")
        # Reintegrar es `requalify` al pool, el mismo camino que la tabla de
        # excluidas: dos formas de reintegrar podrían divergir.
        self.assertIn("reason_code: 'pool'", shared)
        self.assertIn("quarantine_id: member.quarantine_key", shared)
        self.assertIn(".member-excluded>:is(td,th){background:", self.static("styles.css"))

    def test_the_sibling_dialog_is_an_offer_and_never_blocks_the_exclusion(self) -> None:
        script = self.static("exclusion_reason.js")
        # Leer los hermanos es una lectura más; si falla, la exclusión de
        # siempre tiene que seguir saliendo. Un `throw` aquí convertiría una
        # ayuda en un candado.
        self.assertIn("return {reasonCode, siblings: []};", script)
        self.assertIn("postManager('siblings', {set_path: setPath})", script)
        # Desmarcados por defecto: arrastrar hermanos es decisión del usuario.
        self.assertNotIn("checked>", script.split("siblingRowMarkup")[1].split("}")[0])
        self.assertIn("data-sibling-all", script)
        self.assertIn("data-sibling-none", script)
        # La ventana sólo sale si hay algún hermano que arrastrar: con cuatro
        # suspendidos y ninguna casilla era un paso de más (2026-12-21).
        # El árbol cuenta igual: sin hermanos libres puede quedar alguien de él.
        self.assertIn("if (!data || !(offered(data.siblings) || offered(data.tree)))", script)
        self.assertNotIn("Ninguno sigue en el pool", script)
        # Un hermano ya excluido se enseña, pero no se vuelve a excluir: eso le
        # reescribiría el motivo que ya tiene.
        self.assertIn("input[data-sibling]:not(:disabled)", script)

    def test_the_rest_of_the_tree_is_a_separate_folded_option(self) -> None:
        # Decisión del usuario (2026-12-22): el árbol entero se ofrece, pero
        # aparte de los hermanos, plegado, por relación y sin nada marcado. En
        # AXI el de un SALESFORCE H1 eran 330 sets: no puede caer de un clic.
        script = self.static("exclusion_reason.js")
        section = script.split("function treeSectionMarkup")[1].split("\n}\n")[0]
        self.assertIn("<details class=\"sibling-tree\">", section)
        self.assertNotIn("<details class=\"sibling-tree\" open", section)
        self.assertNotIn("checked", script.split("function treeGroupMarkup")[1].split("\n}\n")[0])
        # «Todos los hermanos» no arrastra al árbol; «Ninguno» limpia los dos.
        all_button = script.split("[data-sibling-all]').onclick")[1].split("};")[0]
        self.assertNotIn("treeInputs", all_button)
        self.assertIn("[...inputs, ...treeInputs].forEach(input => { input.checked = false; })", script)
        # El botón y el aviso separan hermanas del árbol.
        self.assertIn("tree ? `${tree} del árbol` : ''", script)
        self.assertIn(".sibling-tree>summary{", self.static("styles.css"))

    def test_every_reason_code_matches_the_python_side(self) -> None:
        script = self.static("exclusion_reason.js")
        from mt5_manager.portfolio import candidate_verdict

        for code in candidate_verdict.REASON_CODES:
            self.assertIn(f"code: '{code}'", script)
            self.assertIn(f"{code}: []", script)
            # La etiqueta del selector y la de la tabla son la misma cadena: dos
            # textos distintos para un mismo estado se leen como dos estados.
            self.assertIn(f"label: '{candidate_verdict.REASON_LABELS[code]}'", script)

    def test_the_table_button_offers_every_reason_and_the_pool(self) -> None:
        # El botón de la tabla no es «Reintegrar» a secas: mueve la estrategia
        # entre los cuatro motivos y el pool, que son estados de la misma cosa.
        script = self.static("exclusion_reason.js")
        self.assertIn("code: 'pool'", script)
        self.assertIn("options: [...EXCLUSION_REASONS, POOL_TARGET]", script)
        # Excluir NO ofrece el pool: no es un motivo de exclusión.
        self.assertIn("options: EXCLUSION_REASONS,", script)
        self.assertIn('onclick="requalifyStrategy(', script)

    def test_every_scope_sends_the_requalification_to_its_own_endpoint(self) -> None:
        for name in self.PAGES:
            script = self.static(f"{name}.js")
            with self.subTest(script=name):
                self.assertIn("async function requalifyStrategy(", script)
                self.assertIn("postManager('requalify'", script)
                self.assertIn("reason_code: target", script)
                self.assertNotIn("postManager('release'", script)

    def test_choosing_the_current_state_reports_that_nothing_changed(self) -> None:
        helper = self.static("exclusion_reason.js")
        self.assertIn("function quarantineTargetIsTheSame(", helper)
        for name in self.PAGES:
            script = self.static(f"{name}.js")
            with self.subTest(script=name):
                expected = 2 if name == "portfolios" else 1
                self.assertEqual(script.count("quarantineTargetIsTheSame("), expected)
                self.assertNotIn("target === currentCode) return;", script)
                self.assertNotIn("target === row.reason_code) return;", script)


if __name__ == "__main__":
    unittest.main()

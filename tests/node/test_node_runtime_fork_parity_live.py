"""Parity checks for node lifecycle and live-audit runtime behavior."""
from __future__ import annotations

import re
from pathlib import Path

try:
    from .node_runtime_parity_base import (
        FORK_CANDIDATES, MANAGER_ROOT, NodeRuntimeForkParityBase,
        fork_live_account_source, fork_live_audit_source, fork_node_source,
        fork_node_tests, fork_node_tests_source,
        domain_sources, manager_node_source, manager_snapshot_source, module_source,
    )
except ImportError:
    from tests.node.node_runtime_parity_base import (
        FORK_CANDIDATES, MANAGER_ROOT, NodeRuntimeForkParityBase,
        fork_live_account_source, fork_live_audit_source, fork_node_source,
        fork_node_tests, fork_node_tests_source,
        domain_sources, manager_node_source, manager_snapshot_source, module_source,
    )


# Cada criterio del auditor que tiene que existir en la copia del agente, con
# lo que se rompe si falta. Vive fuera del método porque la lista crece y la
# comprobación no puede pasar de 60 líneas por culpa de la tabla.
AUDITOR_RESTORE_TOKENS = (
    ("def _restore_tester_login", "la restauración de la cuenta de pruebas"),
    (
        "def _persist_terminal_account_retrying",
        "el segundo intento que salva la carrera del arranque con el INI",
    ),
    ("def _remember_real_account_terminal", "el registro de terminales con la cuenta real"),
    ("def _tester_terminal_pool", "el reparto del tester entre terminales habilitadas"),
    (
        "def _multiterminal_worker_limit",
        "el tope de terminales simultáneas que el nodo ya aplica al pipeline",
    ),
    (
        "def _principal_terminal_only",
        "la casilla del multiterminal: desmarcada, todo el uso va a la principal",
    ),
    ('"use_multiterminal"', "la casilla que el manager manda en el payload del uso"),
    (
        "single_terminal_audit",
        "el modo que leen la cuenta real, el tester, el informe nativo y la restauración",
    ),
    (
        "def _unique_terminal_paths",
        "el descarte de la instalación repetida, que no es una terminal más",
    ),
    (
        "def _honour_stop_request",
        "el corte entre fases que atiende el botón de detener",
    ),
    (
        "def _terminate_tester_process",
        "cortar el lanzador del tester sin forzar el cierre de ninguna terminal",
    ),
    (
        "def _close_tester_terminals",
        "cerrar las terminales que el tester dejó abiertas al detener",
    ),
    ('"stopped"', "el estado DETENIDA, que no es una avería del auditor"),
    ('"tester_execution"', "la evidencia del modo y del pool de terminales ejecutado"),
    ('"workers": str(', "el número efectivo de terminales del tester"),
    ("def _close_terminal_pids_gracefully", "el cierre que deja a MT5 guardar la cuenta"),
    ('request["restore_login"]', "el login final independiente de la cuenta tester"),
    ('request["restore_password"]', "la credencial final independiente de la cuenta tester"),
    ('request["restore_server"]', "el servidor final independiente de la cuenta tester"),
    ('"finalizing"', "el estado que impide publicar un fin antes de restaurar las terminales"),
)


def _delegates_to_the_manager(project: Path) -> bool:
    return "last_payload=payload" in fork_live_audit_source(project)


class NodeRuntimeForkParityLiveTests(NodeRuntimeForkParityBase):
    def test_stop_without_the_lock_reaches_every_reachable_fork(self) -> None:
        # Quien retiene el bloqueo es el nodo del agente, así que ahí es donde
        # detener se quedaba esperando. Un nodo sin portar acepta el POST, tarda
        # minutos en atenderlo y deja el trabajo corriendo: la pantalla dice que
        # falló y el pipeline sigue. No hay 404 que lo delate.
        manager_node = manager_node_source()
        for token in (
            "self.stop_requested = True",
            "self.lock.acquire(timeout=CONTROL_LOCK_TIMEOUT)",
            "def _honour_stop_request",
        ):
            self.assertIn(token, manager_node, f"El manager perdió `{token}`.")

        def check(project: Path, _source: str) -> None:
            node_source = fork_node_source(project)
            for token, hint in (
                ("self.stop_requested = True", "la petición de parada fuera del bloqueo"),
                (
                    "self.lock.acquire(timeout=CONTROL_LOCK_TIMEOUT)",
                    "la espera acotada por el bloqueo",
                ),
                ("def _honour_stop_request", "el cierre del pipeline entre etapas"),
                (
                    "if self.stop_requested or self.pause_requested:",
                    "la comprobación dentro del bucle que descarta etapas",
                ),
            ):
                self._assert_present(
                    node_source,
                    re.escape(token),
                    f"{project}: falta {hint} (`{token}`) en manager_node_runtime/node.py. "
                    "Portar el cambio desde mt5_manager/node/node.py: sin él, «Detener» no "
                    "hace nada mientras el pipeline descarta etapas sin pendientes, que "
                    "en una reparación de cien runs son minutos seguidos. Duplicar la "
                    "prueba en tests/test_manager_node_stop.py y reiniciar la aplicación "
                    "del agente.",
                )
            covered = [
                path for path in fork_node_tests(project)
                if "stop_requested" in path.read_text(encoding="utf-8", errors="replace")
            ]
            self.assertTrue(
                covered,
                msg=(
                    f"{project}: ninguna prueba del nodo cubre detener con el bloqueo "
                    "ocupado; duplicar allí la cobertura de `stop_requested`."
                ),
            )

        self._assert_on_every_fork(check, "detener sin depender del bloqueo")

    def test_application_restart_reaches_every_embedded_node_fork(self) -> None:
        manager_node = manager_node_source()
        self.assertIn("/api/v1/application/restart", manager_node)
        self.assertIn("application_restart", manager_node)

        def check(project: Path, _source: str) -> None:
            node_source = fork_node_source(project)
            lifecycle_source = (project / "manager_node_lifecycle.py").read_text(
                encoding="utf-8", errors="replace"
            )
            lifecycle_tests = fork_node_tests_source(project, "lifecycle")
            for token in (
                "/api/v1/application/restart",
                "application_restart",
                "request_application_restart",
            ):
                self.assertIn(token, node_source, msg=f"{project}: falta `{token}` en el nodo real")
            # Aquí se comprueba el criterio, no cómo se escribe el comando. Hasta
            # el 2026-10-31 se exigía la cadena `git pull --ff-only origin`, y eso
            # dejó la guarda en rojo cuando Vantage partió ese pull en `fetch` +
            # `merge --ff-only`, que hace exactamente lo mismo: el fast-forward no
            # se había perdido, sólo había cambiado de nombre. Lo que no puede
            # faltar es traer origin, conservar el fast-forward, rehacer los
            # commits locales cuando la rama diverge —si no, un checkout con
            # commits sin publicar deja de sincronizar para siempre— y las dos
            # barandillas del rebase: no tocar un árbol sucio y abortar al
            # conflicto, porque el relanzamiento carga esos fuentes acto seguido.
            for token in (
                "restart_callback",
                "consume_restart_request",
                "sync_origin_before_relaunch",
                "FETCH_HEAD",
                "--ff-only",
                "--untracked-files=no",
                "git rebase --abort",
                "git push origin",
                "relaunch_application",
            ):
                self.assertIn(token, lifecycle_source, msg=f"{project}: falta `{token}` en el ciclo de vida")
            self.assertIn(
                "/api/v1/application/restart",
                lifecycle_tests,
                msg=f"{project}: el reinicio completo no tiene prueba en el proyecto del agente",
            )

        self._assert_on_every_fork(check, "reinicio completo de la aplicacion")

    @staticmethod
    def _manager_auditor_source() -> str:
        """El auditor del manager entero, sea cual sea su carpeta.

        Era un `glob("live_audit_*.py")` sobre la raiz del paquete, que al
        bajar el dominio a `mt5_manager/live_audit/` devolvio cero
        ficheros. `domain_sources` recorre el paquete entero.
        """
        return domain_sources("live_audit")

    def _assert_manager_auditor_restore_contract(self) -> None:
        manager_engine = self._manager_auditor_source()
        manager_node = manager_node_source()
        self.assertIn('"live_audit_restore_account": True', manager_node)
        for token in (
            "def _restore_tester_login",
            "def _persist_terminal_account_retrying",
            "def _remember_real_account_terminal",
            "def _tester_terminal_pool",
            "def _multiterminal_worker_limit",
            "def _principal_terminal_only",
            '"use_multiterminal"',
            "single_terminal_audit",
            "def _honour_stop_request",
            "def _terminate_tester_process",
            "def _close_tester_terminals",
            '"stopped"',
            "def _unique_terminal_paths",
            '"tester_execution"',
            # Sin el nombre de la variable: el fork lo escribe
            # `str(terminals.workers)` y el criterio es el mismo.
            '"workers": str(',
            "def _close_terminal_pids_gracefully",
            "remember_for=str(request[\"audit_key\"])",
            'request["restore_login"]',
            'request["restore_password"]',
            'request["restore_server"]',
            '"finalizing"',
        ):
            self.assertIn(token, manager_engine, f"El manager perdió `{token}`.")

    def _check_auditor_restore_on_fork(self, project: Path, _source: str) -> None:
        source = fork_live_audit_source(project)
        if not source:
            print(f"\n[paridad] auditor real: {project} no tiene manager_node_runtime/live_audit.py")
            return
        node_source = fork_node_source(project)
        self.assertIn(
            '"live_audit_restore_account": True', node_source,
            f"{project}: el runtime nuevo no anuncia al manager la restauración independiente.",
        )
        for token, hint in AUDITOR_RESTORE_TOKENS:
            self._assert_present(
                source,
                re.escape(token),
                f"{project}: falta {hint} (`{token}`) en manager_node_runtime/live_audit.py. "
                "Portar el cambio desde mt5_manager/live_audit/live_audit_engine.py: sin él el "
                "terminal se queda en la cuenta real y el siguiente backtest del "
                "pipeline no usa la cuenta demo de pruebas.",
            )
        self._assert_absent(
            source, r"finally:\s*\n\s*if paused_by_auditor:",
            f"{project}: la copia del agente reanuda el pipeline sin restaurar antes la "
            "cuenta de pruebas del terminal.",
        )
        covered = [
            path for path in fork_node_tests(project)
            if "_restore_tester_login" in path.read_text(encoding="utf-8", errors="replace")
            or "terminal_restore" in path.read_text(encoding="utf-8", errors="replace")
        ]
        self.assertTrue(covered, msg=(
            f"{project}: ninguna prueba del nodo cubre en qué cuenta queda el terminal; "
            "duplicar allí la cobertura de `terminal_restore`."
        ))

    def test_the_auditor_leaves_the_configured_account_on_every_ported_fork(self) -> None:
        self._assert_manager_auditor_restore_contract()
        self._assert_on_every_fork(
            self._check_auditor_restore_on_fork,
            "cuenta que queda en el terminal tras auditar",
        )

    def test_the_auditor_accepts_a_single_variant_improvement_on_every_ported_fork(self) -> None:
        tokens = (
            "def single_variant_mode", "own_mode = single_variant_mode(detail)",
            "guarda una sola variante, modo",
        )
        manager_engine = self._manager_auditor_source()
        for token in tokens:
            self.assertIn(token, manager_engine, f"El manager perdió `{token}`.")

        def check(project: Path, _source: str) -> None:
            source = fork_live_audit_source(project)
            if not source:
                return
            for token in tokens:
                self.assertIn(token, source, f"{project}: falta `{token}` en el auditor real")

        self._assert_on_every_fork(check, "auditar una mejora de una sola variante")

    def test_the_account_read_waits_out_the_access_point_scan_on_every_fork(self) -> None:
        # `_active_account_settled` espera a que la cuenta conmute; esto es la
        # relectura de después, que decidía con **una sola** muestra de
        # `connected`. Entre una y otra cabe el «scanning network for access
        # points», y ahí vale `False` sin que la cuenta tenga nada malo: el
        # 2026-11-01 costó `10068103@Axi-US50-Demo` en el sondeo de AXI —con su
        # tanda dada por agotada— y la auditoría del uso 109, sobre una cuenta
        # que ese mismo turno se leyó bien dos veces. El dato sólo lo ve el
        # nodo: sin el port, esa copia sigue perdiendo cuentas por un parpadeo.
        audit_token = "_login, _server, connected = self._settled_account("
        snapshot_tokens = ("def _settled_connection", "if not _settled_connection(mt5, ")
        self.assertIn(audit_token, self._manager_auditor_source(), "El manager lo perdió.")
        manager_snapshot = manager_snapshot_source()
        for token in snapshot_tokens:
            self.assertIn(token, manager_snapshot, f"El manager perdió `{token}`.")

        def check(project: Path, _source: str) -> None:
            self._assert_present(
                fork_live_audit_source(project), re.escape(audit_token),
                f"{project}: la auditoría sigue decidiendo con una sola lectura de "
                "`connected`. Portar el reasentamiento desde "
                "mt5_manager/live_audit/live_audit_extraction.py.",
            )
            for token in snapshot_tokens:
                self._assert_present(
                    fork_live_account_source(project), re.escape(token),
                    f"{project}: el sondeo de cuentas sigue decidiendo con una sola "
                    "lectura de `connected`. Portar `_settled_connection` desde "
                    "mt5_manager/live_account/live_account_snapshot.py.",
                )

        self._assert_on_every_fork(check, "reasentar la conexión antes de darla por perdida")

    def test_the_tester_login_check_waits_for_the_switch_on_every_ported_fork(self) -> None:
        tokens = (
            "def _settled_account", "def _activate_account",
            "def _active_account_settled",
            "tester_login_settle_seconds", "mt5.login(int(login)",
        )
        manager_engine = self._manager_auditor_source()
        for token in tokens:
            self.assertIn(token, manager_engine, f"El manager perdió `{token}`.")

        def check(project: Path, _source: str) -> None:
            source = fork_live_audit_source(project)
            if not source:
                return
            for token in tokens:
                self.assertIn(token, source, f"{project}: falta `{token}` en el auditor real")

        self._assert_on_every_fork(check, "esperar la conmutación de la cuenta tester")

    def test_the_real_lot_drives_volume_and_pnl_on_every_ported_fork(self) -> None:
        tokens = (
            "def _expected_real_volume", "def _matching_open_position",
            "real_position_still_open_at_period_end", "tester_scaled_to_real_lot",
            "open_positions_at_period_end",
        )
        manager_engine = self._manager_auditor_source()
        for token in tokens:
            self.assertIn(token, manager_engine, f"El manager perdió `{token}`.")

        def check(project: Path, _source: str) -> None:
            if _delegates_to_the_manager(project):
                return
            source = fork_live_audit_source(project)
            if not source:
                return
            for token in tokens:
                self.assertIn(token, source, f"{project}: falta `{token}` en el auditor real")

        self._assert_on_every_fork(check, "lote real como expectativa de volumen y PnL")

    def test_every_fork_publishes_the_entry_stops_of_each_real_trade(self) -> None:
        # El SL/TP de la orden de entrada es la huella que empareja un cierre
        # real con la operación del tester. El criterio lo aplica el manager,
        # pero el dato sólo lo puede observar el nodo: sin el port, la copia de
        # ese agente audita sin la evidencia más fuerte y nadie lo dice.
        tokens = (
            "def _entry_order_stops", "def _real_order_stops",
            "history_orders_get", '"position_id": position',
            'getattr(trade, "sl"', 'getattr(trade, "tp"',
        )
        manager_engine = self._manager_auditor_source()
        for token in tokens:
            self.assertIn(token, manager_engine, f"El manager perdió `{token}`.")
        self.assertIn(
            "def _stops_evidence", manager_engine,
            "El manager dejó de usar los stops para repartir los cierres reales.",
        )

        def check(project: Path, _source: str) -> None:
            source = fork_live_audit_source(project)
            if not source:
                return
            for token in tokens:
                self._assert_present(
                    source, re.escape(token),
                    f"{project}: falta `{token}` en el auditor real. Portar la "
                    "publicación de SL/TP desde mt5_manager/live_audit/live_audit_extraction.py "
                    "y mt5_manager/live_audit/live_audit_tester.py, y duplicar la prueba en "
                    "tests/test_manager_node_live_audit.py.",
                )

        self._assert_on_every_fork(check, "stops de entrada de cada cierre real")

    def test_every_fork_falls_back_to_the_native_report_when_the_api_is_empty(self) -> None:
        # `history_deals_get` devuelve una caché que puede estar vacía justo
        # después de cambiar de login. El 2026-10-24 dio 0 deals de la cuenta
        # 77049426 y la auditoría publicó «0 reales» mientras el HTML que ese
        # mismo terminal acababa de escribir traía 50 posiciones cerradas. El
        # dato sólo lo ve el nodo: sin el port, esa copia sigue publicando
        # ceros y el manager no tiene con qué desmentirlos.
        tokens = (
            "def _contrasted_with_native_report", "read_native_account_history",
            '"real_trades_source"', '"native_closed_positions"',
        )
        manager_engine = self._manager_auditor_source()
        for token in tokens:
            self.assertIn(token, manager_engine, f"El manager perdió `{token}`.")
        reader = (
            Path(__file__).resolve().parents[2] / "portfolio_manager" / "mt5_account_history.py"
        ).read_text(encoding="utf-8")

        def check(project: Path, _source: str) -> None:
            source = fork_live_audit_source(project)
            if not source:
                return
            for token in tokens:
                self._assert_present(
                    source, re.escape(token),
                    f"{project}: falta `{token}` en el auditor real. Portar "
                    "`_contrasted_with_native_report` desde "
                    "mt5_manager/live_audit/live_audit_extraction.py y duplicar la prueba en "
                    "tests/test_manager_node_live_audit.py.",
                )
            parser = project / "portfolio_manager" / "mt5_account_history.py"
            self.assertTrue(
                parser.is_file(),
                f"{project}: falta portfolio_manager/mt5_account_history.py, que es "
                "quien lee el informe nativo del terminal.",
            )
            self.assertIn(
                "def read_native_account_history",
                parser.read_text(encoding="utf-8"),
                f"{project}: su copia del lector del informe nativo no publica la función.",
            )
            # El lector es el mismo fichero en los dos lados. Casaba el
            # comentario por segundo de apertura y en AXI, RoboForex e IC
            # repartía el de la última transacción a todas las posiciones de
            # ese segundo: arreglarlo sólo aquí dejaba el nodo publicándolo mal.
            self.assertEqual(
                parser.read_text(encoding="utf-8").splitlines(), reader.splitlines(),
                f"{project}: su portfolio_manager/mt5_account_history.py no es el del manager.",
            )

        self._assert_on_every_fork(check, "informe nativo como red de la API vacía")

    def test_broker_prefixed_symbols_keep_their_price_floor_on_every_ported_fork(self) -> None:
        tokens = ("_NIKKEI_SYMBOL_PREFIXES", '"nikkei"', r're.sub(r"^[^A-Z0-9]+"')
        for token in tokens:
            self.assertIn(token, self._manager_auditor_source(), f"El manager perdió `{token}`.")

        def check(project: Path, _source: str) -> None:
            if _delegates_to_the_manager(project):
                return
            source = fork_live_audit_source(project)
            if not source:
                return
            for token in tokens:
                self.assertIn(token, source, f"{project}: falta `{token}` en el precio real")

        self._assert_on_every_fork(check, "piso de precio con prefijo de broker")

    def test_a_ported_fork_publishes_raw_material_instead_of_a_verdict(self) -> None:
        analysis = module_source("live_audit_analysis")
        for token in ("def analyze", "def analyse_node_state", "def has_raw_material"):
            self.assertIn(token, analysis, f"El manager perdió `{token}`.")
        ported: list[Path] = []

        def check(project: Path, _source: str) -> None:
            source = fork_live_audit_source(project)
            if not source:
                return
            if "last_payload=payload" in source:
                ported.append(project)
                self.assertIn('"last_payload": raw.get("last_payload")', source)

        self._assert_on_every_fork(check, "el nodo publica materia prima")
        if not ported:
            self.skipTest("Ninguna copia alcanzable tiene el reparto nuevo")

    def test_ictrading_live_auditor_has_calendar_boundaries_and_effective_lot_contract(self) -> None:
        manager_engine = self._manager_auditor_source()
        ic_project = FORK_CANDIDATES[0]
        ic_engine = fork_live_audit_source(ic_project)
        if not ic_engine:
            self.skipTest(f"La copia ICTrading no está montada: {ic_project}")
        node_tokens = (
            "def _audit_period",
            'period_mode == "fixed_dates"',
            "datetime.min.time()",
            "datetime.max.time()",
            "tester_lot = max(portfolio_lot, volume_min)",
            "configured_lot_below_broker_minimum",
            "lot_matches_effective_lot",
        )
        comparison_tokens = (
            "def _effective_price_tolerance", "def _pnl_comparison",
            '"pnl_policy": "adverse_shortfall_only"', '"pnl_adverse_delta"',
            '"indices": 10.5', '"gold": 2.05', '"silver": 0.02',
            '"jpy_fx": 0.05', '"fx": 0.0005',
        )
        for token in (*node_tokens, *comparison_tokens):
            self.assertIn(token, manager_engine, f"El manager perdió `{token}`.")
        for token in node_tokens:
            self.assertIn(token, ic_engine, f"ICTrading no ejecutará la regla `{token}`.")
        if not _delegates_to_the_manager(ic_project):
            for token in comparison_tokens:
                self.assertIn(token, ic_engine, f"ICTrading no ejecutará la regla `{token}`.")

    def test_every_reachable_fork_ignores_fields_from_a_newer_manager(self) -> None:
        # El manager manda la tanda de riesgo por equity (`max_balance_dd_001`,
        # `max_equity_dd_001`, DD flotante, rendimiento reciente, rutas de informe)
        # y los campos de auditoría del resultado. El `portfolio_manager/ubs_portfolio.py`
        # de cada agente es una generación anterior y no los declara: con
        # `StrategyAllocation(**item)` el nodo moría con `unexpected keyword argument`,
        # devolvía un 500 con la traza en su consola y solo guardaba en el segundo
        # POST, el del reintento con `legacy_compatible_portfolio_save_payload`.
        # El reintento del manager es la red, no el arreglo: cada guardado dejaba
        # una traza que parecía una caída.
        self._assert_present(
            self.manager_source,
            r"StrategyAllocation\(\*\*_supported_dataclass_values\(",
            "El manager dejó de tolerar campos desconocidos al reconstruir las "
            "asignaciones; sin eso esta paridad no compara nada.",
        )

        def check(project: Path, source: str) -> None:
            for dataclass_name in (
                "StrategyAllocation",
                "OptimizationDecision",
                "UnusedSetInfo",
                "BootstrapDrawdownAnalysis",
                "PortfolioResult",
            ):
                self._assert_absent(
                    source,
                    rf"{dataclass_name}\(\*\*(?:item|stress|result_values)\)",
                    f"{project}: `_deserialize_proposals` sigue construyendo "
                    f"{dataclass_name} con el diccionario crudo del manager. "
                    "Portar `_supported_dataclass_values` de "
                    "mt5_manager/portfolio/portfolio_service.py a "
                    "manager_node_runtime/portfolio_save.py: sin él, cada guardado "
                    "deja un TypeError y una traza en la consola del agente antes "
                    "de que el manager reintente con el payload heredado.",
                )
            self._assert_present(
                source,
                r"def _supported_dataclass_values",
                f"{project}: falta `_supported_dataclass_values` en "
                "manager_node_runtime/portfolio_save.py.",
            )
            covered = [
                path for path in fork_node_tests(project)
                if "max_balance_dd_001" in path.read_text(encoding="utf-8", errors="replace")
            ]
            self.assertTrue(
                covered,
                msg=(
                    f"{project}: ninguna prueba del nodo cubre un payload de un manager "
                    "más nuevo; duplicar allí la cobertura del filtro de campos."
                ),
            )

        self._assert_on_every_fork(check, "campos nuevos del manager en el guardado")

    def test_optional_cli_values_are_omitted_instead_of_stringified_on_every_fork(self) -> None:
        # `_add` es quien construye la línea de comandos de ubs_agent.py, y quien
        # la ejecuta es el nodo del agente. Con `str(None)` la semilla vacía se
        # convertía en `--random-seed None` y argparse mataba la generación con
        # código 2 antes de crear un solo candidato (2026-08-17, run #124 de
        # ICTrading). Arreglarlo solo aquí no habría cambiado nada para el usuario.
        manager_node = manager_node_source()
        self._assert_present(
            manager_node,
            r"def _add\(.*?\n(?:\s*#.*\n)*\s*if value is None:\s*\n\s*return",
            "El manager volvió a convertir un valor opcional en el texto \"None\" "
            "al construir la orden de ubs_agent.py.",
        )

        def check(project: Path, _source: str) -> None:
            node_source = fork_node_source(project)
            self._assert_present(
                node_source,
                r"def _add\(.*?\n(?:\s*#.*\n)*\s*if value is None:\s*\n\s*return",
                f"{project}: `_add` de manager_node_runtime/node.py sigue pasando "
                "el texto \"None\" como valor. Portar la guarda del manager "
                "(`if value is None: return`): sin ella, dejar la semilla "
                "reproducible vacía hace fallar la generación con código 2.",
            )

        self._assert_on_every_fork(check, "valores opcionales de la orden de ubs_agent.py")

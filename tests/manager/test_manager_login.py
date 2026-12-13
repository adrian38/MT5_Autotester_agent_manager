"""Sin sesion no se ve nada del manager, por el servidor de verdad.

Va por HTTP contra un `ManagerServer` y no contra `guard` a solas: lo que
importa es que **ninguna** ruta conteste antes que la puerta, y eso solo se ve
pasando por el despacho.
"""
from __future__ import annotations

import http.client
import json
import os
import tempfile
import threading
import unittest
import urllib.parse
from pathlib import Path
from unittest.mock import patch

from mt5_manager.common import save_json
from mt5_manager.manager import manager_auth, manager_login_routes
from mt5_manager.manager.manager import STATIC_FILES, ManagerServer
from mt5_manager.manager.manager_auth import ManagerLogin, TooManyAttempts, new_record

PASSWORD = "una clave de prueba"


class ManagerLoginTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "manager_login.json"
        self.now = 1_000_000.0

    def login(self, **options) -> ManagerLogin:
        return ManagerLogin(self.path, clock=lambda: self.now, **options)

    def test_the_password_is_not_in_the_file(self) -> None:
        save_json(self.path, new_record(PASSWORD))
        self.assertNotIn(PASSWORD, self.path.read_text(encoding="utf-8"))

    def test_a_short_password_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            new_record("corta")

    def test_the_session_survives_a_restart_and_expires(self) -> None:
        save_json(self.path, new_record(PASSWORD))
        token = self.login().open_session(PASSWORD)
        self.assertTrue(self.login().valid_session(token))
        self.now += manager_auth.SESSION_SECONDS + 1
        self.assertFalse(self.login().valid_session(token))

    def test_changing_the_password_closes_the_open_sessions(self) -> None:
        save_json(self.path, new_record(PASSWORD))
        token = self.login().open_session(PASSWORD)
        save_json(self.path, new_record(PASSWORD))
        self.assertFalse(self.login().valid_session(token))

    def test_a_forged_or_stretched_session_is_worth_nothing(self) -> None:
        save_json(self.path, new_record(PASSWORD))
        login = self.login()
        expires, nonce, signature = login.open_session(PASSWORD).split(".")
        for token in (
            "", ".", "..", "x", f"{int(expires) + 1}.{nonce}.{signature}",
            f"{expires}.{nonce}.", f"{expires}.{nonce}.ñ",
        ):
            with self.subTest(token=token):
                self.assertFalse(login.valid_session(token))

    def test_too_many_failures_stop_even_the_good_one_for_a_while(self) -> None:
        save_json(self.path, new_record(PASSWORD))
        login = self.login()
        with patch.object(manager_auth, "_digest", return_value="mala"):
            for _ in range(manager_auth.MAX_FAILURES):
                self.assertIsNone(login.open_session("otra"))
        with self.assertRaises(TooManyAttempts):
            login.open_session(PASSWORD)
        self.now += manager_auth.FAILURE_WINDOW_SECONDS + 1
        self.assertIsNotNone(login.open_session(PASSWORD))

    def test_only_an_unpublished_manager_without_password_is_open(self) -> None:
        self.assertFalse(self.login().required)
        self.assertTrue(self.login(published=True).required)
        save_json(self.path, new_record(PASSWORD))
        self.assertTrue(self.login().required)

    def test_a_broken_file_closes_instead_of_opening(self) -> None:
        for content in ("{", "[]", "{}", '{"salt": "zz", "hash": "a", "session_secret": "b"}'):
            with self.subTest(content=content), patch("sys.stderr"):
                self.path.write_text(content, encoding="utf-8")
                login = self.login()
                self.assertTrue(login.required)
                self.assertIsNone(login.open_session(PASSWORD))

    def test_the_proxy_domain_is_what_says_published(self) -> None:
        config = {"login_file": str(self.path)}
        with patch.dict(os.environ, {"MANAGER_DOMAIN": "casa.ddns.net"}):
            self.assertTrue(manager_auth.from_config(config).required)
            self.assertFalse(manager_auth.from_config({}).required)
        with patch.dict(os.environ, {"MANAGER_DOMAIN": ""}):
            self.assertFalse(manager_auth.from_config(config).required)


class SafeNextTest(unittest.TestCase):
    def test_it_never_leaves_the_manager(self) -> None:
        for value in (
            "", "https://malo.example", "//malo.example", "/\\malo.example",
            "javascript:alert(1)", "/a\r\nSet-Cookie: x=1", "/login", "/login?next=/login",
        ):
            with self.subTest(value=value):
                self.assertEqual(manager_login_routes.safe_next(value), "/")
        self.assertEqual(
            manager_login_routes.safe_next("/live_audit.html?node=a"), "/live_audit.html?node=a",
        )


class ManagerLoginHttpTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.path = root / "manager_login.json"
        save_json(self.path, new_record(PASSWORD))
        with patch.dict(os.environ, {"MANAGER_DOMAIN": "casa.ddns.net"}):
            self.server = ManagerServer(("127.0.0.1", 0), {
                "nodes": [{"id": "ic", "name": "IC", "url": "http://127.0.0.1:9"}],
                "login_file": str(self.path),
                "preferences_file": str(root / "preferences.json"),
                "portfolio_settings_file": str(root / "portfolio.json"),
                "live_audit_settings_file": str(root / "live_audit.json"),
                "live_audit_scheduler_settings_file": str(root / "scheduler.json"),
            })
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        log = patch("mt5_manager.manager.manager_handler.ManagerHandler.log_message")
        log.start()
        self.addCleanup(log.stop)

    def ask(self, method: str, path: str, body: str | None = None, **headers: str):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        try:
            connection.request(method, path, body, headers)
            response = connection.getresponse()
            return response.status, response.headers, response.read().decode("utf-8", "replace")
        finally:
            connection.close()

    def enter(self, password: str = PASSWORD, **fields: str):
        return self.ask("POST", "/login", urllib.parse.urlencode({"password": password, **fields}))

    def cookie(self) -> str:
        return self.enter()[1]["Set-Cookie"].split(";")[0]

    def test_no_data_route_answers_without_a_session(self) -> None:
        for path in (
            "/api/nodes", "/api/pulse", "/api/live-accounts", "/api/manager/restart",
            "/api/nodes/ic/live-audit-password/1", "/api/live-account-alternate-password/ic",
            "/api/web-push/config", "/app.js", "/no-existe", "//api/nodes", "/login/",
        ):
            with self.subTest(path=path):
                status, headers, body = self.ask("GET", path)
                self.assertEqual(status, 401)
                self.assertEqual(headers["X-Manager-Login"], "required")
                self.assertIn("error", json.loads(body))

    def test_no_order_is_accepted_without_a_session(self) -> None:
        with patch.object(self.server.manager_restart, "start") as restart:
            for path in ("/api/manager/restart", "/api/nodes/ic/start", "/sw.js", "/icon-192.png"):
                with self.subTest(path=path):
                    self.assertEqual(self.ask("POST", path, "{}")[0], 401)
        restart.assert_not_called()

    def test_every_screen_goes_to_the_door_and_comes_back(self) -> None:
        for name in sorted(name for name in STATIC_FILES if name.endswith(".html")):
            status, headers, _ = self.ask("GET", f"/{name}")
            self.assertEqual((status, headers["Location"]), (303, f"/login?next=%2F{name}"))
        self.assertEqual(self.ask("GET", "/")[1]["Location"], "/login")
        status, headers, _ = self.enter(next="/patrimonio.html?mes=1")
        self.assertEqual((status, headers["Location"]), (303, "/patrimonio.html?mes=1"))

    def test_what_the_browser_asks_without_cookies_is_served(self) -> None:
        for path in manager_login_routes.PUBLIC - {"/ca.crt"}:
            with self.subTest(path=path):
                self.assertEqual(self.ask("GET", path)[0], 200)

    def test_the_session_opens_the_manager_and_logout_clears_it(self) -> None:
        cookie = self.cookie()
        for header in (cookie, f"otra=a=b; ring={{x}}; {cookie}"):
            self.assertEqual(self.ask("GET", "/api/nodes", Cookie=header)[0], 200)
        self.assertIn("accounts.js", self.ask("GET", "/", Cookie=cookie)[2])
        _, headers, _ = self.ask("POST", "/login", "action=logout", Cookie=cookie)
        self.assertIn("Max-Age=0", headers["Set-Cookie"])

    def test_the_cookie_is_secure_only_behind_https(self) -> None:
        plain = self.enter()[1]["Set-Cookie"]
        self.assertIn("HttpOnly; SameSite=Lax", plain)
        self.assertNotIn("Secure", plain)
        body = urllib.parse.urlencode({"password": PASSWORD})
        secure = self.ask("POST", "/login", body, **{"X-Forwarded-Proto": "https"})[1]["Set-Cookie"]
        self.assertTrue(secure.endswith("; Secure"))

    def test_a_bad_password_opens_nothing_and_is_not_echoed(self) -> None:
        status, headers, body = self.enter("<b>otra</b>", next='/"><script>')
        self.assertEqual(status, 401)
        self.assertNotIn("Set-Cookie", headers)
        self.assertNotIn("otra", body)
        self.assertNotIn("<script>", body)

    def test_a_form_from_another_site_is_refused(self) -> None:
        body = urllib.parse.urlencode({"password": PASSWORD})
        status, headers, _ = self.ask("POST", "/login", body, Origin="https://malo.example")
        self.assertEqual(status, 400)
        self.assertNotIn("Set-Cookie", headers)

    def test_published_without_a_password_says_how_to_set_it(self) -> None:
        self.path.unlink()
        self.server.login._read_at = None
        self.assertEqual(self.ask("GET", "/api/nodes")[0], 401)
        status, _, body = self.ask("GET", "/login")
        # 200: es donde acaba el HEALTHCHECK de la imagen siguiendo `/`.
        self.assertEqual(status, 200)
        self.assertIn(manager_login_routes.SET_PASSWORD, body)
        self.assertEqual(self.enter()[0], 503)


if __name__ == "__main__":
    unittest.main()

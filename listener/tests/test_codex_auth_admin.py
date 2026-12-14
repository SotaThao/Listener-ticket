"""Admin HTTP surface of the codex-auth account swap: status block, forced no-restart, 64 KiB body."""

import contextlib
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import http.client

from tg_triage import admin, secret_ipc, secrets_store
from tests.test_admin_service import BASE_SCHEMA, NOW, PASSWORD, UI_JOB_ID, _hash_file

TOKEN_SENTINEL = "CODEX_AUTH_TOKEN_NEVER_REFLECT_73"
STAMP = "2026-12-07T01:00:00+00:00"
CODEX = {"configured": True, "account": "a***@example.com", "plan": "plus",
         "verified_at": "2026-12-07T01:12:00Z", "previous_available": True}
PREV_REF = "b" * 32
BODY_LIMIT = 64 * 1024
MODEL = {"transport": "app_server", "default": "gpt-6.2-sol", "allowed": ["gpt-6.2-sol", "gpt-6.2-astra"],
         "selected": "gpt-6.2-astra", "selected_state": "ok", "effective": "gpt-6.2-astra",
         "updated_at": STAMP, "previous": "older-model"}
PAIR = {**MODEL, "efforts": ["low", "medium", "high"], "default_effort": "low", "selected_effort": "high",
        "effective_effort": "high", "previous_effort": "medium"}


class CodexAuthAdminTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.hash_path = self.root / "passwd"
        _hash_file(self.hash_path)
        self.calls = []
        self.codex = dict(CODEX)
        self.codex_model = Ellipsis
        self.server = admin.AdminServer(("127.0.0.1", 0), self.root / "unused.sqlite3", self.hash_path,
                                        clock=lambda: NOW, session_hours=1, secret_client=self.client)
        self.server.secret_store = type("Store", (), {"status": lambda *_a, **_k: []})()
        thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05})
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.cookie = self.login()

    def client(self, op, args):
        self.calls.append((op, dict(args)))
        if op == "status":
            status = {"bot": {"state": "running", "pid": 100, "instance": "f" * 32},
                      "write_ready": True, "previous": {}, "model": None, "active_job": None}
            if self.codex is not Ellipsis:
                status["codex"] = self.codex
            if self.codex_model is not Ellipsis:
                status["codex_model"] = self.codex_model
            return status
        if op == "history":
            return {"entries": [{"ts": STAMP, "action": "set", "name": admin.CODEX_AUTH,
                                 "actor": "admin-ui.0123456789ab", "source": "ui", "result": "saved_next_start"}]}
        checking = op == "check"
        return {"job": {"id": args["id"], "name": args["name"], "actor": args["actor"], "action": op,
                        "phase": "done", "stored": not checking, "check": "verified", "started_at": STAMP,
                        "finished_at": STAMP, "result": {"code": "model_verified" if checking else "saved_next_start",
                                                         "unit_pid": None,
                                                         "effective": None if checking else "next_start"}}}

    def request(self, path, *, method="GET", cookie=None, body=None, headers=None):
        headers = dict(headers or {})
        if cookie:
            headers["Cookie"] = cookie
        if body is not None:
            body = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        with contextlib.closing(http.client.HTTPConnection(*self.server.server_address, timeout=3)) as conn:
            conn.request(method, path, body, headers)
            response = conn.getresponse()
            return response.status, response.headers, response.read()

    def login(self):
        status, headers, _ = self.request("/api/login", method="POST", body={"password": PASSWORD})
        self.assertEqual(status, 204)
        return headers["Set-Cookie"].split(";", 1)[0]

    def summary(self):
        status, _, raw = self.request("/api/secrets", cookie=self.cookie)
        self.assertEqual(status, 200)
        return json.loads(raw)

    def headers(self):
        return {"Origin": f"http://127.0.0.1:{self.server.server_port}",
                "X-CSRF-Token": self.summary()["csrf_token"], "Idempotency-Key": UI_JOB_ID}

    def post(self, path="/api/secrets/codex-auth", *, headers=None, size=None, **overrides):
        body = {"confirm_password": PASSWORD, "value": TOKEN_SENTINEL, "expires_at": None,
                "verify": True, "restart": False, "bot_ref": None, "model_ref": None}
        body.update(overrides)
        if size is not None:
            body["value"] = ""
            body["value"] = "x" * (size - len(json.dumps(body)))
            self.assertEqual(len(json.dumps(body)), size)
        status, response_headers, raw = self.request(
            path, method="POST", cookie=self.cookie, body=body, headers=self.headers() if headers is None else headers)
        for private in (TOKEN_SENTINEL, PASSWORD):
            self.assertNotIn(private, raw.decode())
            self.assertNotIn(private, str(response_headers))
        return status, json.loads(raw)

    def writes(self):
        return [call for call in self.calls if call[0] in ("set", "rollback")]

    def refused_before_body(self, path, length):
        """Announce a body of `length` bytes and read the answer without sending any of it.

        The server answers 413 from the headers and closes. Sending the oversize body anyway races that
        close (WinError 10053 on the client), so the refusal is observed the way a limit is meant to
        work: before a single body byte travels."""
        headers = {**self.headers(), "Cookie": self.cookie, "Content-Type": "application/json"}
        with contextlib.closing(http.client.HTTPConnection(*self.server.server_address, timeout=3)) as conn:
            conn.putrequest("POST", path)
            for name, value in {**headers, "Content-Length": str(length)}.items():
                conn.putheader(name, value)
            conn.endheaders()
            response = conn.getresponse()
            return response.status, json.loads(response.read())

    def test_status_carries_the_helper_codex_block_and_nothing_else(self):
        self.codex = {**CODEX, "token": TOKEN_SENTINEL, "email": "alice@example.com"}
        payload = self.summary()
        self.assertEqual(payload["codex"], CODEX)
        self.assertNotIn(TOKEN_SENTINEL, json.dumps(payload))
        self.assertNotIn("alice@example.com", json.dumps(payload))
        self.codex = {**CODEX, "configured": False, "account": None, "plan": None, "verified_at": None,
                      "previous_available": False}
        self.assertEqual(self.summary()["codex"], self.codex)

    def test_status_accepts_masked_account_with_a_non_alphanumeric_first_character(self):
        self.codex = {**CODEX, "account": "****@example.com"}
        self.assertEqual(self.summary()["codex"], self.codex)

    def test_status_projects_only_valid_public_model_metadata(self):
        self.assertIsNone(self.summary()["codex_model"])
        self.codex_model = {**MODEL, "token": TOKEN_SENTINEL}
        payload = self.summary()
        self.assertEqual(payload["codex_model"], MODEL)
        self.assertNotIn(TOKEN_SENTINEL, json.dumps(payload))
        self.codex_model = {**MODEL, "allowed": ["gpt-6.2-astra"], "effective": MODEL["default"],
                            "selected": "retired-model", "selected_state": "not_allowed"}
        self.assertEqual(self.summary()["codex_model"], self.codex_model)
        for override in ({"allowed": ["bad/path"]}, {"allowed": [f"model-{i}" for i in range(9)]},
                         {"allowed": "gpt-6.2-sol"}, {"default": "<svg>"}, {"effective": "outside"},
                         {"selected": "not a model"}, {"previous": "x" * 129}, {"updated_at": "yesterday"},
                         {"transport": "unknown"}, {"selected_state": "unknown"}):
            with self.subTest(override=override):
                self.codex_model = {**MODEL, **override}
                payload = self.summary()
                self.assertIsNone(payload["codex_model"])
                self.assertTrue(payload["helper"]["available"])
        self.codex_model = {**MODEL, "transport": "router", "default": "", "allowed": [""],
                            "effective": "", "selected": None, "selected_state": "none",
                            "updated_at": None, "previous": None}
        self.assertEqual(self.summary()["codex_model"],
                         {**self.codex_model, "default": None, "effective": None, "allowed": []})

    def test_model_set_and_rollback_require_reauth_and_force_helper_arguments(self):
        self.codex_model = PAIR
        base = "/api/secrets/codex-model"
        headers = self.headers()
        for path, args in (
            (base, {"value": PAIR["effective"] + " medium\n", "verify": False, "expires_at": "2027-01-01",
                    "model_ref": PREV_REF}),
            (base + "/rollback", {"prev_ref": PREV_REF}),
        ):
            with self.subTest(path=path):
                body = {**args, "restart": True, "bot_ref": "c" * 32}
                for password, expected in (("wrong", (401, "reauth_failed")), (None, (400, "bad_request"))):
                    attempt = {**body, "confirm_password": password} if password else body
                    status, _, raw = self.request(path, method="POST", cookie=self.cookie, body=attempt, headers=headers)
                    self.assertEqual((status, json.loads(raw)["error"]), expected)
                status, _, raw = self.request(path, method="POST", cookie=self.cookie,
                                              body={**body, "confirm_password": PASSWORD}, headers=headers)
                self.assertEqual((status, json.loads(raw)["job"]["name"]), (200, "codex-model"))
                self.assertNotIn(PASSWORD, raw.decode())
                if path == base:
                    self.assertEqual(len(self.writes()), 1)
        ((set_op, selected), (rollback_op, previous)) = self.writes()
        self.assertEqual((set_op, rollback_op), ("set", "rollback"))
        for args in (selected, previous):
            self.assertEqual((args["name"], args["restart"], args["bot_ref"]), ("codex-model", False, None))
            self.assertNotIn("confirm_password", args)
        self.assertEqual((selected["value"], selected["verify"], selected["expires_at"], selected["model_ref"]),
                         (PAIR["effective"] + " medium", True, None, None))
        self.assertNotIn("effort", selected)
        self.assertNotIn("effort", previous)
        self.assertEqual(previous["prev_ref"], PREV_REF)
        with patch.object(self.server, "secret_client", side_effect=self.reject_model_write("previous_invalid")):
            status, _, raw = self.request(base + "/rollback", method="POST", cookie=self.cookie, headers=headers,
                                          body={"confirm_password": PASSWORD, "prev_ref": PREV_REF})
        self.assertEqual((status, json.loads(raw)["error"]), (409, "previous_invalid"))

    def test_custom_model_check_requires_session_and_csrf_without_reauth(self):
        self.codex_model = {**PAIR, "custom_supported": True, "selected_custom": False, "previous_custom": True}
        route = "/api/secrets/codex-model/check"
        headers = self.headers()
        self.calls.clear()
        body = {"value": "custom/model.preview high"}
        for cookie, request_headers, request_body, expected in (
            (None, headers, body, (401, "unauthorized")),
            (self.cookie, {**headers, "Origin": "http://invalid.example"}, body, (403, "csrf")),
            (self.cookie, {**headers, "X-CSRF-Token": "0" * 64}, body, (403, "csrf")),
            (self.cookie, headers, {"value": "custom/../invalid"}, (400, "bad_format")),
            (self.cookie, headers, {"value": "custom/model.preview high\n"}, (400, "bad_format")),
        ):
            status, _, raw = self.request(route, method="POST", cookie=cookie, headers=request_headers,
                                          body=request_body)
            self.assertEqual((status, json.loads(raw)["error"]), expected)
        self.assertFalse(any(op == "check" for op, _ in self.calls))
        with patch.object(self.server.sessions, "reauthenticate", side_effect=AssertionError("check reauth")):
            status, _, raw = self.request(route, method="POST", cookie=self.cookie, headers=headers, body=body)
        for write_route, write_body in (("/api/secrets/codex-model", body),
                                        ("/api/secrets/codex-model/rollback", {"prev_ref": PREV_REF})):
            rejected, _, _ = self.request(write_route, method="POST", cookie=self.cookie,
                                          headers=headers, body=write_body)
            self.assertEqual(rejected, 400)
        job = json.loads(raw)["job"]
        self.assertEqual((status, job["action"], job["stored"], job["result"]["code"]),
                         (200, "check", False, "model_verified"))
        op, args = self.calls[-1]
        self.assertEqual((op, args["name"], args["value"], args["verify"], args["restart"]),
                         ("check", "codex-model", "custom/model.preview high", True, False))
        self.assertNotIn("confirm_password", args)
        self.assertEqual(self.writes(), [])

        self.codex_model.update(effective="model.preview", selected="model.preview", selected_custom=True)
        self.assertEqual(self.summary()["codex_model"], self.codex_model)

    def test_model_set_reports_an_active_app_server_conflict(self):
        self.codex_model = PAIR
        headers = self.headers()
        with patch.object(self.server, "secret_client", side_effect=self.reject_model_write("code_repro_busy")):
            status, _, raw = self.request("/api/secrets/codex-model", method="POST", cookie=self.cookie,
                                          headers=headers, body={"confirm_password": PASSWORD,
                                                                 "value": MODEL["effective"]})
        self.assertEqual((status, json.loads(raw)), (409, {"error": "code_repro_busy"}))

    def reject_model_write(self, code):
        def helper(op, args):
            if op == "status":
                return self.client(op, args)
            raise secret_ipc.RemoteError(code)
        return helper

    def test_pair_status_projects_only_valid_effort_and_writes_require_compatible_app_server(self):
        self.codex_model = {**PAIR, "hidden": TOKEN_SENTINEL}
        self.assertEqual(self.summary()["codex_model"], PAIR)
        self.codex_model = {**PAIR, "efforts": ["low", "medium"], "selected_state": "effort_not_allowed",
                            "effective": PAIR["default"], "effective_effort": "low"}
        self.assertEqual(self.summary()["codex_model"], self.codex_model)
        route = "/api/secrets/codex-model"
        body = {"confirm_password": PASSWORD, "value": PAIR["effective"] + " high"}
        headers = self.headers()
        for broken in ({"efforts": ["low", "low"]}, {"efforts": "low"}, {"default_effort": []},
                       {"effective_effort": "medium"}, {"previous_effort": "xhigh"}):
            with self.subTest(broken=broken):
                self.codex_model = {**PAIR, **broken}
                self.assertIsNone(self.summary()["codex_model"])
        for model, expected in [(MODEL, (503, "helper_incompatible")), (None, (503, "helper_incompatible")),
                                ({**PAIR, "transport": "router"}, (409, "model_changed"))]:
            with self.subTest(model=model):
                self.codex_model = model
                response, _, raw = self.request(route, method="POST", cookie=self.cookie, body=body, headers=headers)
                self.assertEqual((response, json.loads(raw)["error"]), expected)
        self.assertEqual(self.writes(), [])
        self.codex_model = PAIR
        for tail in (" xhigh", " HIGH", "  high", " high\n\n"):
            response, _, raw = self.request(route, method="POST", cookie=self.cookie, headers=headers,
                                            body={**body, "value": PAIR["effective"] + tail})
            self.assertEqual((response, json.loads(raw)["error"]), (400, "bad_format"))
        self.assertEqual(self.writes(), [])

    def test_history_exposes_only_valid_public_pair_metadata(self):
        entry = {"ts": STAMP, "action": "set", "name": "codex-model", "actor": "admin-ui.0123456789ab",
                 "source": "ui", "result": "saved_next_start", "model": PAIR["effective"]}
        rows = [{**entry, "effort": "high"}, entry, {**entry, "effort": TOKEN_SENTINEL},
                {**entry, "name": "codex-auth", "effort": "high"}]
        with patch.object(self.server, "secret_client", return_value={"entries": rows}):
            status, _, raw = self.request("/api/secrets/history", cookie=self.cookie)
        self.assertEqual(status, 200)
        data = json.loads(raw)["entries"]
        self.assertEqual((data[0]["model"], data[0]["effort"]), (PAIR["effective"], "high"))
        self.assertTrue(all("effort" not in row for row in data[1:]))
        self.assertNotIn("model", data[-1])
        self.assertNotIn(TOKEN_SENTINEL, raw.decode())

    def test_status_codex_is_null_when_the_helper_has_no_block_or_is_down(self):
        self.codex = Ellipsis
        payload = self.summary()
        self.assertIsNone(payload["codex"])
        self.assertTrue(payload["helper"]["available"])
        # A block that would leak a full email, or that is malformed, is hidden rather than forwarded.
        for broken in ({**CODEX, "account": "alice@example.com"}, {**CODEX, "plan": "Plus plan!"},
                       {**CODEX, "verified_at": "yesterday"}, {**CODEX, "configured": 1},
                       {"configured": True}, "configured"):
            with self.subTest(broken=broken):
                self.codex = broken
                self.assertIsNone(self.summary()["codex"])
        with patch.object(self.server, "secret_client", side_effect=secret_ipc.RemoteError("helper_unavailable")):
            payload = self.summary()
        self.assertEqual((payload["codex"], payload["helper"]), (None, {"available": False, "write_ready": False}))

    def test_codex_auth_row_takes_its_state_from_the_helper_block_not_from_root_only_files(self):
        seen = []

        def status(_store, required, **kw):
            seen.append(kw["codex"])
            return [secrets_store.SecretsStore._codex_row("codex-auth", "Tài khoản Codex (App Server)", True, kw["codex"])]

        self.server.secret_store = type("Store", (), {"status": status})()
        row, = self.summary()["secrets"]
        self.assertEqual(seen, [CODEX])
        self.assertEqual((row["state"], row["status"], row["updated_at"], row["command"]),
                         ("ok", "OK", CODEX["verified_at"], None))
        self.codex = {**CODEX, "configured": False, "account": None, "plan": None, "verified_at": None,
                      "previous_available": False}
        self.assertEqual(self.summary()["secrets"][0]["state"], "missing")
        self.codex = Ellipsis  # No block from the helper: the row is built from a hidden/absent block.
        self.assertIsNone(self.summary()["codex"])
        self.assertIsNone(seen[-1])

    def test_post_forces_no_restart_and_reaches_the_helper_with_the_account_value(self):
        status, payload = self.post(restart=True, bot_ref="c" * 32)
        self.assertEqual((status, payload["job"]["name"], payload["job"]["result"]["code"]),
                         (200, "codex-auth", "saved_next_start"))
        (op, args), = self.writes()
        self.assertEqual((op, args["name"], args["restart"], args["bot_ref"], args["value"]),
                         ("set", "codex-auth", False, None, TOKEN_SENTINEL))
        self.assertNotIn("confirm_password", args)

    def test_rollback_route_forces_no_restart(self):
        status, payload = self.post("/api/secrets/codex-auth/rollback", restart=True, bot_ref="c" * 32,
                                    prev_ref=PREV_REF, value=None, expires_at=None, verify=None, model_ref=None)
        # `set` fields are not part of the rollback schema, so the request is refused before the helper.
        self.assertEqual((status, payload), (400, {"error": "bad_request"}))
        body = {"confirm_password": PASSWORD, "restart": True, "bot_ref": "c" * 32, "prev_ref": PREV_REF}
        status, _, raw = self.request("/api/secrets/codex-auth/rollback", method="POST", cookie=self.cookie,
                                      body=body, headers=self.headers())
        self.assertEqual((status, json.loads(raw)["job"]["action"]), (200, "rollback"))
        (op, args), = self.writes()
        self.assertEqual((op, args["name"], args["restart"], args["bot_ref"], args["prev_ref"]),
                         ("rollback", "codex-auth", False, None, PREV_REF))

    def test_body_limit_is_64_kib_for_codex_auth_and_unchanged_for_other_keys(self):
        self.assertEqual(self.post(size=BODY_LIMIT)[0], 200)
        self.assertEqual(len(self.writes()), 1)
        self.assertEqual(self.refused_before_body("/api/secrets/codex-auth", BODY_LIMIT + 1),
                         (413, {"error": "payload_too_large"}))
        self.assertEqual(len(self.writes()), 1)
        self.assertEqual(self.post(size=20 * 1024)[0], 200)
        self.assertEqual(self.refused_before_body("/api/secrets/gh-token", 20 * 1024),
                         (413, {"error": "payload_too_large"}))
        self.assertEqual(len(self.writes()), 2)

    def test_csrf_origin_session_and_idempotency_apply_like_any_other_key(self):
        good = self.headers()
        for name, mutate in (
            ("no origin", lambda h: h.pop("Origin")),
            ("foreign origin", lambda h: h.update(Origin="http://untrusted.invalid")),
            ("wrong csrf", lambda h: h.update({"X-CSRF-Token": "0" * 64})),
            ("no csrf", lambda h: h.pop("X-CSRF-Token")),
        ):
            with self.subTest(name):
                attempt = dict(good)
                mutate(attempt)
                self.assertEqual(self.post(headers=attempt), (403, {"error": "csrf"}))
        for key in ("not-a-uuid", ""):
            self.assertEqual(self.post(headers={**good, "Idempotency-Key": key})[0], 400)
        status, _, raw = self.request("/api/secrets/codex-auth", method="POST",
                                      body={"confirm_password": PASSWORD, "value": TOKEN_SENTINEL}, headers=good)
        self.assertEqual((status, json.loads(raw)), (401, {"error": "unauthorized"}))
        self.assertEqual(self.post(confirm_password="wrong password"), (401, {"error": "reauth_failed"}))
        self.assertEqual(self.writes(), [])

    def test_no_route_beyond_the_two_posts_and_history_names_the_account(self):
        self.assertEqual(self.request("/api/secrets/codex-auth", cookie=self.cookie)[0], 405)
        self.assertEqual(self.post("/api/secrets/codex-auth/other")[0], 404)
        status, _, raw = self.request("/api/secrets/history", cookie=self.cookie)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw)["entries"][0]["name"], "codex-auth")


if __name__ == "__main__":
    unittest.main()

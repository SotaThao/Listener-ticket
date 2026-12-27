"""Admin HTTP, Agent rework, Listener integration, configuration and the GitHub client for GĐ3."""
import asyncio
from dataclasses import replace
import hashlib
import http.client
import importlib.util
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from tests.delivery_support import FILE_A, Install
from tests.helpers import EXAMPLE, write_test_config
from tests.test_admin_service import PASSWORD, _hash_file
from tests.helpers import leave_live_services_alone
from tg_triage import admin, delivery_cli, delivery_github, telegram_io
from tg_triage import delivery_files as files
from tg_triage import delivery_gate as gate
from tg_triage.config import ConfigError, load_admin_config, load_config

SPEC = importlib.util.spec_from_file_location(
    "microbig_review_delivery", Path(__file__).resolve().parents[1] / "tools" / "microbig_review" / "review.py")
review = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(review)


class AdminApi(unittest.TestCase):
    """TC58 and the read endpoints, over the real Admin HTTP server."""

    def setUp(self):
        self.env = Install()
        self.addCleanup(self.env.close)
        self.env.enable()
        root = Path(self.env.tmp)
        _hash_file(root / "passwd")
        self.serve(root, self.env.admin)

    def serve(self, root, delivery):
        server = admin.AdminServer(("127.0.0.1", 0), root / "triage.sqlite3", root / "passwd",
                                   clock=self.env.clock, delivery=delivery)
        leave_live_services_alone(self, server)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.server = server

    def request(self, path, *, method="GET", body=None, headers=None, raw=None):
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=5)
        headers = dict(headers or {})
        data = raw
        if body is not None:
            data = json.dumps(body).encode()
        if data is not None:
            headers.setdefault("Content-Type", "application/json")
        try:
            connection.request(method, path, data, headers)
            response = connection.getresponse()
            return response.status, response.headers, response.read()
        finally:
            connection.close()

    def session(self):
        status, headers, _ = self.request("/api/login", method="POST", body={"password": PASSWORD})
        self.assertEqual(status, 204)
        cookie = headers["Set-Cookie"].split(";", 1)[0]
        value = json.loads(self.request("/api/delivery", headers={"Cookie": cookie})[2])
        host = f"127.0.0.1:{self.server.server_address[1]}"
        return {"Cookie": cookie, "Origin": "http://" + host, "X-CSRF-Token": value.get("csrf_token", "")}

    def post(self, body, headers, **options):
        status, _, data = self.request("/api/delivery/commands", method="POST", body=body, headers=headers,
                                       **options)
        return status, json.loads(data or b"{}")

    def body(self, **changes):
        value = self.env.body("emergency_stop")
        value.update(changes)
        return value

    def test_tc58_authentication_origin_csrf_and_shape(self):
        headers = self.session()
        commands = lambda: sorted(p.name for p in self.env.paths.commands.iterdir())
        before = commands()
        self.assertEqual(self.post(self.body(), {})[0], 401)
        self.assertEqual(self.post(self.body(), dict(headers, **{"X-CSRF-Token": "0" * 64}))[0], 403)
        self.assertEqual(self.post(self.body(), dict(headers, Origin="http://evil.example"))[0], 403)
        missing = dict(headers)
        del missing["Origin"]
        self.assertEqual(self.post(self.body(), missing)[0], 403)
        self.assertEqual(self.post(self.body(extra=1), headers)[0], 400)
        self.assertEqual(self.post(self.body(payload={"x": 1}), headers)[0], 400)
        status, _, _ = self.request("/api/delivery/commands", method="POST", headers=headers,
                                    raw=b"{" + b" " * 9000)
        self.assertIn(status, (400, 413))
        wrong = dict(self.env.body("set_policy", None, dict(key="auto_send", value=True)), confirm_password="wrong")
        self.assertEqual(self.post(wrong, headers), (401, {"error": "reauth_failed"}))
        for _ in range(12):
            status, result = self.post(wrong, headers)
        self.assertEqual(status, 429, result)
        self.assertEqual(commands(), before)

    def test_one_ticket_still_requires_session_origin_csrf_and_the_current_revision(self):
        self.env.to_merge_wait(101)
        headers = self.session()
        body = self.env.body("merge", 101, self.env.merge_payload(101))
        before = set(self.env.paths.commands.iterdir())
        for status, auth in ((401, {}), (403, dict(headers, Origin="https://other.example")),
                             (403, {**headers, "X-CSRF-Token": "0" * 64})):
            self.assertEqual(self.post(body, auth)[0], status)
        self.assertEqual(self.post(dict(body, revision=body["revision"] - 1), headers)[0], 409)
        self.assertEqual(set(self.env.paths.commands.iterdir()), before)
        with patch.object(self.server.sessions, "reauthenticate", side_effect=AssertionError):
            self.assertEqual(self.post(dict(body, confirm_password="old-client-secret"), headers)[0], 202)
        commands = set(self.env.paths.commands.iterdir()) - before
        self.assertEqual(len(commands), 1)
        self.assertNotIn("old-client-secret", commands.pop().read_text())

    def test_switches_ask_for_the_password_every_time_and_a_ticket_does_not(self):
        self.env.new_ticket(101)
        headers = self.session()
        def silent(*what):
            return self.post(self.env.body(*what), headers)
        stop = ("stop_ticket", 101)
        switch = ("set_policy", None, dict(key="auto_send", value=True))
        self.assertEqual(silent(*switch), (400, {"error": "bad_request"}))
        # The password of a switch is for that switch.
        self.assertEqual(self.post(dict(self.env.body(*switch), confirm_password=PASSWORD), headers)[0], 202)
        self.env.cycle()
        self.assertEqual(silent(*stop)[0], 202)
        with patch.object(self.server.sessions, "reauthenticate", side_effect=AssertionError):
            self.assertEqual(self.post(dict(self.env.body("emergency_stop"), confirm_password="ignored"), headers)[0], 202)
        self.env.cycle()
        for bad in (switch, ("resume",), ("set_policy", 101, switch[2])):
            self.assertEqual(silent(*bad)[0], 400, bad)

    def test_accepted_command_records_the_session_actor(self):
        headers = self.session()
        status, result = self.post(self.body(), headers)
        self.assertEqual((status, result["revocation"]), (202, "confirmed"), result)
        command = files.read_json(self.env.paths.commands / f"{result['command_id']}.json")
        self.assertRegex(command["actor"], r"^admin-ui\.[a-f0-9]{12}$")
        self.assertNotIn(PASSWORD, json.dumps(command))

    def test_overview_uses_a_short_title_without_changing_the_original_issue(self):
        title = '[bug] Tên MICRO BAC: bị lệch. CSDL ghi liền "MICROBAC", nhãn và web ghi tách "MI'
        self.env.github.add_issue(101, title=title)
        self.env.gd1_ticket(101)
        self.env.report(101, None)
        self.env.cycle()
        headers = self.session()
        overview = json.loads(self.request("/api/delivery", headers=headers)[2])["overview"]
        ticket = json.loads(self.request("/api/delivery/tickets/101", headers=headers)[2])
        self.assertEqual(overview["tickets"][0]["headline"], "Tên MICRO BAC: cách viết không thống nhất")
        self.assertEqual(ticket["title"], title)
        self.assertEqual(ticket["headline"], overview["tickets"][0]["headline"])
        self.assertEqual(self.env.github.issues[101]["title"], title)

    def test_board_includes_linked_pr_file_names_without_reading_ticket_views(self):
        self.env.to_merge_wait(101)
        headers = self.session()
        names = self.env.view(101)["pr"][0]["files"]
        with patch.object(files, "read_json", wraps=files.read_json) as read:
            summary = json.loads(self.request("/api/delivery", headers=headers)[2])["overview"]["tickets"][0]
        self.assertEqual([c.args[0].name for c in read.call_args_list], ["overview.json"])
        self.assertEqual(summary["files"], dict(source="patch", paths=[dict(repo="", path=p) for p in names]))
        self.assertNotIn("pr", summary)
        self.assertNotIn("patch", summary)

    def test_views_require_a_session_and_carry_the_patch(self):
        for path in ("/api/delivery", "/api/delivery/history", "/api/delivery/tickets/101"):
            self.assertEqual(self.request(path)[0], 401)
        self.env.new_ticket(101)
        headers = self.session()
        value = json.loads(self.request("/api/delivery", headers=headers)[2])
        self.assertTrue(value["configured"] and not value["stale"])
        self.assertTrue(value["overview"]["gates"]["telegram_send"])
        ticket = json.loads(self.request("/api/delivery/tickets/101", headers=headers)[2])
        self.assertIn("+const a = 10;", ticket["patch"])
        self.assertEqual(ticket["issue_url"], "https://github.com/PersonalProjectJob/microbig/issues/101")
        self.assertEqual(ticket["project_id"], value["overview"]["tickets"][0]["project_id"])
        self.assertEqual(self.request("/api/delivery/tickets/999", headers=headers)[0], 404)
        self.assertEqual(self.request("/api/delivery/history", headers=headers)[0], 200)

    def test_flag_off_reads_nothing(self):
        root = Path(self.env.tmp)
        self.serve(root, None)
        headers = self.session()
        with patch.object(files, "read_json", side_effect=AssertionError("disk")):
            status, _, data = self.request("/api/delivery", headers=headers)
        self.assertEqual((status, json.loads(data)), (200, {"configured": False}))
        self.assertEqual(self.request("/api/delivery/tickets/101", headers=headers)[0], 404)


class Rework(unittest.TestCase):
    """TC13 and REG05: the only change to the existing Agent."""

    def setUp(self):
        self.env = Install()
        self.addCleanup(self.env.close)
        self.enterContext(patch.object(review, "STATE", self.env.review))
        self.enterContext(patch.object(review, "DELIVERY", self.env.paths.root))
        self.env.enable()
        self.env.new_ticket(101)
        self.dest = self.env.review / "issue-101.json"
        self.root = (101, 1010, "root-101")

    def agent(self):
        doc = review.load(self.dest)
        return review.handle_decision(self.root, 100, doc, self.dest)

    def request_rework(self):
        report = self.env.view(101)["report"]
        self.env.command("rework", 101, dict(report_revision=report["revision"]))
        return self.env.review / "decisions" / f"101-{report['revision']}.rework.json"

    def test_without_a_request_nothing_of_gd3_is_read(self):
        before = self.dest.read_bytes()
        with patch.object(files, "read_json", side_effect=AssertionError("read")):
            self.assertIsNone(self.agent())
        self.assertEqual(self.dest.read_bytes(), before)

    def test_request_restarts_the_analysis_and_the_old_approval_is_gone(self):
        path = self.request_rework()
        self.assertTrue(path.exists())
        self.assertIsNone(review.decision_for(self.dest, 101))
        self.assertNotIn("approve_patch", self.env.view(101)["actions"])
        self.assertEqual(self.agent(), "new")
        doc = review.load(self.dest)
        self.assertEqual((doc["state"], doc["attempts"]), ("new", 0))
        self.assertEqual(doc["rework"]["command_id"], json.loads(path.read_text())["command_id"])
        self.env.cycle()
        self.assertEqual(self.env.state(101), "tracking")

    def ignored(self, revoke):
        self.request_rework()
        before = self.dest.read_bytes()
        revoke()
        self.assertIsNone(self.agent())
        self.assertEqual(self.dest.read_bytes(), before)

    def test_revoked_by_emergency_stop(self):
        self.ignored(lambda: self.env.command("emergency_stop"))

    def test_revoked_by_disable(self):
        self.ignored(lambda: self.env.command("set_policy", payload=dict(key="enabled", value=False)))

    def test_revoked_by_stopping_the_ticket(self):
        self.ignored(lambda: self.env.command("stop_ticket", 101))

    def test_missing_state_or_ledger_keeps_the_report(self):
        self.ignored(lambda: self.env.paths.state.unlink())
        self.env.paths.ledger.unlink()
        self.assertIsNone(self.agent())

    def test_a_request_from_a_lost_database_changes_nothing_after_enabling_again(self):
        env = self.env
        path = self.request_rework()
        original = self.dest.read_bytes()
        for database in env.paths.db.glob("delivery.sqlite3*"):
            database.unlink()
        env.worker = env.new_worker()
        env.cycle(2)
        self.assertIsNone(self.agent())
        env.enable()
        env.cycle(2)
        self.assertEqual(env.overview()["tickets"], [])
        with patch("sys.stderr"):
            self.assertIsNone(self.agent())
        self.assertEqual(self.dest.read_bytes(), original)
        self.assertTrue(path.exists(), "nothing was deleted")

    def test_missing_or_foreign_state_keeps_the_report(self):
        state = self.env.paths.state
        path = self.request_rework()
        original = self.dest.read_bytes()
        kept = state.read_bytes()
        foreign = dict(json.loads(kept), store_id="f" * 32)
        for damage in (lambda: files.write_json(state, foreign), lambda: state.write_bytes(b"!"),
                       lambda: state.unlink()):
            damage()
            with patch("sys.stderr"):
                self.assertIsNone(self.agent())
            self.assertEqual(self.dest.read_bytes(), original)
        files.write_json(state, json.loads(kept))
        self.assertEqual(self.agent(), "new", json.loads(path.read_text()))

    def test_a_malformed_request_changes_nothing(self):
        path = self.request_rework()
        path.write_bytes(b"{}")
        before = self.dest.read_bytes()
        with patch("sys.stderr"):
            self.assertIsNone(self.agent())
        self.assertEqual(self.dest.read_bytes(), before)


class Listener(unittest.IsolatedAsyncioTestCase):
    """TC01 and TC63: the sender is optional and can never stop the Listener."""

    async def run_listener(self, *, enabled, start):
        from tests.test_round3_settings import FakeClassifier, FakeGitHub, Pipeline, Store, config

        store = Store(":memory:")
        self.addCleanup(store.close)
        cfg = replace(config(), delivery_enabled=enabled, db_path=str(Path(tempfile.gettempdir()) / "unused.db"))
        registered, disconnected = asyncio.Event(), asyncio.Event()
        client = SimpleNamespace(add_event_handler=lambda h, b: registered.set(), remove_event_handler=Mock(),
                                 connect=AsyncMock(),
                                 get_me=AsyncMock(return_value=SimpleNamespace(id=42, bot=False)),
                                 disconnect=AsyncMock(),
                                 run_until_disconnected=AsyncMock(side_effect=disconnected.wait))
        pipeline = Pipeline(cfg, store, FakeClassifier(), FakeGitHub())
        router = SimpleNamespace(subscribe=Mock(), start=AsyncMock(), close=AsyncMock(), is_legacy=lambda c: True)
        telethon = SimpleNamespace(events=SimpleNamespace(NewMessage=lambda **k: k))
        with patch.dict("sys.modules", {"telethon": telethon}), \
                patch("tg_triage.telegram_io.make_client", return_value=client), \
                patch("tg_triage.project_router.ProjectRouter", return_value=router), \
                patch("tg_triage.delivery_send.start", side_effect=start) as started:
            task = asyncio.create_task(telegram_io.run(cfg, pipeline))
            await asyncio.wait_for(registered.wait(), 2)
            await asyncio.sleep(0.2)
            alive = not task.done()
            disconnected.set()
            with self.assertRaises(RuntimeError):
                await asyncio.wait_for(task, 10)
        return started, alive

    async def test_flag_off_never_starts_the_sender(self):
        started, alive = await self.run_listener(enabled=False, start=AssertionError("started"))
        self.assertTrue(alive)
        started.assert_not_called()

    async def test_sender_failure_leaves_the_listener_running(self):
        with self.assertLogs("tg_triage.telegram_io", level="WARNING"):
            started, alive = await self.run_listener(enabled=True, start=RuntimeError("boom"))
        self.assertTrue(alive)
        started.assert_called_once()

    async def test_sender_task_is_cancelled_on_shutdown(self):
        holder = {}

        def start(client, cfg):
            task = asyncio.get_running_loop().create_task(asyncio.sleep(3600))
            holder.update(task=task, sender=Mock())
            return holder["sender"], task

        _, alive = await self.run_listener(enabled=True, start=start)
        self.assertTrue(alive and holder["task"].cancelled())
        holder["sender"].close.assert_called_once()

    async def test_a_failing_tick_is_caught(self):
        env = Install()
        self.addCleanup(env.close)
        env.sender._pending = Mock(side_effect=OSError("disk full"))
        with patch("tg_triage.delivery_send.INTERVAL", 0.01), \
                self.assertLogs("tg_triage.delivery_send", level="WARNING"):
            task = asyncio.create_task(env.sender.run())
            await asyncio.sleep(0.1)
            self.assertFalse(task.done())
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


class Configuration(unittest.TestCase):
    """REG08."""

    def load(self, extra=""):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        return write_test_config(root / "listener.toml", EXAMPLE.read_text(encoding="utf-8") + extra)

    def test_default_adds_only_delivery_enabled_false(self):
        value = load_config(self.load()).redacted()
        self.assertEqual({k: v for k, v in value.items() if k.startswith("delivery")}, {"delivery_enabled": False})

    def test_enabled_and_invalid_tables(self):
        cfg = load_config(self.load("\n[delivery]\nenabled = true\n"))
        self.assertEqual((cfg.delivery_enabled, cfg.delivery_telegram_send), (True, False))
        self.assertFalse(cfg.redacted()["delivery_telegram_send"])
        for text in ("\n[delivery]\nenabled = 1\n", "\n[delivery]\ngithub_write = true\n"):
            with self.assertRaises(ConfigError):
                load_config(self.load(text))

    def test_admin_config_carries_the_flags(self):
        path = self.load('\n[admin]\nbind = "127.0.0.1:8787"\n\n[delivery]\nenabled = true\n')
        cfg = load_admin_config(path)
        self.assertEqual((cfg.delivery_enabled, cfg.delivery_telegram_send), (True, False))


class GitHubClient(unittest.TestCase):
    def setUp(self):
        requests = self.requests = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, status, body=b"", headers=()):
                self.send_response(status)
                for name, value in headers:
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                requests.append((self.command, self.path, self.headers.get("Authorization")))
                base = f"http://127.0.0.1:{self.server.server_address[1]}/repos/o/r"
                if self.path == "/repos/o/r/list?per_page=100":
                    self.reply(200, b'{"items":[1]}', [("Link", f'<{base}/list?page=2>; rel="next"')])
                elif self.path == "/repos/o/r/list?page=2":
                    self.reply(200, b'{"items":[2]}')
                elif self.path == "/repos/o/r/foreign?per_page=100":
                    self.reply(200, b"[]", [("Link", '<http://evil.example/x>; rel="next"')])
                elif self.path == "/repos/o/r/endless?per_page=100":
                    self.reply(200, b"[]", [("Link", f'<{base}/endless?per_page=100>; rel="next"')])
                elif self.path == "/repos/o/r/broken":
                    self.reply(200, b"{")
                elif self.path == "/repos/o/r/huge":
                    self.reply(200, b" " * (delivery_github.MAX_BYTES + 1))
                elif self.path == "/redirect-version":
                    self.reply(302, headers=[("Location", f"http://127.0.0.1:{self.server.server_address[1]}/version")])
                elif self.path == "/repos/o/r/moved":
                    self.reply(302, headers=[("Location", "http://evil.example/")])
                elif self.path == "/version":
                    self.reply(200, b"a" * 40 + b"\n")
                elif self.path == "/long":
                    self.reply(200, b"a" * 400)
                else:
                    self.reply(int(self.path.rsplit("/", 1)[1]))

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                self.do_GET()

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.base = f"http://127.0.0.1:{server.server_address[1]}"
        self.client = delivery_github.GitHub("tok", api=self.base + "/repos/o/r",
                                             version_url=self.base + "/version")

    def test_pages_follow_only_links_of_this_repository(self):
        self.assertEqual(self.client.pages("/list", key="items"), [1, 2])
        with self.assertRaises(delivery_github.GitHubError):
            self.client.pages("/foreign")

    def test_endless_broken_or_oversized_answers_are_refused(self):
        for path in ("/broken", "/huge"):
            with self.assertRaises(delivery_github.GitHubError, msg=path):
                self.client.get(path)
        with self.assertRaises(delivery_github.GitHubError):
            self.client.pages("/endless")
        self.assertEqual(sum("endless" in path for _, path, _ in self.requests), delivery_github.MAX_PAGES)
        self.assertIsNone(delivery_github.read_version(self.base + "/redirect-version"))

    def test_errors_say_whether_the_write_may_have_happened(self):
        for status, possible in ((422, False), (403, False), (500, True), (429, True)):
            with self.assertRaises(delivery_github.GitHubError) as caught:
                self.client.post(f"/status/{status}", {})
            self.assertEqual((caught.exception.status, caught.exception.applied_possible), (status, possible))
        with self.assertRaises(delivery_github.GitHubError) as caught:
            self.client.get("/moved")
        self.assertEqual(caught.exception.status, 302)
        with self.assertRaises(ValueError):
            self.client.get("evil")

    def test_version_reader_accepts_only_one_commit_id(self):
        self.assertEqual(self.client.version(), "a" * 40)
        self.assertIsNone(delivery_github.read_version(self.base + "/long"))
        self.assertIsNone(delivery_github.read_version(self.base + "/status/500"))


class Commands(unittest.TestCase):
    def test_worker_and_intake_entry_points_need_no_listener_config(self):
        from tg_triage.__main__ import main

        env = Install()
        self.addCleanup(env.close)
        env.cycle()
        root = str(env.paths.root)
        with patch("builtins.print"):
            self.assertEqual(main(["delivery-worker", "--root", root, "--gates", root + "/none.toml"]), 0)
        self.assertTrue((env.paths.view / "overview.json").exists())

    def test_preflight_is_read_only_and_reports_missing_parts(self):
        env = Install()
        self.addCleanup(env.close)
        report = delivery_cli.preflight(env.paths, env.github, gates=dict(env.gates), units=Path(env.tmp))
        self.assertFalse(report["ok"])
        self.assertFalse(report["checks"]["unit:tg-triage-delivery.service"]["ok"])
        self.assertEqual(env.github.writes(), [])


if __name__ == "__main__":
    unittest.main()

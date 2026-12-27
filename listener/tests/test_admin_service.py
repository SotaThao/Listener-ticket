import base64
import contextlib
import hashlib
import http.client
import io
import json
import os
import sqlite3
import tempfile
import threading
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import ANY, AsyncMock, Mock, patch

from tg_triage import admin, classification_log, code_repro_trace, collection_log, secret_ipc
from tg_triage.__main__ import main
from tg_triage.config import ConfigError, load_admin_config, load_config
from tg_triage.router_transport import RouterReply, ToolCall
from tg_triage.store import Store
from tg_triage.ticket_templates import load_templates
from tests.helpers import leave_live_services_alone, message, write_test_config
from tests.helpers import EXAMPLE, FAKE_HASH


NEW_SCHEMA = """
CREATE TABLE IF NOT EXISTS classification_model_calls (
  run_id INTEGER NOT NULL, seq INTEGER NOT NULL,
  link TEXT NOT NULL,
  model TEXT, started_at REAL NOT NULL,
  latency_ms INTEGER NOT NULL DEFAULT 0, timeout_s REAL, finish_reason TEXT,
  prompt_tokens INTEGER NOT NULL DEFAULT 0, completion_tokens INTEGER NOT NULL DEFAULT 0,
  reasoning_tokens INTEGER, cached_tokens INTEGER NOT NULL DEFAULT 0,
  reasoning_text TEXT,
  content_text TEXT,
  tool_calls_json TEXT,
  error_class TEXT, schema_error_kind TEXT,
  PRIMARY KEY (run_id, seq));
ALTER TABLE classification_tool_calls ADD COLUMN result_json TEXT;
ALTER TABLE classification_tool_calls ADD COLUMN started_at REAL;
ALTER TABLE classification_tool_calls ADD COLUMN args_full_json TEXT;
"""
PASSWORD = "test password"
NOW = 1_800_000_000.0
UI_JOB_ID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
SECRET_SENTINEL = "G2_JOB_CREDENTIAL_NEVER_REFLECT_41"
CHAT = -1001234567890
URL = "https://github.com/owner/repo/issues/42"
SCRIPT = "<script>alert('hello')</script>"
BASE_SCHEMA = """
CREATE TABLE classification_runs (
    run_id INTEGER PRIMARY KEY AUTOINCREMENT, created_at REAL NOT NULL,
    turn_key TEXT NOT NULL, topic_id TEXT, phase TEXT NOT NULL,
    mode TEXT NOT NULL DEFAULT 'live', batch_fingerprint TEXT NOT NULL,
    attempt_no INTEGER, chat_id INTEGER NOT NULL, message_ids TEXT NOT NULL,
    id_space TEXT NOT NULL, image_ids TEXT NOT NULL DEFAULT '[]', rules_version TEXT,
    rules_fingerprint TEXT NOT NULL, provider TEXT, model TEXT, effort TEXT,
    model_calls INTEGER NOT NULL DEFAULT 0, latency_ms INTEGER NOT NULL DEFAULT 0,
    tokens_in INTEGER NOT NULL DEFAULT 0, tokens_out INTEGER NOT NULL DEFAULT 0,
    cache_hit_tokens INTEGER NOT NULL DEFAULT 0, reasoning_tokens INTEGER,
    finish_reason TEXT, cost REAL NOT NULL DEFAULT 0, fallback INTEGER NOT NULL DEFAULT 0,
    fallback_reason TEXT, error_class TEXT, circuit_state TEXT NOT NULL DEFAULT 'none',
    retry_at REAL, proposal_json TEXT, reasoning_summary TEXT, final_state TEXT,
    decision_rule TEXT, outcomes_json TEXT, template TEXT, ticket_ref TEXT, error TEXT);
CREATE TABLE classification_tool_calls (
    run_id INTEGER NOT NULL, seq INTEGER NOT NULL, tool TEXT NOT NULL, args_json TEXT,
    result_bytes INTEGER NOT NULL DEFAULT 0, latency_ms INTEGER NOT NULL DEFAULT 0,
    error TEXT, PRIMARY KEY (run_id, seq));
CREATE TABLE messages (
    chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL, received_at TEXT NOT NULL,
    sender_name TEXT NOT NULL, text TEXT NOT NULL, decision TEXT NOT NULL,
    issue_url TEXT, chat_username TEXT, PRIMARY KEY (chat_id, message_id));
"""


def _hash_file(path):
    salt = b"test-salt-for-admin"
    digest = hashlib.scrypt(PASSWORD.encode(), salt=salt, n=1024, r=8, p=1, dklen=32)
    path.write_bytes(b"$".join((b"scrypt$1024$8$1", base64.b64encode(salt), base64.b64encode(digest))))
    path.chmod(0o600)


class MessageSearchCost(unittest.TestCase):
    def test_search_work_grows_with_the_rows_and_not_with_their_square(self):
        def steps(count):
            with tempfile.TemporaryDirectory() as folder:
                store = Store(Path(folder) / "triage.db")
                db = store.connection
                with db:
                    classification_log.init_store(db)
                    collection_log.init_store(db, recover_pending=False)
                    db.executemany("""INSERT INTO messages(chat_id,message_id,received_at,sender_name,text,tier,decision)
                        VALUES(-1,?,'2026-12-27T00:00:00+00:00','A','Hóa đơn','t','noise')""", ((i,) for i in range(1, count + 1)))
                    db.executemany("""INSERT INTO classification_runs(run_id,created_at,turn_key,phase,batch_fingerprint,
                        chat_id,message_ids,id_space,rules_fingerprint,final_state,log_thread_id)
                        VALUES(?1,?1,'k','extract','f',-1,'['||?1||']','message','r','CHAT',?1)""", ((i,) for i in range(1, count + 1)))
                    db.executemany("INSERT INTO classification_run_sources VALUES(?1,0,?1,-1,?1)", ((i,) for i in range(1, count + 1)))
                work = [0]
                db.set_progress_handler(lambda: work.__setitem__(0, work[0] + 1), 1000)
                page = admin._message_page([admin.MAIN], [(admin.MAIN, db)], "q=hoa+don", 10**6)
                db.set_progress_handler(None, 0)
                store.close()
                self.assertEqual(len(page["items"]), 50)
                return work[0]
        self.assertLess(steps(1600), 3 * steps(800))


class AdminServiceTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db_path = self.root / "admin #test.sqlite3"
        self.hash_path = self.root / "passwd"
        _hash_file(self.hash_path)
        self.db = sqlite3.connect(self.db_path, isolation_level=None)
        self.addCleanup(self.db.close)
        self.db.executescript(BASE_SCHEMA)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute(
            "INSERT INTO messages VALUES (?, 1, '2025-01-01T01:00:00+01:00', 'Sender', ?, 'created', ?, 'triage')",
            (CHAT, SCRIPT, URL),
        )
        self.now = NOW
        self.server = admin.AdminServer(("127.0.0.1", 0), self.db_path, self.hash_path,
                                        clock=lambda: self.now, session_hours=1)
        leave_live_services_alone(self, self.server)
        thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05})
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def add_run(self, **overrides):
        values = dict(created_at=self.now, turn_key="turn", phase="assistant_live", batch_fingerprint="batch",
                      chat_id=CHAT, message_ids="[1]", id_space="message", rules_fingerprint="rules",
                      final_state="HOLD", error_class="infra")
        values.update(overrides)
        columns = ", ".join(values)
        placeholders = ", ".join("?" for _ in values)
        return self.db.execute(f"INSERT INTO classification_runs ({columns}) VALUES ({placeholders})",
                               tuple(values.values())).lastrowid

    def request(self, path, *, method="GET", cookie=None, body=None, headers=None, stream=False):
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=2)
        headers = dict(headers or {})
        if cookie:
            headers["Cookie"] = cookie
        if body is not None:
            body = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        try:
            connection.request(method, path, body, headers)
            response = connection.getresponse()
            if stream and response.status == 200:
                self.addCleanup(response.close)
                self.addCleanup(connection.close)
                return connection, response
            with response:
                return response.status, response.headers, response.read()
        finally:
            if not stream or "response" not in locals() or response.status != 200:
                connection.close()

    def login(self, password=PASSWORD):
        return self.request("/api/login", method="POST", body={"password": password})

    def cookie(self):
        status, headers, body = self.login()
        self.assertEqual((status, body), (204, b""))
        cookie = headers["Set-Cookie"]
        self.assertRegex(cookie, r"^la_sid=[a-f0-9]{64}; HttpOnly; SameSite=Strict; Path=/$")
        return cookie.split(";", 1)[0]

    def assert_headers(self, headers):
        for name, value in admin.SECURITY_HEADERS.items():
            self.assertEqual(headers[name], value)

    def test_overview_cost_windows_and_local_health(self):
        cookie = self.cookie()
        week = 7 * 86400
        for age in (0, week, week + 1, 2 * week, 2 * week + 1):
            self.add_run(created_at=self.now - age, provider="codex", model="gpt-6.3-astra", tokens_in=1000000, model_calls=1)
        self.add_run(created_at=self.now - week - 1, provider="other", model="unpriced", tokens_in=7, model_calls=1)
        self.add_run(created_at=self.now - 3 * week, provider="other", model="historic", tokens_in=4, model_calls=1)
        self.add_run(created_at=self.now, provider="other", model="zero-model")
        self.enterContext(patch.object(admin, "GD2_USAGE_PATH", None))
        settings = admin.price_settings.Settings()
        def helper(op, args):
            if op == "prices":
                return dict(events=[], revision=settings.revision)
            if op == "price_models":
                return dict(choices=[dict(model="unused")])
            if op == "status":
                return dict(bot=dict(state="running", pid=23, instance=None), previous={}, model=None,
                            active_job=None, write_ready=True)
            raise AssertionError(op)

        self.server.secret_client = helper
        feed = dict(checked=self.now, sources={"LiteLLM": {"gpt-6.3-astra": ["openai", 1, 2, 3]}})
        self.enterContext(patch.object(admin.model_prices, "read", return_value=feed))
        self.enterContext(patch.object(admin.vendor_quota, "view", return_value={
            "abc": dict(state="ok", windows=[dict(used=35, resets=100), dict(used=95, resets=200)]),
            "def": dict(state="login", windows=[])}))
        self.enterContext(patch.object(admin.vendor_quota, "ask", side_effect=AssertionError("network")))
        self.enterContext(patch.object(admin.codex_quota, "ask", side_effect=AssertionError("network")))
        code, headers, raw = self.request("/api/overview", cookie=cookie)
        self.assertEqual(code, 200)
        data = json.loads(raw)
        self.assert_headers(headers)
        self.assertEqual(data["bot"], "running")
        self.assertEqual(data["last_message"], 1735689600)
        self.assertNotIn(SCRIPT, str(data))
        self.assertIn("keys", data["missing"])
        self.assertIsNone(data["keys"])
        self.assertEqual(data["quota"]["lowest"], dict(name="abc", kind="vendor", left=5, resets=200))
        self.assertEqual(data["quota"]["failed"], [dict(name="def", kind="vendor")])
        self.assertEqual(data["costs"]["current"], dict(turns=3, total=16, unknown=0))
        self.assertEqual(data["costs"]["previous"], dict(turns=3, total=None, unknown=1))
        self.assertEqual(set(data["prices"]["unpriced"]), {"unpriced", "historic"})
        self.assertEqual(data["prices"]["proposals"], ["gpt-6.3-astra"])
        self.add_run(provider="other", model="unpriced", tokens_out=5, model_calls=1)
        again = json.loads(self.request("/api/overview", cookie=cookie)[2])
        self.assertIsNone(again["costs"]["current"]["total"])
        self.assertEqual(again["costs"]["current"]["unknown"], 1)

    def test_overview_bad_quota_is_isolated_from_bot_and_failed_checks(self):
        cookie = self.cookie()
        self.server.secret_client = lambda op, args: {"bot": {"state": "stopped"}, "codex_accounts": {"bad": SCRIPT}}
        self.server.vendor_client = Mock(return_value=dict(job=dict(phase="failed", vendor="abc", account=SCRIPT)))
        self.enterContext(patch.object(admin, "_models_enabled", return_value=True))
        self.enterContext(patch.object(admin.vendor_connect, "SOCKET", self.db_path))
        self.enterContext(patch.object(admin.microbig_models, "view", return_value={
            "check": {"state": "failed", "model": "example", "at": 42, "selected": SCRIPT}}))
        code, _, raw = self.request("/api/overview", cookie=cookie)
        self.assertEqual(code, 200)
        data = json.loads(raw)
        self.assertIsNone(data["quota"])
        self.assertIn("quota", data["missing"])
        self.assertEqual(data["bot"], "stopped")
        self.assertEqual(data["checks"], [{"name": "example", "at": 42}])
        self.assertEqual(data["vendors"], ["abc"])
        self.server.vendor_client.assert_called_once_with("status", {})
        self.assertNotIn(SCRIPT, str(data))

    def test_overview_expiration_cutoff_and_no_credentials(self):
        store = Mock()
        stamp = datetime(2026, 12, 1, 12).timestamp()
        store.status.return_value = [
            dict(name=str(day), description="key", state="ok", expires_at=day, value=SECRET_SENTINEL)
            for day in ("2026-11-30", "2026-12-01", "2026-12-15", "2026-12-16", None)]
        rows = admin._overview_keys(SimpleNamespace(secret_store=store, required_secrets=()), stamp)
        self.assertEqual([row["days"] for row in rows], [-1, 0, 14])
        self.assertNotIn(SECRET_SENTINEL, str(rows))
        self.assertTrue(store.status.call_args.kwargs["metadata_only"])

    def test_auth_login_logout_expiry_and_security_headers(self):
        for path in ("/api/me", "/api/messages", "/api/runs/1", "/api/stream", "/api/unknown"):
            status, headers, body = self.request(path)
            self.assertEqual((status, json.loads(body)), (401, {"error": "unauthorized"}))
            self.assert_headers(headers)
        status, headers, body = self.login("wrong")
        self.assertEqual((status, json.loads(body)), (401, {"error": "invalid"}))
        self.assert_headers(headers)
        cookie = self.cookie()
        status, headers, body = self.request("/api/me", cookie=cookie)
        info = json.loads(body)
        self.assertRegex(info.pop("csrf_token"), r"^[a-f0-9]{64}$")
        self.assertEqual((status, info), (200, dict(ok=True, server_time=NOW, poll_ms=1000, name="Chủ",
                                                    role="owner", projects=None, merge=[])))
        self.assert_headers(headers)
        status, headers, _ = self.request("/api/logout", method="POST", cookie=cookie)
        self.assertEqual(status, 204)
        self.assertIn("Max-Age=0", headers["Set-Cookie"])
        self.assertEqual(self.request("/api/me", cookie=cookie)[0], 401)
        cookie = self.cookie()
        self.now += 3600
        self.assertEqual(self.request("/api/me", cookie=cookie)[0], 401)

    def test_batch_endpoints_are_authenticated_and_resolve_exact_sources(self):
        for path in ("/api/messages", "/api/batches/old", "/api/rounds/1"):
            self.assertEqual(401, self.request(path)[0])
        cookie = self.cookie()
        self.assertEqual({"items": [], "next_before": None}, json.loads(self.request("/api/messages", cookie=cookie)[2]))
        self.assertEqual(404, self.request("/api/batches/old", cookie=cookie)[0])

        collection_log.init_store(self.db, recover_pending=False)
        classification_log.init_store(self.db)
        self.db.executemany("INSERT INTO collection_batches VALUES (?, ?, ?, ?, ?)", [
            ("a/b", CHAT, "Triage", NOW - 1, "collecting"),
            ("newer", CHAT, None, NOW, "finished"),
        ])
        self.db.execute("INSERT INTO collection_batch_messages VALUES ('a/b', 1, 0)")
        self.db.execute("""INSERT INTO messages VALUES
            (?, 2, '2025-01-01T00:00:00+00:00', 'Other', 'No run', 'queued', NULL, NULL)""", (CHAT,))
        self.db.execute("INSERT INTO collection_batch_messages VALUES ('a/b', 2, 1)")
        before = self.db.total_changes
        listing = json.loads(self.request("/api/messages", cookie=cookie)[2])
        self.assertEqual(["newer", "a/b"], [row["batch_id"] for row in listing["items"]])
        self.assertEqual(2, listing["items"][1]["message_count"])
        second_row, first_row = listing["items"]
        self.assertEqual(("Sender", "<script>alert('hello')</script>", {"created": 1, "queued": 1}, [42]), tuple(first_row[key] for key in ("sender", "preview", "results", "tickets")))
        self.assertEqual((None, "", {}, []), tuple(second_row[key] for key in ("sender", "preview", "results", "tickets")))
        detail = json.loads(self.request("/api/batches/a%2Fb", cookie=cookie)[2])
        self.assertEqual([[], []], [row["run_ids"] for row in detail["messages"]])
        self.assertEqual(before, self.db.total_changes)

        def insert(chat, message_ids, keys, **extra):
            row = dict(created_at=NOW, turn_key="turn", phase="extract", batch_fingerprint="batch",
                       chat_id=chat, message_ids=json.dumps(message_ids), id_space="message",
                       rules_fingerprint="rules", _source_keys=keys)
            row.update(extra)
            return classification_log._insert_run(self.db, row)

        first = insert(CHAT, [1], [(1, CHAT, 1)])
        same_id_other_chat = insert(-100, [1], [(1, -100, 1)])
        second = insert(CHAT, [9], [(9, CHAT, 1)], id_space="topic_ref", log_thread_id=first)
        insert(CHAT, [2], [], id_space="topic_ref", log_thread_id=first)
        for _ in range(admin.THREAD_ROUND_LIMIT):
            insert(CHAT, [100], [(100, CHAT, 100)], log_thread_id=first)

        after_writes = self.db_path.stat().st_mtime_ns
        detail = json.loads(self.request("/api/batches/a%2Fb", cookie=cookie)[2])
        self.assertEqual([1, 2], [row["message_id"] for row in detail["messages"]])
        self.assertEqual([first, second], detail["messages"][0]["run_ids"])
        self.assertNotIn(same_id_other_chat, detail["messages"][0]["run_ids"])
        self.assertEqual([], detail["messages"][1]["run_ids"])
        self.assertEqual("queued", detail["messages"][1]["decision"])
        self.assertEqual(1735689600, detail["messages"][0]["received_at"])
        exact = json.loads(self.request(f"/api/rounds/{second}", cookie=cookie)[2])
        self.assertEqual(2, exact["round_index"])
        self.assertEqual(second, exact["run"]["run_id"])
        self.assertEqual([9], exact["run"]["message_refs"])
        self.assertEqual((CHAT, 1, 9, URL), tuple(exact["inputs"][0][k]
                         for k in ("chat_id", "message_id", "input_ref", "issue_url")))
        self.assertEqual(after_writes, self.db_path.stat().st_mtime_ns)

    def test_messages_join_exact_sources_and_search_every_member_before_paging(self):
        cookie = self.cookie()
        collection_log.init_store(self.db, recover_pending=False)
        classification_log.init_store(self.db)
        self.db.execute("INSERT INTO collection_batches VALUES ('a/b', ?, 'Nhóm A', ?, 'finished')", (CHAT, NOW - 30))
        self.db.executemany("INSERT INTO collection_batch_messages VALUES ('a/b',?,?)", [(1, 0), (2, 1)])
        self.db.execute("INSERT INTO messages VALUES (?,2,'2026-12-01','Đặng Tú',?,'issue',?,NULL)",
                        (CHAT, "x" * 400 + " Thiếu hóa đơn %", URL.replace("42", "92")))
        linked = self.add_run(id_space="topic_ref", message_ids="[90]", model="sample", error_class=None)
        self.db.execute("INSERT INTO classification_run_sources VALUES (?,0,90,?,2)", (linked, CHAT))
        orphan = self.add_run(chat_id=-15, message_ids="[2]", final_state="CHAT", error_class=None)
        self.db.execute("INSERT INTO classification_run_sources VALUES (?,0,2,-15,2)", (orphan,))
        self.add_run(created_at=NOW-90000, message_ids="[]", final_state="FUTURE", error_class=None)
        def page(query=""):
            status, _, body = self.request("/api/messages?" + query, cookie=cookie)
            self.assertEqual(status, 200, body)
            return json.loads(body)
        result = page("limit=1&groups=1")
        self.assertEqual(result["items"][0]["run_id"], orphan)
        self.assertEqual({g["chat_id"] for g in result["groups"]}, {CHAT, -15})
        self.assertEqual(page("before=" + result["next_before"])["items"][0]["batch_id"], "a/b")
        self.assertEqual(len(page()["items"]), 3)
        self.assertEqual(page()["items"][2]["outcome"], "FUTURE")
        self.assertEqual(len(page("days=1")["items"]), 2)
        for query in ("q=dang+tu", "q=thieu+hoa+don", "q=%2392", "q=%25", "q=a%2Fb", "result=issue",
                      "model=SAM&chat=" + str(CHAT), "q=nhom+a&days=1"):
            with self.subTest(query=query):
                item, = page(query)["items"]
                self.assertEqual(item["batch_id"], "a/b")
                self.assertNotIn("Thiếu", item["preview"])
        self.assertEqual(page("q=dang&chat=-15")["items"], [])
        self.assertEqual(json.loads(self.request(f"/api/runs/{linked}", cookie=cookie)[2])["batch_id"], "a/b")
        for query in ("before=@@", "before=A", "q=" + "a" * 129, "limit=0", "chat=x", "days=-1", "project=1&project=2"):
            self.assertEqual(self.request("/api/messages?" + query, cookie=cookie)[0], 400, query)

    def test_reply_requires_a_sent_receipt_even_when_a_draft_is_saved(self):
        cookie = self.cookie()
        self.db.execute("CREATE TABLE group_notices(chat_id,message_id,status,notice_message_id)")
        self.db.execute("INSERT INTO group_notices VALUES (?,1,'reserved',NULL)", (CHAT,))
        self.db.execute("UPDATE messages SET decision='chat', issue_url=NULL")
        run = self.add_run(final_state="STATUS", error_class=None)
        def replies():
            return json.loads(self.request("/api/messages?result=reply", cookie=cookie)[2])["items"]
        self.assertEqual(replies(), [])
        self.db.execute("UPDATE group_notices SET status='sent',notice_message_id=88")
        self.assertEqual(replies()[0]["run_id"], run)
        self.assertEqual(json.loads(self.request(f"/api/runs/{run}", cookie=cookie)[2])["inputs"][0]["reply_id"], 88)

    def test_search_matches_earlier_inputs_of_a_standalone_thread_without_duplicate_rows(self):
        cookie = self.cookie()
        classification_log.init_store(self.db)
        self.db.execute("INSERT INTO messages VALUES (?,2,'2026-12-01','B','Second','chat',NULL,NULL)", (CHAT,))
        first = self.add_run(error_class=None)
        last = self.add_run(log_thread_id=first, message_ids="[2]", error_class=None)
        for query in ("q=sender", "q=second"):
            response = self.request("/api/messages?" + query, cookie=cookie)
            self.assertEqual(response[0], 200)
            row, = json.loads(response[2])["items"]
            self.assertEqual((row["run_id"], row["latest_run_id"]), (first, last))

    def test_reply_text_needs_the_saved_body_and_an_unambiguous_sent_receipt(self):
        cookie = self.cookie()
        self.db.executescript("""
            CREATE TABLE rules_sources(topic_id,ref,chat_id,message_id);
            CREATE TABLE rules_notices(topic_id,sequence,status,notice_id);
            CREATE TABLE rules_readonly_notices(chat_id,message_id,body,body_hash);
            INSERT INTO rules_notices VALUES ('topic',1,'reserved',NULL);
            UPDATE messages SET issue_url=NULL,decision='chat';
        """)
        body = "Đã tiếp nhận yêu cầu."
        self.db.execute("INSERT INTO rules_sources VALUES ('topic',1,?,1)", (CHAT,))
        self.db.execute("INSERT INTO rules_readonly_notices VALUES (?,1,?,?)",
                        (CHAT, body, hashlib.sha256(body.encode()).hexdigest()))
        run = self.add_run(final_state="STATUS", error_class=None)
        def message():
            return json.loads(self.request(f"/api/runs/{run}", cookie=cookie)[2])["inputs"][0]
        self.assertNotIn("reply_text", message())
        self.db.execute("UPDATE rules_notices SET status='sent',notice_id=91")
        self.assertEqual(message()["reply_text"], body)
        self.db.execute("UPDATE rules_readonly_notices SET body='another draft'")
        self.assertNotIn("reply_text", message())
        self.db.execute("UPDATE rules_readonly_notices SET body=?", (body,))
        self.db.execute("INSERT INTO rules_notices VALUES ('topic',2,'sent',92)")
        self.assertNotIn("reply_text", message())

    def test_message_pages_include_open_and_finished_in_time_order(self):
        cookie = self.cookie()
        collection_log.init_store(self.db, recover_pending=False)
        self.db.executemany("INSERT INTO collection_batches VALUES (?, ?, NULL, ?, ?)", [
            (f"{status}-{index}", CHAT, NOW + index, status)
            for status in ("collecting", "finished") for index in range(admin.PAGE_SIZE + 2)
        ])
        seen, cursor = [], ""
        while True:
            page = json.loads(self.request("/api/messages?before=" + cursor, cookie=cookie)[2])
            self.assertLessEqual(len(page["items"]), admin.PAGE_SIZE)
            seen.extend(row["batch_id"] for row in page["items"])
            cursor = page["next_before"]
            if not cursor:
                break
            self.assertLess(len(seen), 105)
        self.assertEqual(seen, [f"{status}-{i}" for i in range(admin.PAGE_SIZE + 1, -1, -1)
                                for status in ("finished", "collecting")])

    def test_lockout_is_per_ip_and_expires_after_ten_minutes(self):
        for _ in range(4):
            self.assertEqual(self.login("wrong")[0], 401)
        status, _, body = self.login("wrong")
        self.assertEqual((status, json.loads(body)), (429, {"error": "locked", "retry_after": 600}))
        sid, retry = self.server.sessions.login(PASSWORD.encode(), "100.64.0.2")
        self.assertEqual(retry, 0)
        self.assertTrue(self.server.sessions.valid(sid))
        self.now += 599.25
        status, _, body = self.login()
        self.assertEqual((status, json.loads(body)), (429, {"error": "locked", "retry_after": 1}))
        self.now += 0.75
        self.cookie()

    def test_global_failure_backoff_allows_valid_password(self):
        sessions = self.server.sessions
        for index in range(admin.GLOBAL_FAILURE_LIMIT):
            sid, retry = sessions.login(b"wrong", f"100.64.0.{index + 1}")
            self.assertIsNone(sid)
        self.assertEqual(retry, 600)
        self.assertEqual(sessions.login(b"wrong", "100.64.1.1"), (None, 600))
        sid, retry = sessions.login(PASSWORD.encode(), "100.64.1.1")
        self.assertEqual(retry, 0)
        self.assertTrue(sessions.valid(sid))

    def test_host_allowlist_applies_before_routing_and_keeps_origin_check(self):
        headers = {"Host": "evil.com:8787", "Origin": "http://evil.com:8787"}
        for method, path in (("GET", "/"), ("POST", "/api/login"), ("GET", "/api/stream")):
            with self.subTest(method=method, path=path):
                status, response_headers, body = self.request(path, method=method, headers=headers)
                self.assertEqual((status, json.loads(body)), (403, {"error": "forbidden"}))
                self.assert_headers(response_headers)
        host = f"localhost:{self.server.server_port}"
        self.assertEqual(self.request("/", headers={"Host": host})[0], 200)
        self.assertEqual(self.request("/api/login", method="POST", body={"password": PASSWORD},
                                      headers={"Host": host, "Origin": "http://evil.com:8787"})[0], 403)

    def secret_session(self, client=None):
        self.server.secret_store = Mock()
        self.server.secret_store.status.return_value = []
        self.server.secret_client = client
        cookie = self.cookie()
        status, headers, raw = self.request("/api/secrets", cookie=cookie)
        self.assertEqual(status, 200)
        self.assert_headers(headers)
        csrf = json.loads(raw)["csrf_token"]
        self.assertRegex(csrf, r"^[a-f0-9]{64}$")
        return cookie, {
            "Origin": f"http://127.0.0.1:{self.server.server_port}",
            "X-CSRF-Token": csrf, "Idempotency-Key": UI_JOB_ID,
        }

    def write_secret(self, cookie, headers, *, path="/api/secrets/gh-token", **overrides):
        body = {"confirm_password": PASSWORD, "value": SECRET_SENTINEL, "expires_at": None,
                "verify": True, "restart": False, "bot_ref": None, "model_ref": None}
        body.update(overrides)
        status, response_headers, raw = self.request(path, method="POST", cookie=cookie, body=body, headers=headers)
        for private in (SECRET_SENTINEL, PASSWORD):
            self.assertNotIn(private, raw.decode())
            self.assertNotIn(private, str(response_headers))
        return status, response_headers, json.loads(raw)

    def test_s6_write_checks_origin_csrf_allowlist_and_schema_before_ipc(self):
        client = Mock(side_effect=secret_ipc.RemoteError("helper_unavailable"))
        cookie, headers = self.secret_session(client)
        self.assertEqual(self.write_secret(None, headers)[0], 401)
        for origins in ({}, {"Origin": "null"}, {"Origin": "https://127.0.0.1:" + str(self.server.server_port)},
                        {"Origin": "http://untrusted.invalid", "X-Forwarded-Host": "untrusted.invalid"}):
            attempt = {name: value for name, value in headers.items() if name != "Origin"}
            attempt.update(origins)
            self.assertEqual(self.write_secret(cookie, attempt)[::2], (403, {"error": "csrf"}))
        new_cookie = self.cookie()
        blocked = self.write_secret(new_cookie, headers)
        self.assertEqual(blocked[::2], (403, {"error": "csrf"}))
        self.assertNotEqual(headers["X-CSRF-Token"],
                            json.loads(self.request("/api/secrets", cookie=new_cookie)[2])["csrf_token"])
        self.assertEqual(self.write_secret(cookie, headers, path="/api/secrets/admin-password")[0], 404)
        for overrides in ({"actor": SECRET_SENTINEL}, {"extra": SECRET_SENTINEL}, {"restart": 1},
                          {"restart": True, "bot_ref": None}, {"confirm_password": "a" * 1025}):
            self.assertEqual(self.write_secret(cookie, headers, **overrides)[0], 400)
        self.assertEqual(self.write_secret(cookie, headers, expires_at="2026-02-30")[::2],
                         (400, {"error": "bad_format"}))
        self.assertEqual(self.write_secret(cookie, headers, value="x" * 4097)[0], 400)
        self.assertEqual(self.write_secret(cookie, headers, value="x" * 16384)[0], 413)
        self.assertEqual([call.args[0] for call in client.call_args_list], ["status", "status"])

    def test_s6_shared_password_counter_reauth_does_not_logout_or_rotate_sid(self):
        client = Mock(side_effect=secret_ipc.RemoteError("helper_unavailable"))
        cookie, headers = self.secret_session(client)
        self.assertEqual(self.login("false-one")[0], 401)
        self.assertEqual(self.login("false-two")[0], 401)
        for _ in range(2):
            status, response_headers, body = self.write_secret(cookie, headers, confirm_password="false-three")
            self.assertEqual((status, body), (401, {"error": "reauth_failed"}))
            self.assertIsNone(response_headers["Set-Cookie"])
        self.assertEqual(self.request("/api/me", cookie=cookie)[0], 200)
        status, response_headers, body = self.write_secret(cookie, headers, confirm_password="false-five")
        self.assertEqual((status, body), (429, {"error": "locked", "retry_after": 600}))
        self.assertEqual(response_headers["Retry-After"], "600")
        self.assertEqual(self.login()[0], 429)
        self.assertEqual(self.write_secret(cookie, headers)[0], 429)
        self.now += 600
        self.assertEqual(self.write_secret(cookie, headers)[::2], (503, {"error": "helper_unavailable"}))
        self.assertEqual(self.request("/api/me", cookie=cookie)[0], 200)

    def test_s6_slow_or_malformed_body_rejected_without_admission(self):
        client = Mock(side_effect=secret_ipc.RemoteError("helper_unavailable"))
        cookie, headers = self.secret_session(client)
        for extra, payload, expected in (
            ([], b'{"value":"G2_JOB_CREDENTIAL_NEVER_REFLECT_41","value":"dup"}', 400),
            ([("Origin", headers["Origin"])], b"{}", 403),
            ([("Content-Encoding", "gzip")], b"{}", 415),
            ([("Content-Length", "2")], b"{}", 400),
            ([("Transfer-Encoding", "chunked")], b"{}", 415),
        ):
            with self.subTest(extra=extra):
                with contextlib.closing(http.client.HTTPConnection(*self.server.server_address, timeout=2)) as conn:
                    conn.putrequest("POST", "/api/secrets/gh-token")
                    for key, value in {**headers, "Cookie": cookie, "Content-Type": "application/json",
                                       "Content-Length": str(len(payload))}.items():
                        conn.putheader(key, value)
                    for key, value in extra:
                        conn.putheader(key, value)
                    conn.endheaders(payload)
                    response = conn.getresponse()
                    self.assertEqual(response.status, expected)
                    self.assertNotIn(SECRET_SENTINEL.encode(), response.read())
        with patch.object(admin, "SECRET_BODY_SECONDS", .1):
            with contextlib.closing(http.client.HTTPConnection(*self.server.server_address, timeout=2)) as conn:
                conn.request("POST", "/api/secrets/gh-token", b"{", {
                    **headers, "Cookie": cookie, "Content-Type": "application/json", "Content-Length": "30",
                })
                response = conn.getresponse()
                self.assertEqual((response.status, json.loads(response.read())),
                                 (408, {"error": "request_timeout"}))
        self.assertEqual([call.args[0] for call in client.call_args_list], ["status"])

    def test_s1_ack_and_poll_contract_survives_new_login_without_echo(self):
        calls = []
        jobs = {}
        disconnect = False
        stamp = "2026-11-27T05:00:00+00:00"

        def client(op, args):
            nonlocal disconnect
            if op == "status":
                return {"bot": {"state": "running", "pid": 100, "instance": "f" * 32},
                        "write_ready": True, "previous": {}, "model": None, "active_job": None}
            if op in ("set", "rollback"):
                calls.append((op, dict(args)))
                jobs.setdefault(args["id"], {"id": args["id"], "name": args["name"], "actor": args["actor"],
                                             "action": op, "phase": "stopping", "stored": True,
                                             "check": "write_unconfirmed", "started_at": stamp, "finished_at": None,
                                             "result": None, "value": SECRET_SENTINEL, "password": PASSWORD})
                if disconnect:
                    raise secret_ipc.RemoteError("submission_unknown")
            return {"job": jobs[args["id"]]}

        cookie, headers = self.secret_session(client)
        disconnect = True
        with contextlib.redirect_stderr(io.StringIO()) as err, contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(self.write_secret(cookie, headers)[::2], (503, {"error": "submission_unknown"}))
        self.assertNotIn(SECRET_SENTINEL, err.getvalue() + out.getvalue())
        self.assertNotIn(PASSWORD, err.getvalue() + out.getvalue())
        status, _, raw = self.request("/api/secrets/jobs/" + UI_JOB_ID, cookie=cookie)
        self.assertEqual(status, 200)
        self.assertNotIn(SECRET_SENTINEL.encode(), raw)
        self.assertNotIn(PASSWORD.encode(), raw)
        origin_actor = json.loads(raw)["job"]["actor"]
        self.assertRegex(origin_actor, r"^admin-ui\.[a-f0-9]{12}$")
        self.assertNotIn("confirm_password", calls[0][1])
        self.assertEqual(calls[0][1]["value"], SECRET_SENTINEL)
        self.request("/api/logout", method="POST", cookie=cookie)
        self.assertEqual(self.request("/api/secrets/jobs/" + UI_JOB_ID, cookie=cookie)[0], 401)
        disconnect = False
        new_cookie, new_headers = self.secret_session(client)
        status, extra, result = self.write_secret(new_cookie, new_headers)
        self.assertEqual(status, 202)
        self.assertEqual(extra["Location"], "/api/secrets/jobs/" + UI_JOB_ID)
        self.assertEqual(result["job"]["actor"], origin_actor)
        self.assertEqual(calls[1][1]["actor"], origin_actor)
        self.assertEqual(len(jobs), 1)
        jobs[UI_JOB_ID].update(phase="done", finished_at=stamp, result={
            "code": "saved_next_start", "unit_pid": None, "effective": "next_start", "raw": SECRET_SENTINEL,
        })
        self.assertEqual(self.write_secret(new_cookie, new_headers)[0], 200)
        self.assertEqual(self.request("/api/secrets/jobs/" + UI_JOB_ID, cookie=new_cookie)[0], 200)

    def test_s8_helper_fallback_and_history_recovery_are_read_only(self):
        ready = False
        event = {"ts": "2026-11-26T12:00:00+00:00", "action": "migrate", "name": "admin-password",
                 "actor": "local", "source": "migrate", "result": "saved_next_start",
                 "length": 500, "value": SECRET_SENTINEL, "hash": PASSWORD}

        def client(op, _args):
            if not ready:
                raise secret_ipc.RemoteError("helper_incompatible")
            if op == "status":
                return {"bot": {"state": "stopped", "pid": None, "instance": None},
                        "model": None, "previous": {}, "active_job": None, "write_ready": True}
            return {"entries": [event] * 11}

        cookie, headers = self.secret_session(client)
        _, _, raw = self.request("/api/secrets", cookie=cookie)
        self.assertEqual(json.loads(raw)["helper"], {"available": False, "write_ready": False})
        self.assertEqual(self.write_secret(cookie, headers)[::2], (503, {"error": "helper_incompatible"}))
        self.assertEqual(self.request("/api/secrets/history", cookie=cookie)[0], 503)
        ready = True
        status, _, raw = self.request("/api/secrets/history", cookie=cookie)
        self.assertEqual(status, 200)
        rows = json.loads(raw)["entries"]
        self.assertEqual(len(rows), 10)
        self.assertEqual(set(rows[0]), {"ts", "action", "name", "actor", "source", "result"})
        self.assertNotIn(SECRET_SENTINEL.encode(), raw)
        self.assertNotIn(PASSWORD.encode(), raw)
        self.assertEqual(self.request("/api/secrets/history?limit=20", cookie=cookie)[0], 400)

    def test_round_f_web_exposes_only_fixed_audit_block_reason_and_refuses_post(self):
        reason = "audit_migration_required"

        def client(op, _args):
            if op == "status":
                return {"bot": {"state": "stopped", "pid": None, "instance": None},
                        "model": None, "previous": {}, "active_job": None, "write_ready": False,
                        "write_block_reason": reason, "legacy_fingerprint": SECRET_SENTINEL}
            raise secret_ipc.RemoteError(reason)

        cookie, headers = self.secret_session(client)
        for reason in ("audit_migration_required", "audit_legacy_changed", "audit_legacy_unsafe",
                       "audit_legacy_reappeared"):
            _, _, raw = self.request("/api/secrets", cookie=cookie)
            self.assertEqual(json.loads(raw)["helper"], {
                "available": True, "write_ready": False, "write_block_reason": reason})
            self.assertNotIn(SECRET_SENTINEL.encode(), raw)
            self.assertEqual(self.write_secret(cookie, headers)[::2], (503, {"error": reason}))
        self.assertEqual(self.request("/api/secrets/history", method="PUT", cookie=cookie)[0], 405)

    def test_static_whitelist_with_and_without_resources(self):
        package = self.root / "tg_triage"
        static = package / "admin_static"
        static.mkdir(parents=True)
        routes = {"/": "index.html", "/static/app.css": "app.css", "/static/app.js": "app.js"}
        with patch.object(admin.resources, "files", return_value=package):
            self.assertEqual(self.request("/")[0], 404)
            for path, filename in routes.items():
                (static / filename).write_bytes(filename.encode())
                status, headers, body = self.request(path)
                self.assertEqual((status, body), (200, filename.encode()))
                self.assert_headers(headers)
            self.assertEqual(self.request("/static/../passwd")[0], 404)

    def test_database_connection_rejects_writes_and_requests_preserve_mtime(self):
        run_id = self.add_run()
        before = self.db_path.stat().st_mtime_ns
        with admin._read_database(self.db_path) as db:
            self.assertEqual(db.execute("PRAGMA query_only").fetchone()[0], 1)
            with self.assertRaisesRegex(sqlite3.OperationalError, "readonly"):
                db.execute("DELETE FROM classification_runs")
            db.execute("PRAGMA query_only=OFF")
            with self.assertRaisesRegex(sqlite3.OperationalError, "readonly"):
                db.execute("DELETE FROM classification_runs")
        cookie = self.cookie()
        self.assertEqual(self.request("/api/messages", cookie=cookie)[0], 200)
        self.assertEqual(self.request(f"/api/runs/{run_id}", cookie=cookie)[0], 200)
        self.assertEqual(before, self.db_path.stat().st_mtime_ns)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM classification_runs").fetchone()[0], 1)

    def test_delete_journal_busy_returns_503_with_retry_after(self):
        self.assertEqual(self.db.execute("PRAGMA journal_mode=DELETE").fetchone()[0], "delete")
        cookie = self.cookie()
        self.db.execute("BEGIN EXCLUSIVE")
        try:
            for path in ("/api/messages", "/api/runs/1", "/api/stream"):
                with self.subTest(path=path):
                    start = time.monotonic()
                    status, headers, body = self.request(path, cookie=cookie)
                    self.assertLess(time.monotonic() - start, 0.25)
                    self.assertEqual((status, headers["Retry-After"], json.loads(body)),
                                     (503, "1", {"error": "unavailable"}))
        finally:
            self.db.execute("ROLLBACK")

    def test_prices_are_read_before_the_database_is_locked(self):
        self.assertEqual(self.db.execute("PRAGMA journal_mode=DELETE").fetchone()[0], "delete")
        run_id = self.add_run()
        cookie = self.cookie()
        asked = []

        def helper(op, args):
            if op == "prices":
                try:
                    with contextlib.closing(sqlite3.connect(self.db_path, timeout=0, isolation_level=None)) as db:
                        db.execute("BEGIN EXCLUSIVE")
                        db.execute("ROLLBACK")
                    asked.append("free")
                except sqlite3.Error as error:
                    asked.append(str(error))
            raise secret_ipc.RemoteError("helper_unavailable")

        self.server.secret_client = helper
        for path in ("/api/messages", f"/api/runs/{run_id}", f"/api/rounds/{run_id}", "/api/batches/none", "/api/costs",
                     "/api/stream"):
            with self.subTest(path=path):
                asked.clear()
                if path == "/api/stream":
                    connection, response = self.request(path, cookie=cookie, stream=True)
                    self.assertEqual(self.event(response)[0], "hello")
                    response.close()
                    connection.close()
                else:
                    self.assertIn(self.request(path, cookie=cookie)[0], (200, 404))
                self.assertEqual(asked[:1], ["free"])
                self.assertEqual(set(asked), {"free"})

    def test_delete_journal_admin_poll_and_stream_allow_writer_commits(self):
        self.assertEqual(self.db.execute("PRAGMA journal_mode=DELETE").fetchone()[0], "delete")
        run_id = self.add_run(latency_ms=0)
        cookie = self.cookie()
        commits, failures = [], []
        active = threading.Event()
        polled_during_writes = threading.Event()
        poll = admin._Handler._poll

        def observe_poll(handler, *args):
            if active.is_set():
                polled_during_writes.set()
            return poll(handler, *args)

        def write():
            try:
                with contextlib.closing(sqlite3.connect(self.db_path, timeout=0.45)) as db:
                    active.set()
                    for latency in range(1, 61):
                        db.execute("UPDATE classification_runs SET latency_ms=? WHERE run_id=?", (latency, run_id))
                        start = time.monotonic()
                        db.commit()
                        commits.append(time.monotonic() - start)
                        time.sleep(0.02)
            except sqlite3.Error as error:
                failures.append(error)
            finally:
                active.clear()

        with patch.object(admin, "POLL_SECONDS", 0.01), patch.object(admin._Handler, "_poll", observe_poll):
            connection, response = self.request("/api/stream", cookie=cookie, stream=True)
            self.assertEqual(self.event(response)[0], "hello")
            writer = threading.Thread(target=write)
            writer.start()
            try:
                self.assertTrue(polled_during_writes.wait(2), "SSE did not poll during writes")
                for _ in range(20):
                    for path in ("/api/messages", f"/api/runs/{run_id}"):
                        self.assertIn(self.request(path, cookie=cookie)[0], (200, 503))
            finally:
                response.close()
                connection.close()
                writer.join(5)
        self.assertFalse(writer.is_alive())
        self.assertEqual(failures, [])
        self.assertEqual(len(commits), 60)
        print(f"DELETE journal: {len(commits)} writer commits, max {max(commits) * 1000:.2f} ms", flush=True)
        self.assertLess(max(commits), 0.5)

    def test_runs_list_filters_and_pagination(self):
        first = self.add_run()
        second = self.add_run(provider="google", model="Gemini-3", final_state="READY", error_class=None)
        third = self.add_run(provider="openai", model="GPT-6", final_state="READY", error_class="timeout")
        fourth = self.add_run(chat_id=-123, model="GPT-6", final_state="READY", error_class=None)
        cookie = self.cookie()

        def results(query):
            status, _, body = self.request("/api/messages?" + query, cookie=cookie)
            self.assertEqual(status, 200)
            return json.loads(body)

        page = results("limit=2")
        self.assertEqual([row["run_id"] for row in page["items"]], [fourth, third])
        self.assertTrue(page["next_before"])
        page = results("limit=2&before=" + page["next_before"])
        self.assertEqual([row["run_id"] for row in page["items"]], [second, first])
        self.assertIsNone(page["next_before"])
        self.assertTrue(page["items"][1]["in_progress"])
        for query, expected in (
            ("state=READY", [fourth, third, second]),
            ("model=gPt", [fourth, third]),
            (f"chat={CHAT}", [third, second, first]),
            ("errors=1", [third, first]),
            (f"state=READY&model=gPt&chat={CHAT}&errors=1", [third]),
            ("model=%25", []),
        ):
            with self.subTest(query=query):
                self.assertEqual([row["run_id"] for row in results(query)["items"]], expected)

    def test_detail_old_schema_and_plain_json_message_text(self):
        run_id = self.add_run(proposal_json='[{"intent":"bug"}]', outcomes_json='[{"final_state":"READY"}]')
        self.db.execute("INSERT INTO classification_tool_calls VALUES (?, 1, 'lookup', '{}', 25, 8, NULL)", (run_id,))
        cookie = self.cookie()
        status, headers, body = self.request(f"/api/runs/{run_id}", cookie=cookie)
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "application/json; charset=utf-8")
        data = json.loads(body)
        self.assertEqual(set(data), {"run", "inputs", "steps"})
        self.assertEqual(data["run"]["chat_label"], "triage")
        self.assertEqual(data["run"]["ticket_url"], URL)
        self.assertEqual(data["run"]["tool_calls"], 1)
        self.assertEqual(data["run"]["proposal"], [{"intent": "bug"}])
        self.assertEqual(data["run"]["outcomes"], [{"final_state": "READY"}])
        self.assertEqual(data["inputs"], [dict(chat_id=CHAT, message_id=1, received_at=1735689600.0,
                                               sender_name="Sender", text=SCRIPT, decision="created", issue_url=URL)])
        self.assertEqual(data["steps"], [dict(kind="tool", seq=1, started_at=None, tool="lookup",
                                              args={}, result=None, result_bytes=25, latency_ms=8, error=None)])
        status, _, body = self.request(f"/api/runs/{run_id + 1}", cookie=cookie)
        self.assertEqual((status, json.loads(body)), (404, {"error": "not_found"}))

    def test_detail_new_schema_interleaving_and_full_fields(self):
        self.db.executescript(NEW_SCHEMA)
        run_id = self.add_run(model_calls=2, tokens_in=23, reasoning_tokens=7, cache_hit_tokens=3)
        self.db.execute(
            """INSERT INTO classification_model_calls
               (run_id, seq, link, started_at, reasoning_text, content_text, tool_calls_json)
               VALUES (?, 1, 'gemini', ?, 'thinking', 'raw content', '[{"id":"1","name":"lookup","arguments":{}}]'),
                      (?, 2, 'gpt', ?, 'more thinking', 'another response', ?)""",
            (run_id, NOW, run_id, NOW + 2, '[{"id":"2"' + "…[truncated]"),
        )
        self.db.execute(
            """INSERT INTO classification_tool_calls
               (run_id, seq, tool, args_json, result_json, started_at, args_full_json)
               VALUES (?, 1, 'lookup', '{"reduced":true}', '{"found":true}', ?, '{"full":true}'),
                      (?, 2, 'lookup', '{"reduced":true}', 'plain result', ?, 'invalid JSON')""",
            (run_id, NOW, run_id, NOW + 1),
        )
        status, _, body = self.request(f"/api/runs/{run_id}", cookie=self.cookie())
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertEqual(set(data["run"]), set(admin.SUMMARY_FIELDS + admin.DETAIL_FIELDS) | {
            "proposal", "outcomes", "chat_label", "message_count", "image_count",
            "tool_calls", "ticket_url", "in_progress",
            "activity_key", "activity_label", "cost_estimate", "gd2_progress", "project_id", "project_name", "has_error",
        })
        self.assertEqual(data["run"]["tokens_in"], 23)
        self.assertEqual(data["run"]["reasoning_tokens"], 7)
        self.assertEqual(data["run"]["cache_hit_tokens"], 3)
        self.assertEqual([(step["kind"], step["seq"]) for step in data["steps"]],
                         [("model", 1), ("tool", 1), ("tool", 2), ("model", 2)])
        model, first, second, truncated = data["steps"]
        self.assertEqual(model["reasoning_text"], "thinking")
        self.assertEqual(model["content_text"], "raw content")
        self.assertEqual(model["tool_calls"], [{"id": "1", "name": "lookup", "arguments": {}}])
        self.assertEqual((first["args"], first["result"]), ({"full": True}, {"found": True}))
        self.assertEqual((second["args"], second["result"]), ({"reduced": True}, "plain result"))
        self.assertEqual(truncated["tool_calls"], '[{"id":"2"' + "…[truncated]")

    def test_topic_ref_returns_refs_and_never_looks_up_message_ids(self):
        run_id = self.add_run(id_space="topic_ref", message_ids="[1,42]", topic_id="topic")
        status, _, body = self.request(f"/api/runs/{run_id}", cookie=self.cookie())
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertEqual(data["inputs"], [])
        self.assertEqual(data["run"]["message_refs"], [1, 42])
        self.assertIsNone(data["run"]["ticket_url"])

    def test_topic_ref_detail_joins_real_messages_across_chats(self):
        classification_log.init_store(self.db)
        self.db.execute("INSERT INTO messages VALUES (?, 1, '2025-01-01T00:00:00+00:00', 'Ops', ?, 'queued', NULL, NULL)",
                        (-100, "ops answer"))
        run_id = self.add_run(id_space="topic_ref", message_ids="[7,8]", topic_id="topic")
        self.db.executemany("INSERT INTO classification_run_sources VALUES (?,?,?,?,?)",
                            [(run_id, 0, 7, CHAT, 1), (run_id, 1, 8, -100, 1)])
        status, _, body = self.request(f"/api/runs/{run_id}", cookie=self.cookie())
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertEqual([(row["input_ref"], row["chat_id"], row["message_id"], row["text"])
                          for row in data["inputs"]], [(7, CHAT, 1, SCRIPT), (8, -100, 1, "ops answer")])
        self.assertEqual(data["run"]["message_refs"], [7, 8])
        self.assertEqual(data["run"]["ticket_url"], URL)

    def event(self, response):
        fields = {}
        while True:
            line = response.readline()
            self.assertTrue(line, "SSE closed without an event")
            if line.startswith(b":"):
                continue
            if line == b"\n":
                if fields:
                    return fields["event"], int(fields["id"]), json.loads(fields["data"])
                continue
            name, value = line.decode().rstrip("\n").split(": ", 1)
            fields[name] = value

    def test_sse_hello_created_updated_and_last_event_id_resume(self):
        baseline = self.add_run()
        cookie = self.cookie()
        connection, response = self.request("/api/stream", cookie=cookie, stream=True)
        self.assertEqual(response.headers["Content-Type"], "text/event-stream")
        self.assert_headers(response.headers)
        self.assertEqual(self.event(response), ("hello", baseline, {"server_time": NOW}))
        start = time.monotonic()
        run_id = self.add_run()
        event, cursor, data = self.event(response)
        self.assertLess(time.monotonic() - start, 2)
        self.assertEqual((event, cursor, data["run_id"]), ("run.created", run_id, run_id))
        self.db.execute("UPDATE classification_runs SET provider='gemini', model_calls=1 WHERE run_id=?", (baseline,))
        event, cursor, data = self.event(response)
        self.assertEqual((event, cursor, data["run_id"], data["provider"]),
                         ("run.updated", run_id, baseline, "gemini"))
        response.close()
        connection.close()
        missed = self.add_run()
        _, resumed = self.request("/api/stream", cookie=cookie, headers={"Last-Event-ID": str(cursor)}, stream=True)
        self.assertEqual(self.event(resumed), ("hello", cursor, {"server_time": NOW}))
        event, cursor, data = self.event(resumed)
        self.assertEqual((event, cursor, data["run_id"]), ("run.created", missed, missed))

    def test_fifth_sse_stream_returns_503(self):
        cookie = self.cookie()
        for _ in range(4):
            _, response = self.request("/api/stream", cookie=cookie, stream=True)
            self.assertEqual(self.event(response)[0], "hello")
        status, headers, _ = self.request("/api/stream", cookie=cookie)
        self.assertEqual(status, 503)
        self.assert_headers(headers)

    def test_sse_max_lifetime_closes_connection_and_releases_slot(self):
        cookie = self.cookie()
        with patch.object(admin, "STREAM_SECONDS", 0.15):
            _, response = self.request("/api/stream", cookie=cookie, stream=True)
            self.assertEqual(self.event(response)[0], "hello")
            self.assertEqual(response.read(), b"")
        for _ in range(4):
            self.assertTrue(self.server.streams.acquire(timeout=1))
            self.addCleanup(self.server.streams.release)


class AdminCodeReproTraceTests(unittest.TestCase):
    """Code Repro runs written by code_repro_trace, read back through the Admin API."""

    request, login, cookie, event = (AdminServiceTests.request, AdminServiceTests.login,
                                     AdminServiceTests.cookie, AdminServiceTests.event)

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.now = NOW
        self.db_path = self.root / "repro.sqlite3"
        self.store = Store(self.db_path, clock=lambda: datetime.fromtimestamp(self.now, timezone.utc))
        self.addCleanup(self.store.close)
        for ref in (1, 2):
            self.store.enqueue(message(ref * 10, f"tin {ref} {SCRIPT}"))
        self.hash_path = self.root / "passwd"
        _hash_file(self.hash_path)
        self.server = admin.AdminServer(("127.0.0.1", 0), self.db_path, self.hash_path,
                                        clock=lambda: self.now, session_hours=1)
        leave_live_services_alone(self, self.server)
        thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05})
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def set_job(self, job_id="job-1", *, status="running", epoch="epoch-1"):
        """Create or move a followup job. A done job is finished, a running one is not."""
        finished = "2026-12-07T09:05:00Z" if status == "done" else None
        with self.store.connection:
            changed = self.store.connection.execute(
                "UPDATE code_repro_jobs SET status=?, worker_epoch=?, finished_at=? WHERE job_id=?",
                (status, epoch, finished, job_id)).rowcount
            if not changed:
                self.store.connection.execute(
                    """INSERT INTO code_repro_jobs (job_id, kind, repo, issue_number, append_chat_id,
                       append_message_id, source_refs, status, worker_epoch, created_at, started_at, finished_at)
                       VALUES (?, 'followup', 'o/r', 221, ?, 10, '[]', ?, ?, '2026-12-07T09:00:00Z',
                               '2026-12-07T09:00:01Z', ?)""",
                    (job_id, message().chat_id, status, epoch, finished))

    def start(self, job_id="job-1", epoch="epoch-1"):
        sources = type("Case", (), dict(sources=tuple((ref, message(ref * 10)) for ref in (1, 2))))()
        opened = code_repro_trace.ReproTrace.open(
            self.store, job=dict(job_id=job_id, worker_epoch=epoch, kind="followup", intent_id=None), case=sources)
        self.assertTrue(opened.enabled)
        return opened

    def listed(self):
        status, _, body = self.request("/api/messages", cookie=self.cookie())
        self.assertEqual(status, 200)
        return json.loads(body)["items"]

    def test_job_attempts_list_as_one_own_thread_that_is_never_joined_to_intake(self):
        with self.store.connection:
            intake = classification_log._insert_run(self.store.connection, dict(
                created_at=self.now, turn_key="assistant:x", topic_id="topic", phase="assistant_decide",
                batch_fingerprint="b", chat_id=message().chat_id, message_ids="[10]", id_space="message",
                rules_fingerprint="r", final_state="READY", log_thread_id=None))
        self.set_job(epoch="epoch-1")
        first = self.start(epoch="epoch-1")
        first.close("router_failure")
        self.set_job(epoch="epoch-2")
        second = self.start(epoch="epoch-2")
        runs = self.listed()
        self.assertEqual([(run["run_id"], run["phase"]) for run in runs],
                         [(first.run_id, "code_repro"), (intake, "assistant_decide")])
        thread = runs[0]
        self.assertEqual((thread["latest_run_id"], thread["round_count"], thread["final_state"],
                          thread["message_count"], thread["decided_by"]),
                         (second.run_id, 2, "CODE_REPRO", 2, "Code"))
        status, _, body = self.request(f"/api/runs/{first.run_id}", cookie=self.cookie())
        rounds = json.loads(body)["rounds"]
        self.assertEqual([(item["run"]["run_id"], item["run"]["attempt_no"]) for item in rounds],
                         [(first.run_id, 1), (second.run_id, 2)])

    def test_in_progress_follows_the_job_epoch_and_stops_when_the_run_records_its_outcome(self):
        self.set_job(epoch="epoch-1")
        opened = self.start(epoch="epoch-1")
        self.assertTrue(self.listed()[0]["in_progress"])
        opened.tool_call("seed", "find_modules", {}, dict(ok=True), 1.0, 1)
        self.assertTrue(self.listed()[0]["in_progress"])
        self.set_job(epoch="epoch-2")  # a newer epoch owns the job: this run is orphaned
        self.assertFalse(self.listed()[0]["in_progress"])
        self.set_job(epoch="epoch-1")
        self.assertTrue(self.listed()[0]["in_progress"])
        opened.close("ok")  # outcome recorded while the job transaction is still pending
        self.assertFalse(self.listed()[0]["in_progress"])

    def test_in_progress_is_false_once_the_job_is_done_even_if_the_run_never_closed(self):
        self.set_job(epoch="epoch-1")
        self.start(epoch="epoch-1")
        self.assertTrue(self.listed()[0]["in_progress"])
        self.set_job(status="done", epoch="epoch-1")
        self.assertFalse(self.listed()[0]["in_progress"])

    def test_in_progress_is_false_without_a_job_row_or_without_the_jobs_table(self):
        opened = self.start(job_id="ghost", epoch="epoch-9")
        self.assertFalse(self.listed()[0]["in_progress"])
        with self.store.connection:
            self.store.connection.execute("DROP TABLE code_repro_jobs")
        self.assertFalse(self.listed()[0]["in_progress"])
        status, _, _ = self.request(f"/api/runs/{opened.run_id}", cookie=self.cookie())
        self.assertEqual(status, 200)

    def test_detail_steps_have_the_model_and_tool_step_shape(self):
        self.set_job()
        opened = self.start()
        opened.seed_step([("find_modules", {"query": "gift", "platform": "both"})], started_at=100.0,
                         latency_ms=30, status="ok")
        opened.tool_call("seed", "find_modules", {"platform": "both", "query": "gift"},
                         dict(tool="find_modules", ok=True, untrusted_data={"fe_webapp": [dict(id="gift", score=12)]}),
                         100.5, 7, ["drop_null"])
        call = ToolCall("call_1", "read_file", '{"path":"/src/a.ts","from":null}')
        query = "Gift card balance test@example.com 0901234567"
        search = ToolCall("call_2", "search_code", json.dumps({"target": "be", "query": query}))
        opened.model_call("gpt-x", started_at=101.0, latency_ms=900, timeout_s=55, provider="app_server", effort="high",
                          reply=RouterReply("noi dung", (call, search), "tool_calls", 11, 4, 2, 1, "gpt-x", 900,
                                            "suy luan"))
        opened.tool_call("model", "read_file", {"path": "/src/a.ts", "from": None},
                         dict(tool="read_file", ok=False, error="bad_args", detail="path_leading_slash",
                              hint='Use "src/a.ts".'), 102.0, 3)
        opened.close("ok", dict(conclusion="located", confidence="medium", platform="fe_webapp", modules=(1,),
                                excerpts=(), questions=()), dict(model_calls=1, tool_calls=2))
        status, _, body = self.request(f"/api/runs/{opened.run_id}", cookie=self.cookie())
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertEqual(set(data), {"run", "inputs", "steps", "rounds", "truncated"})
        run = data["run"]
        self.assertEqual((run["effort"], data["rounds"][0]["run"]["effort"]), ("high", "high"))
        self.assertNotIn("effort", self.listed()[0])
        self.assertEqual((run["phase"], run["final_state"], run["model_calls"], run["provider"], run["model"],
                          run["tokens_in"], run["tokens_out"], run["message_refs"], run["in_progress"]),
                         ("code_repro", "CODE_REPRO", 1, "app_server", "gpt-x", 11, 4, [1, 2], False))
        self.assertEqual(run["outcomes"], [dict(outcome="ok", conclusion="located", confidence="medium",
                                                platform="fe_webapp", modules=1, excerpts=0, questions=0,
                                                counters=dict(model_calls=1, tool_calls=2))])
        self.assertEqual([row["message_id"] for row in data["inputs"]], [10, 20])
        seed, seed_tool, model, tool = data["steps"]
        self.assertEqual({key: seed[key] for key in (*admin.MODEL_FIELDS, "kind", "tool_calls")},
                         dict(seq=0, started_at=100.0, link="listener", model="Bước 1 · Listener", latency_ms=30,
                              timeout_s=None, finish_reason="tool_calls", prompt_tokens=0, completion_tokens=0,
                              reasoning_tokens=None, reasoning_text=None, content_text="ok", error_class=None,
                              schema_error_kind=None, kind="model",
                              tool_calls=[dict(id="seed-1", name="find_modules",
                                               arguments='{"platform":"both","query_chars":4}')]))
        self.assertGreater(seed_tool["result_bytes"], 0)
        self.assertEqual(seed_tool, dict(
            kind="tool", seq=0, started_at=100.5, tool="find_modules", args={"platform": "both", "query_chars": 4},
            result=dict(phase="seed", error=None, detail=None, hint=None, normalized=["drop_null"],
                        summary=dict(modules=dict(fe_webapp=[dict(id="gift", score=12)]))),
            result_bytes=seed_tool["result_bytes"], latency_ms=7, error=None))
        self.assertEqual({key: model[key] for key in ("seq", "link", "model", "prompt_tokens", "completion_tokens",
                                                      "reasoning_tokens", "reasoning_text", "content_text",
                                                      "finish_reason", "timeout_s")},
                         dict(seq=1, link="app_server", model="gpt-x", prompt_tokens=11, completion_tokens=4,
                              reasoning_tokens=2, reasoning_text=None, content_text=None,
                              finish_reason="tool_calls", timeout_s=55.0))
        read_call, search_call = model["tool_calls"]
        self.assertEqual(read_call, dict(id="call_1", name="read_file", arguments='{"from":null}'))
        self.assertEqual((search_call["id"], search_call["name"]), ("call_2", "search_code"))
        self.assertEqual(json.loads(search_call["arguments"]),
                         dict(target="be", query="Gift card balance [email đã ẩn] [số đã ẩn]",
                              query_chars=len(query)))
        self.assertEqual((tool["kind"], tool["seq"], tool["tool"], tool["args"], tool["error"], tool["latency_ms"]),
                         ("tool", 1, "read_file", {"from": None},
                          "bad_args:path_leading_slash", 3))
        self.assertEqual(tool["result"], dict(phase="model", error="bad_args", detail="path_leading_slash",
                                              hint='Use "src/a.ts".', normalized=[], summary={}))
        self.assertEqual(run["tool_calls"], 2)

    def next_event(self, response, name, run_id):
        """The next event about this run; events of other runs would fail the name check."""
        event, _, data = self.event(response)
        self.assertEqual((event, data["latest_run_id"]), (name, run_id))
        return data

    def test_stream_reports_run_updated_when_latency_or_model_calls_change(self):
        self.set_job()
        _, response = self.request("/api/stream", cookie=self.cookie(), stream=True)
        self.assertEqual(self.event(response)[0], "hello")
        opened = self.start()
        created = self.next_event(response, "run.created", opened.run_id)
        self.assertEqual((created["phase"], created["final_state"], created["in_progress"], created["model_calls"]),
                         ("code_repro", "CODE_REPRO", True, 0))
        opened.tool_call("seed", "find_modules", {}, dict(ok=True), 1.0, 1)
        after_tool = self.next_event(response, "run.updated", opened.run_id)
        self.assertGreater(after_tool["latency_ms"], created["latency_ms"])
        self.assertEqual((after_tool["model_calls"], after_tool["tool_calls"]), (0, 1))
        opened.model_call("gpt-x", started_at=2.0, reply=RouterReply(None, (), "stop", 1, 1, None, 0, "gpt-x", 5))
        after_model = self.next_event(response, "run.updated", opened.run_id)
        self.assertEqual(after_model["model_calls"], 1)
        self.assertGreater(after_model["latency_ms"], after_tool["latency_ms"])
        opened.close("router_failure")
        closed = self.next_event(response, "run.updated", opened.run_id)
        self.assertEqual((closed["error_class"], closed["in_progress"]), ("router_failure", False))


class AdminCommandTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.config = self.root / "listener.toml"
        self.hash_file = self.root / "passwd"
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.enterContext(patch("os.umask"))

    def write_config(self, text):
        write_test_config(self.config, text)

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = main(list(args))
        return status, out.getvalue(), err.getvalue()

    def test_config_rejects_wildcard_public_and_accepts_loopback_tailscale(self):
        for host in ("0.0.0.0", "8.8.8.8", "100.128.0.1", "localhost", "::1"):
            self.write_config(f'[admin]\nbind = "{host}:8787"\n')
            with self.subTest(host=host), self.assertRaisesRegex(ConfigError, "admin.bind"):
                load_admin_config(self.config)
        for host in ("127.0.0.1", "100.81.90.91"):
            self.write_config(f'[admin]\nbind = "{host}:8787"\nsession_hours = 72\n')
            self.assertEqual(load_admin_config(self.config).address, (host, 8787))
        for field in ('session_hours = 73', 'session_hours = true'):
            self.write_config(f"[admin]\n{field}\n")
            with self.subTest(field=field), self.assertRaises(ConfigError):
                load_admin_config(self.config)

    def test_admin_missing_hash_refuses_start_with_fixed_message(self):
        for section in ("", '[admin]\n', f'[admin]\npassword_hash_file = "{self.hash_file.as_posix()}"\n'):
            self.write_config('[storage]\ndb_path = "db.sqlite3"\n' + section)
            self.assertEqual(self.run_cli("admin", "--config", str(self.config)),
                             (2, "", "ConfigError: admin-password: missing (run secrets migrate or secrets set)\n"))

    def test_check_config_unchanged_without_admin_and_reports_section_when_present(self):
        source = EXAMPLE.read_text(encoding="utf-8")
        self.write_config(source)
        expected = load_config(self.config).redacted()
        expected["assistant"]["pack_fingerprint"] = None
        expected["templates"] = {"fingerprint": load_templates().fingerprint}
        expected["code_repro"]["app_server"].update(effective_model="", model_source="config",
                                                    effective_effort=None, effort_source="model_default",
                                                    model_override_state="none")
        status, out, err = self.run_cli("check-config", "--config", str(self.config))
        self.assertEqual((status, err), (0, ""))
        self.assertEqual(out, json.dumps(expected, ensure_ascii=False, indent=2) + "\n")
        self.write_config(source + '\n[admin]\n')
        args = ("check-config", "--config", str(self.config))
        status, out, err = self.run_cli(*args)
        self.assertEqual((status, out), (2, ""))
        self.assertIn("admin-password: missing", err)
        _hash_file(self.root / "secrets" / "admin-password")
        status, out, err = self.run_cli(*args)
        self.assertEqual((status, err), (0, ""))
        expected["admin"] = {"bind": "127.0.0.1:8787", "configured": True}
        self.assertEqual(json.loads(out), json.loads(json.dumps(expected)))

    def test_bot_run_ignores_admin_config_and_never_imports_admin(self):
        self.write_config(EXAMPLE.read_text(encoding="utf-8") + '\n[admin]\nbind = "invalid"\n')
        with patch.dict("sys.modules", {"tg_triage.admin": None}), \
                patch("tg_triage.__main__.validate_data_directories"), \
                patch("tg_triage.__main__.ProcessLock", return_value=contextlib.nullcontext()), \
                patch("tg_triage.__main__.Store", side_effect=lambda path: Store(":memory:")), \
                patch("tg_triage.telegram_io.run", new_callable=AsyncMock) as run:
            status, _, err = self.run_cli("run", "--config", str(self.config))
        self.assertEqual((status, err), (0, ""))
        run.assert_awaited_once()

    def test_admin_passwd_prompts_twice_refuses_bad_input_and_never_prints_hash(self):
        for pair in (("", ""), ("first", "second")):
            with patch.object(admin.getpass, "getpass", side_effect=pair) as prompt:
                status, out, err = self.run_cli("admin-passwd", "--out", str(self.hash_file))
            self.assertEqual(prompt.call_count, 2)
            self.assertEqual((status, out), (2, ""))
            self.assertIn("passwords must be non-empty and match", err)
            self.assertFalse(self.hash_file.exists())
        gid = self.root.stat().st_gid
        for scenario in ("no_group", "allowed", "denied"):
            with self.subTest(scenario=scenario):
                path = self.root / scenario
                lookup = Mock(return_value=SimpleNamespace(gr_gid=gid),
                              side_effect=KeyError if scenario == "no_group" else None)
                system = SimpleNamespace(
                    name="posix", O_WRONLY=os.O_WRONLY, O_CREAT=os.O_CREAT, O_EXCL=os.O_EXCL,
                    O_BINARY=getattr(os, "O_BINARY", 0), open=Mock(wraps=os.open), close=os.close,
                    write=os.write, fstat=os.fstat,
                    fchown=Mock(side_effect=PermissionError if scenario == "denied" else None),
                    fchmod=Mock(wraps=getattr(os, "fchmod", None)),
                )
                with patch.dict("sys.modules", {"grp": SimpleNamespace(getgrnam=lookup)}), \
                        patch.object(admin, "os", system), \
                        patch.object(admin.getpass, "getpass", side_effect=[PASSWORD, PASSWORD]) as prompt:
                    result = self.run_cli("admin-passwd", "--out", str(path))
                    self.assertEqual(prompt.call_count, 2)
                    lookup.assert_called_once_with("tglistener")
                    self.assertEqual(system.open.call_args.args[-1], 0o600)
                    if scenario == "no_group":
                        system.fchown.assert_not_called()
                    else:
                        system.fchown.assert_called_once_with(ANY, -1, gid)
                    if scenario == "denied":
                        self.assertEqual(result, (2, "", "ConfigError: admin-passwd: cannot give group "
                                                  "tglistener access; run with sudo\n"))
                        system.fchmod.assert_not_called()
                        self.assertFalse(path.exists())
                        continue
                    self.assertEqual(result, (0, "", ""))
                    mode = 0o600 if scenario == "no_group" else 0o640
                    if scenario == "no_group":
                        system.fchmod.assert_not_called()
                    else:
                        system.fchmod.assert_called_once_with(ANY, mode)
                    if os.name != "nt":
                        self.assertEqual(path.stat().st_mode & 0o777, mode)
                        self.assertEqual(path.stat().st_gid, gid)
                    salt, n, r, p, digest = admin._read_password_hash(path)
                    self.assertEqual(hashlib.scrypt(PASSWORD.encode(), salt=salt, n=n, r=r, p=p,
                                                    dklen=32, maxmem=128 * 1024**2), digest)

    def test_admin_passwd_removes_partially_written_file(self):
        write = os.write
        with patch.object(admin.getpass, "getpass", side_effect=[PASSWORD, PASSWORD]), \
                patch.object(admin.os, "write", side_effect=lambda fd, data: write(fd, data[:4])):
            self.assertEqual(self.run_cli("admin-passwd", "--out", str(self.hash_file)),
                             (2, "", "ConfigError: admin-passwd: cannot write password hash file\n"))
        self.assertFalse(self.hash_file.exists())

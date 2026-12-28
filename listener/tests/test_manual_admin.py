"""Unit and HTTP tests for Owner-created Admin tickets, IPC routing and read-only projections."""

import asyncio
import json
import os
import sqlite3
import tempfile
import unittest
import uuid
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tests import test_admin_service as service
from tg_triage import (
    admin,
    admin_people as people,
    admin_sources,
    gd2_intake,
    manual_commands,
    manual_handoff,
    manual_tickets as tickets,
    microbig_models,
    project_ipc,
    project_router,
)
from tg_triage.delivery_profiles import MICROBIG
from tg_triage.github_issues import GitHubNotSent
from tg_triage.projects import ProjectError

GEN = tickets.GEN
RID = tickets.RID
REPO = tickets.REPO
GROUP = tickets.GROUP
ACTOR = tickets.ACTOR
LOGIN = "PersonalProjectJob"
PASSWORD = "Mật khẩu đủ dài 2026"


def _payload(**overrides):
    base = dict(
        project_id=MICROBIG,
        generation=GEN,
        request_id=str(uuid.uuid4()),
        title="Nút tìm kiếm bị che",
        details="Trên điện thoại nút tìm kiếm bị che bởi thanh dưới.",
        kind="bug",
        status="mine",
    )
    base.update(overrides)
    return base


def _github_issue(data, number=120, issue_id=555001, *, state="open", body=None, labels=None, user_id=ACTOR):
    issue = tickets.issue_for(data)
    return dict(
        number=number,
        id=issue_id,
        title=data["title"],
        state=state,
        body=issue.body if body is None else body,
        html_url=f"{tickets.WEB}/issues/{number}",
        repository_url=tickets.API,
        user=dict(id=user_id, login=LOGIN),
        labels=[dict(name=n) for n in (issue.labels if labels is None else labels)],
    )


class _FakeGitHub:
    def __init__(self, *, login=LOGIN, actor_id=ACTOR, repo_id=RID):
        self.login = login
        self.actor_id = actor_id
        self.repo_id = repo_id
        self.issues = {}
        self.next_number = 120
        self.create_calls = 0
        self.create_error = None
        self.get_paths = []
        self.store_on_error = None

    def create_issue(self, issue):
        self.create_calls += 1
        number = self.next_number
        self.next_number += 1
        if self.create_error is not None:
            if self.store_on_error is not None:
                self.issues[number] = self.store_on_error(number, issue)
            err = self.create_error
            self.create_error = None
            raise err
        self.issues[number] = dict(
            number=number,
            id=555000 + number,
            title=issue.title,
            state="open",
            body=issue.body,
            html_url=f"{tickets.WEB}/issues/{number}",
            repository_url=tickets.API,
            user=dict(id=self.actor_id, login=self.login),
            labels=[dict(name=name) for name in issue.labels],
        )
        return number, f"{tickets.WEB}/issues/{number}"

    def _readback_get(self, path, *, viewer=False):
        self.get_paths.append(("viewer" if viewer else path))
        if viewer:
            return dict(id=self.actor_id, login=self.login), ""
        if path == "":
            return dict(id=self.repo_id, full_name=REPO, has_issues=True, archived=False, disabled=False), ""
        if path.startswith("issues?state=all&"):
            expected = f"creator={self.login}&"
            if expected not in path:
                return [], ""
            return list(self.issues.values()), ""
        if path.startswith("issues/"):
            num = int(path.split("/")[1])
            return self.issues[num], ""
        raise AssertionError(f"unexpected GET {path}")


class ValidationTests(unittest.TestCase):
    def test_validate_rejects_extra_fields_and_bad_values(self):
        good = _payload()
        self.assertEqual(tickets.validate(good)["title"], good["title"])
        for bad in (
            dict(good, repo="other/repo"),
            dict(good, labels=["triage"]),
            dict(good, actor=LOGIN),
            dict(good, approve=True),
            dict(good, project_id="999"),
            dict(good, generation="0" * 32),
            dict(good, request_id="not-a-uuid"),
            dict(good, title="   "),
            dict(good, title="dòng 1\ndòng 2"),
            dict(good, title="x\x00y"),
            dict(good, title="<!-- admin:x -->"),
            dict(good, title="x" * 151),
            dict(good, details="   "),
            dict(good, details="x" * 4001),
            dict(good, kind="other"),
            dict(good, status="work"),
            dict(good, details="token ghp_" + "A" * 36),
        ):
            with self.subTest(bad=bad), self.assertRaises(ProjectError):
                tickets.validate(bad)
        confirm = dict(project_id=MICROBIG, generation=GEN, revision="a" * 64)
        self.assertEqual(tickets.validate(confirm, confirm=True), confirm)
        for bad in (
            dict(confirm, extra="x"),
            dict(confirm, revision="short"),
            dict(confirm, revision="Z" * 64),
            dict(confirm, project_id="1"),
        ):
            with self.subTest(bad=bad), self.assertRaises(ProjectError):
                tickets.validate(bad, confirm=True)

    def test_primary_and_check_issue_reject_malformed_markers(self):
        start, end = "<!-- gd2-native-result:start -->", "<!-- gd2-native-result:end -->"
        base = "<!-- admin:ab000000-0000-4000-8000-000000000001 -->\n\nBody"
        self.assertEqual(tickets.primary(base), base)
        self.assertEqual(tickets.primary(f"{base}\n\n{start}\nR\n{end}"), base)
        for bad in (f"{base}\n{start}", f"{base}\n{end}", f"{base}\n{start}\n{end}\ntrail", f"{base}\n{start}\n{start}\n{end}"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                tickets.primary(bad)
        data = _payload(status="confirm")
        row = tickets.source(data, 120, 555120, "2026-12-28T03:00:00+00:00", "confirm")
        issue = _github_issue(data, number=120, issue_id=555120)
        self.assertTrue(tickets.check_issue(row, issue))
        self.assertFalse(tickets.check_issue(row, dict(issue, body=issue["body"] + f"\n{start}")))
        self.assertFalse(tickets.check_issue(row, dict(issue, labels=[dict(name="bug"), dict(name="triage"), dict(name="source:telegram")])))


class CommandTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.db_dir = self.root / "projects" / GEN
        self.db_dir.mkdir(parents=True, mode=0o700)
        self.db_path = self.db_dir / "triage.sqlite3"
        with closing(sqlite3.connect(self.db_path)) as db:
            db.executescript("""
                CREATE TABLE followup_roots(root_key,chat_id,source_message_id,group_key,case_key,issue_number);
            """)
        self.reports = self.root / "reports"
        self.decisions = self.reports / "decisions"
        self.reports.mkdir(mode=0o700)
        self.decisions.mkdir(mode=0o700)
        self.home = self.root / "gd2"
        self.project_home = self.home / "projects" / MICROBIG
        for folder in (self.home, self.home / "projects", self.project_home):
            folder.mkdir(mode=0o700)
        self.write_private(self.reports / "start.json", dict(repo=RID, group=GROUP, generation=GEN, floor=33))
        self.write_private(self.decisions / microbig_models.SWITCHES, {"off": {}})
        self.enterContext(patch.dict(os.environ, TG_GD2_FOLDER_SINCE="1"))
        self.enterContext(patch.object(gd2_intake, "_HOME", self.home))
        self.enterContext(patch.object(manual_commands, "REPORTS", self.reports))
        self.worker_task = SimpleNamespace(done=lambda: False)
        self.stop_event = SimpleNamespace(is_set=lambda: False)
        self.config = SimpleNamespace(mode="live", gh_repo=REPO, gh_token="ghp_test", db_path=str(self.db_path))
        self.worker = SimpleNamespace(task=self.worker_task, stop=self.stop_event, config=self.config)
        self.route = dict(id=RID, mode="live", generation=GEN, repo=REPO, groups=[GROUP], token="ghp_test")
        self.registry = SimpleNamespace(state={"projects": [self.route]}, path=self.root / "project-routes.json")
        self.router = SimpleNamespace(registry=self.registry, workers={RID: self.worker})
        self.github = _FakeGitHub()
        self.enterContext(patch.object(manual_commands, "ProjectGitHub", side_effect=lambda *a, **k: self.github))
        self.enterContext(patch.object(manual_commands, "repository_id", side_effect=lambda gh: gh.repo_id))

    def write_private(self, path, data):
        path.write_text(json.dumps(data), encoding="utf-8")
        if os.name == "posix":
            path.chmod(0o600)

    def db_rows(self):
        with closing(sqlite3.connect(self.db_path)) as db:
            db.row_factory = sqlite3.Row
            return [dict(r) for r in db.execute("SELECT * FROM admin_tickets ORDER BY request_id")]

    def test_capability_checks_route_worker_and_gd2_switch(self):
        self.assertEqual(manual_commands.command(self.router, "manual-capability", {}), {"generation": GEN})
        self.route["mode"] = "paused"
        with self.assertRaisesRegex(ProjectError, "unavailable"):
            manual_commands.command(self.router, "manual-capability", {})
        self.route["mode"] = "live"
        self.worker_task.done = lambda: True
        with self.assertRaisesRegex(ProjectError, "unavailable"):
            manual_commands.command(self.router, "manual-capability", {})
        self.worker_task.done = lambda: False
        self.route["generation"] = "1" * 32
        with self.assertRaisesRegex(ProjectError, "unavailable"):
            manual_commands.command(self.router, "manual-capability", {})
        self.route["generation"] = GEN
        self.write_private(self.decisions / microbig_models.SWITCHES, {"off": {MICROBIG: ["gd2"]}})
        with self.assertRaisesRegex(ProjectError, "unavailable"):
            manual_commands.command(self.router, "manual-capability", {})

    def test_create_mine_then_confirm_idempotent_and_enqueue_once(self):
        data = _payload(status="mine")
        with patch.object(manual_handoff, "enqueue") as enqueue:
            created = manual_commands.command(self.router, "create-ticket", data)
            self.assertEqual(created, {"project_id": MICROBIG, "number": 120, "status": "mine"})
            enqueue.assert_not_called()
            row, = self.db_rows()
            self.assertEqual((row["number"], row["status"], row["enqueued"]), (120, "mine", 0))
            rev = row["revision"]
            confirm = dict(number=120, project_id=MICROBIG, generation=GEN, revision=rev)
            self.assertEqual(manual_commands.command(self.router, "confirm-analysis", confirm),
                             {"project_id": MICROBIG, "number": 120, "status": "confirm"})
            self.assertEqual(enqueue.call_count, 1)
            row, = self.db_rows()
            self.assertEqual((row["status"], row["enqueued"]), ("confirm", 1))
            # Repeating the same confirmation stays idempotent and does not enqueue again.
            self.assertEqual(manual_commands.command(self.router, "confirm-analysis", confirm),
                             {"project_id": MICROBIG, "number": 120, "status": "confirm"})
            self.assertEqual(enqueue.call_count, 1)
            # Wrong revision rejected.
            with self.assertRaisesRegex(ProjectError, "conflict"):
                manual_commands.command(self.router, "confirm-analysis", dict(confirm, revision="0" * 64))

    def test_create_confirm_and_drain_recovery(self):
        data = _payload(status="confirm")
        with patch.object(manual_handoff, "enqueue", side_effect=OSError("disk")) as enqueue:
            with self.assertRaises(OSError):
                manual_commands.command(self.router, "create-ticket", data)
            self.assertEqual(enqueue.call_count, 1)
        row, = self.db_rows()
        self.assertEqual((row["status"], row["enqueued"]), ("confirm", 0))
        with patch.object(manual_handoff, "enqueue") as enqueue:
            manual_commands.drain(self.config)
            enqueue.assert_called_once()
        row, = self.db_rows()
        self.assertEqual(row["enqueued"], 1)

    def test_retry_reconciles_by_viewer_login_and_conflict_on_changed_payload(self):
        self.github.login = "custom-bot-user"
        data = _payload(status="mine")

        def store_issue(number, issue):
            return dict(
                number=number,
                id=555000 + number,
                title=issue.title,
                state="open",
                body=issue.body,
                html_url=f"{tickets.WEB}/issues/{number}",
                repository_url=tickets.API,
                user=dict(id=ACTOR, login=self.github.login),
                labels=[dict(name=n) for n in issue.labels],
            )

        self.github.create_error = TimeoutError("lost response")
        self.github.store_on_error = store_issue
        with self.assertRaisesRegex(ProjectError, "ambiguous"):
            manual_commands.command(self.router, "create-ticket", data)
        self.assertEqual(self.github.create_calls, 1)
        self.assertIsNone(self.db_rows()[0]["number"])
        # Reusing the same request_id with changed content fails with conflict.
        with self.assertRaisesRegex(ProjectError, "conflict"):
            manual_commands.command(self.router, "create-ticket", dict(data, title="Khác nội dung"))
        # Retrying with identical payload reconciles using creator=<viewer login>.
        result = manual_commands.command(self.router, "create-ticket", data)
        self.assertEqual(result, {"project_id": MICROBIG, "number": 120, "status": "mine"})
        self.assertEqual(self.github.create_calls, 1)
        self.assertTrue(any("creator=custom-bot-user&" in path for path in self.github.get_paths))

    def test_not_sent_deletes_intent_and_bad_viewer_or_edited_issue_rejected(self):
        data = _payload(status="mine")
        self.github.create_error = GitHubNotSent("preflight")
        with self.assertRaisesRegex(ProjectError, "github"):
            manual_commands.command(self.router, "create-ticket", data)
        self.assertEqual(self.db_rows(), [])
        self.github.login = "bad login!"
        with self.assertRaisesRegex(ProjectError, "forbidden"):
            manual_commands.command(self.router, "create-ticket", data)
        self.github.login = LOGIN
        created = manual_commands.command(self.router, "create-ticket", data)
        num = created["number"]
        row, = self.db_rows()
        # Edited issue blocks confirmation.
        self.github.issues[num]["body"] = "tampered"
        with self.assertRaisesRegex(ProjectError, "conflict"):
            manual_commands.command(self.router, "confirm-analysis",
                                    dict(number=num, project_id=MICROBIG, generation=GEN, revision=row["revision"]))
        # Restoring body but closing issue also blocks confirmation.
        self.github.issues[num] = _github_issue(data, number=num, issue_id=row["issue_id"], state="closed")
        with self.assertRaisesRegex(ProjectError, "conflict"):
            manual_commands.command(self.router, "confirm-analysis",
                                    dict(number=num, project_id=MICROBIG, generation=GEN, revision=row["revision"]))
        # Disabling GĐ2 blocks confirmation even when issue is open.
        self.github.issues[num] = _github_issue(data, number=num, issue_id=row["issue_id"], state="open")
        self.write_private(self.decisions / microbig_models.SWITCHES, {"off": {MICROBIG: ["gd2"]}})
        with self.assertRaisesRegex(ProjectError, "unavailable"):
            manual_commands.command(self.router, "confirm-analysis",
                                    dict(number=num, project_id=MICROBIG, generation=GEN, revision=row["revision"]))

    def test_router_dispatches_ticket_operations_and_generic_proxy_excludes_them(self):
        self.assertTrue(project_ipc.TICKET_OPERATIONS.isdisjoint(project_ipc.OPERATIONS))
        router = SimpleNamespace(lock=asyncio.Lock(), closing=False, registry=SimpleNamespace(broken=False))
        with patch.object(manual_commands, "command", return_value={"generation": GEN}) as cmd:
            result = asyncio.run(project_router.ProjectRouter.command(router, "manual-capability", {}))
            self.assertEqual(result, {"generation": GEN})
            cmd.assert_called_once_with(router, "manual-capability", {})

            # manual-capability must remain responsive while self.lock is held by a slow GitHub command.
            async def capability_while_locked():
                async with router.lock:
                    return await project_router.ProjectRouter.command(router, "manual-capability", {})
            self.assertEqual(asyncio.run(capability_while_locked()), {"generation": GEN})

            # Non-capability ticket operations still wait on / reject when self.lock is busy.
            async def create_while_locked():
                async with router.lock:
                    return await project_router.ProjectRouter.command(router, "create-ticket", {})
            with self.assertRaisesRegex(ProjectError, "busy"):
                asyncio.run(create_while_locked())

    def test_drain_isolates_failing_row_and_keeps_processing_later_rows(self):
        first = _payload(status="confirm", title="Lỗi 1")
        second = _payload(status="confirm", title="Lỗi 2")
        with patch.object(manual_handoff, "enqueue") as enqueue:
            enqueue.side_effect = [OSError("bad 1"), None]
            with self.assertRaises(OSError):
                manual_commands.command(self.router, "create-ticket", first)
            manual_commands.command(self.router, "create-ticket", second)
        with closing(sqlite3.connect(self.db_path)) as db, db:
            db.execute("UPDATE admin_tickets SET enqueued=0")
        seen = []
        def flaky(row):
            seen.append(row["number"])
            if len(seen) == 1:
                raise OSError("tampered")
        with patch.object(manual_handoff, "enqueue", side_effect=flaky):
            manual_commands.drain(self.config)
        self.assertEqual(len(seen), 2)
        rows = {r["number"]: r["enqueued"] for r in self.db_rows()}
        self.assertEqual(rows[seen[0]], 0)
        self.assertEqual(rows[seen[1]], 1)
        # Disabling GĐ2 propagates ProjectError("unavailable").
        self.write_private(self.decisions / microbig_models.SWITCHES, {"off": {MICROBIG: ["gd2"]}})
        with self.assertRaisesRegex(ProjectError, "unavailable"):
            manual_commands.drain(self.config)


class AdminHttpTests(unittest.TestCase):
    def setUp(self):
        self.http = service.AdminServiceTests("run")
        self.http.setUp()
        self.addCleanup(self.http.doCleanups)
        self.root = self.http.root
        self.origin = "http://127.0.0.1:" + str(self.http.server.server_port)
        self.owner = self.http.cookie()
        self.reports = self.root / "reports"
        self.decisions = self.reports / "decisions"
        self.progress_dir = self.reports / "progress" / "gd2"
        self.progress_dir.mkdir(parents=True, mode=0o700)
        self.decisions.mkdir(mode=0o700)
        self.enterContext(patch.object(admin, "_REPORTS", self.reports))
        self.write_private(self.reports / "start.json", dict(repo=RID, group=GROUP, generation=GEN, floor=33))
        self.write_private(self.decisions / microbig_models.SWITCHES, {"off": {}})
        self.project_db_dir = self.root / "projects" / GEN
        self.project_db_dir.mkdir(parents=True, mode=0o700)
        self.project_db = self.project_db_dir / "triage.sqlite3"
        with closing(sqlite3.connect(self.project_db)) as db:
            db.executescript(service.BASE_SCHEMA + """
                ALTER TABLE messages ADD COLUMN title TEXT;
                ALTER TABLE messages ADD COLUMN has_image INTEGER DEFAULT 0;
                ALTER TABLE messages ADD COLUMN issue_number INTEGER;
                ALTER TABLE messages ADD COLUMN processed_at TEXT;
                CREATE TABLE followup_roots(root_key,chat_id,source_message_id,group_key,case_key,issue_number);
            """ + manual_commands._SCHEMA)
        route = dict(id=RID, repo=REPO, token="t" * 20, name="Microbig", groups=[GROUP],
                     titles={str(GROUP): "Microbig DEV"}, mode="live", ops_chat_id=None, since=1, generation=GEN)
        (self.root / "project-routes.json").write_text(json.dumps(dict(
            version=1, revision="a" * 32, legacy=[service.CHAT], projects=[route])))
        self.socket_patch = self.enterContext(patch.object(project_ipc, "socket_path"))
        self.socket_patch.return_value.is_socket.return_value = True
        self.ipc_mock = self.enterContext(
            patch.object(project_ipc, "request", return_value={"generation": GEN}))
        # Create a reviewer account granted Microbig.
        invite = self.http.server.accounts.change(
            "invite", dict(name="Lan", role="reviewer", projects=[MICROBIG], merge=[]), {MICROBIG})
        self.http.server.accounts.consume(invite["token"], admin._encode_password_hash(PASSWORD).decode())
        code, headers, _ = self.http.request("/api/login", method="POST", body=dict(name="Lan", password=PASSWORD))
        self.assertEqual(code, 204)
        self.reviewer = headers["Set-Cookie"].split(";")[0]

    def write_private(self, path, data):
        path.write_text(json.dumps(data), encoding="utf-8")
        if os.name == "posix":
            path.chmod(0o600)

    def insert_manual(self, number, *, status="mine", title="Lỗi tìm kiếm", details="Mô tả chi tiết",
                      created_at="2026-12-28T03:00:00+00:00"):
        data = _payload(status="mine" if status == "mine" else "confirm", title=title, details=details)
        row = tickets.source(data, number, 900000 + number, created_at, status)
        with closing(sqlite3.connect(self.project_db)) as db, db:
            db.execute("""INSERT INTO admin_tickets(request_id,payload,created_at,number,issue_id,status,revision,enqueued)
                          VALUES(?,?,?,?,?,?,?,?)""",
                       (row["request_id"], json.dumps(data), created_at, number, row["issue_id"],
                        status, row["revision"], 1 if status == "confirm" else 0))
        return row

    def get(self, path, cookie, status=200):
        code, _, raw = self.http.request(path, cookie=cookie)
        self.assertEqual(code, status, (path, raw))
        return json.loads(raw)

    def post(self, path, cookie=None, body=None, headers=None, status=200):
        hdrs = {"Origin": self.origin}
        if cookie:
            hdrs["X-CSRF-Token"] = self.get("/api/me", cookie)["csrf_token"]
        if headers:
            hdrs.update(headers)
        code, _, raw = self.http.request(path, cookie=cookie, method="POST", body=body, headers=hdrs)
        self.assertEqual(code, status, (path, raw))
        return json.loads(raw or b"{}")

    def test_post_rbac_csrf_validation_switch_and_error_mapping(self):
        payload = _payload()
        confirm = dict(project_id=MICROBIG, generation=GEN, revision="a" * 64)
        # Unauthenticated
        self.assertEqual(self.http.request("/api/agent-reports/create", method="POST", body=payload)[0], 401)
        self.assertEqual(self.http.request("/api/agent-reports/120/confirm-analysis", method="POST", body=confirm)[0], 401)
        # Reviewer with Microbig access is denied.
        self.post("/api/agent-reports/create", self.reviewer, payload, status=403)
        self.post("/api/agent-reports/120/confirm-analysis", self.reviewer, confirm, status=403)
        # Generic secrets proxy rejects ticket ops.
        self.post("/api/secrets/projects/create-ticket", self.owner, payload, status=400)
        # Bad CSRF and Origin
        self.post("/api/agent-reports/create", self.owner, payload, headers={"X-CSRF-Token": "0" * 64}, status=403)
        self.post("/api/agent-reports/create", self.owner, payload, headers={"Origin": "http://evil.test"}, status=403)
        # Invalid payload
        self.post("/api/agent-reports/create", self.owner, dict(payload, extra="bad"), status=400)
        # Disabled GĐ2 switch
        self.write_private(self.decisions / microbig_models.SWITCHES, {"off": {MICROBIG: ["gd2"]}})
        self.assertEqual(self.post("/api/agent-reports/create", self.owner, payload, status=409), {"error": "unavailable"})
        self.write_private(self.decisions / microbig_models.SWITCHES, {"off": {}})
        # Missing socket
        self.socket_patch.return_value.is_socket.return_value = False
        self.assertEqual(self.post("/api/agent-reports/create", self.owner, payload, status=503), {"error": "unavailable"})
        self.socket_patch.return_value.is_socket.return_value = True
        # ConnectionRefusedError vs mid-call OSError timeout
        self.ipc_mock.side_effect = ConnectionRefusedError()
        self.assertEqual(self.post("/api/agent-reports/create", self.owner, payload, status=503), {"error": "unavailable"})
        self.ipc_mock.side_effect = OSError("timeout")
        self.assertEqual(self.post("/api/agent-reports/create", self.owner, payload, status=503), {"error": "ambiguous"})
        # Error mapping
        for err, code in (("conflict", 409), ("unavailable", 409), ("github", 502), ("busy", 429), ("weird", 502)):
            self.ipc_mock.side_effect = None
            self.ipc_mock.return_value = {"error": err}
            expected_err = err if err != "weird" else "ambiguous"
            self.assertEqual(self.post("/api/agent-reports/create", self.owner, payload, status=code),
                             {"error": expected_err})
        # Valid create and confirm
        self.ipc_mock.return_value = {"project_id": MICROBIG, "number": 121, "status": "mine"}
        self.assertEqual(self.post("/api/agent-reports/create", self.owner, payload, status=200),
                         {"project_id": MICROBIG, "number": 121, "status": "mine"})
        self.ipc_mock.return_value = {"project_id": MICROBIG, "number": 121, "status": "confirm"}
        self.assertEqual(self.post("/api/agent-reports/121/confirm-analysis", self.owner, confirm, status=200),
                         {"project_id": MICROBIG, "number": 121, "status": "confirm"})
        # Mismatched confirm number fails as ambiguous.
        self.ipc_mock.return_value = {"project_id": MICROBIG, "number": 122, "status": "confirm"}
        self.assertEqual(self.post("/api/agent-reports/121/confirm-analysis", self.owner, confirm, status=502),
                         {"error": "ambiguous"})

    def test_get_reports_detail_progress_overview_and_helpers(self):
        mine = self.insert_manual(140, status="mine", title="Ticket chờ bạn", details="Nội dung chờ")
        queued = self.insert_manual(141, status="confirm", title="Ticket đã xác nhận", details="Nội dung chạy")
        running = self.insert_manual(142, status="confirm", title="Ticket đang chạy", details="Đang phân tích")
        closed = self.insert_manual(143, status="mine", title="Ticket đã đóng", details="Đã xong ngoài")
        self.write_private(self.progress_dir / "ticket-142.json", dict(
            issue_number=142, ticket_key="bug/ticket-142", ticket_ref=f"{REPO}#142", status="running", stage="reproduce",
            started_at=1800000000, updated_at=1800000010, usage={}, trace_steps=[]))
        self.write_private(self.reports / "issue-143.json", dict(
            number=143, state="closed", title="Ticket đã đóng", seen=1800000000,
            closure=dict(at=1800000020, reason="completed", prs=[])))
        # Owner board includes manual_create and revision on mine, never manual_details in list.
        owner_list = self.get("/api/agent-reports", self.owner)
        self.assertEqual(owner_list["manual_create"], {"generation": GEN})
        self.assertEqual(owner_list["total"], 4)
        by_num = {item["number"]: item for item in owner_list["items"]}
        self.assertEqual((by_num[140]["state"], by_num[140]["manual_status"], by_num[140]["revision"]),
                         ("manual-pending", "mine", mine["revision"]))
        self.assertNotIn("manual_details", by_num[140])
        self.assertEqual((by_num[141]["state"], by_num[141]["manual_status"]), ("waiting-gd2", "confirm"))
        self.assertNotIn("manual_status", by_num[142])
        self.assertTrue(by_num[142]["manual_source"])
        self.assertEqual((by_num[142]["gd2_state"], by_num[142]["line"]), ("running", dict(stage="gd2", running=True)))
        self.assertEqual(by_num[143]["state"], "closed")
        self.assertTrue(by_num[143]["manual_source"])
        self.assertNotIn("manual_status", by_num[143])
        # Reviewer gets neither manual_create nor revision.
        reviewer_list = self.get("/api/agent-reports", self.reviewer)
        self.assertNotIn("manual_create", reviewer_list)
        r_mine = next(item for item in reviewer_list["items"] if item["number"] == 140)
        self.assertNotIn("revision", r_mine)
        # Detail and progress routes.
        detail = self.get("/api/agent-reports/140", self.owner)
        self.assertEqual(detail["manual_details"], "Nội dung chờ")
        self.assertEqual(detail["revision"], mine["revision"])
        self.assertEqual(detail["issue_url"], mine["url"])
        self.assertEqual(detail["original"], dict(
            kind="admin", text="Nội dung chờ", received_at=mine["created_at"], has_image=False, images=[]))
        self.assertNotIn("chat_id", detail["original"])
        self.assertNotIn("message_id", detail["original"])
        prog = self.get("/api/agent-reports/142/progress", self.owner)
        self.assertEqual(prog["gd2"]["status"], "running")
        self.assertIsNone(prog["gd3"])
        self.assertEqual(self.http.request("/api/agent-reports/140/preview.png", cookie=self.owner)[0], 404)
        # Missing capability when GĐ2 is off or socket absent.
        self.write_private(self.decisions / microbig_models.SWITCHES, {"off": {MICROBIG: ["gd2"]}})
        self.assertNotIn("manual_create", self.get("/api/agent-reports", self.owner))
        self.write_private(self.decisions / microbig_models.SWITCHES, {"off": {}})
        self.socket_patch.return_value.is_socket.return_value = False
        self.assertNotIn("manual_create", self.get("/api/agent-reports", self.owner))
        # Overview includes mine ticket without manual_details or revision.
        overview = self.get("/api/overview", self.owner)
        proj = next(p for p in overview["projects"] if p["project_id"] == MICROBIG)
        ov_mine = next(r for r in proj["reports"] if r["number"] == 140)
        self.assertEqual((ov_mine["manual_source"], ov_mine["manual_status"]), (True, "mine"))
        self.assertNotIn("manual_details", ov_mine)
        self.assertNotIn("revision", ov_mine)
        # _ticket_titles and _ticket_request helpers.
        source = next(s for s in admin_sources.sources(self.http.db_path, {GEN: self.reports})[0] if s.project == RID)
        self.assertEqual(admin._ticket_titles(source, [140, 141]), {140: "Ticket chờ bạn", 141: "Ticket đã xác nhận"})
        req = admin._ticket_request(source, 140)
        self.assertEqual((req["kind"], req["text"]), ("admin", "Nội dung chờ"))
        self.assertNotIn("chat_id", req)
        self.assertNotIn("message_id", req)

        # Colliding issue numbers in followup_roots and admin_tickets are excluded from both sources.
        from tools.microbig_review import review
        self.insert_manual(145, status="confirm", title="Va chạm", details="Trùng số")
        with closing(sqlite3.connect(self.project_db)) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS cases(chat_id,case_key,status,issue_number,issue_url);
                CREATE TABLE IF NOT EXISTS groups(chat_id,group_key,case_key,issue_number,decision,github_called_at,issue_url,status);
            """)
            db.execute("ALTER TABLE messages ADD COLUMN group_key")
            db.execute("ALTER TABLE messages ADD COLUMN case_key")
            db.execute("ALTER TABLE messages ADD COLUMN github_called_at")
            db.execute("ALTER TABLE messages ADD COLUMN type")
            url = f"{tickets.WEB}/issues/145"
            db.execute("INSERT INTO followup_roots VALUES(145,?,145,145,1,145)", (GROUP,))
            db.execute("INSERT INTO messages(chat_id,message_id,received_at,sender_name,text,decision,issue_url,group_key,case_key,issue_number,github_called_at,type) VALUES(?,145,'2026-12-28','A','x','issue',?,145,1,145,1,'task')", (GROUP, url))
            db.execute("INSERT INTO cases VALUES(?,1,'done',145,?)", (GROUP, url))
            db.execute("INSERT INTO groups VALUES(?,145,1,145,'issue',1,?,'done')", (GROUP, url))
        self.assertNotIn(145, admin._manual_rows(self.project_db, 33))
        with patch.object(review, "SOURCE", self.project_db):
            self.assertNotIn(145, [row[0] for row in review.candidates(33)])

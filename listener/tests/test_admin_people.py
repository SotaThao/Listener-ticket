"""Personal accounts, project boundaries and merge/reply authority. Offline fixtures only."""
import ast
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import inspect
import json
import os
from pathlib import Path
import re
import stat
import unittest
from unittest.mock import patch

from tests import test_admin_service as http, test_delivery_agent as agent, test_nexora_admin as nx
from tests import test_nexora_delivery_worker as nx_worker
from tg_triage import admin, admin_people as people, delivery_people, delivery_worker, nexora_flow
from tg_triage import project_ipc, secret_ipc, vendor_connect
from tg_triage.delivery_profiles import MICROBIG, NEXORA

PASSWORD = "Mật khẩu dài 2026"
PROJECTS = {NEXORA, MICROBIG}


def fields(name="Lan", role="reviewer", projects=None, merge=None):
    return dict(name=name, role=role, projects=projects or [NEXORA], merge=merge or [])


def change(store, action, row, **values):
    return store.change(action, dict(id=row["id"], revision=row["revision"], **values), PROJECTS)["person"]


def create(store, **values):
    result = store.change("invite", fields(**values), PROJECTS)
    store.consume(result["token"], admin._encode_password_hash(PASSWORD).decode())
    return next(r for r in store.listing() if r["id"] == result["person"]["id"])


class Matrix(unittest.TestCase):
    def test_all_commands_and_routes_are_classified(self):
        actions = set(delivery_worker.PAYLOADS) | set(nexora_flow.COMMANDS) | set(nexora_flow.MERGES)
        actions.update(admin.DECISIONS, admin.MODEL_ACTIONS, people.ACCOUNT_ACTIONS, ("confirm_live", "order", "main-preview", "main-save"))
        self.assertEqual(actions, set.union(*people.ACTIONS.values()))
        self.assertEqual(len(actions), sum(map(len, people.ACTIONS.values())))
        # Include exact routes, dynamic families and dispatcher prefixes. Any new API literal must be reviewed.
        tree = ast.parse(inspect.getsource(admin))
        routes = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)
                  and n.value.startswith("/api/")}
        known = {"/api/" + suffix for suffix in (
            "login logout invitation password people me stream projects overview costs quota messages secrets secrets/ "
            "delivery delivery/ delivery/history delivery/commands agent-reports agent-reports/ agent-reports/order "
            "agent-reports/create agent-reports/models agent-reports/stages agent-reports/vendors "
            "prices prices/preview prices/check prices/sync-check prices/agent gd2/progress gd2/progress/ gd2/progress?board=1").split()}
        known.update({r"/api/agent-reports/([1-9][0-9]{0,9})/decision",
                      r"/api/agent-reports/([1-9][0-9]{0,9})/confirm-analysis",
                      r"/api/delivery/tickets/([1-9][0-9]{0,9})",
                      r"/api/agent-reports(?:/([1-9][0-9]{0,9})(/preview\.png|/changes\.patch|/progress|/(?:before|after|live)\.png)?)?"})
        known.add("/api/")
        self.assertEqual(routes, known)
        for path in known - {"/api/"}:
            if path.endswith("/") or "(" in path:
                continue
            self.assertTrue(any(re.fullmatch(pattern, path.split("?")[0]) for method in people.ROUTES.values()
                                for patterns in method.values() for pattern in patterns), path)
        self.assertEqual(people.route("POST", "/api/delivery/future"), "owner")
        for role in people.ROLES:
            person = dict(actor="admin-ui.abcdef012345", **fields(role=role, merge=[NEXORA]))
            for action in actions | {"future"}:
                self.assertEqual(people.allowed(person, action, NEXORA, "master"),
                                 role == "reviewer" and action in people.ACTIONS["review"], action)
                self.assertFalse(people.allowed(person, action, MICROBIG))
            self.assertEqual(people.allowed(person, "merge", NEXORA, "staging"), role == "reviewer")

    def test_systemd_private_state(self):
        path = Path(__file__).resolve().parents[2] / "systemd/tg-triage-admin.service.d/people.conf"
        self.assertIn("StateDirectory=tg-triage-people\nStateDirectoryMode=0700", path.read_text())

    def test_each_method_and_dynamic_family_has_one_explicit_right(self):
        self.assertEqual(set(admin.STATIC), {"/", "/static/app.css", "/static/app.js"})
        self.assertEqual({n for n in vars(admin._Handler) if n.startswith("do_")}, {"do_GET", "do_POST"})
        self.assertEqual(set(project_ipc.OPERATIONS), {"list", "scan", "freeze", "check", "save", "drafts", "main-preview"})
        self.assertEqual(set(secret_ipc.PROFILE_ACTIONS), {"add", "login", "check", "use", "remove"})
        self.assertEqual(set(secret_ipc._FIELDS), {"password", "status", "profile", "device", "cancel", "history",
                                                  "job_status", "set", "rollback", "check",
                                                  "prices", "price_models", "price_change", "main_project"})
        self.assertEqual(set(vendor_connect._ARGS), {"status", "connect", "remove", "answer", "cancel"})
        settings = ["people", "agent-reports/models", "agent-reports/vendors", "agent-reports/stages"]
        matrix = {
            "GET": {
                "self": ["me", "projects", "overview"],
                "read": ["agent-reports", "agent-reports/7", "delivery", "delivery/history", "delivery/tickets/7",
                         "gd2/progress", "gd2/progress/7"] + ["agent-reports/7/" + name for name in
                         ("preview.png", "before.png", "after.png", "live.png", "changes.patch", "progress")],
                "owner": settings + ["messages", "runs/7", "rounds/7", "batches/k", "costs", "prices", "prices/agent", "stream",
                                     "secrets", "secrets/history", "secrets/jobs/id", "secrets/codex-auth/device/id"],
            },
            "POST": {
                "self": ["password"],
                "public": ["login", "logout", "invitation"],
                "review": ["agent-reports/7/decision", "delivery/commands"],
                "owner": settings + ["prices", "prices/preview", "prices/check", "prices/sync-check", "prices/agent", "quota", "agent-reports/order",
                                     "agent-reports/create", "agent-reports/7/confirm-analysis",
                                     "secrets/codex-auth/profile",
                                     "secrets/codex-auth/cancel", "secrets/projects/main-save"]
                         + ["secrets/projects/" + op for op in project_ipc.OPERATIONS]
                         + ["secrets/" + key + tail for key in secret_ipc.WRITE_NAMES for tail in ("", "/rollback")]
                         + ["secrets/" + key + "/check" for key in secret_ipc.MODEL_NAMES],
            },
        }
        covered = set()
        for method, rights in matrix.items():
            for expected, paths in rights.items():
                for path in paths:
                    url = "/api/" + path
                    matches = [(right, pattern) for right, patterns in people.ROUTES[method].items()
                               for pattern in patterns if re.fullmatch(pattern, url)]
                    self.assertEqual([right for right, _ in matches], [expected], (method, url))
                    covered.add((method, *matches[0]))
                    self.assertEqual(people.route(method, url), expected)
        self.assertEqual(covered, {(method, right, p) for method, groups in people.ROUTES.items()
                                   for right, paths in groups.items() for p in paths})


class Accounts(unittest.TestCase):
    request = http.AdminServiceTests.request
    login = http.AdminServiceTests.login
    cookie = http.AdminServiceTests.cookie

    def setUp(self):
        http.AdminServiceTests.setUp(self)
        self.store = self.server.accounts
        self.owner = self.cookie()
        self.origin = "http://127.0.0.1:" + str(self.server.server_port)

    def get(self, path, cookie, status=200):
        code, _, raw = self.request(path, cookie=cookie)
        self.assertEqual(code, status, path)
        return json.loads(raw)

    def post(self, path, cookie=None, status=200, headers=None, **body):
        auth = {"Origin": self.origin}
        if cookie:
            auth["X-CSRF-Token"] = self.get("/api/me", cookie)["csrf_token"]
        code, _, raw = self.request(path, cookie=cookie, method="POST", body=body, headers={**auth, **(headers or {})})
        self.assertEqual(code, status, path)
        return json.loads(raw or b"{}")

    def personal(self, name="Lan", password=PASSWORD):
        code, headers, _ = self.request("/api/login", method="POST", body=dict(name=name, password=password))
        self.assertEqual(code, 204)
        return headers["Set-Cookie"].split(";")[0]

    def invite(self):
        return self.post("/api/people", self.owner, action="invite", confirm_password=http.PASSWORD, **fields())

    def test_invite_consume_reset_revoke_expiry_and_private_storage(self):
        r = self.invite()
        self.assertRegex(r["token"], r"^[a-f0-9]{64}$")
        self.assertNotIn(r["token"], self.store.path.read_text())
        self.assertNotIn(r["token"], str(self.get("/api/people", self.owner)))
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(self.store.root.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(self.store.path.stat().st_mode), 0o600)
        self.post("/api/invitation", token=r["token"], password="x"*11, status=400)
        self.post("/api/invitation", token=r["token"], password=PASSWORD, headers={"Origin": "http://bad"}, status=403)
        self.assertEqual(self.post("/api/invitation", token=r["token"], password=PASSWORD), {"name": "Lan"})
        self.post("/api/invitation", token=r["token"], password=PASSWORD, status=409)
        cookie = self.personal()
        row, = self.store.listing()
        self.assertEqual(row["last_login"], int(self.now))
        self.assertNotIn(PASSWORD, self.store.path.read_text())
        result = self.post("/api/people", self.owner, action="reset", id=row["id"], revision=row["revision"],
                           confirm_password=http.PASSWORD)
        self.get("/api/me", cookie, 401)
        revoked = change(self.store, "revoke", result["person"])
        self.post("/api/invitation", token=result["token"], password=PASSWORD, status=409)
        reset = self.store.change("reset", dict(id=revoked["id"], revision=revoked["revision"]), PROJECTS)
        self.now += people.TTL
        self.post("/api/invitation", token=reset["token"], password=PASSWORD, status=409)

    def test_bad_names_role_and_confirmation(self):
        for name in ("<img src=x>", "\u202eabc", " Lan", "Owner", "Chủ", "\x00", "a\nb", "x"*61, "Ｌａｎ"):
            self.assertFalse(people.valid_name(name))
        for attrs in (fields(role="owner"), fields(role="viewer", merge=[NEXORA]), fields(merge=[MICROBIG])):
            self.post("/api/people", self.owner, action="invite", confirm_password=http.PASSWORD, status=400, **attrs)
        self.post("/api/people", self.owner, action="invite", confirm_password="wrong", status=401, **fields())
        self.post("/api/people", self.owner, headers={"X-CSRF-Token":"0"*64}, action="invite", status=403)
        self.assertEqual(self.store.listing(), [])

    def test_live_grants_viewer_posting_scope_errors_and_removed_sessions(self):
        row = create(self.store, role="viewer")
        cookie = self.personal()
        self.assertEqual(self.get("/api/me", cookie)["role"], "viewer")
        for path in ("secrets", "costs", "messages?limit=1", "batches/k", "runs/1", "rounds/1", "stream", "people", "secrets/history",
                     "agent-reports/stages", "agent-reports/vendors", "agent-reports/models", "future"):
            self.get("/api/" + path, cookie, 403)
        for path in ("agent-reports/12/decision", "agent-reports/order", "agent-reports/create",
                     "agent-reports/12/confirm-analysis", "delivery/commands", "people", "quota"):
            self.post("/api/" + path, cookie, 403, action="approve")
        for path in ("agent-reports", "agent-reports/12", "agent-reports/12/live.png", "agent-reports/12/before.png",
                     "agent-reports/12/preview.png", "agent-reports/12/progress", "agent-reports/12/changes.patch",
                     "delivery", "delivery/history", "delivery/tickets/12", "gd2/progress/12"):
            self.assertEqual(self.get("/api/" + path + "?project=" + MICROBIG, cookie, 404), {"error":"not_found"})
        row = change(self.store, "edit", row, **fields(projects=[MICROBIG]))
        self.assertEqual(self.get("/api/me", cookie)["role"], "reviewer")
        for path in ("messages?project=" + MICROBIG, "batches/k", "runs/1", "rounds/1", "stream"):
            self.get("/api/" + path, cookie, 403)
        self.assertEqual(self.get("/api/gd2/progress?board=1", cookie)["total"], 0)
        self.assertEqual(self.get("/api/projects", cookie)["projects"], [])
        self.post("/api/agent-reports/12/decision", cookie, 404, project=NEXORA, action="approve")
        self.post("/api/delivery/commands", cookie, 404, project=NEXORA, action="merge")
        self.post("/api/agent-reports/order", cookie, 403, order=[12])
        self.post("/api/agent-reports/create", cookie, 403, project_id=MICROBIG)
        self.post("/api/agent-reports/12/confirm-analysis", cookie, 403, project_id=MICROBIG)
        sample = {"manual_create": {"generation": "x"}}
        people.present(sample, dict(actor="admin-ui.abcdef012345", role="reviewer"), {})
        self.assertNotIn("manual_create", sample)
        for action in people.ACTIONS["owner"] | {"merge", "future"}:
            self.post("/api/delivery/commands", cookie, 403, action=action, ticket=12, payload={"tickets":[12,13]})
        row = change(self.store, "edit", row, **fields(projects=[NEXORA], merge=[NEXORA]))
        self.post("/api/delivery/commands", cookie, 403, action="merge", project=NEXORA, payload={"target":"master"})
        self.post("/api/delivery/commands", cookie, 403, action="confirm_live", project=NEXORA, payload={"env":"master"})
        change(self.store, "remove", row)
        self.get("/api/me", cookie, 401)
        history = [dict(actor=people.PREFIX + row["id"]), dict(actor=people.OWNER), dict(actor="admin-ui.abcdef012345")]
        people.present(history, {"actor":people.OWNER}, self.store.names())
        self.assertEqual([x["actor_name"] for x in history], ["Lan", "Chủ", "Chủ (phiên cũ)"])

    def test_password_change_block_and_broken_store(self):
        row = create(self.store)
        old, other = self.personal(), self.personal()
        self.post("/api/password", old, 401, confirm_password=http.PASSWORD, password="x"*12)
        self.post("/api/password", old, 204, confirm_password=PASSWORD, password="x"*12)
        for cookie in (old, other):
            self.get("/api/me", cookie, 401)
        cookie = self.personal(password="x"*12)
        change(self.store, "block", self.store.listing()[0])
        self.get("/api/me", cookie, 401)
        create(self.store, name="Mai")
        cookie = self.personal("Mai")
        self.store.path.write_text('{"schema":1}')
        self.get("/api/me", cookie, 401)
        self.get("/api/people", self.owner, 503)
        self.get("/api/me", self.cookie())
        self.post("/api/login", name="Mai", password=PASSWORD, status=401)
        self.store.path.unlink()
        self.get("/api/me", self.cookie())
        self.post("/api/login", name="Mai", password=PASSWORD, status=401)

    def test_owner_may_type_the_reserved_name(self):
        for name in ("owner", " Owner "):
            self.post("/api/login", name=name, password=PASSWORD, status=401)
            self.post("/api/login", name=name, password=http.PASSWORD, status=204)
        sid = self.server.sessions.login(http.PASSWORD.encode(), "x", "OWNER")[0]
        self.assertEqual(self.server.sessions.person(sid)["actor"], people.OWNER)
        with self.assertRaises(ValueError):
            create(self.store, name="Owner")

    def test_wrong_and_unknown_share_cost_and_lock_but_owner_is_independent(self):
        create(self.store)
        with patch.object(admin, "_scrypt", wraps=admin._scrypt) as derive:
            for name in ("Lan", "Unknown"):
                self.assertEqual(self.post("/api/login", name=name, password="bad", status=401), {"error":"invalid"})
            self.assertEqual([c.args[2:] for c in derive.call_args_list], [(65536, 8, 1)] * 2)
        for status in (401, 401, 429):
            self.post("/api/login", name="Lan", password="bad", status=status)
        self.cookie()

    def test_owner_rotates_server_password_only_and_all_old_sessions_end(self):
        other = self.cookie()
        def rotate(op, args):
            self.assertEqual(op, "password")
            self.assertEqual(args["old"], http.PASSWORD)
            self.hash_path.write_bytes(admin._encode_password_hash(args["new"]))
            return {"changed": True}
        self.server.secret_client = rotate
        self.post("/api/password", self.owner, 401, confirm_password="bad", password=PASSWORD)
        self.post("/api/password", self.owner, 204, confirm_password=http.PASSWORD, password=PASSWORD)
        for old in (other, self.owner):
            self.get("/api/me", old, 401)
        self.assertEqual(self.login()[0], 401)
        self.assertEqual(self.login(PASSWORD)[0], 204)
        self.assertFalse(self.store.path.exists())

    def test_two_concurrent_consumers_and_writers(self):
        token = self.invite()["token"]
        encoded = admin._encode_password_hash(PASSWORD).decode()
        def race(fn):
            def run(_):
                try:
                    fn()
                    return True
                except people.Conflict:
                    return False
            with ThreadPoolExecutor(2) as pool:
                self.assertEqual(sum(pool.map(run, range(2))), 1)
        race(lambda: self.store.consume(token, encoded))
        row, = self.store.listing()
        race(lambda: change(self.store, "block", row))


class Projects(unittest.TestCase):
    """Two real stores both own #101. No project can borrow the other project's address."""
    request = nx.Projects.request
    session = nx.Projects.session
    serve = nx.Projects.serve
    post = nx.Projects.post
    get = nx.Projects.get
    save = nx.Projects.save
    change = nx.Projects.change
    publish = nx.Projects.publish
    install = nx.Projects.install
    body = nx.Projects.body

    def setUp(self):
        nx.Projects.setUp(self)
        self.install()
        self.env.report(101, state="new", title="Other project")
        self.owner = self.headers
        self.store = self.server.accounts
        self.server.nexora.accounts = self.store
        self.row = create(self.store)
        self.actor = people.PREFIX + self.row["id"]
        code, headers, _ = self.request("/api/login", method="POST", body=dict(name="Lan", password=PASSWORD))
        self.assertEqual(code, 204)
        self.headers = {"Origin": self.owner["Origin"], "Cookie": headers["Set-Cookie"].split(";")[0]}
        self.headers["X-CSRF-Token"] = self.get("/api/me")["csrf_token"]

    def test_overview_scopes_readers_and_filters_each_ticket_before_returning_it(self):
        path = "/api/overview"
        self.assertEqual(self.request(path)[0], 401)
        self.overview["tickets"][0].update(state="merge_wait", actions=["merge"], message="PRIVATE")
        self.ticket["prs"][0].update(message="PRIVATE", proofs={"run": {"id": 15, "token": "PRIVATE"}})
        self.ticket["live"] = {"master": {"verdict": "failed", "note": "PRIVATE"}}
        self.publish()
        with patch.object(admin._Handler, "_call_secret_helper", side_effect=AssertionError("owner only")), \
                patch.object(admin, "_overview_usage", side_effect=AssertionError("owner only")):
            for role in ("reviewer", "viewer"):
                if role == "viewer":
                    self.row = change(self.store, "edit", self.row, **fields(role=role))
                data = self.get(path)
                self.assertEqual(set(data), {"server_time", "projects", "missing"})
                self.assertEqual([r["project_id"] for r in data["projects"]], [NEXORA])
                self.assertNotIn("PRIVATE", str(data))
                self.assertNotIn("Other project", str(data))
                self.assertNotIn(MICROBIG, str(data))
                project = data["projects"][0]
                self.assertEqual(project["reports"][0]["number"], 101)
                ticket = project["delivery"]["overview"]["tickets"][0]
                self.assertEqual(ticket["actions"], [])
                self.assertEqual(ticket["live"], {"master": {"verdict": "failed"}})
                self.assertEqual(ticket["prs"][0]["proofs"]["run"], {"id": 15})
                self.assertNotIn("merge", ticket["prs"][0]["actions"])
                if role == "viewer":
                    self.assertFalse(project["reports"][0].get("actions"))
                for suffix in ("?project="+MICROBIG, "?project=unlisted", "?project=legacy&project=legacy", "?role=owner"):
                    self.get(path + suffix, 404)
        self.headers = self.owner
        with patch.object(admin, "_overview_progress", side_effect=OSError("PRIVATE")):
            data = self.get(path + "?project=legacy")
        self.assertIn("progress:legacy", data["missing"])
        self.assertIsNone(data["projects"][0]["progress"])
        self.assertEqual(data["projects"][0]["reports"][0]["number"], 101)
        self.assertNotIn("PRIVATE", str(data))
        self.assertNotIn("csrf_token", str(data))
        self.assertIn("costs", data)

    def test_colliding_issue_numbers_foreign_urls_board_counts_and_order(self):
        self.assertEqual(self.get(self.detail + "?project=legacy")["title"], "Bộ lọc")
        self.assertEqual(self.get(self.api + "?project=legacy")["total"], 1)
        for path in (self.api, self.detail, self.detail+"?project="+MICROBIG, self.detail+"/preview.png",
                     self.detail+"/changes.patch", self.detail+"/progress", "/api/delivery/tickets/101",
                     self.detail+"?project=legacy&project="+MICROBIG, self.detail+"?project=%31"+MICROBIG[1:]):
            self.assertEqual(self.get(path, 404), self.get(self.api + "/999?project=legacy", 404))
        board = self.get("/api/gd2/progress?board=1")
        self.assertNotIn(MICROBIG, str(board))
        self.assertNotIn("Other project", str(board))
        self.assertTrue(all(p["project_id"] == NEXORA for p in self.get("/api/projects")["projects"]))
        self.change(self.api + "/order", 403, order=[101], seen=[])
        self.change(self.detail + "/decision", 404, action="approve", project=MICROBIG, confirm_password=PASSWORD)
        self.assertFalse(list(self.decisions.iterdir()))
        row = change(self.store, "edit", self.row, **fields(projects=[MICROBIG]))
        self.assertEqual(self.get(self.detail)["title"], "Other project")
        self.get(self.detail+"?project=legacy", 404)
        self.get("/api/delivery/tickets/101?project=legacy", 404)
        self.assertNotIn("Bộ lọc", str(self.get("/api/gd2/progress?board=1")))
        change(self.store, "block", row)
        self.get(self.detail, 401)

    def test_original_is_only_read_for_the_current_project_on_all_detail_routes(self):
        paths = (self.detail, "/api/delivery/tickets/101", "/api/gd2/progress/101")
        self.env.gd1_ticket(101, text="Nexora only")
        db = self.env.listener.connection
        url = f"https://github.com/{self.nx.repository('be').name}/issues/101"
        db.execute("UPDATE messages SET issue_url=? WHERE issue_number=101", (url,))
        db.commit()
        with patch.object(admin, "_agent_progress_index", return_value={101: {"number": 101}}), \
                patch.object(admin, "_ticket_request", wraps=admin._ticket_request) as read:
            for path in paths:
                with self.subTest(path=path):
                    self.assertEqual(self.get(path + "?project=" + MICROBIG, 404), {"error": "not_found"})
                    read.assert_not_called()
                    self.assertEqual(self.get(path + "?project=legacy")["original"]["text"], "Nexora only")
                    read.assert_called_once()
                    source, number = read.call_args.args
                    self.assertEqual((source.identity()["project_id"], number), (NEXORA, 101))
                    read.reset_mock()
            change(self.store, "edit", self.row, **fields(projects=[MICROBIG]))
            for path in paths:
                self.assertEqual(self.get(path + "?project=legacy", 404), {"error": "not_found"})
            read.assert_not_called()

    def test_ticket_writes_recheck_project_grants_after_the_body_arrives(self):
        read_body = admin._Handler._read_secret_body
        row = self.row

        def revoke(handler, limit):
            nonlocal row
            body = read_body(handler, limit)
            row = change(self.store, "edit", row, **fields(projects=[MICROBIG]))
            return body

        revision = self.get(self.detail + "?project=legacy")["revision"]
        with patch.object(admin._Handler, "_read_secret_body", revoke):
            self.change(self.detail + "/decision", 404, action="approve", revision=revision)
            row = change(self.store, "edit", row, **fields(merge=[NEXORA]))
            self.assertEqual(self.post(self.body("merge", target="staging"), self.headers)[0], 404)
        self.assertFalse(list(self.decisions.iterdir()))
        self.assertFalse(list(self.paths.commands.iterdir()))

    def test_decision_and_execute_command_keep_the_name_after_removal(self):
        self.ticket.update(state="tracking", actions=["execute"], prs=[])
        self.publish()
        item = self.get(self.detail+"?project=legacy")
        self.assertNotIn("models", item)
        result = self.change(self.detail+"/decision", 202, action="approve", revision=item["revision"],
                             delivery=True)
        self.assertTrue(result["delivery"])
        command, = self.paths.commands.iterdir()
        self.assertEqual(json.loads(command.read_bytes())["actor"], self.actor)
        self.save("issue-101.json", dict(self.report, state="executing",
                                         decision=dict(action="approve", revision=item["revision"])))
        change(self.store, "remove", self.row)
        self.headers = self.owner
        detail = self.get(self.detail+"?project=legacy")
        self.assertEqual(detail["decision_actor_name"], "Lan")
        event, = detail["decision_history"]
        self.assertEqual((event["actor_name"], event["action"]), ("Lan", "approve"))
        self.assertNotIn("note", event)

    def test_project_progress_filters_a_conflicting_url_before_counting(self):
        change(self.store, "edit", self.row, **fields(projects=[MICROBIG]))
        source = admin.admin_sources.Source(project=int(MICROBIG), name="Shop", repo=admin._REPORT_REPO,
                                            agents=self.env.review)
        self.enterContext(patch.object(admin._Handler, "_sources", return_value=([admin.MAIN, source], True)))
        folder = self.env.review / "progress" / "gd2"
        folder.mkdir(parents=True, exist_ok=True)
        for n, repo in ((101, admin._REPORT_REPO), (102, self.nx.repository("be").name)):
            self.env.write(folder / f"ticket-{n}.json", dict(issue_number=n, ticket_ref=f"#{n}",
                           ticket_url=f"https://github.com/{repo}/issues/101", status="running",
                           last_detail="private" if n == 102 else "visible", model="private-model"))
        for query in ("", "?board=1", "?project=all", "?project="+MICROBIG):
            result = self.get("/api/gd2/progress"+query)
            self.assertEqual(result["total"], 1)
            self.assertNotIn("private", str(result))
        self.get("/api/gd2/progress?project=legacy", 404)
        self.get("/api/gd2/progress/102?project="+MICROBIG, 404)
        self.assertIn("visible", str(self.get("/api/gd2/progress/101?project="+MICROBIG)))

    def test_project_merge_can_never_authorize_master_or_another_target(self):
        path = "/api/delivery/tickets/101?project=legacy"
        overview = self.get("/api/delivery?project=legacy")["overview"]
        self.assertEqual(set(overview["policy"]), {"enabled", "stopped"})
        self.assertNotIn("store_id", overview)
        self.assertNotIn("merge_master", overview["gates"])
        self.assertEqual(overview["actions"], [])
        self.assertTrue(self.get(path)["prs"][0]["needs_owner_merge"])
        row = change(self.store, "edit", self.row, **fields(merge=[NEXORA]))
        self.assertNotIn("merge", self.get(path)["actions"])
        def send(**payload):
            return self.post(self.body("merge", **payload), self.headers)[0]
        self.assertEqual(send(), 403)
        self.assertEqual(send(target="staging", staging_release_id=None), 409)
        self.cell["target"] = "staging"
        self.publish()
        self.assertIn("merge", self.get(path)["prs"][0]["actions"])
        self.assertEqual(send(staging_release_id=None), 202)
        command, = self.paths.commands.iterdir()
        self.assertEqual(json.loads(command.read_bytes())["actor"], self.actor)
        change(self.store, "edit", row, **fields(merge=[]))
        self.assertEqual(send(staging_release_id=None), 403)
        self.assertNotIn("merge", self.get(path)["prs"][0]["actions"])


@unittest.skipUnless(os.name == "posix", "delivery runs on Linux")
class Delivery(agent.AgentCase):
    def setUp(self):
        super().setUp()
        self.store = people.Accounts(Path(self.env.tmp) / "people", self.env.clock, admin._parse_password_hash)
        self.env.admin.accounts = self.store
        self.admin = self.enterContext(ExitStack())
        self.restart()

    def restart(self):
        self.admin.enter_context(delivery_people.serve(self.store, self.env.paths, MICROBIG))

    def queue(self):
        self.helper(True)
        self.env.to_merge_wait()
        with patch("tests.delivery_support.ACTOR", self.actor), patch.object(self.env.worker, "_merges"):
            self.env.command("merge", 101, self.env.merge_payload(101))
        self.assertEqual(self.env.state(101), "merge_queued")

    def test_admin_restart_preserves_manual_approval_and_merge_queue(self):
        self.queue()
        self.admin.close()
        self.env.cycle(2)
        self.assertFalse(self.env.github.writes("/merge"))
        self.assertEqual(self.env.state(101), "merge_queued")
        self.restart()
        self.env.cycle(3)
        self.assertEqual(len(self.env.github.writes("/merge")), 1)

    def test_unreadable_accounts_pause_instead_of_revoking_the_queue(self):
        self.queue()
        original = self.store.path.read_bytes()
        self.store.path.write_bytes(b"{}")
        self.env.cycle()
        self.assertEqual(self.env.state(101), "merge_queued")
        self.assertFalse(self.env.github.writes("/merge"))
        self.store.path.write_bytes(original)
        self.env.cycle(2)
        self.assertEqual(len(self.env.github.writes("/merge")), 1)

    def test_revoke_while_queued_voids_instead_of_waiting_for_regrant(self):
        self.queue()
        row = change(self.store, "edit", self.row, **fields(projects=[MICROBIG]))
        self.env.cycle()
        self.assertEqual(self.env.state(101), "merge_wait")
        self.assertEqual(self.env.view(101)["reason"], "merge_permission")
        change(self.store, "edit", row, **fields(projects=[MICROBIG], merge=[MICROBIG]))
        self.env.cycle(2)
        self.assertFalse(self.env.github.writes("/merge"))

    def test_no_answer_immediately_before_put_returns_manual_approval_to_queue(self):
        self.queue()
        reserve = self.env.worker._reserve
        def interrupt(*args, **kwargs):
            claim = reserve(*args, **kwargs)
            self.admin.close()
            return claim
        with patch.object(self.env.worker, "_reserve", side_effect=interrupt):
            self.env.cycle()
        self.assertEqual(self.env.state(101), "merge_queued")
        self.assertFalse(self.env.github.writes("/merge"))
        self.restart()
        self.env.cycle(3)
        self.assertEqual(len(self.env.github.writes("/merge")), 1)

    def test_auto_merge_survives_no_answer_at_approval_and_before_put(self):
        self.env.switch("auto_merge")
        self.helper(True)
        self.admin.close()
        pr = self.to_pr()
        self.env.github.ci(pr)
        self.env.cycle()
        self.assertTrue(self.env.view(101)["auto"]["merge"])
        self.assertFalse(self.env.github.writes("/merge"))
        self.restart()
        reserve = self.env.worker._reserve
        def interrupt(*args, **kwargs):
            claim = reserve(*args, **kwargs)
            self.admin.close()
            return claim
        with patch.object(self.env.worker, "_reserve", side_effect=interrupt):
            self.env.cycle()
        self.assertEqual(self.env.state(101), "merge_wait")
        self.assertTrue(self.env.view(101)["auto"]["merge"])
        self.assertFalse(self.env.github.writes("/merge"))
        self.restart()
        self.env.cycle(3)
        self.assertEqual(len(self.env.github.writes("/merge")), 1)

    def test_pending_command_keeps_original_expiry_during_restart(self):
        self.helper(True)
        self.env.to_merge_wait()
        self.admin.close()
        with patch("tests.delivery_support.ACTOR", self.actor):
            self.env.command("merge", 101, self.env.merge_payload(101))
        self.env.clock.advance(901)
        self.restart()
        self.env.cycle()
        self.assertFalse(self.env.github.writes("/merge"))
        self.assertEqual(self.env.last(101)["code"], "expired")

    def helper(self, merge=False):
        self.row = create(self.store, projects=[MICROBIG], merge=[MICROBIG] if merge else [])
        self.actor = people.PREFIX + self.row["id"]
        self.enterContext(patch.object(agent, "ACTOR", self.actor))

    def test_both_switches_cannot_merge_but_send_even_after_removal(self):
        self.env.switch("auto_merge")
        self.helper()
        pr = self.to_pr()
        self.env.github.ci(pr)
        self.env.cycle(3)
        self.assertEqual(self.env.state(101), "merge_wait")
        self.assertEqual(self.env.view(101)["reason"], "merge_permission")
        self.assertFalse(self.env.github.writes("/merge"))
        change(self.store, "remove", self.row)
        self.merge(pr)
        self.assertEqual(len(self.env.telegram.sent), 1)

    def test_send_off_waits_for_personal_manual_reply(self):
        self.env.switch("auto_send", False)
        self.helper()
        pr = self.to_pr()
        self.env.github.ci(pr)
        self.env.cycle()
        self.merge(pr)
        self.assertEqual(self.env.state(101), "reply_wait")
        self.assertFalse(self.env.telegram.sent)
        with patch("tests.delivery_support.ACTOR", self.actor):
            self.env.describe(101)
            self.env.command("approve_send", 101, self.env.send_payload(101))
            self.env.send()
        self.assertEqual(len(self.env.telegram.sent), 1)

    def test_merge_revoked_and_restored_before_ci_needs_new_click(self):
        self.env.switch("auto_merge")
        self.helper(True)
        pr = self.to_pr()
        self.assertTrue(self.env.view(101)["auto"]["merge"])
        row = change(self.store, "edit", self.row, **fields(projects=[MICROBIG]))
        change(self.store, "edit", row, **fields(projects=[MICROBIG], merge=[MICROBIG]))
        self.env.github.ci(pr)
        self.env.cycle(3)
        self.assertFalse(self.env.github.writes("/merge"))
        with patch("tests.delivery_support.ACTOR", self.actor):
            self.env.command("merge", 101, self.env.merge_payload(101))
        self.assertEqual(len(self.env.github.writes("/merge")), 1)

    def test_reviewers_with_a_continuous_grant_can_use_auto_merge(self):
        self.env.switch("auto_merge")
        self.helper(True)
        pr = self.to_pr()
        self.env.github.ci(pr)
        self.env.cycle(3)
        self.assertEqual(len(self.env.github.writes("/merge")), 1)

    def test_direct_group_merge_without_a_grant_stops_in_worker_as_well(self):
        self.helper()
        self.env.to_merge_wait()
        pr = self.env.view(101)["pr"][0]["number"]
        self.env.new_ticket(102)
        self.env.approve_patch(102)
        self.env.command("link_pr", 102, dict(pr=pr))
        self.env.cycle(2)
        payload = self.env.merge_payload(101)
        self.assertEqual(len(payload["tickets"]), 2)
        with patch("tests.delivery_support.ACTOR", self.actor):
            self.env.command("merge", 101, payload)
        self.env.cycle(2)
        self.assertEqual(self.env.last(101)["status"], "rejected")
        self.assertFalse(self.env.github.writes("/merge"))

    def test_merge_rechecks_right_after_the_worker_has_claimed_the_write(self):
        self.helper(True)
        self.env.to_merge_wait()
        reserve = self.env.worker._reserve
        def revoke(*args, **kwargs):
            result = reserve(*args, **kwargs)
            change(self.store, "block", self.row)
            return result
        with patch.object(self.env.worker, "_reserve", side_effect=revoke) as called, \
                patch("tests.delivery_support.ACTOR", self.actor):
            self.env.command("merge", 101, self.env.merge_payload(101))
            called.assert_called_once()
        self.env.cycle(2)
        self.assertEqual(self.env.state(101), "merge_wait")
        self.assertFalse(self.env.github.writes("/merge"))

    def test_rework_and_approving_the_next_patch_do_not_restore_merge(self):
        self.env.switch("auto_merge")
        self.helper()
        self.env.new_ticket()
        with patch("tests.delivery_support.ACTOR", self.actor):
            self.env.command("rework", 101, dict(report_revision=self.env.view(101)["report"]["revision"]))
            self.env.report(101, seen=int(self.env.clock()))
            self.env.cycle()
            self.env.approve_patch(101)
        self.env.create_pr(101)
        self.env.github.ci(self.env.view(101)["pr"][0]["number"])
        self.env.cycle(3)
        self.assertEqual(self.env.state(101), "merge_wait")
        self.assertFalse(self.env.github.writes("/merge"))

    def test_stop_resume_cannot_restore_automatic_merge(self):
        self.env.switch("auto_merge")
        self.helper()
        pr = self.to_pr()
        with patch("tests.delivery_support.ACTOR", self.actor):
            self.env.command("stop_ticket", 101)
            self.env.command("resume_ticket", 101)
        self.env.github.ci(pr)
        self.env.cycle(3)
        self.assertFalse(self.env.github.writes("/merge"))


@unittest.skipUnless(os.name == "posix", "delivery runs on Linux")
class NexoraQueue(nx_worker.Scenario):
    def setUp(self):
        super().setUp()
        self.store = people.Accounts(Path(self.env.tmp) / "people", self.clock, admin._parse_password_hash)
        self.env.admin.accounts = self.store
        self.admin = self.enterContext(ExitStack())
        self.restart()
        self.fe.right = True
        self.drafts()
        self.row = create(self.store, merge=[NEXORA])
        self.actor = people.PREFIX + self.row["id"]

    def restart(self):
        self.admin.enter_context(delivery_people.serve(self.store, self.paths, NEXORA))

    def submit_merge(self):
        cell = self.view["prs"][0]
        payload = {k:cell[k] for k in nx_worker.CELL_KEYS if k != "staging_release_id"}
        payload["staging_release_id"] = None
        code, _ = self.env.admin.command(dict(action="merge", ticket=101, revision=self.view["revision"],
                                              payload=payload), self.actor)
        self.assertEqual(code, 202)

    def queue(self):
        self.submit_merge()
        reserve = nx_worker.worker.Worker.reserve
        def interrupt(worker, key, n, kind, *args):
            claim = reserve(worker, key, n, kind, *args)
            if kind == "merge":
                self.admin.close()
            return claim
        with patch.object(nx_worker.worker.Worker, "reserve", interrupt):
            self.tick()
        self.assertFalse(self.fe.writes("merge"))
        self.assertEqual(self.view["prs"][0]["state"], "merging")

    def test_refused_staging_command_keeps_the_initiator_in_history(self):
        self.submit_merge()
        change(self.store, "remove", self.row)
        self.tick()
        self.assertFalse(self.fe.writes("merge"))
        history = self.env.admin.history()
        people.present(history, {"actor": people.OWNER}, self.store.names())
        event, = [r for r in history["rows"] if r["action"] == "merge" and r["ticket"] == 101]
        self.assertEqual((event["actor_name"], event["actor"]), ("Lan", self.actor))
        self.assertEqual(json.loads(event["detail"])["result"], nx_worker.worker.REVOKED)

    def test_admin_restart_on_staging_keeps_approval_and_never_repeats_ready(self):
        self.queue()
        self.tick()
        self.assertFalse(self.fe.writes("merge"))
        self.restart()
        self.tick()
        self.tick()
        self.assertEqual(len(self.fe.writes("merge")), 1)
        self.assertEqual(len(self.fe.writes("graphql")), 1)

    def test_approval_cannot_outlive_900_seconds_while_admin_is_down(self):
        self.queue()
        self.clock.advance(901)
        self.restart()
        self.tick()
        self.tick()
        self.assertFalse(self.fe.writes("merge"))
        self.assertNotEqual(self.view["prs"][0]["state"], "merging")

"""Two independent installations on one authenticated Admin. No remote services."""
import json
import os
import sqlite3
import tempfile
from dataclasses import replace
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from tests import test_delivery_service as http
from tg_triage import admin, delivery_files as files, delivery_gate as gate, microbig_models as models
from tg_triage.delivery_admin import DeliveryAdmin
from tg_triage.delivery_profiles import MICROBIG, NEXORA, PROFILES
from tg_triage.models import IncomingMessage
from tg_triage.project_router import ProjectRouter
from tg_triage.store import Store


class ProjectDetails(unittest.IsolatedAsyncioTestCase):
    async def test_main_group_names_are_local_and_scoped(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        telegram = SimpleNamespace(chat_ids=(-1, -2, -3), ops_chat_id=-4, listen_all_groups=False)
        config = SimpleNamespace(telegram=telegram, db_path=root / "listener.db", gh_repo="own/main", mode="live")
        store = Store(":memory:")
        self.addCleanup(store.close)
        for chat, number, title in [(-1, 1, "Old"), (-1, 2, "Main"), (-4, 1, "Ops"), (-5, 1, "Other")]:
            store.enqueue(IncomingMessage(chat, number, store.clock(), "name", "private", chat_title=title))
        router = ProjectRouter(config, SimpleNamespace(store=store), None, None, None)
        router.groups = {-2: "From scan", -6: "Unrelated"}
        data = await router.command("list", {})
        self.assertEqual(data["legacy_groups"], [-3, -2, -1])
        self.assertEqual(data["legacy_ops_chat_id"], -4)
        self.assertEqual(data["legacy_titles"], {"-1": "Main", "-2": "From scan", "-4": "Ops"})
        self.assertNotIn("private", json.dumps(data))
        self.assertIsNone(router.scanned)


class Projects(unittest.TestCase):
    request = http.AdminApi.request
    session = http.AdminApi.session
    serve = http.AdminApi.serve
    post = http.AdminApi.post

    def setUp(self):
        http.AdminApi.setUp(self)
        root = Path(self.env.tmp)
        self.enterContext(patch.object(admin, "_REPORTS", self.env.review))
        self.nx = replace(PROFILES[NEXORA], reports=root / "nx-review", delivery=root / "nx-delivery")
        self.enterContext(patch.dict(PROFILES, {NEXORA: self.nx}))
        self.enterContext(patch.dict(os.environ, GH_REPO=self.nx.repository("be").name))
        self.headers = self.session()
        self.root = self.nx.reports
        self.decisions = self.root / "decisions"
        self.decisions.mkdir(mode=0o700, parents=True)
        self.paths = files.Paths(self.nx.delivery).create()
        self.start = dict(project_id=NEXORA, repo=self.nx.repository("be").id, generation="1"*32,
                          groups=[-1001], floor=100, enabled_at=int(self.env.clock()))
        self.report = dict(project_id=NEXORA, number=101, issue_id=42, chat_id=-1001, message=1,
                           state="awaiting-approval", title="Bộ lọc", ticket_digest="a"*64, rev_sha="b"*64,
                           plan_meta_sha="c"*64, models=models.defaults(), bases=dict(fe="d"*40),
                           plan=dict(status="ready", summary="Mất lựa chọn", proposed=["Lưu"], checks=["Tải lại"],
                                     findings=[dict(repo="fe", path="src/view.ts", observation="Chưa lưu")],
                                     options=[], questions=[]))
        self.save("start.json", self.start)
        self.save("issue-101.json", self.report)
        self.overview = dict(schema=1, store_id="1"*32, project_id=NEXORA, heartbeat_at=int(self.env.clock()),
                             policy=dict(enabled=True, stopped=False, auto_send=False, revision=3),
                             gates=dict(github_write=True, merge_staging=True, merge_master=True, telegram_send=False),
                             actions=["set_policy", "emergency_stop"], tickets=[dict(number=101, project_id=NEXORA, revision=2)])
        self.cell = dict(repo="fe", target="master", pr=42, head_sha="a"*40, base_sha="b"*40, tree_sha="c"*40,
                         state="merge_wait", actions=["approve_external", "merge"], can_merge=True, carried=2)
        self.ticket = dict(schema=1, store_id=self.overview["store_id"], project_id=NEXORA, number=101,
                           revision=2, state="merge_wait", actions=["execute", "stop_ticket", "approve_external", "merge"],
                           report=dict(revision=files.digest((self.root / "issue-101.json").read_bytes())),
                           gates=self.overview["gates"], prs=[self.cell],
                           live=dict(staging=dict(release_id="f"*64, verdict="fixed")))
        self.publish()
        # Package B checks syntax. The current view must still authorize the exact request.
        self.validator = Mock(side_effect=lambda profile, action, number, payload:
                              (type(number) is int or number is None) and action != "create_pr"
                              and payload.get("key") != "auto_merge")
        self.enterContext(patch.dict(sys.modules, {"tg_triage.nexora_flow": SimpleNamespace(validate_command=self.validator)}))
        self.api = "/api/agent-reports"
        self.detail = self.api + "/101"

    def install(self):
        self.server.nexora = DeliveryAdmin(self.paths, decisions=self.decisions, clock=self.env.clock, profile=self.nx)

    def publish(self):
        files.write_json(self.paths.view / "overview.json", self.overview)
        files.write_json(self.paths.tickets / "101.json", self.ticket)

    def save(self, name, value):
        files.write_json(self.root / name, value, mode=0o600)

    def get(self, path, status=200):
        code, _, raw = self.request(path, headers=self.headers)
        self.assertEqual(code, status, (path, raw[:200]))
        return json.loads(raw)

    def change(self, path, status, **values):
        code, _, raw = self.request(path, method="POST", headers=self.headers, body={"project": NEXORA, **values})
        self.assertEqual(code, status, raw)
        return json.loads(raw)

    def test_off_and_invalid_project_never_fall_back(self):
        with patch.object(admin, "_report_file", side_effect=AssertionError("disk")):
            for path in (self.api, "/api/delivery"):
                for project in ("all", "", "other", "legacy&project=" + MICROBIG):
                    self.get(path + "?project=" + project, 400)
                self.assertFalse(self.get(path + "?project=legacy")["configured"])
        self.change(self.api + "/order", 409, order=[101], seen=[])
        self.assertFalse(list(self.decisions.iterdir()))

    def test_ticket_decision_and_order_are_scoped(self):
        self.install()
        self.env.report(101, state="new", title="Cũ")
        self.ticket.update(state="tracking", actions=["execute"], prs=[])
        self.publish()
        self.assertEqual(self.get(self.detail)["title"], "Cũ")
        self.assertEqual(self.get(self.detail + "?project=" + MICROBIG)["title"], "Cũ")
        item = self.get(self.detail + "?project=legacy")
        self.assertEqual(item["title"], "Bộ lọc")
        self.assertEqual(item["plan"]["findings"][0]["repo"], "fe")
        self.assertEqual(item["bases"], self.report["bases"])
        self.change(self.api + "/order", 200, order=[101], seen=[])
        self.change(self.api + "/order", 409, order=[], seen=[])
        self.change(self.api + "/order", 400, order=[101], seen=[], project="all")
        self.assertEqual(self.get(self.api + "?project=legacy")["order"], [101])
        decision = dict(action="approve", revision=item["revision"], delivery=True)
        self.change(self.detail + "/decision", 400, **decision, project=None)
        self.change(self.detail + "/decision", 409, **dict(decision, revision="0"*64))
        self.assertTrue(self.change(self.detail + "/decision", 202, **decision)["delivery"])
        self.change(self.detail + "/decision", 409, **decision)
        self.assertEqual(self.get(self.detail + "?project=legacy")["state"], "queued")
        self.assertEqual(self.get(self.detail)["state"], "new")
        command, = self.paths.commands.iterdir()
        self.assertEqual(files.read_json(command)["payload"], dict(report_revision=item["revision"]))

    def test_wrong_source_or_unbound_plan_is_read_only(self):
        self.install()
        for values in (dict(project_id=MICROBIG), dict(chat_id=-2001)):
            self.save("issue-101.json", dict(self.report, **values))
            self.get(self.detail + "?project=legacy", 503)
            self.change(self.api + "/order", 400, order=[101], seen=[])
        for values in (dict(bases={}), dict(models={}), dict(plan_meta_sha=""), dict(ticket_digest=""),
                       dict(plan=dict(self.report["plan"], status="unclear"))):
            self.save("issue-101.json", dict(self.report, **values))
            self.assertNotIn("approve", self.get(self.detail + "?project=legacy").get("actions", []))
        self.save("start.json", dict(self.start, generation=""))
        self.get(self.api + "?project=legacy", 503)
        self.assertFalse(list(self.decisions.iterdir()))

    def body(self, action="approve_external", **changes):
        payload = {key: self.cell[key] for key in ("repo", "target", "pr", "head_sha", "base_sha", "tree_sha")}
        payload.update(staging_release_id="f"*64)
        payload.update(changes)
        return dict(project=NEXORA, action=action, ticket=101, revision=2, payload=payload)

    def test_master_uses_session_and_rejects_a_forged_target(self):
        self.install()
        send = lambda b: self.post(b, self.headers)[0]
        self.cell["target"] = "staging"
        self.publish()
        self.assertEqual(send(self.body(staging_release_id=None)), 202)
        self.cell.update(target="master", pr=43)
        self.publish()
        self.assertEqual(send(self.body(target="staging", staging_release_id=None)), 409)
        with patch.object(self.server.sessions, "reauthenticate", wraps=self.server.sessions.reauthenticate) as auth:
            for action in ("approve_external", "merge"):
                self.assertEqual(send(self.body(action)), 202)
                self.assertEqual(send(self.body(action)), 202)
            auth.assert_not_called()
        self.assertEqual(len(list(self.paths.commands.iterdir())), 3)
        for path in self.paths.commands.iterdir():
            self.assertNotIn(http.PASSWORD, path.read_text())
            self.assertNotIn("project", files.read_json(path))

    def test_only_the_offered_cell_and_staging_release_can_be_approved(self):
        self.install()
        for obj, changes in ((self.ticket, dict(actions=[])), (self.cell, dict(actions=[])),
                             (self.cell, dict(head_sha="c"*40)), (self.cell, dict(state="draft")),
                             (self.cell, dict(merge_sha="a"*40)), (self.ticket, dict(live={})),
                             (self.ticket, dict(live=dict(staging=dict(verdict="still", release_id="f"*64)))),
                             (self.ticket, dict(prs=[self.cell, self.cell])),
                             (self.ticket, dict(paused=True)), (self.overview, dict(tickets=[]))):
            with self.subTest(changes=changes), patch.dict(obj, changes):
                self.publish()
                body = self.body(head_sha="a"*40)
                self.assertEqual(self.post(body, self.headers)[0], 409)
        self.publish()
        for action, payload in (("approve_external", dict(staging_release_id="d"*64)), ("merge", dict(base_sha="d"*40)),
                                ("merge", dict(tree_sha="a"*40))):
            self.assertEqual(self.post(self.body(action, **payload), self.headers)[0], 409)
        self.assertFalse(list(self.paths.commands.iterdir()))
        # The team merges into a branch that others move: the approval outlives a new base.
        moved = self.body(base_sha="d"*40, tree_sha="a"*40)
        self.assertEqual(self.post(moved, self.headers)[0], 202)

    def test_owner_confirms_a_merge_the_team_made_before_the_approval(self):
        self.install()
        self.ticket.update(state="merge_unknown", actions=["approve_external"])
        for state, action, status in (("merge_wait", "approve_external", 409), ("merge_unknown", "merge", 409),
                                      ("merge_unknown", "approve_external", 202)):
            self.cell.update(state=state, actions=["approve_external", "merge"])
            self.publish()
            self.assertEqual(self.post(self.body(action), self.headers)[0], status)

    def test_owner_confirms_the_site_for_one_release_using_session(self):
        self.install()
        live = self.ticket["live"]
        live["staging"]["verdict"] = "unsure"
        self.ticket.update(state="live_hold", actions=["recheck", "confirm_live"])
        def send(env, release="f"*64):
            self.publish()
            return self.post(dict(project=NEXORA, ticket=101, revision=2, action="confirm_live",
                                  payload=dict(env=env, release_id=release)), self.headers)[0]
        self.assertEqual(send("staging", "e"*64), 409)
        self.assertEqual(send("master"), 409)
        for verdict in ("fixed", "requested"):
            with patch.dict(live["staging"], verdict=verdict):
                self.assertEqual(send("staging"), 409)
        with patch.dict(self.ticket, state="merge_wait"):
            self.assertEqual(send("staging"), 409)
        self.assertFalse(list(self.paths.commands.iterdir()))
        self.assertEqual(send("staging"), 202)
        live.update(staging=dict(release_id="f"*64, verdict="fixed"), master=dict(release_id="d"*64, verdict="still"))
        self.assertEqual(send("master", "d"*64), 202)

    def test_a_stopped_ticket_is_handed_over_again_under_its_old_approval(self):
        self.install()
        revision = self.ticket["report"]["revision"]
        self.save(f"decisions/101-{revision}.json", dict(number=101, action="approve", revision=revision))
        body = dict(project=NEXORA, ticket=101, revision=2, action="execute",
                    payload=dict(report_revision=revision))
        for decision, status in ((dict(action="approve", revision="0"*64), 409), (dict(action="reject", revision=revision), 409),
                                 (dict(action="approve", revision=revision), 202)):
            self.save("issue-101.json", dict(self.report, state="executing", decision=dict(decision, at=1)))
            self.ticket.update(state="tracking", actions=["execute"], permitted=False,
                               report=dict(revision="9"*64, decision=revision))
            self.publish()
            self.assertEqual(self.post(body, self.headers)[0], status)
        self.assertEqual(self.get(self.detail + "?project=legacy")["approved_revision"], revision)

    def test_listener_merge_requires_operator_and_cell_rights(self):
        self.install()
        for obj, changes in ((self.cell, dict(can_merge=False)), (self.ticket["gates"], dict(merge_master=False)),
                             (self.ticket["gates"], dict(github_write=False)), (self.ticket, dict(gates={}))):
            with patch.dict(obj, changes):
                self.publish()
                self.assertEqual(self.post(self.body("merge"), self.headers)[0], 409)
        self.assertFalse(list(self.paths.commands.iterdir()))
        self.cell.update(can_merge=False)
        self.publish()
        self.assertEqual(self.post(self.body(), self.headers)[0], 202)

    def test_ticket_commands_need_the_current_draft_and_report(self):
        self.install()
        body = dict(project=NEXORA, ticket=101, revision=2)
        for action, payload in (("execute", dict(report_revision="0"*64)), ("recheck", {}),
                                ("edit_draft",dict(draft_revision=1, text="Ghi chú.")),
                                ("approve_send",dict(draft_revision=1,draft_sha="a"*64,source_sha="b"*64))):
            with self.subTest(action=action):
                self.assertEqual(self.post(dict(body, action=action, payload=payload), self.headers)[0], 409)
        self.ticket.update(actions=["edit_draft","approve_send"], state="reply_wait",
                           reply=dict(draft_revision=1,draft_sha="a"*64,source_sha="b"*64))
        self.publish()
        self.assertEqual(self.post(dict(body,action="edit_draft",payload=dict(draft_revision=2,text="Sai bản.")),
                                   self.headers)[0], 409)
        self.assertEqual(self.post(dict(body,action="approve_send",payload=payload), self.headers)[0], 409)
        self.assertFalse(list(self.paths.commands.iterdir()))

    def test_execute_needs_an_immutable_approval_and_no_cross_project_grant(self):
        self.install()
        revision = self.ticket["report"]["revision"]
        self.ticket.update(state="tracking", actions=["execute"], prs=[])
        self.publish()
        body = dict(project=NEXORA, ticket=101, revision=2, action="execute",
                    payload=dict(report_revision=revision))
        self.assertEqual(self.post(body,self.headers)[0], 409)
        self.save(f"decisions/101-{revision}.json",dict(number=101, action="reject", revision=revision))
        self.assertEqual(self.post(body,self.headers)[0], 409)
        self.assertFalse(list(self.paths.commands.iterdir()))

    def test_retry_only_the_approved_revision_that_still_exists(self):
        self.install()
        self.ticket.update(state="tracking", actions=["execute"], prs=[], permitted=False)
        self.publish()
        revision = self.ticket["report"]["revision"]
        body = dict(project=NEXORA, ticket=101, revision=2, action="execute",
                    payload=dict(report_revision=revision))
        self.change(self.detail + "/decision", 202, action="approve", revision=revision)
        item = self.get(self.detail + "?project=legacy")
        self.assertEqual(item["approved_revision"],revision)
        self.assertEqual(self.get(self.api + "?project=legacy")["items"][0]["approved_revision"],revision)
        self.save("issue-101.json",dict(self.report,title="Đã đổi"))
        self.assertEqual(self.post(body,self.headers)[0],409)
        self.assertFalse(list(self.paths.commands.iterdir()))
        self.save("issue-101.json",self.report)
        self.assertEqual(self.post(body,self.headers)[0],202)
        self.assertEqual(len(list(self.paths.commands.iterdir())),1)

    def test_only_fresh_production_and_current_source_allow_reply(self):
        self.install()
        self.server.nexora.telegram_send = True
        payload = dict(draft_revision=1, draft_sha="a"*64, source_sha="b"*64)
        self.ticket.update(actions=["approve_send"], state="reply_wait", reply=dict(payload),
                           source=dict(source_sha=payload["source_sha"]))
        self.ticket["gates"]["telegram_send"] = True
        live = self.ticket["live"]
        live["master"] = dict(verdict="fixed", release_id="f"*64)
        body = dict(project=NEXORA, ticket=101, revision=2, action="approve_send",
                    payload=payload)
        for obj, changes in ((live["master"],dict(verdict="still")), (live["master"],dict(release_id=None)),
                             (self.ticket["source"],dict(source_sha="c"*64)), (self.ticket["reply"],dict(draft_sha="d"*64))):
            with self.subTest(changes=changes), patch.dict(obj, changes):
                self.publish()
                self.assertEqual(self.post(body,self.headers)[0],409)
        self.assertFalse(list(self.paths.commands.iterdir()))
        self.publish()
        self.assertEqual(self.post(body,self.headers)[0],202)

    def test_unavailable_or_changed_views_cannot_grant(self):
        self.install()
        body = self.body()
        self.validator.side_effect = None
        self.validator.return_value = False
        self.assertEqual(self.post(body, self.headers)[0], 409)
        self.validator.assert_called_with(self.nx, "approve_external", 101, body["payload"])
        self.validator.return_value = True
        for key, value in (("project_id", MICROBIG), ("number", 102), ("store_id", "bad"), ("revision", 3)):
            with patch.dict(self.ticket, {key: value}):
                self.publish()
                self.assertIn(self.post(body, self.headers)[0], (404, 409, 503))
        self.publish()
        self.env.clock.advance(181)
        self.assertEqual(self.post(body, self.headers)[0], 409)
        self.assertFalse(list(self.paths.commands.iterdir()))

    def test_stop_before_cancel_unless_merged_or_uncertain(self):
        self.install()
        for state in ("merged", "deploy_wait", "verified", "merge_unknown", "merging"):
            self.cell["state"] = state
            self.publish()
            self.change(self.detail + "/decision", 409, action="cancel")
        self.assertFalse(list(self.decisions.iterdir()))
        self.cell.update(state="draft")
        self.publish()
        self.change(self.detail + "/decision", 202, action="cancel")
        self.assertTrue(gate.cancelled(self.paths, 101))
        self.assertTrue((self.decisions / "101.cancel.json").exists())
        self.assertFalse(gate.cancelled(self.env.paths, 101))

    def test_policy_and_emergency_stop_are_local(self):
        self.install()
        before = gate.read_ledger(self.env.paths)
        body = dict(project=NEXORA, ticket=None, revision=3, action="set_policy")
        self.assertEqual(self.post(dict(body, payload=dict(key="auto_merge", value=True), confirm_password=http.PASSWORD), self.headers)[0], 400)
        switch = dict(body, payload=dict(key="enabled", value=False))
        self.assertEqual(self.post(switch, self.headers)[0], 400)
        self.assertEqual(self.post(dict(switch, confirm_password=http.PASSWORD), self.headers)[0], 202)
        self.assertEqual(self.post(dict(body, action="emergency_stop", payload={}), self.headers)[0], 202)
        after = gate.read_ledger(self.paths)
        self.assertEqual((after["disable"], after["stop"]), (1, 1))
        self.assertEqual(gate.read_ledger(self.env.paths), before)

    def test_stage_has_its_own_password_and_explicit_opt_in_file(self):
        common = self.env.review / "decisions"
        common.chmod(0o700)
        path = self.api + "/stages"
        local = self.decisions / "gd3-enabled.json"
        old = common / models.SWITCHES
        password = dict(confirm_password=http.PASSWORD)
        self.assertNotIn("gd3", self.get(path)["projects"][NEXORA])
        self.change(path, 400, stage="gd3", on=True, **password)
        self.assertFalse(local.exists())
        self.install()
        self.assertEqual(self.get(path)["projects"][NEXORA], {"gd2": True, "gd3": False})
        self.assertEqual(self.get(self.api + "?project=legacy")["off"], ["gd3"])
        self.change(self.detail + "/decision", 202, action="reject",
                    revision=self.get(self.detail + "?project=legacy")["revision"])
        self.change(path, 400, stage="gd3", on=True)
        self.change(path, 400, stage="gd3", on=1, **password)
        self.assertFalse(local.exists())
        self.assertTrue(self.change(path, 200, stage="gd3", on=True, **password)["projects"][NEXORA]["gd3"])
        self.assertFalse(old.exists())
        record = json.loads(local.read_bytes())
        self.assertEqual(set(record), {"on", "actor", "at"})
        self.assertIs(record["on"], True)
        self.assertRegex(record["actor"], r"^admin-ui\.[a-f0-9]{12}$")
        self.assertEqual(local.stat().st_mode & 0o777, 0o600)
        self.assertNotIn("off", self.get(self.api + "?project=legacy"))
        self.change(path, 200, project=MICROBIG, stage="gd3", on=False, **password)
        self.assertEqual(self.get(self.api)["off"], ["gd3"])
        self.assertNotIn("off", self.get(self.api + "?project=legacy"))
        self.change(path, 200, stage="gd2", on=False, **password)
        self.assertEqual(self.get(self.api + "?project=legacy")["off"], ["gd2"])
        before = old.read_bytes()
        self.change(path, 200, stage="gd3", on=False, **password)
        self.assertEqual(old.read_bytes(), before)
        self.assertEqual(self.get(self.api + "?project=legacy")["off"], ["gd2","gd3"])
        self.assertFalse(json.loads(local.read_bytes())["on"])
        self.assertIsNone(gate.read_ledger(self.paths))

    def test_unsafe_or_malformed_enablement_is_off(self):
        self.install()
        (self.env.review / "decisions").chmod(0o700)
        path = self.api + "/stages"
        local = self.decisions / "gd3-enabled.json"
        valid = dict(on=True, actor="admin-ui."+"b"*12, at=100)
        for bad in (b"{", b'{"on":true}', dict(valid,on=1),dict(valid,at=True),dict(valid,at=2**50),
                    dict(valid,actor=""),dict(valid,extra=True)):
            self.env.write(local,bad)
            self.assertIs(self.get(path)["projects"][NEXORA]["gd3"], False)
        self.env.write(local,valid)
        local.chmod(0o644)
        self.assertFalse(self.get(path)["projects"][NEXORA]["gd3"])
        local.unlink()
        target = self.root / "unrelated"
        self.env.write(target, valid)
        local.symlink_to(target)
        self.assertFalse(self.get(path)["projects"][NEXORA]["gd3"])
        self.change(path,400,stage="gd3",on=True,confirm_password=http.PASSWORD)
        self.assertTrue(local.is_symlink())

    def test_approval_is_retained_but_never_handed_out_to_an_old_report(self):
        self.install()
        revision = self.ticket["report"]["revision"]
        self.ticket.update(state="tracking", actions=["execute"], prs=[])
        self.publish()
        self.change(self.detail + "/decision", 202, action="approve",revision=revision)
        self.save("issue-101.json",dict(self.report,title="Đã đổi"))
        self.assertFalse(self.server.nexora.permit(101,revision,"admin-ui."+"a"*12))
        self.assertFalse(list(self.paths.commands.iterdir()))

    def test_progress_reads_the_main_analysis_and_the_local_fix_only(self):
        self.install()
        gd2, gd3 = self.root / "gd2-main", self.root / "progress/gd3"
        gd2.mkdir()
        gd3.mkdir(parents=True)
        repo = self.nx.repository("be").name
        session = dict(ticket_ref=repo+"#101", issue_number=101, status="running", usage={}, trace_steps=[],
                       ticket_key="101-fix-"+"a"*16)
        for folder,stage in ((gd2,"reproduce"),(gd3,"fix")):
            files.write_json(folder / "ticket-101.json", dict(session,stage=stage))
        with patch.object(admin,"GD2_PROGRESS_DIR",gd2):
            self.assertEqual(self.get(self.detail+"?project=legacy")["progress"],["gd2","gd3"])
            data = self.get(self.detail+"/progress?project=legacy")
            self.assertEqual(data["gd2"]["stage"],"reproduce")
            self.assertEqual(data["gd3"]["stage"],"fix")
            files.write_json(gd2 / "ticket-101.json", dict(session,ticket_ref="other/project#101"))
            self.assertIsNone(self.get(self.detail+"/progress?project=legacy")["gd2"])

    def test_only_start_with_the_install_flag_and_matching_repository(self):
        cfg = SimpleNamespace(delivery_enabled=True, delivery_nexora_telegram_send=False)
        with patch.object(DeliveryAdmin, "start") as start:
            self.assertIsNone(admin._delivery(cfg, self.nx))
            cfg.delivery_nexora_enabled = True
            with patch.dict(os.environ, GH_REPO="other/repo"):
                self.assertIsNone(admin._delivery(cfg, self.nx))
            start.assert_not_called()
            service = admin._delivery(cfg, self.nx)
            self.assertEqual(service.paths.root, self.nx.delivery)
            self.assertEqual(service.decisions, self.decisions)
            start.assert_called_once()

    def test_board_gets_the_current_release_status_but_no_message_content(self):
        self.install()
        item = self.overview["tickets"][0]
        item.update(state="replied", actions=[])
        self.ticket.update(state="replied", actions=[], receipt=dict(status="sent", message_id=73),
                           reply=dict(text="Không công bố trên bảng."), cancel_reason="Cần đối soát")
        self.publish()
        def summary():
            return self.get("/api/delivery?project=legacy")["overview"]["tickets"][0]
        self.assertEqual(summary()["receipt"], self.ticket["receipt"])
        self.assertNotIn("reply", summary())
        self.ticket["revision"] += 1
        self.publish()
        self.assertFalse(summary().get("receipt"))
        self.ticket.update(revision=2, state="merge_wait")
        item.update(state="merge_wait", actions=["approve_external"])
        self.publish()
        self.assertTrue(summary()["cancel_reason"])
        self.assertEqual(summary()["prs"][0]["pr"], 42)

    def test_board_files_keep_repo_and_skip_unknown_sources_without_opening_patches(self):
        self.install()
        endpoint = self.api + "?project=legacy"
        plan = dict(self.report["plan"], findings=[dict(repo=k, path="src/view.ts", observation="PRIVATE")
                                                   for k in ("fe", "other", None, "be")])
        self.save("issue-101.json", dict(self.report, plan=plan))
        item = self.get(endpoint)["items"][0]
        self.assertNotIn("PRIVATE", str(item))
        self.assertEqual(item["files"], dict(source="plan", paths=[dict(repo=k, path="src/view.ts") for k in ("fe", "be")]))
        patches = dict(fe=dict(changed=["src/new.ts"]), be=dict(changed=["backend/new.cs"]),
                       other=dict(changed=["src/foreign.ts"]))
        self.save("issue-101.json", dict(self.report, state="review-ready", patches=patches))
        summary = self.get(endpoint)["items"][0]["files"]
        self.assertEqual(summary["source"], "patch")
        self.assertCountEqual(summary["paths"], [dict(repo="fe", path="src/new.ts"), dict(repo="be", path="backend/new.cs")])
        self.get(self.detail + "?project=legacy", 404)

    def test_published_repro_hints_are_read_only_scoped_and_replaced_by_an_analysis(self):
        self.install()
        self.server.db_path = Path(self.env.tmp) / "early.sqlite3"
        item = dict(self.report, state="waiting-gd2", plan={})
        self.save("issue-101.json", item)

        def board():
            return self.get(self.api + "?project=legacy")["items"][0]

        self.assertNotIn("files", board())  # No database yet.
        self.assertFalse(self.server.db_path.exists())
        db = sqlite3.connect(self.server.db_path)
        self.addCleanup(db.close)
        self.assertNotIn("files", board())  # No Code Repro tables.
        db.executescript("""
            CREATE TABLE code_repro_jobs(job_id,worker_epoch,repo,status,kind,issue_number);
            CREATE TABLE code_repro_runs(run_id,job_id,worker_epoch,repo,issue_number,outcome,published_at,result);
            CREATE INDEX code_repro_published_baseline ON code_repro_runs(repo,issue_number,published_at);
        """)
        repo = self.nx.repository("be").name
        points = [dict(target=t, path="src/checkout.ts", line=7, note="PRIVATE") for t in ("be", "fe_webapp", "fe_app")]
        result = dict(contract="code_repro/v1", conclusion="matched", cause="src/guess.ts", flow=[
            dict(target="be", path="src/read.ts", line=1)], excerpts=[dict(target="fe_webapp", path="only-read.ts")],
            change_points=points + [dict(target="be", path="../bad", line=1), dict(target="be", path=".env", line=1)])
        db.execute("INSERT INTO code_repro_jobs VALUES('job','epoch',?,'done','create',NULL)", (repo,))
        db.execute("INSERT INTO code_repro_runs VALUES('run','job','epoch',?,101,'ok',NULL,?)", (repo, json.dumps(result)))
        db.commit()
        self.assertNotIn("files", board())
        db.execute("UPDATE code_repro_runs SET published_at='2026-12-25T09:10:00+00:00'")
        db.commit()
        expected = dict(source="repro", paths=[dict(repo=key, path="src/checkout.ts") for key in ("be", "fe")])
        self.assertEqual(board()["files"], expected)
        self.assertNotIn("PRIVATE", json.dumps(board()))
        source = admin.admin_sources.Source(self.server.db_path, repo=repo)
        progress = [dict(issue_number=101, status="running")]
        self.assertEqual(admin._board_progress([source], progress)["items"][0]["files"], expected)
        self.assertNotIn("files", admin._board_progress([replace(source, repo="else/other")], progress)["items"][0])
        db.execute("INSERT INTO code_repro_jobs VALUES('more','again',?,'done','followup',101)", (repo,))
        follow = dict(result, conclusion="located", change_points=[dict(target="be", path="src/later.ts", line=10)])
        db.execute("INSERT INTO code_repro_runs VALUES('new','more','again',?,101,'ok','2026-12-26',?)",
                   (repo, json.dumps(follow)))
        db.commit()
        self.assertEqual(board()["files"], dict(source="repro", paths=[dict(repo="be", path="src/later.ts")]))
        self.save("issue-101.json", self.report)
        self.assertEqual(board()["files"]["source"], "plan")
        self.save("issue-101.json", dict(self.report, patches=dict(fe=dict(changed=["src/patch.ts"]))))
        self.assertEqual(board()["files"]["source"], "patch")
        self.save("issue-101.json", dict(item, state="closed"))
        self.assertNotIn("files", board())
        self.save("issue-101.json", item)
        db.execute("DELETE FROM code_repro_runs WHERE run_id='run'")
        for raw in ("{", "[]", "x"*65537, json.dumps(dict(follow, contract="other")),
                    json.dumps(dict(follow, conclusion="need_info")), json.dumps(dict(follow, change_points=[])),
                    json.dumps(dict(follow, change_points=[{}, None, dict(target=[], path="a", line=2),
                               dict(target="be", path="x", line=False), dict(target="neither", path="x", line=1)]))):
            db.execute("UPDATE code_repro_runs SET result=?", (raw,))
            db.commit()
            self.assertNotIn("files", board())
        db.execute("UPDATE code_repro_runs SET result=?,worker_epoch='stale'", (json.dumps(follow),))
        db.commit()
        self.assertNotIn("files", board())
        db.execute("UPDATE code_repro_runs SET worker_epoch='again',repo='other/repo'")
        db.commit()
        self.assertNotIn("files", board())

    def test_scoped_views_patches_and_images(self):
        self.install()
        files.write_json(self.paths.view / "history.json", dict(schema=1, rows=[dict(ticket=101)]))
        self.assertEqual(self.get("/api/delivery/history?project=legacy")["rows"], [dict(ticket=101)])
        self.assertEqual(self.get("/api/delivery?project=legacy")["overview"]["tickets"][0]["project_id"], NEXORA)
        self.assertEqual(self.get("/api/delivery/tickets/101?project=legacy")["issue_url"],
                         "https://github.com/vlink-group/vlink-nexora/issues/101")
        self.assertEqual(self.get(self.detail + "/progress?project=legacy")["project_id"], NEXORA)
        png = b"\x89PNG\r\n\x1a\nimage"
        files.write_bytes(self.root / "issue-101.png", png, mode=0o600)
        self.report["plan"]["ui"] = True
        self.save("issue-101.json", dict(self.report, preview_sha=files.digest(png)))
        self.assertEqual(self.request(self.detail + "/preview.png?project=legacy", headers=self.headers)[2], png)
        fix, live = "101-fix-" + "a"*16, "101-live-" + "b"*16
        (self.root / "jobs").mkdir()
        for name, job in (("before", fix), ("after", fix), ("live", live)):
            files.write_bytes(self.root / "jobs" / f"{job}-{name}.png", png, mode=0o600)
        self.save("live-101.json", dict(number=101, env="master", evidence={"job": live, "live.png": files.digest(png)}))
        files.write_bytes(self.root / "issue-101-fe.patch", b"diff", mode=0o600)
        part = dict(base_sha="d"*40, patch_sha=files.digest(b"diff"), changed=["src/view.ts"], checks=[])
        self.save("issue-101.json", dict(self.report, state="review-ready", patches=dict(fe=part), job=fix,
                                         agent=dict(steps=[], evidence={name+".png": files.digest(png) for name in ("before","after")})))
        for name in ("before.png", "after.png", "live.png"):
            path = self.detail + "/" + name + "?project=legacy"
            if name == "live.png":
                self.get(path, 400)
                self.get(path + "&env=staging", 404)
                path += "&env=master"
            self.assertEqual(self.request(path, headers=self.headers)[2], png)
        files.write_bytes(self.root / "jobs" / f"{live}-live.png", png+b"changed", mode=0o600)
        self.get(self.detail + "/live.png?project=legacy&env=master", 503)
        path = self.detail + "/changes.patch?project=legacy"
        self.get(path, 400)
        self.get(path + "&repo=be", 404)
        self.get(path + "&repo=fe&repo=be", 400)
        self.assertEqual(self.request(path + "&repo=fe", headers=self.headers)[2], b"diff")
        files.write_bytes(self.root / "issue-101-fe.patch", b"changed", mode=0o600)
        self.get(path + "&repo=fe", 503)

    def test_progress_filter_is_unambiguous(self):
        for query in ("project=", "project=all", "project=legacy&project=legacy", "project=legacy&other=1"):
            self.get("/api/gd2/progress/101?" + query, 404)

    def test_no_validator_or_other_source_never_grants(self):
        self.install()
        body = self.body()
        with patch.dict(sys.modules, {"tg_triage.nexora_flow": None}):
            self.assertEqual(self.post(body, self.headers)[0], 503)
        with patch.dict(os.environ, GH_REPO="other/repo"):
            self.assertEqual(self.post(body, self.headers)[0], 409)
            self.assertFalse(self.get("/api/agent-reports?project=legacy")["configured"])
        self.assertFalse(list(self.paths.commands.iterdir()))

    def test_corrupt_start_and_policy_cannot_turn_into_permission(self):
        self.install()
        self.overview["policy"]["enabled"] = "no"
        self.publish()
        self.assertNotEqual(self.post(self.body(), self.headers)[0], 202)
        self.assertFalse(list(self.paths.commands.iterdir()))
        self.save("start.json", dict(self.start, repo=123))
        self.change(self.detail + "/decision", 503, action="approve", revision=files.digest(
            (self.root / "issue-101.json").read_bytes()))
        self.assertFalse(list(self.decisions.iterdir()))

class Overview(unittest.TestCase):
    def test_usage_project_and_batch_include_the_new_stage_after_installation(self):
        from tests import test_admin_projects as projects
        app = projects.AdminProjectTests("run")
        app.setUp()
        self.addCleanup(app.doCleanups)
        nx = replace(PROFILES[NEXORA], reports=app.root / "nx-review")
        nx.reports.mkdir()
        self.enterContext(patch.dict(PROFILES,{NEXORA:nx}))
        repo = nx.repository("be").name
        self.enterContext(patch.dict(os.environ, GH_REPO=repo))
        app.usage(app.nexora_usage,ticket_ref=repo+"#12")
        app.usage(app.agents / "gd3-usage.jsonl",ticket_ref=projects.REPO+"#12",phase="gd3_fix")
        for phase in ("gd3_fix","gd3_live"):
            app.usage(nx.reports / "gd3-usage.jsonl",ticket_ref=repo+"#12",phase=phase)
        self.assertEqual(app.read("/api/costs?project=legacy&stage=gd3")["by_stage"],[])
        self.assertNotIn("release_repos",app.read("/api/projects")["projects"][0])
        app.server.nexora = object()
        source = app.read("/api/projects")["projects"][0]
        self.assertEqual(source["stages"],["gd1","gd2","gd3"])
        self.assertTrue(source["owner_decisions"])
        self.assertEqual(set(source["release_repos"]),{"be","fe"})
        costs = app.read("/api/costs?project=legacy")
        self.assertEqual([(r["stage"],r["turns"]) for r in costs["by_stage"]],[("gd1",0),("gd2",1),("gd3",2)])
        self.assertEqual(costs["by_ticket"][0]["gd3_turns"],2)
        self.assertAlmostEqual(costs["by_project"][0]["gd3_cost_usd"],.024)
        self.assertEqual(app.read("/api/costs?stage=gd3")["summary"]["total_turns"],3)
        projects.init_store(app.db,recover_pending=False)
        chat = projects.service.CHAT
        app.db.execute("INSERT INTO collection_batches VALUES ('batch',?,'test',?,'finished')",(chat,app.now-20))
        app.db.execute("INSERT INTO collection_batch_messages VALUES ('batch',9132,0)")
        app.db.execute("INSERT INTO messages VALUES (?,9132,'2025-01-01T01:00:00+01:00','','Lỗi','issue',?,'test')",
                       (chat,f"https://github.com/{repo}/issues/12"))
        batch = app.read("/api/batches/batch")["cost_summary"]
        self.assertEqual(batch["gd3_tickets"],["#12"])
        self.assertAlmostEqual(batch["gd3_cost_usd"],.024)

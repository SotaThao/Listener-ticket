"""Two independent installations on one authenticated Admin. No remote services."""
import json
import os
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
                             policy=dict(enabled=True, stopped=False, revision=3), gates={},
                             actions=["set_policy", "emergency_stop"], tickets=[dict(number=101)])
        self.cell = dict(repo="fe", target="master", pr=42, head_sha="a"*40, base_sha="b"*40, tree_sha="c"*40,
                         state="merge_wait", actions=["approve_external", "merge"], can_merge=True)
        self.ticket = dict(schema=1, store_id=self.overview["store_id"], project_id=NEXORA, number=101,
                           revision=2, state="merge_wait", actions=["execute", "stop_ticket"], prs=[self.cell],
                           live=dict(staging=dict(release_id="f"*64, verdict="fixed")))
        self.publish()
        self.validator = Mock(return_value=True)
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
        decision = dict(action="approve", revision=item["revision"], delivery=True, confirm_password=http.PASSWORD)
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

    def test_master_always_reauthenticates_and_rejects_a_forged_target(self):
        self.install()
        send = lambda b: self.post(b, self.headers)[0]
        self.cell["target"] = "staging"
        self.publish()
        self.assertEqual(send(dict(self.body(staging_release_id=None), confirm_password=http.PASSWORD)), 202)
        self.cell.update(target="master", pr=43)
        self.publish()
        self.assertEqual(send(self.body(target="staging", staging_release_id=None)), 409)
        with patch.object(self.server.sessions, "reauthenticate", wraps=self.server.sessions.reauthenticate) as auth:
            for action in ("approve_external", "merge"):
                self.assertEqual(send(self.body(action)), 401)
                self.assertEqual(send(dict(self.body(action), confirm_password=http.PASSWORD)), 202)
                self.assertEqual(send(self.body(action)), 401)
            self.assertEqual(auth.call_count, 2)
        for path in self.paths.commands.iterdir():
            self.assertNotIn(http.PASSWORD, path.read_text())
            self.assertNotIn("project", files.read_json(path))

    def test_unavailable_or_changed_views_cannot_grant(self):
        self.install()
        body = dict(self.body(), confirm_password=http.PASSWORD)
        self.validator.return_value = False
        self.assertEqual(self.post(body, self.headers)[0], 409)
        self.validator.assert_called_with(self.nx, "approve_external", self.ticket, body["payload"])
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
            self.change(self.detail + "/decision", 409, action="cancel", confirm_password=http.PASSWORD)
        self.assertFalse(list(self.decisions.iterdir()))
        self.cell.update(state="draft")
        self.publish()
        self.change(self.detail + "/decision", 202, action="cancel", confirm_password=http.PASSWORD)
        self.assertTrue(gate.cancelled(self.paths, 101))
        self.assertTrue((self.decisions / "101.cancel.json").exists())
        self.assertFalse(gate.cancelled(self.env.paths, 101))

    def test_policy_and_emergency_stop_are_local(self):
        self.install()
        before = gate.read_ledger(self.env.paths)
        body = dict(project=NEXORA, ticket=None, revision=3, action="set_policy", confirm_password=http.PASSWORD)
        self.assertEqual(self.post(dict(body, payload=dict(key="auto_merge", value=True)), self.headers)[0], 400)
        self.assertEqual(self.post(dict(body, payload=dict(key="enabled", value=False)), self.headers)[0], 202)
        self.assertEqual(self.post(dict(body, action="emergency_stop", payload={}), self.headers)[0], 202)
        after = gate.read_ledger(self.paths)
        self.assertEqual((after["disable"], after["stop"]), (1, 1))
        self.assertEqual(gate.read_ledger(self.env.paths), before)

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
        self.save("live-101.json", dict(number=101, env="master", job=live))
        files.write_bytes(self.root / "issue-101-fe.patch", b"diff", mode=0o600)
        part = dict(base_sha="d"*40, patch_sha=files.digest(b"diff"), changed=["src/view.ts"], checks=[])
        self.save("issue-101.json", dict(self.report, state="review-ready", patches=dict(fe=part), job=fix,
                                         agent=dict(steps=[], evidence=[])))
        for name in ("before.png", "after.png", "live.png"):
            path = self.detail + "/" + name + "?project=legacy"
            if name == "live.png":
                self.get(path, 400)
                self.get(path + "&env=staging", 404)
                path += "&env=master"
            self.assertEqual(self.request(path, headers=self.headers)[2], png)
        path = self.detail + "/changes.patch?project=legacy"
        self.get(path, 400)
        self.get(path + "&repo=be", 404)
        self.get(path + "&repo=fe&repo=be", 400)
        self.assertEqual(self.request(path + "&repo=fe", headers=self.headers)[2], b"diff")
        files.write_bytes(self.root / "issue-101-fe.patch", b"changed", mode=0o600)
        self.get(path + "&repo=fe", 503)

    def test_no_validator_or_other_source_never_grants(self):
        self.install()
        body = dict(self.body(), confirm_password=http.PASSWORD)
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
        self.assertNotEqual(self.post(dict(self.body(), confirm_password=http.PASSWORD), self.headers)[0], 202)
        self.assertFalse(list(self.paths.commands.iterdir()))
        self.save("start.json", dict(self.start, repo=123))
        self.change(self.detail + "/decision", 503, action="approve", revision=files.digest(
            (self.root / "issue-101.json").read_bytes()), confirm_password=http.PASSWORD)
        self.assertFalse(list(self.decisions.iterdir()))

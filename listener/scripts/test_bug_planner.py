import json
import unittest
from types import SimpleNamespace
from tests import test_scenario_enrichment as fx
from tg_triage.bug_planner import plan_bug


class PlannerTests(unittest.TestCase):
    def setUp(self):
        self.env = fx.EnrichmentTests()
        self.addCleanup(self.env.doCleanups)
        self.env.setUp()
        self.env.ready(facts={"object": "Máy in", "observed": "không in được receipt"},
                       text="Máy in không in được receipt", knowledge=True)
        self.action = dict(action="select_tab", target_ref="tab", subject_ref="subject",
                           control_ref="control", path=fx.PATH)
        self.kw = dict(actor="qa-1", actions=[self.action], authorize=lambda: True,
                       allowed_refs={"tab", "subject", "control"})
        self.packets, self.override = [], {}
        self.model = SimpleNamespace(settings=SimpleNamespace(model="fixture"), think=False,
                                     request_budget_bytes=24000, _ask=self.ask)

    def ask(self, body, parse, attempts):
        self.assertEqual(attempts, 1)
        self.assertFalse(self.env.conn.in_transaction)
        data = json.loads(body["messages"][1]["content"])
        self.packets.append(data)
        if data["git"] is None:
            ids = data["modules"]
            result = dict(choice=1, module=ids.index("printer") + 1 if ids else 0, line=1)
        else:
            result = dict(choice=1, proof_ref=data["git"]["ref"], line=1)
            result.update(self.override)
        return parse(json.dumps(result))

    def plan(self, **kw):
        docs = [dict(target="fe_webapp", path=fx.DOC, terms=["máy in"], approved=True)]
        self.session = self.env.session(documents=docs)
        return plan_bug(self.session, self.model, **{**self.kw, **kw})

    def test_ready(self):
        result = self.plan()
        self.assertEqual(len(self.packets), 2)
        self.assertEqual(result["proof"], self.packets[1]["git"])
        self.assertEqual(result["proof"]["location"]["sha"], fx.SHA)
        self.assertEqual(result["proof"]["location"]["path"], fx.PATH)
        self.assertEqual(result["docs"]["location"]["path"], fx.DOC)
        self.assertEqual(result["binding_digest"], self.env.plan["binding_digest"])

    def test_pending_append(self):
        self.plan(append_text="chỉ khi chọn mẫu mới")
        for packet in self.packets:
            self.assertEqual(packet["reports"][-1], ["pending_append", "chỉ khi chọn mẫu mới"])

    def test_verified_append_once(self):
        self.env.append()
        self.env.access["methods"]["O2"] = ["context"]
        result = self.plan()
        self.assertNotEqual(result["binding_digest"], self.env.plan["binding_digest"])
        for packet in self.packets:
            self.assertEqual(packet["reports"].count(["append", "vẫn bị"]), 1)

    def test_denied(self):
        for kw in (dict(authorize=lambda: False), dict(allowed_refs={"tab"}),
                   dict(actions=[self.action] * 2), dict(max_bytes=1),
                   dict(actions=[dict(self.action, action="save")])):
            with self.subTest(kw=kw), self.assertRaises(ValueError):
                self.plan(**kw)
        self.assertFalse(self.packets)

    def test_forged(self):
        self.override = {"proof_ref": "evidence:" + "0" * 64}
        with self.assertRaises(ValueError):
            self.plan()
        self.assertEqual(len(self.packets), 2)

    def test_injected_selector(self):
        self.override = {"selector": "#unsafe"}
        with self.assertRaises(ValueError):
            self.plan()
        self.assertEqual(len(self.packets), 2)

    def test_revocation(self):
        with self.assertRaises(ValueError):
            self.plan(authorize=lambda: not self.packets)
        self.assertEqual(len(self.packets), 1)


if __name__ == "__main__":
    unittest.main()

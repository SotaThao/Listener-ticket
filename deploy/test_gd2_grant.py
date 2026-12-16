"""The installed approval has exactly the fields used by the actor and planner."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tg_triage import bug_actor

from .gd2 import grant
from .gd2 import provision as p

NOW = 1800000000
ACTION = dict(action="select_tab", target_ref="t1", subject_ref="s1", control_ref="c1")
OPTIONS = [dict(ACTION, path="src/dashboard/services.tsx")]
POLICY = dict(approval="ab" * 16, start=NOW, end=NOW + 900, max_jobs=2, views=[dict(action=ACTION)])


class ApprovalTests(unittest.TestCase):
    def test_round_trip_approved_json_and_ticket(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(grant.time, "time", return_value=NOW):
            root = Path(folder)
            policy, options = root / "owner.json", root / "planner.json"
            policy.write_text(json.dumps(POLICY))
            options.write_text(json.dumps(OPTIONS))
            layout = p.Layout(root)
            layout.real(p.POLICY).parent.mkdir(parents=True)
            for folder in ("/var/lib/gd2play/claims", p.VAULT + "/worker/claims", p.VAULT + "/worker/receipts"):
                layout.real(folder).mkdir(parents=True)
            with patch.object(p, "ancestor_problems", return_value=[]):
                p.approval(layout, policy, options, install=True)
            installed = grant.load_json(layout.real(p.POLICY))
            self.assertEqual(installed, POLICY)
            self.assertEqual(grant.load_json(layout.real(p.ACTIONS)), OPTIONS)
            ticket = dict(approval=POLICY["approval"], job="a" * 64, run="f" * 32, deadline=NOW + 200,
                          action=ACTION, kind="gd2", policy=bug_actor.digest(POLICY))
            self.assertEqual(bug_actor.checked(installed, ticket), POLICY["views"][0])
            for folder in ("/var/lib/gd2play/claims", p.VAULT + "/worker/claims"):
                claim = layout.real(folder) / (POLICY["approval"] + "-gd2-" + ticket["job"])
                claim.write_text("claimed")
                with self.assertRaisesRegex(p.Refuse, "already claimed"):
                    p.approval(layout, policy, options, install=True)
                claim.unlink()
            (layout.real(p.VAULT + "/worker/receipts") / ticket["run"]).write_text(json.dumps(dict(ticket=ticket)))
            with self.assertRaisesRegex(p.Refuse, "already recorded"):
                p.approval(layout, policy, options, install=True)
            p.approval(layout, policy, options)  # Normal restart must still allow publishing stored captures.
            policy.write_text('{"start": 1,"start": 2}')
            with self.assertRaises(grant.GrantError):
                p.approval(layout, policy, options, install=True)
            self.assertEqual(grant.load_json(layout.real(p.POLICY)), POLICY)

    def test_unlimited_is_explicit_and_does_not_extend_the_window(self):
        p = dict(POLICY, max_jobs="unlimited")
        grant.validate(p, OPTIONS, now=NOW)
        with self.assertRaises(grant.GrantError):
            grant.validate(p, OPTIONS, now=p["end"])
        for bad in ("Unlimited", "unlimited ", "0", None, 1.0):
            with self.assertRaises(grant.GrantError):
                grant.validate(dict(p, max_jobs=bad), OPTIONS, now=NOW)

    def test_invalid_approvals(self):
        for change in (dict(approval="nothex"), dict(start=NOW + 1), dict(end=NOW), dict(max_jobs=0),
                       dict(max_jobs=True), dict(max_jobs=100001), dict(chat=1), dict(sender=3), dict(views=[]),
                       dict(views=POLICY["views"] * 2), dict(views=[dict(action=dict(ACTION, control_ref="other"))])):
            with self.subTest(change=change), self.assertRaises(grant.GrantError):
                grant.validate(dict(POLICY, **change), OPTIONS, now=NOW)

    def test_invalid_options(self):
        for options in ([], OPTIONS * 2, [dict(OPTIONS[0], target_ref="s1")], [dict(OPTIONS[0], action="click")],
                        [dict(OPTIONS[0], subject_ref="a b")], *([dict(OPTIONS[0], path=path)] for path in
                        ("/dashboard", "a//b", "a/./b", "a/../b", "a\\b", "C:x", "a\nb", "", "a" * 513))):
            with self.subTest(options=options), self.assertRaises(grant.GrantError):
                grant.validate(POLICY, options, now=NOW)

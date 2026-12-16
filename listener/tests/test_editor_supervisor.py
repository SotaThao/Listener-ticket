"""The lifecycle boundary. Unit control is simulated here, the SQLite ledger is real."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from tg_triage import editor_receipts as e
from tg_triage.editor_supervisor import SupervisedEditor, UserUnits, _group, _restore
from tests import test_editor_cutover as cut


ARGS = ("/opt/agentfleet/gd2/bin/bwrap", "--unshare-net", "--die-with-parent", "--clearenv",
        "--unshare-pid", "--unshare-ipc", "--new-session")
UNIT = "tg-editor-" + "e" * 32 + ".service"
IDENT = "a" * 32


class Process(cut.Session):
    def call(self, op, **q):
        c = self.case
        c.assertFalse(c.store.connection.in_transaction)
        c.assertFalse(c.pipe._lock._is_owned())
        if op == "identity":
            return dict(ok=True, invocation=IDENT, pid=1234)
        if op == "begin":
            row = c.store.connection.execute("SELECT data FROM editor_jobs WHERE slot=1").fetchone()
            m = json.loads(row[0])["monitor"]
            c.assertEqual(m["invocation"]["id"], q["invocation"])
            c.calls.append(op)
            return dict(ok=True)
        if op == "observe":
            c.calls.append(op)
            return dict(ok=True, request=q["request"], repo=cut.REPO, repo_id=1411467012,
                        actor=cut.ACTOR, visibility="private", issue=42, comment=None, matches=1,
                        title=c.draft.title, body=c.body,
                        media=[[cut.URL, c.asset.digest, c.asset.size]])
        return super().call(op, **q)


class Units:
    def __init__(self, case):
        self.c = case
        self.dead = False
        self.mismatch = False
        self.starts = []

    def launch(self, monitor, argv, timeout):
        self.starts.append((monitor["unit"], monitor["reader"]))
        return Process(self.c)

    def identify(self, unit, packet):
        e.need(not self.mismatch)
        return dict(id=IDENT, group="/test/" + unit)

    def gone(self, monitor):
        self.c.assertFalse(self.c.store.connection.in_transaction)
        self.c.assertFalse(self.c.pipe._lock._is_owned())
        return self.dead


class Lifecycle(unittest.TestCase):
    def setUp(self):
        c = self.c = cut.Cutover()
        c.setUp()
        self.addCleanup(c.doCleanups)
        c.path.chmod(0o600)
        self.units = Units(c)
        self.host = self.make()
        c.host = self.host

    def make(self, actor=cut.ACTOR, sandbox=lambda *_: ARGS, rehearsal=True):
        h = SupervisedEditor(self.c.store, repo=cut.REPO, repo_id=1411467012, actor=actor,
                             sandbox=sandbox, clock=lambda: self.c.clock,
                             approved=lambda p: True, rehearsal=rehearsal)
        h.units = self.units
        return h

    def record(self):
        return self.c.store.connection.execute("SELECT * FROM editor_jobs WHERE seq=1").fetchone()

    def interrupted(self, op):
        self.c.fail = op
        with patch("tg_triage.editor_supervisor.time.sleep"), self.assertRaises(e.Hold):
            self.c.send()
        self.c.fail = None
        row = self.record()
        self.assertEqual(row["slot"], 1)
        self.units.dead = True
        return row["intent"]

    def test_death_proof_before_release_and_restored_file(self):
        self.interrupted("fill")
        self.units.dead = False
        with patch("tg_triage.editor_supervisor.time.sleep"), self.assertRaises(e.Hold):
            self.make().recover()
        self.assertEqual(self.record()["slot"], 1)
        self.units.dead = True
        self.assertEqual(self.make().recover().next_step, "revalidate")
        self.assertIsNone(self.make().recover())
        self.c.host = self.make()
        self.assertEqual(self.c.send().issue, 42)
        self.assertEqual(self.c.restored, 1)
        self.assertEqual(self.c.calls.count("attach"), 1)

    def test_ambiguous_file_never_replayed_or_promoted_by_post_reader(self):
        intent = self.interrupted("missing")
        self.assertEqual(self.make().recover().next_step, "hold_file")
        with self.assertRaises(e.Hold):
            self.c.send()
        with self.assertRaises(e.Hold):
            self.make().observe_post(self.c.pipe, intent, number=42)
        self.assertEqual(len(self.units.starts), 1)
        self.assertIsNone(self.record()["slot"])
        other = e.Draft("", "<!-- tg:-1:3 -->\n\n![Test]({{file:0}})")
        self.c.draft = other
        self.assertEqual(self.c.send(key="second", route="append", labels=(), issue=77,
                                     marker="<!-- tg:-1:3 -->").issue, 77)

    def test_read_only_after_lost_post_and_expiry(self):
        intent = self.interrupted("readback")
        self.c.clock += 3600
        h = self.make()
        self.assertEqual(h.recover().next_step, "observe")
        with self.c.pipe._lock:
            state = h.observe_post(self.c.pipe, intent, number=42)
        self.assertEqual((state["phase"], state["media"]), ("done", "verified"))
        self.assertTrue({"token", "session", "monitor"}.isdisjoint(state))
        self.assertEqual([r for u, r in self.units.starts], [False, True])
        self.assertNotEqual(self.units.starts[0][0], self.units.starts[1][0])
        self.assertEqual(self.c.send().issue, 42)
        self.assertEqual(self.c.calls.count("press"), 1)

    def test_wrong_candidate_cannot_complete_post(self):
        intent = self.interrupted("readback")
        with self.assertRaises(e.Hold):
            self.make().observe_post(self.c.pipe, intent, number=41)
        self.assertEqual(self.record()["state"], "ambiguous")
        self.assertIsNone(self.record()["slot"])
        self.assertEqual(self.c.calls.count("press"), 1)

    def test_wrong_identity_no_start_and_no_write(self):
        self.units.mismatch = True
        self.units.dead = True
        with self.assertRaises(e.Hold):
            self.c.send()
        self.assertEqual(self.c.calls, [])
        self.assertIsNone(self.record()["slot"])

    def test_no_plain_ack_or_stale_monitor(self):
        self.interrupted("open")
        row = self.record()
        meta = json.loads(row["data"])["monitor"]
        plan = _restore(meta["plan"], row["intent"], row["plan"])
        for wrong in (None, dict(meta, unit=UNIT)):
            with self.assertRaises(e.Hold):
                self.host.ledger.stopped(plan, 1, confirmed=True, monitor=wrong)
        self.assertEqual(self.record()["slot"], 1)

    def test_mode_actor_and_corrupt_record_fail_closed(self):
        self.interrupted("open")
        for h in (self.make(actor="other"), self.make(rehearsal=False)):
            with self.assertRaises(e.Hold):
                h.recover()
        with self.c.store.transaction() as db:
            db.execute("UPDATE editor_jobs SET seal='invalid'")
        with self.assertRaises(e.Hold):
            self.make().recover()
        self.assertEqual(self.record()["slot"], 1)

    def test_unreadable_group_keeps_slot(self):
        self.interrupted("open")
        h = self.make()
        h.units = UserUnits()
        h.units._status = lambda _: dict(InvocationID="")
        original = Path.read_text
        def deny(path, *args, **kwargs):
            if path.name == "cgroup.events":
                raise PermissionError
            return original(path, *args, **kwargs)
        with patch.object(Path, "read_text", deny), self.assertRaises(e.Hold):
            h.recover()
        self.assertEqual(self.record()["slot"], 1)

    def test_exclusive_lock_between_two_hosts(self):
        with self.host._exclusive(), self.assertRaises(e.Hold):
            self.make().recover()
        self.assertIsNone(self.make().recover())

    def test_wrong_lock_file_or_permissions_stop(self):
        self.host._file.symlink_to(self.c.path)
        with self.assertRaises(e.Hold):
            self.host.recover()
        self.host._file.unlink()
        self.c.path.chmod(0o640)
        with self.assertRaises(e.Hold):
            self.host.recover()

    def test_sandbox_required(self):
        self.units.dead = True
        self.c.host = self.make(sandbox=lambda *_: ("/bin/false",))
        with self.assertRaises(e.Hold):
            self.c.send()
        self.assertEqual(self.units.starts, [])

    def test_expired_does_not_restart(self):
        self.interrupted("open")
        self.c.clock += 400
        self.assertEqual(self.make().recover().next_step, "expired")
        with self.assertRaises(e.Hold):
            self.c.send()
        self.assertEqual(len(self.units.starts), 1)


class GroupProof(unittest.TestCase):
    def setUp(self):
        self.units = UserUnits()
        self.fields = dict(Id=UNIT, InvocationID="", LoadState="not-found", ActiveState="inactive",
                           SubState="dead", MainPID="0", ControlGroup="")
        self.units._status = lambda _: self.fields
        self.m = dict(unit=UNIT, invocation=dict(id=IDENT, group="/test/" + UNIT))

    def test_reused_invocation_is_never_ours(self):
        self.fields["InvocationID"] = "b" * 32
        with self.assertRaises(e.Hold):
            self.units.gone(self.m)

    def test_unreadable_or_malformed_group_is_a_hold(self):
        with patch.object(Path, "read_text", side_effect=PermissionError), self.assertRaises(e.Hold):
            self.units.gone(self.m)
        with patch.object(Path, "read_text", return_value="bad"), self.assertRaises(e.Hold):
            self.units.gone(self.m)

    def test_dead_main_pid_is_insufficient(self):
        with patch.object(Path, "read_text", return_value="populated 1\n"):
            self.assertFalse(self.units.gone(self.m))
        with patch.object(Path, "read_text", return_value="populated 0\n"):
            self.fields["ActiveState"] = "deactivating"
            self.assertFalse(self.units.gone(self.m))
            self.fields["ActiveState"] = "inactive"
            self.assertTrue(self.units.gone(self.m))

    def test_cgroup_path_is_constrained(self):
        for name in ("../" + UNIT, "/../" + UNIT, "//" + UNIT, "/foo/system.service"):
            with self.assertRaises(e.Hold):
                _group(name, UNIT)

    def test_manager_unavailable_does_not_confirm_exit(self):
        with patch("subprocess.run", side_effect=OSError), self.assertRaises(e.Hold):
            UserUnits().gone(self.m)

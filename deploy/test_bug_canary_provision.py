"""Pure helpers of deploy/bug_canary/provision.py, run against a fake root directory (never the real host)."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

# deploy/bug_canary/ is a package (proxy, grant), so deploy.bug_canary would not resolve to the script.
_spec = importlib.util.spec_from_file_location("bug_canary_provision", Path(__file__).with_name("bug_canary") / "provision.py")
bc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bc)


def state(session=None, domain="github.com"):
    cookies = [] if session is None else [dict(name="user_session", value=session, domain=domain)]
    return dict(cookies=cookies, origins=[])


class ProvisionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.layout = bc.Layout(self.root)

    def write(self, name, value):
        path = self.root / name
        path.write_text(json.dumps(value))
        return path

    def test_main_service_paths_are_forbidden(self):
        for path in ("/opt/agentfleet/listener", "/opt/agentfleet/listener/.venv/bin/python",
                     "/etc/tg-triage/listener.toml", "/etc/systemd/system/tg-triage.service",
                     "/etc/systemd/system/tg-triage.service.d/codex-app.conf", "/etc/tg-triage/secrets/gh-token",
                     "/var/lib/agentfleet/tg/triage.sqlite3"):
            with self.subTest(path=path):
                self.assertTrue(bc.forbidden(path))
                with self.assertRaises(bc.Refuse):
                    self.layout.real(path)

    def test_dot_dot_and_slash_tricks_are_forbidden(self):
        for path in ("/etc/tg-bug/../tg-triage/listener.toml", "/opt/agentfleet/tg-bug/../listener/x",
                     "//etc//tg-triage//listener.toml", "/etc/tg-triage/./secrets/gh-token", "/run/tg-bug/../x"):
            with self.subTest(path=path):
                self.assertTrue(bc.forbidden(path))

    def test_canary_paths_stay_allowed(self):
        for path in ("/etc/tg-triage/bug-grant.json", "/opt/agentfleet/tg-bug/proxy.py", "/run/tg-bug/qa.json",
                     "/etc/systemd/system/tg-bug.service"):
            with self.subTest(path=path):
                self.assertFalse(bc.forbidden(path))

    def test_write_root_file_does_not_follow_a_planted_temp_symlink(self):
        target = self.root / "victim"
        target.write_text("keep")
        dest = self.root / "etc" / "tg-triage" / "bug-capture.json"
        dest.parent.mkdir(parents=True)
        try:
            os.symlink(target, dest.with_name(dest.name + ".new"))
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable")
        bc.write_root_file(self.layout, "/etc/tg-triage/bug-capture.json", b"{}", 0o644)
        self.assertEqual(target.read_text(), "keep")
        self.assertEqual(dest.read_bytes(), b"{}")

    def test_canary_paths_are_allowed(self):
        for path in (bc.GRANT, bc.POLICY, bc.CONFIG, bc.STATE + "/qa.json", bc.OPT + "/.venv", bc.GD2 + "/kit",
                     "/etc/systemd/system/tg-bug.service", bc.TMPFILES):
            with self.subTest(path=path):
                self.assertFalse(bc.forbidden(path))
        self.assertEqual(self.layout.real(bc.GRANT), self.root / "etc" / "tg-triage" / "bug-grant.json")

    def test_every_unit_is_a_tg_bug_unit_and_systemctl_refuses_main(self):
        self.assertTrue(all(u.startswith("tg-bug") for u in bc.UNITS))
        for unit in ("tg-triage.service", "tg-triage-admin.service", "ollama.service", "tg-triage-codex-app.socket"):
            with self.subTest(unit=unit), mock.patch.object(bc, "run") as run, self.assertRaises(bc.Refuse):
                bc.ctl("restart", unit)
                run.assert_not_called()
        with mock.patch.object(bc, "run") as run:
            bc.ctl("stop", "tg-bug.service")
            run.assert_called_once()

    @unittest.skipUnless(os.name == "posix", "owner and mode bits need POSIX")
    def test_ancestor_problems(self):
        (self.root / "etc" / "tg-triage").mkdir(parents=True)
        owner = os.getuid()
        for item in (self.root, self.root / "etc", self.root / "etc" / "tg-triage"):
            item.chmod(0o755)
        self.assertEqual(bc.ancestor_problems(self.layout, "/etc/tg-triage/bug-grant.json", owner), [])
        (self.root / "etc").chmod(0o775)
        self.assertEqual(len(bc.ancestor_problems(self.layout, "/etc/tg-triage/bug-grant.json", owner)), 1)
        self.assertTrue(bc.ancestor_problems(self.layout, "/etc/tg-triage", owner + 1))
        (self.root / "etc").chmod(0o755)
        (self.root / "link").symlink_to(self.root / "etc")
        self.assertTrue(bc.ancestor_problems(self.layout, "/link/tg-triage", owner))

    def test_manifest_hashes_files_and_symlink_targets(self):
        folder = self.root / "tree"
        (folder / "sub").mkdir(parents=True)
        (folder / "a.txt").write_bytes(b"abc")
        (folder / "sub" / "b.txt").write_bytes(b"")
        result = bc.manifest(folder)
        self.assertEqual(result, {
            "a.txt": "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
            "sub/b.txt": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"})
        self.assertEqual(bc.manifest(folder), result)

    def test_state_files_need_two_different_github_accounts(self):
        nexora = self.write("n.json", dict(cookies=[dict(name="t", value="x", domain="nexoratouch.com")], origins=[]))
        qa, writer = self.write("qa.json", state("one")), self.write("w.json", state("two"))
        bc.check_state_files(qa, writer, nexora)
        for bad_writer in (state("one"), state(None), state("two", ".example.com"),
                           dict(cookies=[dict(name="user_session", value=v, domain="github.com") for v in "ab"], origins=[])):
            with self.subTest(writer=bad_writer), self.assertRaises(bc.Refuse):
                bc.check_state_files(qa, self.write("bad.json", bad_writer), nexora)
        with self.assertRaises(bc.Refuse):
            bc.check_state_files(qa, writer, self.write("bad.json", [1]))

    def test_install_file_sets_owner_mode_and_leaves_no_temp(self):
        (self.root / "run" / "tg-bug").mkdir(parents=True)
        source = self.write("src.json", state("one"))
        calls = []
        bc.install_file(self.layout, source, bc.STATE + "/qa.json", 994, 0o600, chown=lambda *a: calls.append(a))
        dest = self.root / "run" / "tg-bug" / "qa.json"
        self.assertEqual(json.loads(dest.read_text()), state("one"))
        if os.name == "posix":
            self.assertEqual(dest.stat().st_mode & 0o777, 0o600)
        self.assertEqual((calls[0][1], calls[0][2]), (994, -1))
        self.assertEqual([p.name for p in dest.parent.iterdir()], ["qa.json"])
        with self.assertRaises(bc.Refuse):
            bc.install_file(self.layout, source, "/etc/tg-triage/listener.toml", 0, 0o600, chown=lambda *a: None)

    def test_rollback_deletes_grant_first_and_only_touches_canary(self):
        (self.root / "etc" / "tg-triage").mkdir(parents=True)
        (self.root / "run" / "tg-bug").mkdir(parents=True)
        grant, main = self.root / "etc/tg-triage/bug-grant.json", self.root / "etc/tg-triage/listener.toml"
        grant.write_text("{}")
        main.write_text("main")
        for name in bc.AUTH:
            (self.root / "run/tg-bug" / name).write_text("x")
        order = []

        def fake_run(*cmd, **kwargs):
            order.append((cmd, grant.exists()))
            return mock.Mock(stdout="")
        bc.FAILED.clear()
        with mock.patch.object(bc, "run", fake_run):
            bc.rollback(self.layout)
        self.assertFalse(grant.exists())
        self.assertTrue(order and all(not existed for _, existed in order), "grant must be gone before any stop")
        self.assertEqual(main.read_text(), "main")
        self.assertFalse(any((self.root / "run/tg-bug" / n).exists() for n in bc.AUTH))
        self.assertTrue(any("disable-linger" in cmd for cmd, _ in order))
        self.assertFalse(any("tg-triage" in " ".join(cmd) for cmd, _ in order))
        self.assertEqual(bc.FAILED, [])


if __name__ == "__main__":
    unittest.main()

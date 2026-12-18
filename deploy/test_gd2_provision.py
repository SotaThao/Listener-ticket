"""Offline GD2 deployment contracts. No host login, systemd, browser or root required."""
import argparse
import configparser
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import fields
import errno
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import tomllib
import unittest
from unittest import mock

from tg_triage import gd2_browser
from tg_triage.config import Gd2Config, parse_gd2
from .gd2 import provision as bc

EXAMPLE = bc.SOURCE / "config/listener.example.toml"
LOGIN = "Company-Login"


def example_with_gd2():
    base, heading, block = EXAMPLE.read_text(encoding="utf8").partition("# [gd2]\n")
    if not heading:
        raise AssertionError("expected a commented [gd2] example")
    return base + "[gd2]\n" + "".join(line.removeprefix("# ") for line in block.splitlines(keepends=True))


def state(session=None, domain="github.com", login=LOGIN):
    cookies = [] if session is None else [dict(name="user_session", value=session, domain=domain)]
    return dict(cookies=cookies, origins=[], login=login)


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
        for path in ("/etc/tg-gd2/../tg-triage/listener.toml", "/opt/agentfleet/tg-gd2/../listener/x",
                     "//etc//tg-triage//listener.toml", "/etc/tg-triage/./secrets/gh-token", "/run/tg-gd2/../x"):
            with self.subTest(path=path):
                self.assertTrue(bc.forbidden(path))

    def test_every_unit_is_a_tg_gd2_unit_and_systemctl_refuses_main(self):
        self.assertTrue(all(u.startswith("tg-gd2") for u in bc.UNITS))
        for unit in ("tg-triage.service", "tg-triage-admin.service", "ollama.service", "tg-triage-codex-app.socket"):
            with self.subTest(unit=unit), mock.patch.object(bc, "run") as run, self.assertRaises(bc.Refuse):
                bc.ctl("restart", unit)
                run.assert_not_called()
        with mock.patch.object(bc, "run") as run:
            bc.ctl("stop", "tg-gd2-worker.service")
            run.assert_called_once()

    @unittest.skipUnless(os.name == "posix", "owner and mode bits need POSIX")
    def test_ancestor_problems(self):
        (self.root / "etc" / "tg-triage").mkdir(parents=True)
        owner = os.getuid()
        for item in (self.root, self.root / "etc", self.root / "etc" / "tg-triage"):
            item.chmod(0o755)
        self.assertEqual(bc.ancestor_problems(self.layout, "/etc/tg-triage/capture.json", owner), [])
        (self.root / "etc").chmod(0o775)
        self.assertEqual(len(bc.ancestor_problems(self.layout, "/etc/tg-triage/capture.json", owner)), 1)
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

    def test_repeat_stage_check_manifest_and_preserve_old_on_failed_validation(self):
        runtime, dest = self.root / "runtime", self.layout.real(bc.GD2)
        dest.parent.mkdir(parents=True)
        (runtime / "node_modules").mkdir(parents=True)
        (runtime / "browsers").mkdir()
        (runtime / "package.json").write_text("{}")
        node = self.write("node", "node22")
        with (mock.patch.object(bc, "NODE", node), mock.patch.object(os, "lchown", create=True),
              mock.patch.object(bc, "BWRAP_SOURCE", self.write("bwrap", "test-bwrap")),
              mock.patch.object(bc, "require_idle"), mock.patch.object(bc, "check_source"),
              mock.patch.object(bc, "check_seal"), mock.patch.object(bc, "ancestor_problems", return_value=[])):
            for _ in range(2):
                bc.stage(self.layout, bc.SOURCE, runtime, self.root)
                bc.verify_runtime(self.layout)
            self.assertIn("bin/bwrap", json.loads((dest / "MANIFEST.json").read_text()))
            if os.name == "posix":
                self.assertEqual((dest / "bin/bwrap").stat().st_mode & 0o777, 0o700)
            self.assertEqual({f.name for f in (dest / "kit").iterdir()}, set(bc.KIT))
            original = (dest / "node").read_bytes()
            node.write_bytes(b"new")
            with mock.patch.object(bc, "verify_runtime", side_effect=bc.Refuse), self.assertRaises(bc.Refuse):
                bc.stage(self.layout, bc.SOURCE, runtime, self.root)
            self.assertEqual((dest / "node").read_bytes(), original)
            (dest / "kit/live.mjs").write_bytes(b"tamper")
            with self.assertRaises(bc.Refuse):
                bc.verify_runtime(self.layout)

    def test_install_does_not_start_or_enable_services(self):
        self.layout.real(bc.TMPFILES).parent.mkdir(parents=True)
        self.layout.real(bc.UNIT_DIR + "/" + bc.MAIN).parent.mkdir(parents=True)
        config = self.root / bc.CONFIG.lstrip("/")
        config.parent.mkdir(parents=True)
        config.write_text(example_with_gd2(), encoding="utf8")
        with (mock.patch.object(bc, "ancestor_problems", return_value=[]),
              mock.patch.object(bc, "check_vault") as vault, mock.patch.object(bc, "verify_runtime"),
              mock.patch.object(bc, "configure_bwrap") as group,
              mock.patch.object(bc, "check_directories"), mock.patch.object(bc, "run") as run):
            config.write_text(example_with_gd2().replace("gateway.session", "elsewhere.session"), encoding="utf8")
            with self.assertRaises(bc.Refuse):
                bc.install(self.layout)
            self.assertFalse(self.layout.real(bc.TMPFILES).exists())
            config.write_text(example_with_gd2(), encoding="utf8")
            bc.install(self.layout)
            vault.assert_called_once_with(self.layout, create=True)
            group.assert_called_once_with(self.layout)
            self.assertEqual(set(bc.MASKS), {"tg-triage.service", "tg-triage-admin.service"})
            for unit, logical in bc.MASKS.items():
                self.assertEqual(logical, f"/etc/systemd/system/{unit}.d/gd2-isolation.conf")
                self.assertIn("InaccessiblePaths=-/run/tg-gd2", self.layout.real(logical).read_text().splitlines())
            self.assertEqual(run.call_args_list, [
                mock.call("systemd-tmpfiles", "--create", bc.TMPFILES), mock.call("systemctl", "daemon-reload"),
                mock.call("loginctl", "enable-linger", "tglistener")])
            for name in bc.UNITS:
                self.assertTrue(self.layout.real(bc.UNIT_DIR + "/" + name).is_file())

    def test_both_running_services_must_have_hidden_mounts(self):
        (self.root / bc.UNIT_DIR.lstrip("/")).mkdir(parents=True)
        pids = {"tg-triage.service": 42, "tg-triage-admin.service": 51}
        hidden = {self.root / f"proc/{pid}/root/run/tg-gd2" for pid in pids.values()}

        def metadata(path):
            masked = path in hidden
            return argparse.Namespace(st_mode=0o40000 if masked else 0o40755, st_dev=1, st_ino=2 if masked else 1)

        with (mock.patch.object(bc, "ancestor_problems", return_value=[]),
              mock.patch.object(bc, "run", side_effect=lambda *cmd, **kw: mock.Mock(stdout=str(pids[cmd[-1]])))):
            bc.listener_mask(self.layout)
            with mock.patch.object(Path, "stat", autospec=True, side_effect=metadata):
                bc.check_listener_mask(self.layout)
                for unit, pid in pids.items():
                    path = self.root / f"proc/{pid}/root/run/tg-gd2"
                    hidden.remove(path)
                    with self.subTest(unit=unit), self.assertRaisesRegex(bc.Refuse, unit):
                        bc.check_listener_mask(self.layout)
                    hidden.add(path)
                pids["tg-triage-admin.service"] = 0
                with self.assertRaisesRegex(bc.Refuse, "tg-triage-admin"):
                    bc.check_listener_mask(self.layout)

    def test_upgrades_known_listener_drop_in_and_refuses_foreign_admin_mask(self):
        main, admin = (self.layout.real(bc.MASKS[unit]) for unit in ("tg-triage.service", "tg-triage-admin.service"))
        main.parent.mkdir(parents=True)
        content = bc.mask_content("tg-triage.service")
        previous = content.replace(b"InaccessiblePaths=-", b"InaccessiblePaths=")
        main.write_bytes(previous)
        with mock.patch.object(bc, "ancestor_problems", return_value=[]):
            bc.listener_mask(self.layout)
            self.assertEqual(main.read_bytes(), content)
            admin.write_bytes(b"custom")
            for remove in (True, False):
                with self.assertRaisesRegex(bc.Refuse, "tg-triage-admin"):
                    bc.listener_mask(self.layout, remove=remove)
                self.assertEqual(admin.read_bytes(), b"custom")
                self.assertEqual(main.read_bytes(), content)

    def test_stage_requires_idle_system_and_user_units(self):
        with (mock.patch.object(bc, "run") as run, mock.patch.object(bc, "as_user") as user,
              mock.patch.object(Path, "is_socket", return_value=True)):
            run.return_value.stdout = "tg-gd2-other.socket loaded active listening"
            with self.assertRaisesRegex(bc.Refuse, "tg-gd2"):
                bc.require_idle()
            user.assert_not_called()
            run.return_value.stdout = ""
            user.return_value.stdout = "tg-editor-abc.service loaded active running"
            with self.assertRaisesRegex(bc.Refuse, "tg-editor"):
                bc.require_idle()
            self.assertIn("tg-gd2-*", run.call_args.args)
            self.assertIn("tg-editor-*", user.call_args.args)
            user.return_value.stdout = ""
            bc.require_idle()
        with (mock.patch.object(bc, "run") as run, mock.patch.object(Path, "is_socket", return_value=False)):
            run.side_effect = [mock.Mock(stdout=""), mock.Mock(stdout="active")]
            with self.assertRaisesRegex(bc.Refuse, "cannot inspect"):
                bc.require_idle()

    def test_source_matches_commit_and_role(self):
        sha = "a" * 40
        with mock.patch.object(bc, "run") as run:
            run.return_value.stdout = sha + "\n"
            for service, commit in (("listener", "b" * 40), ("nailhub", sha)):
                self.write("build.json", dict(service=service, commit=commit))
                with self.assertRaises(bc.Refuse):
                    bc.check_source(self.root, self.root)
            self.write("build.json", dict(service="listener", commit=sha))
            bc.check_source(self.root, self.root)
            self.assertIn("diff", run.call_args.args)

    def test_bwrap_group_exact_membership_and_reversal(self):
        binary = self.layout.real(bc.BWRAP)
        binary.parent.mkdir(parents=True)
        binary.write_bytes(b"stamp")
        record = self.layout.real(bc.GROUP_RECORD)
        record.parent.mkdir(parents=True)
        group = argparse.Namespace(gr_gid=933, gr_mem=["tglistener", "gd2play"])
        grp, pwd = mock.Mock(), mock.Mock()
        grp.getgrnam.side_effect = [KeyError(), group, group]
        pwd.getpwall.return_value = []
        with (mock.patch.dict(sys.modules, {"grp": grp, "pwd": pwd}),
              mock.patch.object(bc, "ancestor_problems", return_value=[]), mock.patch.object(bc, "run") as run,
              mock.patch.object(bc, "BWRAP_SOURCE", binary), mock.patch.object(os, "chown", create=True) as owner):
            bc.configure_bwrap(self.layout)
            self.assertEqual(record.read_text(), "933")
            owner.assert_called_once_with(binary, 0, 933)
            self.assertEqual(run.call_args_list, [mock.call("groupadd", "--system", bc.BWRAP_GROUP),
                                                 mock.call("gpasswd", "-M", "tglistener,gd2play", bc.BWRAP_GROUP)])
            if os.name == "posix":
                self.assertEqual(binary.stat().st_mode & 0o777, 0o750)
            grp.getgrnam.side_effect = None
            grp.getgrnam.return_value = group
            bc.configure_bwrap(self.layout)
            group.gr_mem.append("unrelated")
            with self.assertRaises(bc.Refuse):
                bc.configure_bwrap(self.layout)
            group.gr_mem.pop()
            pwd.getpwall.return_value = [argparse.Namespace(pw_gid=933)]
            with self.assertRaises(bc.Refuse):
                bc.group_id(self.layout)
            pwd.getpwall.return_value = []
            bc.configure_bwrap(self.layout, remove=True)
            owner.assert_called_with(binary, 0, 0)
            run.assert_called_with("groupdel", bc.BWRAP_GROUP)
            self.assertFalse(record.exists())
            with self.assertRaisesRegex(bc.Refuse, "refusing to adopt"):
                bc.configure_bwrap(self.layout)

    def test_existing_profile_attachments_block_installation(self):
        path = self.layout.real(bc.PROFILE)
        path.parent.mkdir(parents=True)
        other = path.with_name("other")
        with mock.patch.object(bc, "ancestor_problems", return_value=[]):
            for header in (f'profile other "{bc.BWRAP}" flags=(unconfined)', f'profile {bc.BWRAP}',
                           bc.BWRAP, 'profile other /opt/agentfleet/gd2/**', '/{opt,srv}/agentfleet/gd2/bin/bwrap'):
                other.write_text(header + " {\n  userns,\n}\n")
                with self.subTest(header=header), self.assertRaisesRegex(bc.Refuse, "conflicting"):
                    bc.apparmor(self.layout, False)
                self.assertFalse(path.exists())
            other.write_text(f"# {bc.BWRAP} {{\nprofile other /usr/bin/bwrap {{\n {bc.BWRAP} ix,\n}}\n")
            bc.check_attachments(self.layout)

    def test_rollback_attempts_each_file_and_preserves_mask_when_unlink_fails(self):
        folder = self.layout.real(bc.STATE)
        folder.mkdir(parents=True)
        (folder / "qa.json").mkdir()
        for name in ("writer.json", "nexora.json"):
            (folder / name).write_bytes(b"private")
        with (mock.patch.object(bc, "Layout", return_value=self.layout), mock.patch.object(bc, "need_root"),
              mock.patch.object(bc, "ancestor_problems", return_value=[]), mock.patch.object(bc, "run"),
              mock.patch.object(bc, "configure_bwrap"), mock.patch.object(bc, "stop") as stop,
              redirect_stderr(io.StringIO())):
            (self.root / bc.UNIT_DIR.lstrip("/")).mkdir(parents=True)
            bc.listener_mask(self.layout)
            def broken_stop():
                self.assertEqual([p.name for p in folder.iterdir()], ["qa.json"])
                raise OSError("systemd unavailable")
            stop.side_effect = broken_stop
            self.assertEqual(bc.main(["rollback"]), 1)
            stop.assert_called_once()
            self.assertTrue(all(self.layout.real(p).exists() for p in bc.MASKS.values()))

    def test_two_logins_one_actor(self):
        qa = self.write("qa", state("one"))
        nexora = self.write("nx", dict(cookies=[], origins=[dict(origin="https://nexoratouch.com")]))
        for value in (state("two", ".github.com"), dict(cookies=[
                dict(name="user_session", value="two", domain="github.com"),
                dict(name="dotcom_user", value=LOGIN, domain=".github.com")], origins=[])):
            writer = self.write("writer", value)
            self.assertEqual(bc.check_state_files(qa, writer, nexora, LOGIN)["writer.json"], writer.read_bytes())
        for bad in (state("one"), state("two", login="other"), state(None), state("two", ".other.test"),
                    state("two", login=None), dict(state("two"), cookies=state("two")["cookies"] * 2),
                    dict(state("two"), cookies=state("two")["cookies"] + [
                        dict(name="dotcom_user", value="other", domain="github.com")])):
            with self.subTest(bad=bad), self.assertRaises(bc.Refuse):
                bc.check_state_files(qa, self.write("bad", bad), nexora, LOGIN)
        with self.assertRaises(bc.Refuse):
            bc.check_state_files(qa, writer, nexora, "wrong")
        for bad in ([], state("xx"), state()):
            with self.assertRaises(bc.Refuse):
                bc.check_state_files(qa, writer, self.write("bad", bad), LOGIN)

    def test_state_install_validates_before_copy(self):
        path = self.root / bc.CONFIG.lstrip("/")
        path.parent.mkdir(parents=True)
        path.write_text(example_with_gd2().replace("replace-with-company-login", LOGIN), encoding="utf8")
        with self.assertRaises(bc.Refuse):
            bc.settings(self.layout, enabled=True)
        args = argparse.Namespace(qa=self.write("q", state("one")), writer=self.write("w", state("two")),
                                  nexora=self.write("n", state("token", ".nexoratouch.com")))
        folder = self.layout.real(bc.STATE)
        folder.mkdir(parents=True)
        with (mock.patch.object(bc, "ancestor_problems", return_value=[]), mock.patch.object(bc, "run") as run,
              mock.patch.object(bc, "check_listener_mask") as isolation,
              mock.patch.object(os, "chown", create=True) as owner):
            run.return_value.stdout = "ext4"
            with self.assertRaises(bc.Refuse):
                bc.install_state(self.layout, args)
            owner.assert_not_called()
            run.return_value.stdout = "tmpfs\n"
            isolation.side_effect = bc.Refuse("restart required")
            with self.assertRaises(bc.Refuse):
                bc.install_state(self.layout, args)
            owner.assert_not_called()
            isolation.side_effect = None
            bc.install_state(self.layout, args)
            self.assertEqual([c.args[1] for c in owner.call_args_list], [994, 994, 966])
            self.assertEqual({p.name for p in folder.iterdir()}, set(bc.AUTH))
            if os.name == "posix":
                self.assertTrue(all(p.stat().st_mode & 0o777 == 0o600 for p in folder.iterdir()))
            args.writer.write_bytes(args.qa.read_bytes())
            with self.assertRaises(bc.Refuse):
                bc.install_state(self.layout, args)
            self.assertEqual(json.loads((folder / "writer.json").read_bytes()), state("two"))

    def test_apparmor_reversible_and_preserves_foreign_file(self):
        path = self.layout.real(bc.PROFILE)
        path.parent.mkdir(parents=True)
        with (mock.patch.object(bc, "ancestor_problems", return_value=[]), mock.patch.object(bc, "run") as run,
              mock.patch.object(bc, "check_private_binary"),
              mock.patch.object(bc, "aa_loaded", side_effect=[False, True])):
            bc.apparmor(self.layout, False)
            self.assertIn(bc.BWRAP.encode(), path.read_bytes())
            self.assertNotIn(b"/usr/bin/bwrap", path.read_bytes())
            self.assertIn(b"userns,", path.read_bytes())
            bc.apparmor(self.layout, False)
            bc.apparmor(self.layout, True)
            bc.apparmor(self.layout, True)
            self.assertFalse(path.exists())
            self.assertEqual([c.args[1] for c in run.call_args_list], ["-r", "-r", "-R"])
            path.write_bytes(b"another profile")
            for flag in (False, True):
                with self.assertRaises(bc.Refuse):
                    bc.apparmor(self.layout, flag)
            self.assertEqual(path.read_bytes(), b"another profile")

    def test_preflight_probes_both_uids_even_on_failure_and_never_writes(self):
        with (mock.patch.object(bc, "as_user", side_effect=bc.Refuse("denied")) as probe,
              mock.patch.object(bc, "write_file") as write):
            for label, action in bc.checks(self.layout):
                if label.startswith(("bwrap", "offline Chromium")):
                    with self.assertRaises(bc.Refuse):
                        action()
            self.assertEqual([c.args[0] for c in probe.call_args_list], ["tglistener", "gd2play"] * 2)
            for call in probe.call_args_list:
                self.assertEqual(call.args[1], bc.BWRAP)
                self.assertIn("--cap-drop", call.args)
                self.assertIn("--unshare-user", call.args)
                self.assertIn("--disable-userns", call.args)
                self.assertEqual(call.args[call.args.index("--uid") + 1], str(bc.UIDS[call.args[0]]))
                if "/usr/bin/python3" in call.args:
                    self.assertEqual(call.args[-2], bc.USERNS_PROBE)
                    self.assertEqual(call.args[-1], str(bc.UIDS[call.args[0]]))
                self.assertIn("--unshare-net", call.args)
                self.assertNotIn(bc.STATE, " ".join(call.args))
            write.assert_not_called()

    def test_probe_requires_failed_nested_unshare_and_preserved_uid(self):
        status = "CapInh: 0\nCapPrm: 0\nCapEff: 0\nCapAmb: 0\n"
        with (mock.patch.object(sys, "argv", ["-c", "966"]),
              mock.patch.object(os, "getuid", create=True, return_value=966) as uid,
              mock.patch.object(os, "geteuid", create=True, return_value=966),
              mock.patch.object(os, "CLONE_NEWUSER", create=True, new=0x10000000),
              mock.patch.object(os, "unshare", create=True) as unshare,
              mock.patch.object(errno, "EUSERS", create=True, new=87),
              mock.patch("builtins.open", mock.mock_open(read_data=status))):
            for code in (errno.ENOSPC, errno.EPERM):
                unshare.side_effect = OSError(code, "denied")
                exec(bc.USERNS_PROBE, {})
                unshare.assert_called_with(os.CLONE_NEWUSER)
            unshare.side_effect = OSError(errno.EINVAL, "bad argument")
            with self.assertRaises(OSError):
                exec(bc.USERNS_PROBE, {})
            unshare.side_effect = None
            with self.assertRaisesRegex(SystemExit, "nested user namespace creation succeeded"):
                exec(bc.USERNS_PROBE, {})
            uid.return_value = 0
            with self.assertRaisesRegex(SystemExit, "unexpected sandbox uid"):
                exec(bc.USERNS_PROBE, {})

    def test_dry_run_and_start_order(self):
        with (mock.patch.object(bc, "run") as run, mock.patch.object(bc, "need_root") as root,
              mock.patch.object(bc, "write_file") as write):
            for cmd in ("preflight", "apparmor install", "stage", "install", "start --actors-only",
                        "install-state --qa q --writer w --nexora n", "start", "stop", "status",
                        "rollback --remove-linger --remove-apparmor"):
                with redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(bc.main(cmd.split() + ["--dry-run"]), 0)
                if cmd == "start":
                    plan = output.getvalue()
                    self.assertLess(plan.index("start proxy sockets"), plan.index("start " + bc.MAIN))
                elif cmd.startswith("start "):
                    self.assertNotIn(bc.MAIN, output.getvalue())
            root.assert_not_called()
            write.assert_not_called()
            run.assert_not_called()
        with (mock.patch.object(bc, "need_root"), mock.patch.object(bc, "checks", return_value=[]),
              mock.patch.object(bc, "readiness", side_effect=bc.Refuse("bad config")),
              mock.patch.object(bc, "ctl") as ctl, redirect_stderr(io.StringIO())):
            self.assertEqual(bc.main(["start"]), 1)
            ctl.assert_not_called()

    def test_rollback_scope_and_options(self):
        main = self.root / bc.CONFIG.lstrip("/")
        main.parent.mkdir(parents=True)
        main.write_text("unchanged")
        folder = self.layout.real(bc.STATE)
        folder.mkdir(parents=True)
        for name in (*bc.AUTH, "other"):
            (folder / name).write_text("x")
        with (mock.patch.object(bc, "ancestor_problems", return_value=[]), mock.patch.object(bc, "run") as run,
              mock.patch.object(bc, "configure_bwrap") as group,
              mock.patch.object(bc, "apparmor") as profile, mock.patch.object(Path, "is_socket", return_value=False)):
            for opts in (False, True):
                (self.root / bc.UNIT_DIR.lstrip("/")).mkdir(parents=True, exist_ok=True)
                bc.listener_mask(self.layout)
                args = argparse.Namespace(command="rollback", remove_linger=opts, remove_apparmor=opts)
                for _, action in bc.steps(args, self.layout):
                    action()
                self.assertEqual(run.call_args_list[:2], [mock.call("systemctl", op, *bc.UNITS) for op in ("stop", "disable")])
                self.assertEqual(any("disable-linger" in c.args for c in run.call_args_list), opts)
                self.assertEqual(profile.called, opts)
                self.assertFalse(any(self.layout.real(p).exists() for p in bc.MASKS.values()))
                group.assert_called_with(self.layout, remove=True)
                run.reset_mock()
        self.assertEqual(main.read_text(), "unchanged")
        self.assertEqual([p.name for p in folder.iterdir()], ["other"])


class UnitContracts(unittest.TestCase):
    def test_config_and_units(self):
        self.assertNotIn("gd2", tomllib.loads(EXAMPLE.read_text(encoding="utf8")))
        raw = tomllib.loads(example_with_gd2())
        table = raw["gd2"]
        self.assertEqual(set(table), {f.name for f in fields(Gd2Config)})
        self.assertFalse(table["enabled"] or table["publish"])
        cfg = parse_gd2(dict(table, enabled=True, publish=True))
        self.assertEqual(cfg.listener_db_path, raw["storage"]["db_path"])
        self.assertEqual((cfg.root, cfg.policy_path, cfg.state_dir, cfg.actions_path),
                         (bc.GD2, bc.POLICY, bc.STATE, bc.ACTIONS))
        self.assertEqual([p.as_posix() for p in (gd2_browser.ROOT, gd2_browser.POLICY, gd2_browser.STATE)],
                         [cfg.root, cfg.policy_path, cfg.state_dir])
        units = {}
        for name in bc.UNITS:
            # systemd ANDs repeated ConditionPathExists directives.
            unit = configparser.ConfigParser(interpolation=None, strict=False)
            unit.read(bc.SOURCE / "systemd" / name, encoding="utf8")
            self.assertNotIn("Install", unit)
            if name.endswith(".service"):
                self.assertEqual(unit["Service"]["ProtectSystem"], "strict")
                self.assertEqual(unit["Service"]["NoNewPrivileges"], "yes")
            units[name] = unit
        worker = units[bc.MAIN]["Service"]
        self.assertEqual(worker["User"], "tglistener")
        self.assertEqual(worker["ReadWritePaths"].split(), [bc.DB_DIR, "/run/agentfleet"])
        self.assertIn("agentfleet", worker["SupplementaryGroups"].split())
        self.assertIn("-" + bc.SESSION, worker["InaccessiblePaths"].split())
        self.assertIn(bc.LISTENER, worker["ReadOnlyPaths"].split())
        self.assertIn("tgcodex", worker["SupplementaryGroups"].split())
        self.assertEqual(worker["BindReadOnlyPaths"], "/run/user/994")
        self.assertEqual(worker["Restart"], "on-failure")
        self.assertEqual(worker["ExecStart"], f"{bc.PYTHON} -I -B -m tg_triage gd2-worker --config {bc.CONFIG}")
        text = (bc.SOURCE / "systemd/tg-gd2-tmpfiles.conf").read_text()
        for line in text.splitlines():
            if line.startswith("d "):
                self.assertFalse(bc.forbidden(line.split()[1]), line)
        self.assertIn(f"d {bc.DB_DIR} 0700 tglistener tglistener", text)
        self.assertIn(f"d {gd2_browser.VAULT.as_posix()} 0700 gd2store gd2store", text)
        for name, user in zip(bc.ACTORS, ("gd2store", "gd2play")):
            self.assertEqual(units[name]["Service"]["User"], user)
            self.assertIn(f"{bc.PYTHON} -I -B -m tg_triage.gd2_browser {user}", units[name]["Service"]["ExecStart"])
        for name, owner, site in zip(bc.SOCKETS, ("tglistener", "gd2play"), ("github", "nexora")):
            socket = units[name]["Socket"]
            self.assertEqual(socket["SocketUser"], owner)
            self.assertEqual(socket["SocketMode"], "0600")
            self.assertEqual(socket["ListenStream"], f"{bc.STATE}/{site}.sock")


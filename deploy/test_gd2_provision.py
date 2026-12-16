"""Offline GD2 deployment contracts. No host login, systemd, browser or root required."""
import argparse
import configparser
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import fields
import io
import json
import os
from pathlib import Path
import tempfile
import tomllib
import unittest
from unittest import mock

from tg_triage import bug_actor
from tg_triage.config import Gd2Config, parse_gd2
from .gd2 import provision as bc

EXAMPLE = bc.SOURCE / "config/listener.example.toml"
LOGIN = "Company-Login"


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
              mock.patch.object(bc, "check_seal"), mock.patch.object(bc, "ancestor_problems", return_value=[])):
            for _ in range(2):
                bc.stage(self.layout, bc.SOURCE, runtime)
                bc.verify_runtime(self.layout)
            self.assertEqual({f.name for f in (dest / "kit").iterdir()}, set(bc.KIT))
            original = (dest / "node").read_bytes()
            node.write_bytes(b"new")
            with mock.patch.object(bc, "verify_runtime", side_effect=bc.Refuse), self.assertRaises(bc.Refuse):
                bc.stage(self.layout, bc.SOURCE, runtime)
            self.assertEqual((dest / "node").read_bytes(), original)
            (dest / "kit/live.mjs").write_bytes(b"tamper")
            with self.assertRaises(bc.Refuse):
                bc.verify_runtime(self.layout)

    def test_install_does_not_start_or_enable_services(self):
        self.layout.real(bc.TMPFILES).parent.mkdir(parents=True)
        self.layout.real(bc.UNIT_DIR + "/" + bc.MAIN).parent.mkdir(parents=True)
        with (mock.patch.object(bc, "ancestor_problems", return_value=[]),
              mock.patch.object(bc, "check_directories"), mock.patch.object(bc, "run") as run):
            bc.install(self.layout)
            self.assertEqual(run.call_args_list, [
                mock.call("systemd-tmpfiles", "--create", bc.TMPFILES), mock.call("systemctl", "daemon-reload"),
                mock.call("loginctl", "enable-linger", "tglistener")])
            for name in bc.UNITS:
                self.assertTrue(self.layout.real(bc.UNIT_DIR + "/" + name).is_file())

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
        path.write_text(EXAMPLE.read_text(encoding="utf8").replace("replace-with-company-login", LOGIN), encoding="utf8")
        with self.assertRaises(bc.Refuse):
            bc.settings(self.layout, enabled=True)
        args = argparse.Namespace(qa=self.write("q", state("one")), writer=self.write("w", state("two")),
                                  nexora=self.write("n", state("token", ".nexoratouch.com")))
        folder = self.layout.real(bc.STATE)
        folder.mkdir(parents=True)
        with (mock.patch.object(bc, "ancestor_problems", return_value=[]), mock.patch.object(bc, "run") as run,
              mock.patch.object(os, "chown", create=True) as owner):
            run.return_value.stdout = "ext4"
            with self.assertRaises(bc.Refuse):
                bc.install_state(self.layout, args)
            owner.assert_not_called()
            run.return_value.stdout = "tmpfs\n"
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
              mock.patch.object(bc, "aa_loaded", side_effect=[False, True])):
            bc.apparmor(self.layout, False)
            self.assertIn(b"/usr/bin/bwrap", path.read_bytes())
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
                self.assertIn("--unshare-user", call.args)
                self.assertIn("--unshare-net", call.args)
                self.assertNotIn(bc.STATE, " ".join(call.args))
            write.assert_not_called()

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
              mock.patch.object(bc, "apparmor") as profile, mock.patch.object(Path, "is_socket", return_value=False)):
            for opts in (False, True):
                args = argparse.Namespace(command="rollback", remove_linger=opts, remove_apparmor=opts)
                for _, action in bc.steps(args, self.layout):
                    action()
                self.assertEqual(run.call_args_list[:2], [mock.call("systemctl", op, *bc.UNITS) for op in ("stop", "disable")])
                self.assertEqual(any("disable-linger" in c.args for c in run.call_args_list), opts)
                self.assertEqual(profile.called, opts)
                run.reset_mock()
        self.assertEqual(main.read_text(), "unchanged")
        self.assertEqual([p.name for p in folder.iterdir()], ["other"])


class UnitContracts(unittest.TestCase):
    def test_config_and_units(self):
        raw = tomllib.loads(EXAMPLE.read_text(encoding="utf8"))
        table = raw["gd2"]
        self.assertEqual(set(table), {f.name for f in fields(Gd2Config)})
        self.assertFalse(table["enabled"] or table["publish"])
        cfg = parse_gd2(dict(table, enabled=True, publish=True))
        self.assertEqual(cfg.listener_db_path, raw["storage"]["db_path"])
        self.assertEqual((cfg.root, cfg.policy_path, cfg.state_dir, cfg.actions_path),
                         (bc.GD2, bc.POLICY, bc.STATE, bc.ACTIONS))
        self.assertEqual([p.as_posix() for p in (bug_actor.ROOT, bug_actor.POLICY, bug_actor.STATE)],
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
        self.assertEqual(worker["ReadWritePaths"].split(), [bc.DB_DIR])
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
        self.assertIn(f"d {bug_actor.VAULT.as_posix()} 0700 gd2store gd2store", text)
        for name, user in zip(bc.ACTORS, ("gd2store", "gd2play")):
            self.assertEqual(units[name]["Service"]["User"], user)
            self.assertIn(f"{bc.PYTHON} -I -B -m tg_triage.bug_actor {user}", units[name]["Service"]["ExecStart"])
        for name, owner, site in zip(bc.SOCKETS, ("tglistener", "gd2play"), ("github", "nexora")):
            socket = units[name]["Socket"]
            self.assertEqual(socket["SocketUser"], owner)
            self.assertEqual(socket["SocketMode"], "0600")
            self.assertEqual(socket["ListenStream"], f"{bc.STATE}/{site}.sock")


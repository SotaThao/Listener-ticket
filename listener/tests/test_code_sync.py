"""Portable checks for S1 status, Git invocation and systemd contracts."""

import configparser
import io
import json
import os
import shlex
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stderr
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from tg_triage import code_sync_service as service, code_sync_status as status
from tg_triage.code_tools import GitOutput, GitTarget, ToolError, base_git_args


BE = "vlink-group/vlink-nexora"
FE = "vlink-group/vlink-nexora-fe"
MASTER = "refs/remotes/origin/master"
APP_MASTER = "refs/remotes/origin/app-master"
SHA = "1a" * 20
START = "2026-12-03T00:00:00Z"
FINISH = "2026-12-03T00:00:05.012345+00:00"


def repo_entry(github, path):
    refs = (MASTER, APP_MASTER) if github == FE else (MASTER,)
    return {
        "path": str(path),
        "url": f"https://github.com/{github}.git",
        "refspecs": [f"+refs/heads/{ref.rsplit('/', 1)[1]}:{ref}" for ref in refs],
    }


def repos_file(entries):
    content = []
    for github, fields in entries.items():
        content.append(f"[repos.{json.dumps(github)}]")
        content.extend(f"{key} = {json.dumps(value, ensure_ascii=False)}" for key, value in fields.items())
    return io.BytesIO("\n".join(content).encode("utf-8"))


def payload(repos=None):
    return {"v": 1, "started_at": START, "finished_at": FINISH,
            "repos": {BE: {"code": "ok", "refs": {MASTER: SHA}}} if repos is None else repos}


class StatusTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.path = self.root / "status.json"

    def read(self, value):
        self.path.write_text(json.dumps(value), encoding="utf-8")
        return status.read_sync_status(self.path)

    def test_reader_returns_utc_datetimes_and_per_repo_codes(self):
        self.assertEqual(status.DEFAULT_STATUS, "/var/lib/tg-triage-code-sync/status.json")
        self.assertEqual(status.SYNC_CODES, {"ok", "auth", "timeout", "fetch_failed", "invalid_repo"})
        for code in ("auth", "timeout", "fetch_failed", "invalid_repo"):
            loaded = self.read(payload({BE: {"code": code}, FE: {
                "code": "ok", "refs": {MASTER: SHA, APP_MASTER: SHA},
            }}))
            self.assertEqual(loaded.started_at, datetime(2026, 12, 3, tzinfo=timezone.utc))
            self.assertEqual(loaded.finished_at.isoformat(), FINISH)
            self.assertEqual(loaded.repos, {
                BE: status.RepoSync(BE, code, {}),
                FE: status.RepoSync(FE, "ok", {MASTER: SHA, APP_MASTER: SHA}),
            })

    def test_missing_unreadable_and_nonregular_snapshots(self):
        with self.assertRaisesRegex(status.SyncStatusError, "^missing$") as raised:
            status.read_sync_status(self.path)
        self.assertEqual(raised.exception.code, "missing")
        self.path.write_text("{}", encoding="utf-8")
        with patch.object(status.os, "open", side_effect=PermissionError("fake private diagnostic")):
            with self.assertRaisesRegex(status.SyncStatusError, "^unreadable$") as raised:
                status.read_sync_status(self.path)
        self.assertEqual(raised.exception.code, "unreadable")
        with self.assertRaisesRegex(status.SyncStatusError, "^invalid$"):
            status.read_sync_status(self.root)

    def test_rejects_duplicate_keys_nonfinite_invalid_utf8_and_trailing_json(self):
        raw = json.dumps(payload(), separators=(",", ":")).encode()
        for invalid in (raw.replace(b'"v":1', b'"v":1,"v":1'), raw + b" {}",
                        raw.replace(b'"ok"', b'"ok","code":"auth"'),
                        raw.replace(b'"v":1', b'"v":NaN'), raw.replace(b'"v":1', b'"v":Infinity'),
                        raw.replace(b'"ok"', b'"\xff"'), b'[]', b''):
            with self.subTest(data=invalid), self.assertRaisesRegex(status.SyncStatusError, "^invalid$"):
                self.path.write_bytes(invalid)
                status.read_sync_status(self.path)

    def test_size_limit_counts_utf8_bytes(self):
        raw = json.dumps(payload()).encode()
        cap = status.MAX_STATUS_BYTES
        self.path.write_bytes(raw.ljust(cap))
        self.assertEqual(status.read_sync_status(self.path).repos[BE].refs, {MASTER: SHA})
        self.path.write_bytes(raw.ljust(cap + 1))
        with self.assertRaisesRegex(status.SyncStatusError, "^invalid$"):
            status.read_sync_status(self.path)

    def test_rejects_unapproved_fields_repos_codes_and_refs(self):
        good = payload()
        for value in (dict(good, v=True), dict(good, v=1.0), dict(good, v=2),
                      dict(good, code="busy"), dict(good, stderr="fake diagnostic"), payload({}),
                      dict(good, repos=[]), payload({"unknown/repo": {"code": "auth"}}),
                      payload({BE: {"code": "busy"}}), payload({BE: {"code": []}}),
                      payload({BE: {"code": "auth", "refs": {}}}),
                      payload({BE: {"code": "fetch_failed", "path": "/clone"}}),
                      payload({BE: {"code": "ok"}}),
                      payload({BE: {"code": "ok", "refs": {MASTER: SHA, APP_MASTER: SHA}}}),
                      payload({BE: {"code": "ok", "refs": {"refs/heads/master": SHA}}}),
                      payload({FE: {"code": "ok", "refs": {MASTER: SHA}}})):
            with self.subTest(value=value), self.assertRaisesRegex(status.SyncStatusError, "^invalid$"):
                self.read(value)
        for sha in (None, 123, "g" * 40, SHA[:-1], SHA + "a", SHA + "\n"):
            with self.subTest(sha=sha), self.assertRaisesRegex(status.SyncStatusError, "^invalid$"):
                self.read(payload({BE: {"code": "ok", "refs": {MASTER: sha}}}))

    def test_utc_order_and_real_calendar_dates(self):
        for start in ("2026-12-03T00:00:00", "2026-12-03T00:00:00+07:00",
                      "2026-02-30T00:00:00Z", "2026-12-03 00:00:00Z",
                      "2026-12-03T00:00:06Z", 1, None):
            with self.subTest(start=start), self.assertRaisesRegex(status.SyncStatusError, "^invalid$"):
                self.read(dict(payload(), started_at=start))

    def test_writer_fsync_then_renames_then_fsyncs_directory(self):
        before = self.read(payload())
        new = payload({BE: {"code": "fetch_failed"}})
        operations = []
        fsync, replace = os.fsync, os.replace

        def sync_file(fd):
            operations.append("fsync-file")
            fsync(fd)

        def rename(source, destination):
            operations.append("rename")
            self.assertEqual(source.parent, self.root)
            self.assertEqual(destination, self.path)
            self.assertEqual(status.read_sync_status(self.path), before)
            self.assertEqual(status.read_sync_status(source).repos[BE].code, "fetch_failed")
            replace(source, destination)

        def sync_directory(parent):
            operations.append("fsync-dir")
            self.assertEqual(parent, self.root)
            self.assertEqual(status.read_sync_status(self.path).repos[BE].code, "fetch_failed")

        with patch.object(service.os, "fsync", side_effect=sync_file), \
                patch.object(service.os, "replace", side_effect=rename), \
                patch.object(service, "_fsync_directory", side_effect=sync_directory):
            service._write_status(self.path, new)
        self.assertEqual(operations, ["fsync-file", "rename", "fsync-dir"])
        self.assertEqual(list(self.root.iterdir()), [self.path])

    def test_failed_publish_keeps_previous_snapshot_and_cleans_temp(self):
        before = self.read(payload())
        with patch.object(service.os, "replace", side_effect=OSError("synthetic rename failure")):
            with self.assertRaises(OSError):
                service._write_status(self.path, payload({BE: {"code": "auth"}}))
        self.assertEqual(status.read_sync_status(self.path), before)
        self.assertEqual(list(self.root.iterdir()), [self.path])

    def test_per_repo_failures_publish_and_exit_zero_but_cancel_does_not_publish(self):
        cancel = threading.Event()
        with patch.object(service, "_fsync_directory"):
            result = service._run_once(lambda *_: {BE: {"code": "timeout"}, FE: {"code": "auth"}},
                                       self.path, cancel)
        self.assertEqual(result, 0)
        before = status.read_sync_status(self.path)
        self.assertEqual(before.repos[BE].code, "timeout")
        self.assertEqual(before.repos[FE].code, "auth")
        cancel.set()
        self.assertEqual(service._run_once(lambda *_: {}, self.path, cancel), 1)
        self.assertEqual(status.read_sync_status(self.path), before)

    def test_permanent_configuration_error_has_exit_two_and_no_diagnostic_leak(self):
        with patch.object(service, "_configuration", side_effect=ValueError("fake private diagnostic")), \
                redirect_stderr(io.StringIO()) as captured:
            self.assertEqual(service.main(), 2)
        self.assertEqual(captured.getvalue(), "code-sync: invalid_config\n")


class ConfigAndGitTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.be_path, self.fe_path = self.root / "be", self.root / "fe"
        self.entries = {BE: repo_entry(BE, self.be_path), FE: repo_entry(FE, self.fe_path)}
        self.repos = service.load_repos(repos_file(self.entries))
        self.credentials = self.root / "fake credentials"
        self.git = self.root / "git"

    def test_fetch_helper_reads_scoped_credentials_and_ignores_updates(self):
        git = shutil.which("git")
        if git is None:
            self.skipTest("Git is required for the credential helper check")
        executable = Path(git).resolve()
        credentials = self.root / "provisioned 'git' credentials"
        contents = (
            f"https://fixture:synthetic-be@github.com/{BE}.git\n"
            f"https://fixture:synthetic-fe@github.com/{FE}.git\n"
        ).encode("ascii")
        credentials.write_bytes(contents)
        repo = self.repos[0]
        argv = service._fetch_args(base_git_args(executable, repo.path), repo, credentials)
        credential_argv = [*argv[:argv.index("fetch")], "credential"]
        env = service.hardened_env(home=self.root)
        for github, expected in ((BE, b"synthetic-be"), (FE, b"synthetic-fe")):
            request = f"protocol=https\nhost=github.com\npath={github}.git\n".encode("ascii")
            result = subprocess.run(
                [*credential_argv, "fill"], input=request + b"\n", cwd=self.root,
                env=env, capture_output=True, check=True, timeout=15,
            )
            self.assertIn(b"password=" + expected, result.stdout.splitlines())
            for operation, candidate in (("approve", b"synthetic-replacement"), ("reject", expected)):
                result = subprocess.run(
                    [*credential_argv, operation], input=request + b"username=fixture\npassword=" + candidate + b"\n\n",
                    cwd=self.root, env=env, capture_output=True, check=True, timeout=15,
                )
                self.assertEqual(result.stderr, b"")
                self.assertEqual(credentials.read_bytes(), contents)
        self.assertEqual(list(self.root.iterdir()), [credentials])

    def test_loads_toml_into_s2_targets(self):
        config = self.root / "repos.toml"
        config.write_bytes(repos_file(self.entries).getvalue())
        with config.open("rb") as stream:
            be, fe = service.load_repos(stream)
        self.assertEqual(be.targets, (GitTarget("be", self.be_path, BE, MASTER),))
        self.assertEqual(fe.targets, (GitTarget("fe_webapp", self.fe_path, FE, MASTER),
                                      GitTarget("fe_app", self.fe_path, FE, APP_MASTER)))
        self.assertEqual(fe.refspecs, ("+refs/heads/master:refs/remotes/origin/master",
                                       "+refs/heads/app-master:refs/remotes/origin/app-master"))

    def test_rejects_invalid_repo_allowlists(self):
        be = self.entries[BE]
        for fields in ({"path": "relative"}, {"path": str(self.root / ".." / "repos")},
                       {"url": "http://github.com/" + BE + ".git"},
                       {"url": "https://github.com.evil.example/" + BE + ".git"},
                       {"url": "https://user@github.com/" + BE + ".git"},
                       {"url": be["url"] + "?x=1"}, {"extra": "not allowed"},
                       {"refspecs": ["+refs/heads/master:refs/heads/master"]},
                       {"refspecs": ["+refs/heads/app-master:" + MASTER]},
                       {"refspecs": ["refs/heads/master:" + MASTER]},
                       {"refspecs": [be["refspecs"][0]] * 2},
                       {"refspecs": [be["refspecs"][0], "+refs/heads/app-master:" + APP_MASTER]}):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                service.load_repos(repos_file({BE: dict(be, **fields)}))
        for entries in ({"other/repo": be}, {BE: be, FE: dict(self.entries[FE], path=be["path"])},
                        {FE: dict(self.entries[FE], refspecs=[be["refspecs"][0]])}):
            with self.subTest(entries=entries), self.assertRaises(ValueError):
                service.load_repos(repos_file(entries))
        for raw in (b"[repos]\n", b"repos=[]\n", b"a=1\na=2\n", b'x="\xff"'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                service.load_repos(io.BytesIO(raw))

    def test_fetch_argv_resets_helpers_and_uses_explicit_url_and_refspecs(self):
        be, fe = self.repos
        for repo in (be, fe):
            with self.subTest(repo=repo.github):
                base = base_git_args(self.git, repo.path)
                argv = service._fetch_args(base, repo, self.credentials)
                self.assertEqual(argv[:len(base)], base)
                command = argv.index("fetch")
                options = argv[len(base):command]
                self.assertEqual(options[::2], ["-c"] * (len(options) // 2))
                command_path = shlex.quote(str(self.git))
                store_path = shlex.quote(str(self.credentials))
                helper = ('credential.helper=!f() { if [ "$1" = get ]; then exec '
                          f'{command_path} credential-store --file={store_path} get; fi; }}; f')
                self.assertEqual(options[-4:], ["-c", "credential.helper=", "-c", helper])
                self.assertEqual(set(options[1:-4:2]), {
                    "gc.auto=0", "maintenance.auto=false", "fetch.unpackLimit=1",
                    "protocol.allow=never", "protocol.https.allow=always",
                    "http.sslVerify=true", "http.followRedirects=false", "credential.useHttpPath=true",
                })
                self.assertEqual(argv[command:], [
                    "fetch", "--atomic", "--refmap=", "--no-tags", "--no-prune", "--no-prune-tags",
                    "--no-write-fetch-head", "--no-recurse-submodules", "--no-auto-maintenance",
                    "--no-write-commit-graph", "--", self.entries[repo.github]["url"],
                    *self.entries[repo.github]["refspecs"],
                ])

    def test_service_reuses_scrubbed_env_and_only_returns_allowlisted_codes(self):
        dirty = {name: "fake-inherited-value" for name in (
            "GH_TOKEN", "HTTPS_PROXY", "GIT_DIR", "GIT_WORK_TREE", "GIT_CONFIG_COUNT",
            "GIT_CONFIG_PARAMETERS", "GIT_ASKPASS", "GIT_TRACE", "GIT_EXEC_PATH",
            "GIT_ALTERNATE_OBJECT_DIRECTORIES", "HOME", "XDG_CONFIG_HOME")}
        home = self.root / "home"
        with patch.dict(os.environ, dirty):
            sync = service._GitSync(self.repos, home=home, credentials=self.credentials, git=self.git)
        self.assertEqual(sync.env["HOME"], str(home))
        self.assertEqual(sync.env["XDG_CONFIG_HOME"], str(home))
        self.assertEqual(sync.env["GIT_TERMINAL_PROMPT"], "0")
        self.assertEqual(sync.env["GIT_CONFIG_NOSYSTEM"], "1")
        self.assertTrue((dirty.keys() - {"HOME", "XDG_CONFIG_HOME"}).isdisjoint(sync.env))
        config = GitOutput(0, b"core.repositoryformatversion\0remote.origin.fetch\0", None)
        outcomes = (GitOutput(128, b"not a public diagnostic", "auth"),
                    GitOutput(1, b"not a public diagnostic", "unknown"),
                    ToolError("timeout"))
        for outcome, code in zip(outcomes, ("auth", "fetch_failed", "timeout")):
            with self.subTest(code=code), patch.object(service, "_clone_layout", return_value=(1,)), \
                    patch.object(service, "_remove_stale_ref_locks") as cleanup, \
                    patch.object(service, "run_git", side_effect=[config, outcome]) as run:
                cancel = threading.Event()
                deadline = time.monotonic() + 3
                self.assertEqual(sync._sync_repo(self.repos[0], deadline, cancel), {"code": code})
                cleanup.assert_called_once_with(self.be_path / ".git", deadline=deadline, cancel=cancel)
                self.assertEqual(run.call_count, 2)
                for call in run.call_args_list:
                    self.assertEqual(call.kwargs["cwd"], home)
                    self.assertIs(call.kwargs["env"], sync.env)
                    self.assertIs(call.kwargs["cancel"], cancel)
                    self.assertLessEqual(call.kwargs["timeout_s"], 3)

    def test_git_config_redirects_are_refused_without_fetch(self):
        sync = service._GitSync(self.repos, home=self.root, credentials=self.credentials, git=self.git)
        for key in (b"include.path", b"includeIf.gitdir:/somewhere.path", b"http.proxy",
                    b"http.https://github.com.sslVerify", b"url.file:///tmp.insteadOf",
                    b"protocol.file.allow", b"remote.origin.proxy", b"remote.https://github.com.url",
                    b"extensions.worktreeConfig", b"remote.origin.promisor", b"core.askPass",
                    b"credential.https://github.com.helper", b"fetch.bundleURI"):
            with self.subTest(key=key), patch.object(service, "_clone_layout", return_value=(1,)), \
                    patch.object(service, "run_git", return_value=GitOutput(0, key + b"\0", None)) as run:
                result = sync._sync_repo(self.repos[0], time.monotonic() + 3, threading.Event())
                self.assertEqual(result, {"code": "invalid_repo"})
                run.assert_called_once()

    def test_run_once_uses_one_240_second_deadline(self):
        cancel = threading.Event()

        def sync(deadline, event):
            self.assertEqual(deadline, 250)
            self.assertIs(event, cancel)
            return {BE: {"code": "timeout"}, FE: {"code": "timeout"}}

        with patch.object(service.time, "monotonic", return_value=10), patch.object(service, "_write_status") as write:
            self.assertEqual(service._run_once(sync, self.root / "status.json", cancel), 0)
        write.assert_called_once()

    def test_exhausted_global_deadline_skips_all_git_calls(self):
        sync = service._GitSync(self.repos, home=self.root, credentials=self.credentials, git=self.git)
        with patch.object(service, "run_git") as run:
            self.assertEqual(sync(time.monotonic() - 1, threading.Event()),
                             {BE: {"code": "timeout"}, FE: {"code": "timeout"}})
        run.assert_not_called()


class UnitTests(unittest.TestCase):
    def unit(self, filename):
        root = Path(__file__).resolve().parents[2]
        path = root / "systemd" / filename
        if not path.is_file() and root.name == "source" and (root.parent / "build.json").is_file():
            self.skipTest("Listener wheel stage omits the sync unit fixtures; lint them in the full checkout")
        unit = configparser.ConfigParser(interpolation=None)
        with path.open(encoding="utf-8") as stream:
            unit.read_file(stream)
        return unit

    def test_oneshot_service_sandbox_and_narrow_git_paths(self):
        unit = self.unit("tg-triage-code-sync.service")
        values = unit["Service"]
        for key, value in {
            "User": "startechai", "Group": "tglistener", "SupplementaryGroups": "startechai",
            "StateDirectory": "tg-triage-code-sync", "StateDirectoryMode": "0750", "UMask": "0027",
            "Type": "oneshot", "ProtectSystem": "strict", "ProtectHome": "yes",
            "NoNewPrivileges": "yes", "PrivateTmp": "yes", "PrivateDevices": "yes",
            "ProtectControlGroups": "yes", "ProtectKernelTunables": "yes", "ProtectKernelModules": "yes",
            "CapabilityBoundingSet": "", "LimitCORE": "0", "RestrictSUIDSGID": "yes",
            "LockPersonality": "yes", "RestrictNamespaces": "yes", "SystemCallFilter": "@system-service",
            "ExecStart": "/opt/agentfleet/listener/.venv/bin/python -I -B -m tg_triage.code_sync_service",
        }.items():
            self.assertEqual(values[key], value, key)
        self.assertEqual(int(values["TimeoutStartSec"]), service._DEADLINE_S + 15)
        self.assertEqual(values["TimeoutStopSec"], "15")
        self.assertNotIn("Install", unit)
        for key in ("NotifyAccess", "RuntimeDirectory", "Restart", "RestartPreventExitStatus"):
            self.assertNotIn(key, values)
        writable = values["ReadWritePaths"].replace("\\", "").split()
        expected = {f"{'-' if leaf == 'packed-refs' else ''}/data/repos/{name}/.git/{leaf}"
                    for name in ("vlink-nexora", "vlink-nexora-fe")
                    for leaf in ("objects", "refs", "logs", "packed-refs")}
        self.assertEqual(set(writable), expected)
        self.assertEqual(values["ReadOnlyPaths"], "/etc/tg-triage-code-sync")
        blocked = set(values["InaccessiblePaths"].replace("\\", "").split())
        self.assertTrue({
            "-/run/docker.sock", "-/var/run/docker.sock", "-/run/containerd", "-/var/snap/lxd", "-/var/lib/lxd",
            "-/run/libvirt", "-/run/podman", "-/run/user", "-/var/log", "-/run/log/journal",
            "-/run/cups", "-/var/run/cups",
        }.issubset(blocked))
        self.assertEqual(set(values["RestrictAddressFamilies"].split()), {"AF_UNIX", "AF_INET", "AF_INET6"})
        root = Path(__file__).resolve().parents[2]
        self.assertFalse((root / "systemd/tg-triage-code-sync.socket").exists())
        self.assertFalse((root / "listener/src/tg_triage/code_sync_client.py").exists())

    def test_timer_runs_every_eight_hours_with_catchup_and_jitter(self):
        unit = self.unit("tg-triage-code-sync.timer")
        timer = unit["Timer"]
        self.assertEqual(timer["OnCalendar"], "*-*-* 00/8:00:00")
        self.assertEqual(timer["Persistent"], "true")
        self.assertEqual(timer["RandomizedDelaySec"], "10min")
        self.assertEqual(timer["AccuracySec"], "1min")
        self.assertEqual(timer.get("Unit", "tg-triage-code-sync.service"), "tg-triage-code-sync.service")
        self.assertEqual(unit["Install"]["WantedBy"], "timers.target")

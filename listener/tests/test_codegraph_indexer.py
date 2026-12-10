import copy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import runpy
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from tg_triage import codegraph_indexer as graph

PROJECT = Path(__file__).resolve().parents[2]
SRC = "export function leaf() { return 1 }\nexport function anchor() { return leaf() }\n"


def checkout_fixture(relative):
    path = PROJECT / relative
    if not path.is_file() and PROJECT.name == "source" and (PROJECT.parent / "build.json").is_file():
        raise unittest.SkipTest("Listener wheel stage omits this fixture; check it in the full checkout")
    return path


class IndexerTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.pin_path = self.root / "pins.json"
        self.projection = self.root / "projection.json"
        self.stores = {}
        self.issued = int(time.time())
        self.pins = {}
        for target, (repo, branch, prefix) in graph.TARGETS.items():
            checkout = self.root / repo
            if repo not in self.stores:
                checkout.mkdir()
                self.git(checkout, "init", "--quiet")
                self.stores[repo] = checkout / ".git" / "objects"
            path = prefix + "fixture.ts"
            source = checkout / path
            source.parent.mkdir(parents=True, exist_ok=True)
            source.write_text(f"// {target}\n" + SRC, encoding="utf-8")
            source.with_name("credentials.ts").write_text("fixture sentinel", encoding="ascii")
            if target == "be":
                generated = checkout / graph.GENERATED_CLIENT
                generated.parent.mkdir(parents=True)
                generated.write_bytes(b"0" * (graph.MAX_FILE + 1))
            self.git(checkout, "add", ".")
            self.git(checkout, "commit", "--quiet", "-m", target)
            commit = self.git(checkout, "rev-parse", "HEAD")
            anchors = [{"path": path, "kind": "route", "object": "anchor"}]
            if target == "be":
                anchors.append({"path": graph.GENERATED_CLIENT, "kind": "spec", "object": "api"})
            self.pins[target] = {"repo": repo, "ref": f"refs/remotes/origin/{branch}",
                                 "commit": commit, "anchors": anchors}
            # The working tree is deliberately different from the requested object.
            source.write_text("not the pinned source", encoding="ascii")
        self.write_pins()
        self.original = graph.Commands.run

    @staticmethod
    def git(checkout, *args):
        return subprocess.check_output(
            ["git", "-C", str(checkout), "-c", "user.email=fixture@example.invalid",
             "-c", "user.name=Fixture", "-c", "core.autocrlf=false", "-c", "commit.gpgsign=false",
             "-c", f"core.hooksPath={checkout / 'empty-hooks'}", *args],
            stderr=subprocess.DEVNULL,
        ).decode().strip()

    def write_pins(self):
        self.pin_path.write_text(json.dumps({"schema": 1, "issued_at": self.issued,
                                             "targets": self.pins}), encoding="utf-8")

    def execute(self, codegraph=("fixture",)):
        graph.run(self.pin_path, self.root, self.projection, self.stores, codegraph)

    def output(self):
        return graph.read_projection(self.projection, {k: v["commit"] for k, v in self.pins.items()})

    @staticmethod
    def utc_iso(timestamp):
        return datetime.fromtimestamp(timestamp, timezone.utc).isoformat()

    def sync_fixture(self, finished=None):
        finished = self.issued - 0.25 if finished is None else finished
        status = {"v": 1, "started_at": self.utc_iso(finished - 10),
                  "finished_at": self.utc_iso(finished), "repos": {}}
        for target, pin in self.pins.items():
            repo = status["repos"].setdefault(graph.GITHUB_REPOS[target], {"code": "ok", "refs": {}})
            repo["refs"][pin["ref"]] = pin["commit"]
        anchors = self.root / "anchors.json"
        anchors.write_text(json.dumps({"schema": 1, "targets": {
            target: pin["anchors"] for target, pin in self.pins.items()
        }}), encoding="utf-8")
        return self.root / graph.SYNC_STATUS_CREDENTIAL, anchors, status

    def execute_synced(self, status_path, anchors_path):
        graph.run(anchors_path, self.root, self.projection, self.stores, ("fixture",),
                  sync_status_path=status_path)

    def fake(self, *, bad=None, edge_count=1):
        def command(commands, args, **kwargs):
            if args[0] != "fixture":
                return self.original(commands, args, **kwargs)
            self.assertEqual("0", commands.env["CODEGRAPH_TELEMETRY"])
            self.assertEqual("1", commands.env["CODEGRAPH_NO_DAEMON"])
            cmd = args[1]
            if cmd == "--version":
                return b"1.6.7\n"
            if cmd == "telemetry":
                self.assertEqual(("telemetry", "off"), args[1:])
                return b""
            if cmd == "init":
                snapshot = Path(args[-1])
                paths = list(snapshot.rglob("*.ts"))
                self.assertEqual(1, len(paths))
                self.assertIn("return leaf()", paths[0].read_text(encoding="utf-8"))
                return b""
            if cmd == "status":
                return json.dumps({
                    "projectPath": args[-1], "indexPath": str(Path(args[-1]) / ".codegraph"),
                    "version": "1.6.7", "initialized": True, "worktreeMismatch": None,
                    "rebuildInProgress": False, "fileCount": 1, "nodeCount": 2, "unparsedLanguages": [],
                    "pendingChanges": {"added": 0, "modified": 0, "removed": 0},
                    "index": {"builtWithVersion": "1.6.7", "reindexRecommended": False,
                              "state": bad if bad == "partial" else "complete", "filesNeedingReindex": 0,
                              "filesWithParseErrors": 0, "filesOverSizeLimit": 0},
                }).encode()
            snapshot = Path(args[args.index("--path") + 1])
            path = next(snapshot.rglob("fixture.ts")).relative_to(snapshot).as_posix()
            if cmd == "query":
                if bad == "query":
                    raise graph.IndexFailure("query_failed")
                if bad == "pin_changed":
                    self.issued -= 1
                    self.write_pins()
                return json.dumps([{"node": {"name": "anchor", "filePath": path, "id": "a"}}]).encode()
            nodes = [{"name": f"leaf{i}", "filePath": path, "id": f"b{i}", "startLine": 2}
                     for i in range(edge_count)]
            return json.dumps({
                "ambiguous": False, "filteredOut": False, "truncated": False,
                "changedOnDisk": [path] if bad == "stale" else [],
                "definitions": [{"definition": {"filePath": path}, "roots": ["a"], "callees": nodes,
                                 "truncated": False,
                                 "edges": [{"source": "a", "target": node["id"], "line": 3, "kind": "calls"}
                                           for node in nodes]}],
            }).encode()

        return patch.object(graph.Commands, "run", command)

    def test_three_pinned_exports_and_oversize_anchor(self):
        with self.fake():
            self.execute()
        data = self.output()
        self.assertEqual("observe", data["mode"])
        for target in graph.TARGETS:
            anchor = data["targets"][target]["anchors"][0]
            self.assertEqual([3, 3], anchor["edges"][0]["source_range"])
        self.assertEqual("source_oversize", data["targets"]["be"]["anchors"][1]["reason"])

    def test_pin_failures_preserve_baseline(self):
        with self.fake():
            self.execute()
            baseline = self.projection.read_bytes()
            self.pins["fe_app"]["commit"] = "f" * 40
            self.write_pins()
            with self.assertRaisesRegex(graph.IndexFailure, "pin_missing"):
                self.execute()
            self.assertIsNone(self.output())
            self.pins["fe_app"]["commit"] = self.git(self.root / "vlink-nexora-fe", "rev-parse", "HEAD:src/fixture.ts")
            self.write_pins()
            with self.assertRaisesRegex(graph.IndexFailure, "pin_mismatch"):
                self.execute()
            self.assertEqual(baseline, self.projection.read_bytes())

    def test_sync_handoff_maps_all_refs_and_replay_retains_finished_at(self):
        status_path, anchors, status = self.sync_fixture()
        status_path.write_text(json.dumps(status), encoding="utf-8")
        finished = self.issued - 0.25
        with self.fake():
            for now in (self.issued, self.issued + 900):
                with self.subTest(now=now), patch.object(graph.time, "time", return_value=now):
                    self.execute_synced(status_path, anchors)
                    projection = self.output()
                    self.assertEqual("observe", projection["mode"])
                    self.assertEqual(finished, projection["issued_at"])
                    self.assertEqual(finished + graph.MAX_AGE, projection["expires_at"])
                    for target, pin in self.pins.items():
                        self.assertEqual(pin["commit"], projection["targets"][target]["commit"])
                        self.assertEqual(pin["ref"], projection["targets"][target]["ref"])
                        self.assertEqual(pin["anchors"][0], projection["targets"][target]["anchors"][0]["anchor"])

    def test_operator_check_detects_coalesced_trigger_even_with_same_pins(self):
        check = runpy.run_path(str(checkout_fixture("deploy/codegraph-sync/check_projection.py")))["check"]
        status_path, anchors, status = self.sync_fixture()
        status_path.write_text(json.dumps(status), encoding="utf-8")
        with self.fake(), patch.object(graph.time, "time", return_value=self.issued + 20):
            self.execute_synced(status_path, anchors)
            self.assertEqual((0, "projection_current"), check(status_path, self.projection))
            status["finished_at"] = self.utc_iso(self.issued + 10)
            status_path.write_text(json.dumps(status), encoding="utf-8")
            self.assertEqual((1, "projection_out_of_date"), check(status_path, self.projection))
            self.execute_synced(status_path, anchors)
            self.assertEqual((0, "projection_current"), check(status_path, self.projection))
            status["repos"][graph.GITHUB_REPOS["be"]] = {"code": "auth"}
            status_path.write_text(json.dumps(status), encoding="utf-8")
            self.assertEqual((2, "sync_repo_failed"), check(status_path, self.projection))

    def test_invalid_or_incomplete_status_preserves_projection(self):
        status_path, anchors, status = self.sync_fixture()
        be = graph.GITHUB_REPOS["be"]
        fe = graph.GITHUB_REPOS["fe_app"]
        status_path.write_text(json.dumps(status), encoding="utf-8")
        with self.fake():
            self.execute_synced(status_path, anchors)
        baseline = self.projection.read_bytes()
        bad_repo = copy.deepcopy(status)
        bad_repo["repos"][be] = {"code": "auth"}
        missing_repo = copy.deepcopy(status)
        del missing_repo["repos"][be]
        missing_ref = copy.deepcopy(status)
        del missing_ref["repos"][fe]["refs"][graph.ALLOWED_REFS["fe_app"]]
        bad_commit = copy.deepcopy(status)
        bad_commit["repos"][fe]["refs"][graph.ALLOWED_REFS["fe_app"]] = "not-a-pin"
        missing_commit = copy.deepcopy(status)
        missing_commit["repos"][fe]["refs"][graph.ALLOWED_REFS["fe_app"]] = "f" * 40
        _, _, stale = self.sync_fixture(self.issued - graph.MAX_AGE)
        _, _, future = self.sync_fixture(self.issued + 1)
        for payload, error in ((None, "sync_status_missing"), (bad_repo, "sync_repo_failed"),
                               (missing_repo, "sync_incomplete"), (missing_ref, "sync_status_invalid"),
                               (bad_commit, "sync_status_invalid"), (missing_commit, "pin_missing"),
                               (stale, "sync_stale"), (future, "sync_stale")):
            with self.subTest(error=error), self.fake(), patch.object(graph.time, "time", return_value=self.issued):
                if payload is None:
                    status_path.unlink()
                else:
                    status_path.write_text(json.dumps(payload), encoding="utf-8")
                with self.assertRaisesRegex(graph.IndexFailure, f"^{error}$"):
                    self.execute_synced(status_path, anchors)
                self.assertEqual(baseline, self.projection.read_bytes())

    def test_sync_snapshot_change_during_build_keeps_last_good_projection(self):
        status_path, anchors, status = self.sync_fixture()
        status_path.write_text(json.dumps(status), encoding="utf-8")
        with self.fake():
            self.execute_synced(status_path, anchors)
        baseline = self.projection.read_bytes()
        original_build = graph.build

        def change_snapshot(*args):
            targets = original_build(*args)
            fe = status["repos"][graph.GITHUB_REPOS["fe_app"]]["refs"]
            fe[graph.ALLOWED_REFS["fe_app"]] = self.pins["fe_webapp"]["commit"]
            status_path.write_text(json.dumps(status), encoding="utf-8")
            return targets

        with self.fake(), patch.object(graph, "build", side_effect=change_snapshot):
            with self.assertRaisesRegex(graph.IndexFailure, "^pin_changed$"):
                self.execute_synced(status_path, anchors)
        self.assertEqual(baseline, self.projection.read_bytes())

    def test_sync_anchors_cannot_override_commit_or_read_another_target(self):
        status_path, anchors, status = self.sync_fixture()
        status_path.write_text(json.dumps(status), encoding="utf-8")
        config = json.loads(anchors.read_text(encoding="utf-8"))
        for field, value in (("commit", "a" * 40), ("path", "src/outside.ts")):
            with self.subTest(field=field):
                changed = copy.deepcopy(config)
                changed["targets"]["be"][0][field] = value
                anchors.write_text(json.dumps(changed), encoding="utf-8")
                with self.assertRaisesRegex(graph.IndexFailure, "^invalid_anchor$"):
                    graph.read_synced_pins(status_path, anchors)

    def test_partial_query_stale_or_changed_manifest_keep_last_good(self):
        with self.fake():
            self.execute()
        baseline = self.projection.read_bytes()
        for scenario, failure in (("partial", "index_incomplete"), ("query", "query_failed"),
                                  ("stale", "index_stale"), ("pin_changed", "pin_changed")):
            with self.subTest(scenario=scenario), self.fake(bad=scenario):
                with self.assertRaisesRegex(graph.IndexFailure, failure):
                    self.execute()
                self.assertEqual(baseline, self.projection.read_bytes())

    def test_expiry_and_caps(self):
        with self.fake(edge_count=12):
            self.execute()
        result = self.output()
        row = result["targets"]["be"]["anchors"][0]
        self.assertEqual(graph.MAX_EDGES, len(row["edges"]))
        self.assertTrue(row["truncated"])
        self.assertIsNone(graph.read_projection(
            self.projection, {k: v["commit"] for k, v in self.pins.items()}, now=result["expires_at"],
        ))
        baseline = self.projection.read_bytes()
        with patch.object(graph, "MAX_PROJECTION", 128), self.fake():
            with self.assertRaisesRegex(graph.IndexFailure, "projection_limit"):
                self.execute()
        self.assertEqual(baseline, self.projection.read_bytes())
        self.issued -= graph.MAX_AGE
        self.write_pins()
        with self.assertRaisesRegex(graph.IndexFailure, "stale_pin"):
            self.execute()
        self.assertEqual(baseline, self.projection.read_bytes())

    def test_non_utf8_and_case_collision_keep_last_good_projection(self):
        with self.fake():
            self.execute()
        baseline = self.projection.read_bytes()
        entries = graph.snapshot_entries
        meta = b"100644 blob " + b"a" * 40 + b" 1\t"
        for paths, error in (((b"backend/src/bad\xff.ts",), "snapshot_non_utf8_path"),
                             ((b"backend/src/A.ts", b"backend/src/a.ts"), "snapshot_collision")):
            data = b"".join(meta + path + b"\0" for path in paths)
            with self.subTest(error=error), self.fake(), patch.object(
                graph, "snapshot_entries", side_effect=lambda _git, commit, target: entries(
                    lambda *_args, **_kwargs: data, commit, target,
                ),
            ):
                with self.assertRaisesRegex(graph.IndexFailure, f"^{error}$"):
                    self.execute()
                self.assertEqual(baseline, self.projection.read_bytes())

    def test_command_timeout_and_output_limit(self):
        commands = graph.Commands(self.root)
        with self.assertRaisesRegex(graph.IndexFailure, "timeout"):
            commands.run((sys.executable, "-c", "import time; time.sleep(5)"), seconds=0.1)
        with self.assertRaisesRegex(graph.IndexFailure, "command_output_limit"):
            commands.run((sys.executable, "-c", "print('x' * 4096)"), limit=64)

    @unittest.skipUnless(os.name == "posix", "Linux flock contract")
    def test_overlap_is_rejected(self):
        with graph.exclusive_run(self.root):
            with self.assertRaisesRegex(graph.IndexFailure, "overlap"):
                with graph.exclusive_run(self.root):
                    self.fail("overlapping writer acquired the lock")

    def test_legacy_comparison_reports_paths_and_keeps_http_unverified(self):
        with self.fake():
            self.execute()
        parts = {}
        for target, (repo, branch, _) in graph.TARGETS.items():
            field = "be_paths" if target == "be" else "fe_paths"
            part = self.pins[target]
            parts[target] = {"repo": f"vlink-group/{repo}", "branch": branch, "commit": part["commit"],
                             "modules": [{field: [part["anchors"][0]["path"]]}]}
        catalog = {"be": parts["be"], "fe": {"webapp": parts["fe_webapp"], "app": parts["fe_app"]}}
        compare = runpy.run_path(str(checkout_fixture("scripts/nexora-modules/compare_codegraph.py")))["compare"]
        result = compare(self.projection, catalog)
        self.assertEqual("unverified_by_codegraph", result["http_links"])
        self.assertEqual(1, result["targets"]["be"]["same_module"])
        self.assertEqual(1, result["targets"]["be"]["unverified_anchors"])

    @unittest.skipUnless(os.environ.get("CODEGRAPH_FIXTURE_COMMAND"), "verified release CLI not supplied")
    def test_real_release_cli(self):
        self.execute(tuple(json.loads(os.environ["CODEGRAPH_FIXTURE_COMMAND"])))
        result = self.output()
        for pin in result["targets"].values():
            edges = pin["anchors"][0]["edges"]
            self.assertEqual([("leaf", [2, 2], [3, 3])],
                             [(edge["object"], edge["range"], edge["source_range"]) for edge in edges])


class PublicationTests(unittest.TestCase):
    def test_projection_syncs_directory_after_replacement(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "projection.json"
            path.write_bytes(b"old")

            def sync_directory(directory):
                self.assertEqual(path.parent, directory)
                self.assertEqual({"mode": "observe"}, json.loads(path.read_bytes()))
                if os.name == "posix":
                    self.assertEqual(0o640, stat.S_IMODE(path.stat().st_mode))

            with patch.object(graph, "sync_directory", side_effect=sync_directory) as fsync:
                graph.atomic_publish(path, {"mode": "observe"})
                fsync.assert_called_once_with(path.parent)

    @unittest.skipUnless(os.name == "posix", "Linux filesystem modes and directory handling")
    def test_cleanup_only_removes_owned_temporary_entries(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            workspace = root / "build-abcdefgh"
            workspace.mkdir(mode=0o700)
            (workspace / "fixture").touch()
            keep = root / "keep"
            keep.touch()
            unsafe = root / "build-ijklmnop"
            unsafe.symlink_to(keep)
            with self.assertRaisesRegex(graph.IndexFailure, "unsafe_temporary_node"):
                graph.cleanup_abandoned(root, build=True)
            self.assertTrue(workspace.is_dir())
            unsafe.unlink()
            graph.cleanup_abandoned(root, build=True)
            self.assertEqual([keep], list(root.iterdir()))

            root.chmod(0o2710)
            projection = root / "projection.json"
            projection.write_bytes(b"last-good")
            orphan = root / ".projection-abcdefgh"
            orphan.touch(mode=0o600)
            graph.cleanup_abandoned(root, build=False)
            self.assertFalse(orphan.exists())
            self.assertEqual(b"last-good", projection.read_bytes())
            orphan.touch(mode=0o600)
            with patch.object(graph, "MAX_CLEANUP_ENTRIES", 1):
                with self.assertRaisesRegex(graph.IndexFailure, "cleanup_limit"):
                    graph.cleanup_abandoned(root, build=False)
            self.assertTrue(orphan.exists())


class UnitContractTests(unittest.TestCase):
    def test_sync_trigger_is_opt_in_and_loads_only_one_status_file(self):
        units = PROJECT / "systemd"
        sync = units / "tg-triage-code-sync.service"
        index = checkout_fixture("systemd/tg-triage-codegraph-index.service")
        self.assertNotIn("tg-triage-codegraph-index.service", sync.read_text())
        self.assertNotIn("tg-triage-codegraph-index.service", sync.with_suffix(".timer").read_text())
        self.assertFalse((units / f"{sync.name}.d").exists())
        self.assertFalse((units / f"{index.name}.d").exists())
        self.assertIn("--pins /etc/tg-triage-codegraph/pins.json", index.read_text())
        self.assertNotIn("LoadCredential=", index.read_text())
        opt_in = PROJECT / "deploy/codegraph-sync"
        trigger = opt_in / f"{sync.name}.d/90-codegraph.conf"
        self.assertEqual(["[Unit]", "OnSuccess=tg-triage-codegraph-index.service"], trigger.read_text().splitlines())
        override = opt_in / f"{index.name}.d/90-codegraph.conf"
        self.assertEqual([
            "[Service]",
            f"LoadCredential={graph.SYNC_STATUS_CREDENTIAL}:/var/lib/tg-triage-code-sync/status.json",
            "ExecStart=",
            "ExecStart=/opt/agentfleet/listener/.venv/bin/python -I -B -m tg_triage.codegraph_indexer"
            " --sync-anchors /etc/tg-triage-codegraph/anchors.json",
        ], override.read_text().splitlines())

    def test_status_copy_uses_fixed_credential_name_and_requires_a_directory(self):
        for directory in ("", "relative"):
            with self.subTest(directory=directory), patch.dict(os.environ, {"CREDENTIALS_DIRECTORY": directory}):
                with self.assertRaisesRegex(graph.IndexFailure, "^sync_status_missing$"):
                    graph.sync_status_credential()
        with patch.dict(os.environ, {"CREDENTIALS_DIRECTORY": str(PROJECT)}):
            self.assertEqual(PROJECT / "code-sync-status.json", graph.sync_status_credential())

    def test_unit_isolates_identity_network_and_mirror(self):
        unit = checkout_fixture("systemd/tg-triage-codegraph-index.service").read_text().splitlines()
        self.assertIn("User=codegraphindex", unit)
        self.assertIn("Group=codegraphindex", unit)
        self.assertIn("RuntimeDirectoryMode=0700", unit)
        self.assertIn("CacheDirectory=tg-triage-codegraph-work", unit)
        self.assertIn("CacheDirectoryMode=0700", unit)
        self.assertEqual(Path("/run/tg-triage-codegraph-private"), graph.LOCK_ROOT)
        self.assertEqual(Path("/var/cache/tg-triage-codegraph-work"), graph.WORK_ROOT)
        self.assertFalse(any(line.startswith("SupplementaryGroups=") for line in unit))
        self.assertIn("IPAddressDeny=any", unit)
        self.assertIn("PrivateNetwork=yes", unit)
        self.assertIn("RestrictAddressFamilies=AF_UNIX", unit)
        self.assertEqual(["SystemCallFilter=@system-service", "SystemCallFilter=~socket socketcall io_uring_setup"],
                         [line for line in unit if line.startswith("SystemCallFilter=")])
        self.assertEqual(["SystemCallErrorNumber=EPERM"],
                         [line for line in unit if line.startswith("SystemCallErrorNumber=")])
        self.assertIn("KillMode=control-group", unit)
        self.assertIn("TimeoutStartSec=310", unit)
        self.assertIn("Environment=CODEGRAPH_NO_DAEMON=1 CODEGRAPH_TELEMETRY=0 DO_NOT_TRACK=1", unit)
        self.assertIn("TemporaryFileSystem=/data/repos:ro", unit)
        self.assertEqual([
            "BindReadOnlyPaths=/data/repos/vlink-nexora/.git/objects /data/repos/vlink-nexora-fe/.git/objects",
        ], [line for line in unit if line.startswith("BindReadOnlyPaths=")])
        self.assertIn("ReadOnlyPaths=/etc/tg-triage-codegraph /opt/codegraph", unit)
        for line in ("Nice=10", "CPUWeight=25", "IOWeight=25", "MemoryHigh=3G", "MemoryMax=4G",
                     "MemorySwapMax=512M", "LimitFSIZE=1G", "TasksMax=64"):
            self.assertIn(line, unit)
        self.assertEqual(["ReadWritePaths=/var/lib/tg-triage-codegraph"],
                         [line for line in unit if line.startswith("ReadWritePaths=")])

    def test_inaccessible_paths_has_exact_token_list(self):
        unit = checkout_fixture("systemd/tg-triage-codegraph-index.service").read_text()
        directives = [line.partition("=")[2].split() for line in unit.replace("\\\n", " ").splitlines()
                      if line.startswith("InaccessiblePaths=")]
        self.assertEqual([[
            "-/etc/tg-triage",
            "-/etc/tg-triage-code-sync",
            "-/etc/agentfleet",
            "-/var/lib/agentfleet",
            "-/var/lib/tg-triage-code-sync",
            "-/var/lib/tg-triage-secretd",
            "-/var/lib/tg-triage-codex",
            "-/run/agentfleet",
            "-/run/docker.sock",
            "-/run/containerd",
            "-/run/user",
            "-/run/systemd/private",
            "-/var/lib/tg-triage-secret-notices",
            "-/var/lib/tg-triage-audit",
            "-/var/log/tg-triage",
            "-/run/tg-triage-codex-app",
            "-/run/tg-triage-secretd",
            "-/var/lib/tg-triage-codex-workspace",
        ]], directives)

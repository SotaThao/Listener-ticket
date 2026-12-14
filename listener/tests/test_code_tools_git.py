"""Exercise the D4 data boundary with real Git objects, not a subprocess mock."""

import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from tg_triage.code_redact import REDACTED
from tg_triage.code_tools import (
    ALLOWED_REFS, GITHUB_REPOS, CaseTools, GitReader, GitTarget, ToolError,
    base_git_args, hardened_env, pin_targets, run_git,
)

from tg_triage.code_repro_retrieval import run_seed

from .test_code_repro_retrieval import FixtureTools
from .test_code_tools import CatalogFixture


class GitObjectTests(unittest.TestCase):
    _SEED_DIR = "backend/src/Infrastructure/Data/SeedData"
    _SEED_PATH = _SEED_DIR + "/SeedClient.cs"
    _SEED_NEARBY = _SEED_DIR + "/SeedClientHelper.cs"
    _SEED_OTHER_ROOT = "other/SeedClient.cs"

    @classmethod
    def setUpClass(cls):
        git = shutil.which("git")
        if git is None:
            raise unittest.SkipTest("Git executable unavailable")
        cls.git_bin = Path(git).resolve()
        fixture = tempfile.TemporaryDirectory(prefix="code-tools-git-")
        cls.addClassCleanup(fixture.cleanup)
        cls.root = Path(fixture.name).resolve()
        cls.repo = cls.root / "clone"
        cls.repo.mkdir()
        cls.home = cls.root / "empty-home"
        cls.home.mkdir()
        answer = cls.git("--version")
        version = re.search(rb"(\d+)\.(\d+)", answer)
        if not version or tuple(map(int, version.groups())) < (2, 53):
            raise unittest.SkipTest("Git >= 2.53 is required for command-scope safe.directory")

    @classmethod
    def git(cls, *args, stdin=None):
        result = subprocess.run(
            [*base_git_args(cls.git_bin, cls.repo), *args], cwd=cls.repo,
            env=hardened_env(home=cls.home), input=stdin, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, timeout=15, check=False,
        )
        if result.returncode:
            raise AssertionError(f"Git fixture {args[0]} exited {result.returncode}: {result.stderr!r}")
        return result.stdout

    @classmethod
    def write(cls, path, data):
        path = cls.repo / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))

    @classmethod
    def setUpFixture(cls):
        cls.git("init", "--quiet", "--object-format=sha1")
        cls.git("config", "user.name", "Fixture")
        cls.git("config", "user.email", "fixture@example.invalid")
        cls.git("config", "core.autocrlf", "false")
        cls.write(".gitattributes", "*.txt diff=fixture\nsrc/a.txt -diff\n")
        cls.write(".eNv", "fake-needle root-denied\n")
        cls.write("src/.ENV.Dev", "fake-needle nested-denied\n")
        cls.write("src/a.txt", "fake-needle\nDB_PASSWORD=fake-only\n")
        cls.write("src/auth-fixture.ts",
                  'throw new BadRequestException("Invalid or expired token");\n'
                  'api.post("/api/v1/authentication/refresh-token", body);\n'
                  'const apiKey = isProd\n  ? process.env.API_KEY\n  : "dev-only-Xk9pL2";\n')
        cls.write("src/kept[1].txt", "fake-needle bracket\n")
        cls.write("src/kept1.txt", "fake-needle not-the-bracket-file\n")
        cls.write("src/ten có dấu #.txt", "fake-needle unicode\n")
        cls.write("src/binary.txt", b"fake-needle\x00\x01")
        cls.write("src/invalid.txt", b"\xff\xfe")
        cls.write("src/large.txt", b"fake-needle\n" + b"0" * (1024 * 1024))
        cls.write("src/multi.txt", "line 1\n-----BEGIN PRIVATE KEY-----\nfake-needle PRIVATE\n"
                                 "-----END PRIVATE KEY-----\nfake-needle visible\n")
        cls.write("other/else.txt", "fake-needle unrelated\n")
        for path in (cls._SEED_PATH, cls._SEED_NEARBY, cls._SEED_OTHER_ROOT):
            cls.write(path, "synthetic-seed-marker\n")
        cls.write("few/a.txt", "first fixture\n")
        cls.write("few/b.txt", "second fixture\n")
        cls.write("many/hits.txt", "fat-page-fixture\n" * 61)
        cls.git("add", "--all")
        cls.git("commit", "-qm", "Fixture Password=fake-history")
        first = cls.git("rev-parse", "HEAD").strip().decode("ascii")
        fake_symlink = cls.git("hash-object", "-w", "--stdin", stdin=b"src/a.txt").strip().decode("ascii")
        cls.git("update-index", "--add", "--cacheinfo", f"120000,{fake_symlink},src/symlink.txt")
        cls.git("update-index", "--add", "--cacheinfo", f"160000,{first},src/gitlink")
        cls.git("commit", "-qm", "Fixture links")
        cls.pin_sha = cls.git("rev-parse", "HEAD").strip().decode("ascii")
        cls.write("src/a.txt", "new ref, not pin\n")
        cls.git("add", "--", "src/a.txt")
        cls.git("commit", "-qm", "Fixture moves ref")
        cls.tip = cls.git("rev-parse", "HEAD").strip().decode("ascii")
        cls.git("update-ref", ALLOWED_REFS["be"], cls.tip)
        cls.git("update-ref", ALLOWED_REFS["fe_app"], cls.pin_sha)
        cls.git("update-ref", "refs/replace/" + cls.pin_sha, cls.tip)
        cls.write("src/a.txt", "dirty worktree, not pin\n")
        cls.marker = cls.root / "external-ran"
        external = f"echo fake-external > '{cls.marker.as_posix()}'"
        cls.git("config", "diff.fixture.textconv", external)
        cls.git("config", "core.fsmonitor", external)

    @classmethod
    def make_reader(cls, name="be", *, clone=None, cancel=None):
        target = GitTarget(name, cls.repo if clone is None else clone, GITHUB_REPOS[name], ALLOWED_REFS[name])
        return GitReader(target, git=cls.git_bin, home=cls.home, cancel=cancel)

    def setUp(self):
        if not hasattr(type(self), "pin_sha"):
            self.setUpFixture()
        self.reader = self.make_reader()
        self.pins = pin_targets({"be": self.reader}, {"be": self.pin_sha})
        self.tools = CaseTools({"be": self.reader}, self.pins, CatalogFixture())
        empty = self.tools.call("find_modules", dict(query="unmatched-fixture", platform="be"))
        self.assertEqual(empty["untrusted_data"], {"be": []})

    def call(self, tool, **args):
        return self.tools.call(tool, dict(target="be", **args))

    def test_host_retrieval_proves_a_pinned_git_line(self):
        class SeedCatalog(CatalogFixture):
            def prefilter(self, text, *, platform, limit=10):
                rows = super().prefilter(text, platform=platform, limit=limit)
                return {"be": [dict(row, score=20) for row in rows["be"]]}

        tools = FixtureTools(self.reader, self.pins, SeedCatalog())
        result = run_seed('The fixture contains "fake-needle not-the-bracket-file".', tools)
        self.assertEqual(result.status, "ok")
        page, = result.host_evidence["reads"]
        self.assertEqual((page["path"], page["from"], page["to"]), ("src/kept1.txt", 1, 1))
        self.assertTrue(tools.ledger.proven("be", "src/kept1.txt", 1))

    def test_pins_older_sha_replacement_dirty_worktree_and_last_good(self):
        result = self.call("read_file", scope="repo", path="src/a.txt")
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["untrusted_data"]["lines"], ["fake-needle", f"DB_PASSWORD={REDACTED}"])
        self.assertTrue(self.tools.ledger.proven("be", "src/a.txt", 2))
        self.assertEqual(self.pins["be"].sha40, self.pin_sha)
        self.assertFalse(self.pins["be"].stale)
        app = self.make_reader("fe_app")
        other = pin_targets({"be": self.reader, "fe_app": app}, {"be": None})
        self.assertTrue(other["be"].stale)
        self.assertEqual(other["be"].sha40, self.tip)
        self.assertEqual(other["fe_app"].sha40, self.pin_sha)
        self.assertEqual(other["fe_app"].ref, "refs/remotes/origin/app-master")
        for bad in ("HEAD", "0" * 40):
            with self.assertRaisesRegex(ToolError, "^sha_missing$"):
                pin_targets({"be": self.reader}, {"be": bad})

    def test_scoped_listing_and_literal_lookup_use_git_not_worktree(self):
        self.assertTrue(self.call("get_module", id="sample")["ok"])
        self.assertEqual(self.call("list_dir", path="")["untrusted_data"]["entries"],
                         [dict(path="src", kind="dir")])
        listed = self.call("list_dir", path="src")["untrusted_data"]["entries"]
        paths = {entry["path"] for entry in listed}
        self.assertIn("src/ten có dấu #.txt", paths)
        self.assertTrue(paths.isdisjoint(("src/.ENV.Dev", "src/symlink.txt", "src/gitlink")))
        r = self.call("read_file", path="src/kept[1].txt")
        self.assertEqual(r["untrusted_data"]["lines"], ["fake-needle bracket"])
        self.assertEqual(self.call("read_file", path="other/else.txt")["error"], "out_of_scope")
        self.assertEqual(self.call("read_file", path="src/.ENV.Dev")["error"], "denied")
        for path in ("src/symlink.txt", "src/gitlink", "src/binary.txt", "src/invalid.txt"):
            self.assertEqual(self.call("read_file", path=path)["error"], "not_text")
        self.assertEqual(self.call("read_file", path="src/large.txt")["error"], "too_large")
        self.assertEqual(self.call("read_file", path="src/missing.txt")["error"], "not_found")

    def test_grep_only_emits_visible_redacted_hits_and_not_any_denied_path(self):
        response = self.call("search_code", query="fake-needle", scope="repo")
        self.assertTrue(response["ok"], response)
        data = response["untrusted_data"]
        self.assertTrue(data["scan_incomplete"])  # oversized blob not searched
        hits = {(hit["path"], hit["line"]) for hit in data["hits"]}
        self.assertIn(("src/a.txt", 1), hits)  # pinned attributes cannot hide scoped text
        self.assertIn(("src/kept[1].txt", 1), hits)
        self.assertIn(("src/multi.txt", 5), hits)
        self.assertNotIn(("src/multi.txt", 3), hits)
        self.assertTrue({path for path, _ in hits}.isdisjoint((
            ".eNv", "src/.ENV.Dev", "src/large.txt", "src/binary.txt", "src/symlink.txt",
        )))
        self.assertFalse(self.tools.ledger.proven("be", "src/multi.txt", 5))
        literal = self.call("search_code", query="fake-needle", scope="repo", prefix="src/kept[1].txt")
        self.assertEqual(literal["untrusted_data"]["hits"], [dict(path="src/kept[1].txt", line=1)])
        salt = self.call("search_code", query="fake-only", scope="repo")
        self.assertEqual(salt["untrusted_data"]["hits"], [])
        self.assertFalse(self.marker.exists())

    def test_client_seed_is_denied_at_its_exact_path(self):
        for path in (self._SEED_PATH, self._SEED_PATH.lower()):
            with self.subTest(path=path):
                self.assertEqual(self.call("read_file", path=path, scope="repo")["error"], "denied")
                self.assertEqual(self.call("file_history", path=path, scope="repo")["error"], "denied")

        listing = self.call("list_dir", path=self._SEED_DIR, scope="repo")
        self.assertTrue(listing["ok"], listing)
        self.assertEqual(listing["untrusted_data"]["entries"], [dict(path=self._SEED_NEARBY, kind="file")])

        search = self.call("search_code", query="synthetic-seed-marker", scope="repo")
        self.assertTrue(search["ok"], search)
        self.assertEqual(
            {hit["path"] for hit in search["untrusted_data"]["hits"]},
            {self._SEED_NEARBY, self._SEED_OTHER_ROOT},
        )
        for path in (self._SEED_NEARBY, self._SEED_OTHER_ROOT):
            read = self.call("read_file", path=path, scope="repo")
            self.assertTrue(read["ok"], read)
            self.assertEqual(read["untrusted_data"]["lines"], ["synthetic-seed-marker"])

    def test_real_search_paging_preserves_order_and_never_repeats_line(self):
        args = dict(query="fat-page-fixture", prefix="many", scope="repo")
        one = self.call("search_code", **args)["untrusted_data"]
        self.assertEqual([h["line"] for h in one["hits"]], list(range(1, 51)))
        self.assertIsNotNone(one["cursor"])
        two = self.call("search_code", cursor=one["cursor"], **args)["untrusted_data"]
        self.assertEqual([h["line"] for h in two["hits"]], list(range(51, 62)))
        self.assertIsNone(two["cursor"])

    def test_real_search_finds_a_hit_after_the_candidate_page_boundary(self):
        query = "candidate-page-marker"
        filler = self.git("hash-object", "-w", "--stdin", stdin=b"filler\n").strip().decode("ascii")
        match = self.git("hash-object", "-w", "--stdin", stdin=(query + "\n").encode("ascii")).strip().decode("ascii")
        entries = "".join(f"100644 blob {filler}\tfile-{index:03d}.txt\n" for index in range(512))
        entries += f"100644 blob {match}\tfile-512.txt\n"
        tree = self.git("mktree", stdin=entries.encode("ascii")).strip().decode("ascii")
        commit = self.git("commit-tree", tree, "-m", "Candidate page fixture").strip().decode("ascii")
        pins = pin_targets({"be": self.reader}, {"be": commit})
        tools = CaseTools({"be": self.reader}, pins, CatalogFixture())
        tools.call("find_modules", dict(query="unmatched-fixture", platform="be"))
        args = dict(target="be", query=query, scope="repo")

        first = tools.call("search_code", args)
        self.assertTrue(first["ok"], first)
        first = first["untrusted_data"]
        self.assertEqual(first["hits"], [])
        self.assertRegex(first["cursor"], r"^[0-9a-f]{32}$")
        self.assertFalse(first["scan_incomplete"])

        second = tools.call("search_code", dict(args, cursor=first["cursor"]))
        self.assertTrue(second["ok"], second)
        second = second["untrusted_data"]
        self.assertEqual(second["hits"], [dict(path="file-512.txt", line=1)])
        self.assertIsNone(second["cursor"])
        self.assertFalse(second["scan_incomplete"])

    def test_searchable_auth_text_survives_redaction_at_pinned_sha(self):
        self.assertTrue(self.call("get_module", id="sample")["ok"])
        path = "src/auth-fixture.ts"
        for query, expected in (
            ("Invalid or expired token", [dict(path=path, line=1)]),
            ("/api/v1/authentication/refresh-token", [dict(path=path, line=2)]),
            ("Xk9pL2", []),
        ):
            with self.subTest(query=query):
                result = self.call("search_code", query=query, prefix=path)
                self.assertEqual(result["untrusted_data"]["hits"], expected)
        read = self.call("read_file", path=path)
        self.assertIn(REDACTED, read["untrusted_data"]["lines"][4])

    def test_candidate_cut_is_not_empty_module_search(self):
        self.assertEqual(self.call("get_module", id="few")["error"], "not_found")
        with patch.object(CatalogFixture, "scope_paths", return_value=("few",)):
            self.assertTrue(self.call("get_module", id="sample")["ok"])
        with patch("tg_triage.code_tools._CANDIDATE_PAGE", 1):
            one = self.call("search_code", query="missing-fixture")["untrusted_data"]
            self.assertEqual(one["hits"], [])
            self.assertIsNotNone(one["cursor"])
            self.assertEqual(self.call("search_code", query="fake-needle", scope="repo")["error"], "out_of_scope")
            two = self.call("search_code", query="missing-fixture", cursor=one["cursor"])["untrusted_data"]
            self.assertEqual(two["hits"], [])
            self.assertIsNone(two["cursor"])
        self.assertTrue(self.call("search_code", query="fake-needle", scope="repo")["ok"])

    def test_history_and_protected_config_are_pinned_and_hardened(self):
        history = self.call("file_history", path="src/a.txt", scope="repo")
        self.assertTrue(history["ok"], history)
        rows = history["untrusted_data"]["commits"]
        self.assertIsNotNone(re.fullmatch("[0-9a-f]{40}", rows[0]["sha"]))
        self.assertNotEqual(self.tip, rows[0]["sha"])
        self.assertEqual(rows[0]["subject"], f"Fixture Password={REDACTED}")
        self.assertFalse(self.marker.exists())
        scope = self.git("config", "--show-scope", "--get", "safe.directory").decode().strip()
        self.assertEqual(scope, f"command\t{self.repo}")

    def test_config_redirect_is_rejected_before_git_object_reads(self):
        self.git("config", "include.path", str(self.root / "fake-include"))
        try:
            with self.assertRaisesRegex(ToolError, "^denied$"):
                self.make_reader()
        finally:
            self.git("config", "--unset", "include.path")

    def test_alternates_and_commondir_refused_at_init_and_after_pin(self):
        for relative in ("objects/info/alternates", "objects/info/http-alternates", "commondir"):
            with self.subTest(control_file=relative):
                pointer = self.repo / ".git" / relative
                pointer.write_text("fake-redirect\n", encoding="utf-8")
                try:
                    with self.assertRaisesRegex(ToolError, "^denied$"):
                        self.make_reader()
                    with self.assertRaisesRegex(ToolError, "^denied$"):
                        self.reader.read_file(self.pin_sha, "src/a.txt")
                finally:
                    pointer.unlink()

    def test_partial_clone_config_and_config_changed_after_init_are_denied(self):
        config = self.repo / ".git" / "config"
        before = config.read_bytes()
        config.write_bytes(before + b"\n[extensions]\n\tpartialClone = fake-promisor\n")
        try:
            with self.assertRaisesRegex(ToolError, "^denied$"):
                self.make_reader()
            with self.assertRaisesRegex(ToolError, "^denied$"):
                self.reader.verify_commit(self.pin_sha)
        finally:
            config.write_bytes(before)

    def test_git_directory_symlink_is_refused(self):
        clone = self.root / "symlink-clone"
        clone.mkdir()
        try:
            (clone / ".git").symlink_to(self.repo / ".git", target_is_directory=True)
        except OSError as error:
            if os.name == "nt" and error.winerror in (5, 1314):
                self.skipTest("Windows does not grant symlink creation for this test process")
            raise
        with self.assertRaisesRegex(ToolError, "^denied$"):
            self.make_reader(clone=clone)

    @unittest.skipUnless(os.name == "posix", "POSIX clone ownership and permission bits")
    def test_group_or_world_writable_clone_git_dir_and_config_are_denied(self):
        for item, mode in ((self.repo, stat.S_IWGRP), (self.repo / ".git", stat.S_IWOTH),
                           (self.repo / ".git" / "config", stat.S_IWGRP)):
            with self.subTest(node=item.name):
                old = stat.S_IMODE(item.stat().st_mode)
                item.chmod(old | mode)
                try:
                    with self.assertRaisesRegex(ToolError, "^denied$"):
                        self.make_reader()
                    with self.assertRaisesRegex(ToolError, "^denied$"):
                        self.reader.verify_commit(self.pin_sha)
                finally:
                    item.chmod(old)

    def test_pin_targets_honors_the_reader_event_for_reported_and_stale_refs(self):
        event = threading.Event()
        reader = self.make_reader(cancel=event)
        self.assertEqual(pin_targets({"be": reader}, {"be": self.pin_sha})["be"].sha40, self.pin_sha)
        event.set()
        for reported in ({"be": self.pin_sha}, {"be": None}):
            with self.subTest(stale=reported["be"] is None), self.assertRaisesRegex(ToolError, "^cancelled$"):
                pin_targets({"be": reader}, reported)

    def test_timeout_reaps_subprocess_with_inherited_pipe(self):
        child = "import time; time.sleep(4)"
        parent = f"import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', {child!r}]); time.sleep(4)"
        started = time.monotonic()
        with self.assertRaisesRegex(ToolError, "^timeout$"):
            run_git([sys.executable, "-c", parent], cwd=self.repo, env=hardened_env(home=self.home),
                    timeout_s=0.3)
        self.assertLess(time.monotonic() - started, 3)

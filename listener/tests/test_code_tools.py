import os
import json
import sys
import threading
import time
import unittest
from dataclasses import FrozenInstanceError, fields
from pathlib import Path
from unittest.mock import patch

from tg_triage.code_tools import (
    ALLOWED_REFS, GITHUB_REPOS, TARGETS, CaseTools, GitOutput, GitTarget, Pin, ReadLedger, ToolError,
    base_git_args, hardened_env, run_git,
)


class GitPrimitiveTests(unittest.TestCase):
    def setUp(self):
        self.cwd = Path.cwd()
        self.home = self.cwd / "fake-isolated-home"
        self.env = hardened_env(home=self.home)

    def invoke(self, command, **kwargs):
        return run_git([sys.executable, "-c", command], cwd=self.cwd, env=self.env,
                       timeout_s=kwargs.pop("timeout_s", 5), **kwargs)

    def test_frozen_target_allowlists_and_command_scope(self):
        self.assertEqual(TARGETS, ("be", "fe_webapp", "fe_app"))
        self.assertEqual(GITHUB_REPOS, {
            "be": "vlink-group/vlink-nexora", "fe_webapp": "vlink-group/vlink-nexora-fe",
            "fe_app": "vlink-group/vlink-nexora-fe",
        })
        self.assertEqual(ALLOWED_REFS, {
            "be": "refs/remotes/origin/master", "fe_webapp": "refs/remotes/origin/master",
            "fe_app": "refs/remotes/origin/app-master",
        })
        target = GitTarget("be", self.cwd, GITHUB_REPOS["be"], ALLOWED_REFS["be"])
        self.assertEqual(tuple(f.name for f in fields(target)), ("name", "path", "github", "ref"))
        with self.assertRaises(FrozenInstanceError):
            target.ref = "HEAD"
        self.assertEqual(base_git_args(sys.executable, self.cwd), [
            sys.executable, "--no-pager", "--no-optional-locks",
            "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null",
            "-c", f"safe.directory={self.cwd}",
        ])
        with self.assertRaisesRegex(ToolError, "^bad_args$"):
            base_git_args("git", self.cwd)

    def test_environment_is_built_from_allowlist_not_a_copy(self):
        names = (
            "HTTPS_PROXY", "GH_TOKEN", "AWS_SECRET_ACCESS_KEY", "SSH_AUTH_SOCK",
            "GIT_ASKPASS", "GIT_DIR", "GIT_WORK_TREE", "GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS",
            "GIT_EXEC_PATH", "GIT_TRACE", "GIT_TRACE2_EVENT", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
            "GIT_OBJECT_DIRECTORY", "GIT_LITERAL_PATHSPECS", "GIT_ICASE_PATHSPECS",
        )
        with patch.dict(os.environ, dict.fromkeys(names, "fake-poisoned-value") | {"PATH": "fake-path"}):
            env = hardened_env(home=self.home)
        self.assertTrue(set(names).isdisjoint(env))
        self.assertNotIn("fake-path", env["PATH"])
        self.assertEqual(env["HOME"], str(self.home))
        for k, v in {
            "LC_ALL": "C", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_TERMINAL_PROMPT": "0", "GIT_NO_REPLACE_OBJECTS": "1", "GIT_NO_LAZY_FETCH": "1",
            "GIT_OPTIONAL_LOCKS": "0", "GIT_PAGER": "cat",
        }.items():
            self.assertEqual(env[k], v)

    def test_concurrent_io_and_exact_stdout_limit(self):
        payload = b"fixture" * 20000
        result = self.invoke(
            "import sys; sys.stderr.buffer.write(b'd' * 16384); sys.stderr.flush(); "
            "sys.stdout.buffer.write(sys.stdin.buffer.read())",
            stdin=payload, stdout_cap=len(payload),
        )
        self.assertEqual(result, GitOutput(0, payload, None))

    def test_errors_do_not_return_stderr_or_partial_records(self):
        result = self.invoke("import sys; sys.stderr.write('fake-sensitive-stderr'); sys.exit(5)")
        self.assertEqual(result, GitOutput(5, b"", "git_failed"))
        for stream, options in (("stdout", {"stdout_cap": 63}), ("stderr", {"stderr_cap": 63})):
            with self.subTest(stream=stream), self.assertRaisesRegex(ToolError, "^truncated$"):
                self.invoke(f"import sys, time; sys.{stream}.buffer.write(b'x' * 64); "
                            f"sys.{stream}.flush(); time.sleep(5)", **options)

    def test_timeout_and_cancel_interrupt_stalled_stdio(self):
        with self.assertRaisesRegex(ToolError, "^timeout$"):
            self.invoke("import time; time.sleep(5)", timeout_s=0.15, stdin=b"x" * 65536)
        event = threading.Event()
        timer = threading.Timer(0.1, event.set)
        timer.start()
        started = time.monotonic()
        try:
            with self.assertRaisesRegex(ToolError, "^cancelled$"):
                self.invoke("import time; time.sleep(5)", cancel=event)
            self.assertLess(time.monotonic() - started, 3)
        finally:
            timer.join()
        with self.assertRaisesRegex(ToolError, "^cancelled$"):
            self.invoke("raise RuntimeError('must not spawn')", cancel=event)


class CatalogFixture:
    def prefilter(self, text, *, platform, limit=10):
        return {"be": [] if text == "unmatched-fixture"
                else [dict(id="sample", name_vi="Mẫu thử", reason="fixture")]}

    def _get_module(self, target, module_id):
        if target in ("be", "fe_app") and module_id in ("sample", "other", "third", "fourth"):
            return dict(id=module_id, name_vi="Mẫu thử")
        return None

    def expand_links(self, selected):
        return {key: tuple(sorted(ids)) for key, ids in selected.items()}

    def scope_paths(self, target, ids):
        return tuple("src" if module_id == "sample" else module_id for module_id in ids)


class TestReader:
    def __init__(self):
        self.search_result = ([], None, False)
        self.text = ["đã che " + "é" * 150] * 370

    def read_file(self, sha, path, *, cancel=None):
        return self.text

    def search_code(self, sha, query, prefix, *, matcher, after, budget, cancel=None):
        if isinstance(self.search_result, ToolError):
            raise self.search_result
        return self.search_result


class CaseToolsTests(unittest.TestCase):
    def setUp(self):
        self.reader = TestReader()
        self.pins = {name: Pin(name, "a" * 40, ALLOWED_REFS[name], False)
                     for name in ("be", "fe_app")}
        self.tools = CaseTools(dict.fromkeys(self.pins, self.reader), self.pins, CatalogFixture())

    def select(self, name="sample", target="be"):
        return self.tools.call("get_module", dict(target=target, id=name))

    def search(self, **overrides):
        return self.tools.call("search_code", dict(target="be", query="fixture", **overrides))

    def test_schemas_signature_and_strict_args(self):
        self.assertEqual([s["name"] for s in self.tools.schemas()], [
            "find_modules", "get_module", "search_code", "read_file", "list_dir", "file_history",
        ])
        args = dict(target="be", query="fixture")
        one = self.tools.signature("search_code", args)
        self.assertEqual(one, self.tools.signature(
            "search_code", dict(query="fixture", target="be", scope="modules", prefix="")))
        self.assertNotIn("fixture", one)
        self.assertTrue(self.select()["ok"])
        self.assertNotEqual(one, self.tools.signature("search_code", args))
        for tool, args, expected, detail in (
            ("ghp_FAKEtool", {}, "bad_args", "unknown_tool"),
            ("search_code", dict(target="be", query="x" * 201), "bad_args", "invalid_query"),
            ("search_code", dict(target="be", query="DB_PASSWORD=fake"), "denied", "secret_query"),
            ("read_file", {"target": "be", "path": "src/Fake.txt", "from": True}, "bad_args", "invalid_from"),
            ("read_file", dict(target="be", path="../outside.txt"), "bad_args", "invalid_path"),
            ("read_file", dict(target="be", path="src/.ENV"), "denied", "denied_path"),
            ("read_file", dict(target="be", path="other/file.txt"), "out_of_scope", "outside_modules"),
        ):
            with self.subTest(tool=tool, expected=expected):
                response = self.tools.call(tool, args)
                self.assertEqual(response, dict(
                    tool=tool if tool != "ghp_FAKEtool" else "unknown", ok=False, error=expected,
                    detail=detail, hint=response["hint"]))
                self.assertTrue(response["hint"])

    def test_normalized_arguments_share_signature_but_distinct_errors_do_not(self):
        self.assertTrue(self.select()["ok"])
        legacy = {"platform": "backend", "file_path": "/src/Fake.txt/", "start_line": "0", "to": None}
        canonical = {"target": "be", "path": "src/Fake.txt", "from": 1}
        self.assertEqual(self.tools.signature("read_file", legacy), self.tools.signature("read_file", canonical))
        page = self.tools.call("read_file", legacy)
        self.assertTrue(page["ok"], page)
        self.assertGreaterEqual(len(page["normalized"]), 4)
        self.assertTrue(self.search(cursor=None)["ok"])
        invalid_a = dict(canonical, path="../first.txt")
        invalid_b = dict(canonical, path="../second.txt")
        self.assertNotEqual(self.tools.signature("read_file", invalid_a), self.tools.signature("read_file", invalid_b))
        for args in (invalid_a, invalid_b):
            self.assertEqual(self.tools.call("read_file", args)["detail"], "invalid_path")

    def test_selection_cap_and_find_modules_does_not_select(self):
        self.assertEqual(self.tools._repo_scope_reason("be"), "no_selection")
        self.assertEqual(self.search(scope="repo")["error"], "out_of_scope")
        find = self.tools.call("find_modules", dict(platform="be", query="mau"))
        self.assertEqual(find["untrusted_data"]["be"][0]["id"], "sample")
        self.assertEqual(self.search(scope="repo")["error"], "out_of_scope")
        self.assertEqual(self.tools.searched_scope, "modules")
        for key in ("sample", "other", "third", "sample"):
            self.assertTrue(self.select(key)["ok"])
        self.assertEqual(self.select("fourth")["error"], "bad_args")
        self.assertEqual(self.select("absent")["error"], "not_found")

    def test_no_module_paths_requires_completed_selection_on_the_same_target(self):
        self.assertTrue(self.search()["ok"])  # an empty search without selection is not enough
        self.assertEqual(self.search(scope="repo")["error"], "out_of_scope")
        empty = self.tools.call("find_modules", dict(platform="be", query="unmatched-fixture"))
        self.assertEqual(empty["untrusted_data"], {"be": []})
        self.assertEqual(self.tools._repo_scope_reason("be"), "no_module_paths")
        self.assertEqual(self.tools._repo_scope_reason("fe_app"), "no_selection")
        wrong_target = self.tools.call("search_code", dict(target="fe_app", query="x", scope="repo"))
        self.assertEqual(wrong_target["error"], "out_of_scope")
        self.assertTrue(self.search(scope="repo")["ok"])
        self.assertEqual(self.tools._repo_scope_reasons, {"be": "no_module_paths"})

        with patch.object(CatalogFixture, "scope_paths", return_value=()):
            self.assertTrue(self.select(target="fe_app")["ok"])
        self.assertEqual(self.tools._repo_scope_reason("fe_app"), "no_module_paths")
        opened = self.tools.call("search_code", dict(target="fe_app", query="x", scope="repo"))
        self.assertTrue(opened["ok"])
        self.assertEqual(self.tools._repo_scope_reasons["fe_app"], "no_module_paths")

    def test_repo_expansion_requires_exhausted_unprefixed_zero_result(self):
        self.select()
        self.select(target="fe_app")
        for failure in ("timeout", "truncated", "denied"):
            self.reader.search_result = ToolError(failure)
            self.assertEqual(self.search()["error"], failure)
            self.assertEqual(self.search(scope="repo")["error"], "out_of_scope")
        self.reader.search_result = ([], None, True)
        self.assertTrue(self.search()["ok"])
        self.assertEqual(self.search(scope="repo")["error"], "out_of_scope")
        self.reader.search_result = ([], None, False)
        self.assertTrue(self.search(prefix="src/file.txt")["ok"])
        self.assertEqual(self.search(scope="repo")["error"], "out_of_scope")
        self.assertEqual(self.tools.searched_scope, "modules")
        self.assertTrue(self.search()["ok"])
        self.assertTrue(self.search(scope="repo")["ok"])
        self.assertEqual(self.tools.searched_scope, "repo")
        self.assertEqual(self.tools.call("search_code", dict(target="fe_app", query="x", scope="repo"))["error"],
                         "out_of_scope")
        self.select("other")
        self.assertEqual(self.search(scope="repo")["error"], "out_of_scope")

    def test_previous_hit_and_cursor_mismatch_do_not_open_repo(self):
        self.select()
        self.reader.search_result = ([dict(path="src/a", line=1)], ("src/a", 1), False)
        chunk = self.search()["untrusted_data"]
        self.assertEqual(self.search(scope="repo")["error"], "out_of_scope")
        self.assertEqual(self.tools.call("search_code", dict(target="be", query="other",
                                                             cursor=chunk["cursor"]))["error"], "bad_args")
        self.reader.search_result = ([], None, False)
        self.assertTrue(self.search(cursor=chunk["cursor"])["ok"])
        self.assertEqual(self.search(scope="repo")["error"], "out_of_scope")

    def test_page_size_utf8_json_and_proof_only_returned_lines(self):
        self.select()
        args = {"target": "be", "path": "src/file.txt", "from": 2, "to": 369}
        first = self.tools.call("read_file", args)
        self.assertTrue(first["ok"])
        page = first["untrusted_data"]
        self.assertLessEqual(len(json.dumps(first).encode("utf-8")), 65536)
        self.assertLessEqual(len(page["lines"]), 300)
        self.assertTrue(self.tools.ledger.proven("be", "src/file.txt", page["to"]))
        self.assertFalse(self.tools.ledger.proven("be", "src/file.txt", page["to"] + 1))
        self.assertFalse(self.tools.ledger.proven("be", "src/file.txt", 1))
        self.assertFalse(self.tools.ledger.proven("fe_app", "src/file.txt", 2))
        next_args = dict(target="be", path="src/file.txt", cursor=page["cursor"])
        self.assertNotEqual(self.tools.signature("read_file", args), self.tools.signature("read_file", next_args))
        next_page = self.tools.call("read_file", next_args)["untrusted_data"]
        self.assertEqual(next_page["from"], page["to"] + 1)
        self.assertEqual(self.tools.files_read, 1)
        self.assertEqual(self.tools.lines_read, next_page["to"] - 1)
        self.tools.call("read_file", args)
        self.assertEqual(self.tools.lines_read, next_page["to"] - 1)
        self.reader.text = ["x" * 66000]
        self.assertEqual(self.tools.call("read_file", dict(target="be", path="src/long.txt"))["error"], "too_large")
        self.assertFalse(self.tools.ledger.proven("be", "src/long.txt", 1))

    def test_ledger_does_not_prove_gap_or_different_sha(self):
        ledger = ReadLedger()
        ledger._record("be", "a" * 40, "src/a", 1, 3)
        ledger._record("be", "a" * 40, "src/a", 7, 9)
        self.assertFalse(ledger._proven_range("be", "a" * 40, "src/a", 2, 8))
        ledger._record("be", "a" * 40, "src/a", 4, 6)
        self.assertTrue(ledger._proven_range("be", "a" * 40, "src/a", 2, 8))
        self.assertFalse(ledger._proven_range("be", "b" * 40, "src/a", 2, 8))
        self.assertFalse(ledger.proven("be", "src/a", True))
        self.assertEqual(ledger.lines_read, 9)

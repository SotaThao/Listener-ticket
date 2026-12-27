"""github_cli.py against the fake GitHub of the GĐ3 tests.  python -m unittest discover -s agent-team/bots/test"""
import base64
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "listener/src"), str(ROOT / "listener/tests"), str(ROOT / "agent-team/bots")]

from delivery_support import FILE_A, FILE_B, Clock, FakeGitHub  # noqa: E402
import github_cli  # noqa: E402
from tg_triage import delivery_flow as flow, delivery_github  # noqa: E402
from tg_triage.delivery_github import GitHubError  # noqa: E402

FIXED = "const a = 10;\nconst b = 2;\n"
TEST = "tests-unit/new.test.mjs"
BRANCH = "feature/7_agent-team"


class GitHub(FakeGitHub):
    """With what the fake leaves out: real file hashes, commit messages and editing a pull request."""

    def blob(self, data):
        key = github_cli.blob_sha(data.decode())
        self.blobs[key] = data
        return key

    def compare_files(self, number, base):
        super().compare_files(number, base)
        after = self.files_at(self.pulls[number]["head"]["sha"])
        self.pr_files[number] = [dict(item, sha=after.get(item["filename"])) for item in self.pr_files[number]]

    def get(self, path):
        if path.startswith("/issues?"):
            self._enter("GET", path)
            asked = dict(part.split("=") for part in path.partition("?")[2].split("&"))
            size, page = int(asked["per_page"]), int(asked.get("page", 1))
            items = [self.issues[number] for number in sorted(self.issues, reverse=True)]
            if "labels" in asked:
                items = [item for item in items if any(label["name"] == asked["labels"] for label in item["labels"])]
            return items[(page - 1) * size:page * size]
        value = super().get(path) if not path.startswith("/contents/") or not path.endswith("ref=main") else None
        if match := re.fullmatch(r"/git/commits/([0-9a-f]{40})", path):
            value["message"] = self.commits[match[1]].get("message", "")
        return value

    def post(self, path, body):
        if path == "/issues":
            failure = self._enter("POST", path)
            number = max(self.issues, default=0) + 1
            self.add_issue(number, body["title"], body["body"], labels=body["labels"])
            if failure:
                self._raise(failure)
            return dict(number=number)
        value = super().post(path, body)
        if path == "/git/commits":
            self.commits[value["sha"]]["message"] = body["message"]
        return value

    def patch(self, path, body):
        if match := re.fullmatch(r"/pulls/(\d+)", path):
            self._enter("PATCH", path)
            self.pulls[int(match[1])].update(body)
            return {}
        return super().patch(path, body)


class Case(unittest.TestCase):
    def setUp(self):
        self.github = GitHub(Clock())
        self.main = self.github.refs["main"]
        self.ask = dict(number=7, title="Ảnh méo", files={FILE_A: FIXED}, scope=[FILE_A], main=self.main,
                        report=dict(changed=[FILE_A], patch_sha="ab" * 32, agent=dict(cause="Sai số @ai #3", change="Đổi số",
                                    images={}, checks=[dict(name="build", ok=True, seconds=3)])))

    def do(self, op, **more):
        return github_cli.answer({**self.ask, "op": op, **more}, self.github)

    def ready(self):
        done = self.do("deliver")
        self.github.ci(done["pr"])
        return dict(pr=done["pr"], head=done["head"])

    def executable(self, commit):
        tree = self.github.commits[commit]["tree"]
        get = self.github.get

        def changed(path):
            answer = get(path)
            if path == f"/git/trees/{tree}?recursive=1":
                next(item for item in answer["tree"] if item["path"] == FILE_A)["mode"] = "100755"
            return answer
        self.github.get = changed


class Deliver(Case):
    def test_one_branch_one_commit_one_pull_request(self):
        done = self.do("deliver")
        self.assertEqual("done", done["status"])
        head, pull = self.github.refs[BRANCH], self.github.pulls[done["pr"]]
        self.assertEqual([self.main], self.github.commits[head]["parents"])
        self.assertEqual({FILE_A}, {f["filename"] for f in self.github.pr_files[done["pr"]]})
        self.assertIn("Refs #7", pull["body"])
        self.assertNotIn("@ai", pull["body"])
        self.assertTrue(pull["title"].startswith(BRANCH + ": "))

    def test_again_changes_nothing(self):
        done, writes = self.do("deliver"), len(self.github.writes())
        self.assertEqual(done, self.do("deliver", pr=done["pr"]))
        self.assertEqual(done, self.do("deliver"))
        self.assertEqual(writes, len(self.github.writes()))

    def test_notes_follow_the_same_pr_without_mentions_or_private_data(self):
        done = self.do("deliver")
        pull = self.github.pulls[done["pr"]]
        self.assertNotIn("### Lưu ý", pull["body"])
        self.ask["report"]["luu_y"] = ["Kiểm thêm màn hình hẹp", "Xem lại @ai #3\n[mở](https://example.org)", "Mật khẩu là abcdef"]
        self.assertEqual(done, self.do("deliver", pr=done["pr"]))
        body = self.github.pulls[done["pr"]]["body"]
        self.assertIn("### Lưu ý\n- Kiểm thêm màn hình hẹp\n- Xem lại", body)
        for text in ("@ai", "#3", "https://example.org", "abcdef"):
            self.assertNotIn(text, body)
        writes = len(self.github.writes())
        self.assertEqual(done, self.do("deliver", pr=done["pr"]))
        self.assertEqual(writes, len(self.github.writes()))

    def test_secret_notes_are_hidden_once_and_never_block_delivery_or_retries(self):
        token = "ghp_" + "a1B2" * 9
        hidden = "Có lưu ý đã bị ẩn vì có thể chứa khóa hoặc token."
        self.ask["report"]["luu_y"] = ["Không hiện cả câu " + token, "Chỉ kiểm khung hẹp", 'password = "private-example"']
        with mock.patch.object(self.github, "post", wraps=self.github.post) as posted:
            done = self.do("deliver")
            self.assertEqual("done", done["status"])
            for private in (token, "Không hiện cả câu", "password =", "private-example"):
                self.assertNotIn(private, str(posted.call_args_list))
        body = self.github.pulls[done["pr"]]["body"]
        self.assertIn("### Lưu ý\n- Chỉ kiểm khung hẹp\n- " + hidden, body)
        self.assertEqual(1, body.count(hidden))
        writes = len(self.github.writes())
        self.assertEqual(done, self.do("deliver", pr=done["pr"]))
        self.assertEqual(writes, len(self.github.writes()))
        self.ask["report"]["luu_y"] = ["Chỉ có khóa " + token]
        with mock.patch.object(self.github, "patch", wraps=self.github.patch) as patched:
            self.assertEqual(done, self.do("deliver", pr=done["pr"]))
            self.assertNotIn(token, str(patched.call_args_list))
        self.assertTrue(self.github.pulls[done["pr"]]["body"].endswith("### Lưu ý\n- " + hidden + "\n\n<!-- /agent-team:notes -->"))

    def test_nothing_private_in_the_title_the_commit_or_the_text(self):
        token = "ghp_" + "a1B2" * 9
        self.ask["title"] = "Mật khẩu là hoa sen trắng, không vào được"
        self.ask["report"]["agent"].update(cause="Gọi 0912 345 678\nDùng " + token, change="mk: abc def\nXem www.example.org/a")
        self.ask["report"]["luu_y"] = ["Pass là một hai ba"]
        done = self.do("deliver")
        public = json.dumps([self.github.pulls[done["pr"]], self.github.commits[done["head"]].get("message")], ensure_ascii=False)
        for private in ("hoa", "sen", "trắng", "0912", "345 678", token, "abc", "def", "www.", "hai ba"):
            self.assertNotIn(private, public)
        self.assertIn("không vào được", public)

    def test_very_many_notes_still_fit(self):
        self.ask["report"]["luu_y"] = [f"Lưu ý {i} " + "x" * 900 for i in range(200)]
        body = self.github.pulls[self.do("deliver")["pr"]]["body"]
        self.assertLess(len(body), 60000)
        self.assertIn("Còn 170 lưu ý", body)

    def test_a_pull_request_closed_after_a_lost_answer_is_used_again_and_a_merged_one_is_not(self):
        first = self.do("deliver")["pr"]
        self.github.pulls[first]["state"] = "closed"
        self.assertEqual(first, self.do("deliver")["pr"])
        self.assertEqual("open", self.github.pulls[first]["state"])
        self.github.pulls[first].update(state="closed", merged_at="2026-12-26T00:00:00Z")
        self.assertNotEqual(first, self.do("deliver")["pr"])

    def test_a_pull_request_that_was_merged_before_its_number_arrived_is_the_one_of_this_fix(self):
        self.github.fail("POST", "/pulls$", applied=True)
        self.assertEqual("error", self.do("deliver", known=[])["status"])
        [(number, pull)] = self.github.pulls.items()
        pull.update(state="closed", merged_at="2026-12-26T00:00:00Z")
        self.assertEqual({"status": "done", "pr": number, "head": pull["head"]["sha"]}, self.do("deliver", known=[]))
        self.assertNotEqual(number, self.do("deliver", known=[number])["pr"], "one the ticket had before says nothing about this fix")

    def test_a_renamed_file_is_other_content(self):
        pr = self.ready()["pr"]
        self.assertEqual([], self.do("look", pr=pr)["reasons"])
        self.github.pr_files[pr][0].update(status="renamed", previous_filename=FILE_B)
        self.assertIn("other_content", self.do("look", pr=pr)["reasons"])

    def test_a_lost_answer_makes_nothing_twice(self):
        for method, path in (("POST", "/git/refs"), ("POST", "/pulls$")):
            with self.subTest(path):
                self.setUp()
                self.github.fail(method, path, applied=True)
                self.assertEqual("error", self.do("deliver")["status"])
                self.assertEqual("done", self.do("deliver")["status"])
                self.assertEqual(1, len(self.github.pulls))
                self.assertEqual(1, len(self.github.writes("/git/commits")))

    def test_a_repair_goes_on_top_and_takes_back_what_it_no_longer_changes(self):
        self.ask["files"] = {FILE_A: FIXED, TEST: "test\n"}
        first = self.do("deliver")
        second = self.do("deliver", pr=first["pr"], files={FILE_A: "const a = 11;\n"})
        self.assertEqual(first["pr"], second["pr"])
        self.assertEqual([first["head"]], self.github.commits[second["head"]]["parents"])
        self.assertNotIn(TEST, self.github.files_at(BRANCH))

    def test_main_went_on_elsewhere(self):
        first, main = self.do("deliver"), self.github.push_main({FILE_B: b"const c = 4;\n"})
        second = self.do("deliver", pr=first["pr"])
        self.assertEqual([first["head"], main], self.github.commits[second["head"]]["parents"])
        self.assertEqual(b"const c = 4;\n", self.github.blobs[self.github.files_at(BRANCH)[FILE_B]])

    def test_main_changed_the_same_file(self):
        self.github.push_main({FILE_A: b"const a = 5;\n"})
        self.assertEqual({"status": "main_changed", "files": [FILE_A]}, self.do("deliver"))
        self.assertEqual([], self.github.writes())

    def test_main_changed_only_the_mode_of_the_approved_file(self):
        self.executable(self.github.push_main({FILE_B: b"elsewhere\n"}))
        self.assertEqual({"status": "main_changed", "files": [FILE_A]}, self.do("deliver"))
        self.assertEqual([], self.github.writes())

    def test_refresh_keeps_the_reviewers_title_and_notes_and_updates_the_fix(self):
        ready = self.ready()
        pull = self.github.pulls[ready["pr"]]
        title, note = "Giữ tiêu đề", "\n\n### Ý kiến\nKhông đổi phần này."
        pull.update(title=title, body=pull["body"] + note)
        self.github.push_main({FILE_B: b"elsewhere\n"})
        self.ask["report"]["agent"]["change"] = "Giữ tỷ lệ ở khung nhỏ"
        self.ask["report"]["luu_y"] = ["Đã thử lại"]
        self.assertEqual("done", self.do("deliver", pr=ready["pr"])["status"])
        self.assertEqual(title, pull["title"])
        for text in (note, "Giữ tỷ lệ ở khung nhỏ", "Đã thử lại"):
            self.assertEqual(1, pull["body"].count(text))
        self.assertNotIn("Đổi số", pull["body"])
        writes = self.github.writes()
        self.do("deliver", pr=ready["pr"])
        self.assertEqual(writes, self.github.writes())

    def test_a_commit_of_somebody_else_is_not_covered_without_asking(self):
        done = self.do("deliver")
        entries = {**self.github.files_at(BRANCH), FILE_B: self.github.blob(b"by hand\n")}
        head = self.github.refs[BRANCH] = self.github.commit(self.github.tree(entries), [done["head"]])
        self.assertEqual({"status": "foreign", "head": head}, self.do("deliver", pr=done["pr"]))
        self.assertEqual("done", self.do("deliver", pr=done["pr"], over=head)["status"])
        self.assertIn(head, self.github.ancestors(BRANCH))

    def test_a_commit_of_a_ticket_whose_number_begins_the_same_is_foreign(self):
        done, number = self.do("deliver"), self.ask["number"]
        for other, status in ((f"{number}1", "foreign"), (number, "done")):
            head = self.github.refs[BRANCH] = self.github.commit(
                self.github.tree({**self.github.files_at(BRANCH), FILE_B: self.github.blob(b"other\n")}), [done["head"]])
            self.github.commits[head]["message"] = f"x\n\nRefs #{other}\n{github_cli.mark(other)}"
            self.assertEqual(status, self.do("deliver", pr=done["pr"])["status"])

    def test_refused_files(self):
        for files, scope, code in (({FILE_A: FIXED}, [], "scope"), ({FILE_A: FIXED, FILE_B: "x\n"}, [FILE_A], "scope"),
                                   ({"src/new.js": "x\n"}, ["src/new.js"], "path"), ({".github/a.yml": "x\n"}, [".github/a.yml"], "path"),
                                   ({FILE_A: "token = 'ghp_" + "a1B2" * 9 + "'\n"}, [FILE_A], "secret")):
            with self.subTest(files):
                self.assertEqual({"status": "refused", "code": code}, self.do("deliver", files=files, scope=scope))
        self.assertEqual([], self.github.writes())

    def test_a_closed_pull_request_is_opened_again(self):
        done = self.do("deliver")
        self.github.pulls[done["pr"]]["state"] = "closed"
        self.assertEqual(done, self.do("deliver", pr=done["pr"]))
        self.assertEqual("open", self.github.pulls[done["pr"]]["state"])


class LookAndMerge(Case):
    def test_synced_pr_cannot_overwrite_a_change_to_the_approved_file(self):
        ready = self.ready()
        main = self.github.push_main({FILE_A: b"changed on main\n"})
        entries = {**self.github.files_at(main), FILE_A: self.github.blob(FIXED.encode())}
        ready["head"] = self.github.refs[BRANCH] = self.github.commit(self.github.tree(entries), [ready["head"], main])
        self.github.pulls[ready["pr"]]["base"]["sha"] = main
        self.github.catch_up(BRANCH)
        self.github.ci(ready["pr"])
        self.ask["report"]["luu_y"] = ["Không ghi vào PR này"]
        writes = self.github.writes()
        for op in ("look", "merge"):
            with self.subTest(op=op):
                seen = self.do(op, **ready)
                self.assertEqual(("main_changed", [FILE_A]), (seen["status"], seen.get("files")))
        self.assertEqual(writes, self.github.writes())
        self.assertEqual(main, self.github.refs["main"])

    def test_a_different_executable_bit_blocks_the_merge_before_it_happens(self):
        ready = self.ready()
        self.executable(ready["head"])
        seen, done = self.do("look", **ready), self.do("merge", **ready)
        self.assertIn("other_content", seen["reasons"])
        self.assertEqual("open", done["status"])
        self.assertEqual([], self.github.writes("/merge"))

    def test_main_moves_during_the_last_checks_before_the_merge(self):
        ready = self.ready()
        pages = self.github.pages

        def move_main(path, *args, **kwargs):
            if path.endswith("/files"):
                self.github.push_main({FILE_A: b"new version\n"})
            return pages(path, *args, **kwargs)

        self.github.pages = move_main
        seen = self.do("merge", **ready)
        self.assertEqual("main_changed", seen["status"])
        self.assertEqual([], self.github.writes("/merge"))

    def test_a_reviewers_list_is_not_the_bots_list_even_on_a_legacy_pr(self):
        for legacy in (False, True):
            with self.subTest(legacy=legacy):
                self.setUp()
                ready = self.ready()
                pull = self.github.pulls[ready["pr"]]
                if legacy:
                    pull["body"] = flow.pr_body(7, self.ask["report"])
                reviewer = "\n\n### Lưu ý\n- Hỏi đội vận hành trước."
                pull["body"] += reviewer
                self.ask["report"]["luu_y"] = ["Màn hình nhỏ"]
                self.do("look", **ready)
                self.ask["report"]["luu_y"].append("Màn hình rộng")
                self.do("look", **ready)
                self.do("deliver", pr=ready["pr"])
                for text in (reviewer, "Màn hình nhỏ", "Màn hình rộng", "Refs #7"):
                    self.assertEqual(1, pull["body"].count(text), text)
                self.assertIn("<!-- agent-team:", pull["body"])

    def test_existing_notes_of_a_legacy_pr_are_not_duplicated(self):
        ready = self.ready()
        pull = self.github.pulls[ready["pr"]]
        pull["body"] = flow.pr_body(7, self.ask["report"]) + "\n\n### Lưu ý\n- Ghi chú cũ\n\n### Ý kiến\nGiữ lại."
        self.ask["report"]["luu_y"] = ["Ghi chú cũ", "Ghi chú mới"]
        self.do("look", **ready)
        self.do("look", **ready)
        for text in ("Ghi chú cũ", "Ghi chú mới", "Giữ lại.", "<!-- agent-team:"):
            self.assertIn(text, pull["body"])
        self.assertEqual(1, pull["body"].count("Ghi chú cũ"))

    def test_an_extra_file_in_a_manual_merge_is_not_the_accepted_fix_even_when_live(self):
        for method in ("squash", "merge"):
            with self.subTest(method):
                self.setUp()
                ready = self.ready()
                entries = {**self.github.files_at(BRANCH), FILE_B: self.github.blob(b"by hand\n")}
                self.github.refs[BRANCH] = self.github.commit(self.github.tree(entries), [ready["head"]])
                self.github.catch_up(BRANCH)
                commit = self.github.merge(ready["pr"], method)
                self.github.deploy(commit)
                seen = self.do("look", pr=ready["pr"])
                self.assertEqual(("merged", commit, "unverified"), (seen["status"], seen["commit"], seen["deployed"]))
                self.assertIn("other_content", seen["reasons"])

    def test_verify_the_merged_tree_even_when_the_pull_request_files_still_match(self):
        ready = self.ready()
        self.github.push_main({FILE_B: b"unrelated\n"})
        commit = self.github.merge(ready["pr"], "merge")
        self.github.deploy(commit)
        self.assertEqual("verified", self.do("look", pr=ready["pr"])["deployed"])
        entries = {**self.github.files_at(commit), FILE_A: self.github.blob(b"manual conflict resolution\n")}
        self.github.commits[commit]["tree"] = self.github.tree(entries)
        seen = self.do("look", pr=ready["pr"])
        self.assertEqual("unverified", seen["deployed"])
        self.assertIn("other_content", seen["reasons"])

    def test_late_notes_only_patch_the_open_description_once_and_use_the_public_filter(self):
        self.ask["report"]["luu_y"] = ["Lưu ý cũ"]
        ready = self.ready()
        pull = self.github.pulls[ready["pr"]]
        pull["body"] = "Ghi chú của người duyệt\n" + pull["body"] + "\n\n### Ý kiến\nCần giữ nguyên."
        pull["title"] = "Tiêu đề do người duyệt sửa"
        head = self.github.refs[BRANCH]
        token = "ghp_" + "a1B2" * 9
        self.ask["report"]["luu_y"] += ["Ảnh trên máy bảng", "Gọi 0912 345 678", "Mật khẩu là sen trắng",
                                         "Xem www.example.org @ai #3", "Bỏ cả câu " + token]
        with mock.patch.object(self.github, "patch", wraps=self.github.patch) as patch:
            for _ in range(2):
                self.assertEqual("open", self.do("look", pr=ready["pr"])["status"])
            self.assertIn("Ảnh trên máy bảng", pull["body"])
            self.assertEqual(1, pull["body"].count("Lưu ý cũ"))
            self.assertEqual(1, pull["body"].count("### Lưu ý"))
            self.assertIn("đã bị ẩn", pull["body"])
            self.assertTrue(pull["body"].startswith("Ghi chú của người duyệt"))
            self.assertTrue(pull["body"].endswith("### Ý kiến\nCần giữ nguyên."))
            for private in ("0912", "sen trắng", "www.", "@ai", "#3", token, "Bỏ cả câu"):
                self.assertNotIn(private, pull["body"])
            patch.assert_called_once_with(f"/pulls/{ready['pr']}", {"body": pull["body"]})
            self.assertEqual(head, self.github.refs[BRANCH])
            self.ask["report"]["luu_y"].append("Sau khi đóng")
            pull["state"] = "closed"
            self.assertEqual("closed", self.do("look", pr=ready["pr"])["status"])
            self.github.merge(ready["pr"])
            self.assertEqual("merged", self.do("look", pr=ready["pr"])["status"])
            self.assertEqual(1, patch.call_count)

    def test_waits_then_ready(self):
        done = self.do("deliver")
        self.assertEqual(["ci_missing"], self.do("look", pr=done["pr"])["reasons"])
        self.github.ci(done["pr"])
        self.assertEqual([], self.do("look", pr=done["pr"])["reasons"])
        self.github.pulls[done["pr"]].update(mergeable=None, mergeable_state="unknown")
        self.assertEqual(["mergeable_unknown"], self.do("look", pr=done["pr"])["reasons"])
        self.github.pulls[done["pr"]].update(mergeable=True, mergeable_state="unstable")
        self.assertEqual(["other_check"], self.do("look", pr=done["pr"])["reasons"])

    def test_says_what_failed(self):
        done = self.do("deliver")
        self.github.ci(done["pr"], conclusion="failure", failed_step="Unit tests", log="one\n##[error]two\nthree")
        seen = self.do("look", pr=done["pr"])
        self.assertEqual((["ci_failed"], "Unit tests", "one\n##[error]two"), (seen["reasons"], seen["step"], seen["log"]))

    def test_merges_exactly_what_was_accepted(self):
        ready = self.ready()
        done = self.do("merge", **ready)
        self.assertEqual(("merged", self.github.refs["main"], "waiting"), (done["status"], done["commit"], done["deployed"]))
        self.github.deploy(done["commit"])
        self.assertEqual("verified", self.do("look", pr=ready["pr"])["deployed"])
        self.do("merge", **ready)
        self.assertEqual(1, len(self.github.writes("/merge")))

    def test_does_not_merge(self):
        def other_head(ready): ready["head"] = "0" * 40
        def main_moved(ready): self.github.push_main({FILE_B: b"const c = 4;\n"})
        def failed(ready): self.github.ci(ready["pr"], conclusion="failure", failed_step="x")
        def refused(ready): self.github.reviews[ready["pr"]] = [dict(id=1, state="CHANGES_REQUESTED", user=dict(id=1))]
        def draft(ready): self.github.pulls[ready["pr"]]["draft"] = True
        def closed(ready): self.github.pulls[ready["pr"]]["state"] = "closed"

        def other_content(ready):
            entries = {**self.github.files_at(BRANCH), FILE_B: self.github.blob(b"by hand\n")}
            self.github.refs[BRANCH] = ready["head"] = self.github.commit(self.github.tree(entries), [ready["head"]])
            self.github.catch_up(BRANCH)
            self.github.ci(ready["pr"])
        for spoil in (other_head, main_moved, failed, refused, draft, closed, other_content):
            with self.subTest(spoil.__name__):
                self.setUp()
                ready = self.ready()
                spoil(ready)
                self.assertNotEqual("merged", self.do("merge", **ready)["status"])
                self.assertEqual([], self.github.writes("/merge"))

    def test_a_lost_answer_of_the_merge(self):
        ready = self.ready()
        self.github.fail("PUT", "/merge", applied=True)
        self.assertEqual("error", self.do("merge", **ready)["status"])
        self.assertEqual("merged", self.do("merge", **ready)["status"])
        self.assertEqual(1, len(self.github.writes("/merge")))

    def test_a_deployment_that_failed(self):
        ready = self.ready()
        commit = self.do("merge", **ready)["commit"]
        self.github.deploy(commit, conclusion="failure", site=False)
        self.assertEqual("unverified", self.do("look", pr=ready["pr"])["deployed"])

    def test_landing_says_only_whether_it_is_on_its_way(self):
        ready = self.ready()
        landing = lambda: {k: v for k, v in self.do("landing", pr=ready["pr"]).items() if k != "proofs"}
        self.assertEqual({"status": "open"}, landing())
        commit = self.do("merge", **ready)["commit"]
        before = len(self.github.writes(""))
        self.assertEqual({"status": "merged", "commit": commit, "deployed": "waiting"}, landing())
        self.github.deploy(commit)
        self.assertEqual("verified", landing()["deployed"])
        self.github.deploy(commit, conclusion="failure", site=False)
        self.assertEqual("unverified", landing()["deployed"])
        self.assertEqual(before, len(self.github.writes("")))

    def test_nothing_is_on_its_way_once_the_site_has_gone_on_from_it(self):
        ready = self.ready()
        commit = self.do("merge", **ready)["commit"]
        landing = lambda: self.do("landing", pr=ready["pr"])["deployed"]
        self.github.deploy(commit, conclusion="failure", site=False)
        self.assertEqual("unverified", landing())
        self.github.site = self.github.push_main({FILE_B: b"const c = 4;\n"})
        self.assertEqual("verified", landing(), "its own run failed")
        self.github.runs.clear()
        self.assertEqual("verified", landing(), "and GitHub does not list it any more")
        self.github.site = self.main
        self.assertEqual("waiting", landing())

    def test_a_later_merge_is_live_already(self):
        ready = self.ready()
        commit = self.do("merge", **ready)["commit"]
        self.github.deploy(commit)
        self.github.site = self.github.push_main({FILE_B: b"const c = 4;\n"})
        self.assertEqual("verified", self.do("look", pr=ready["pr"])["deployed"])
        self.github.site = self.main
        self.assertEqual("unverified", self.do("look", pr=ready["pr"])["deployed"])


class Issue(Case):
    def put(self, *messages, **more):
        return self.do("issue", **{"source": "tg:-100/5", "title": "Ảnh méo", "messages": messages, **more})

    def test_many_long_messages_fit_and_the_phone_number_is_left_out(self):
        self.put("Gọi 0912 345 678", *["dài " * 900] * 30)
        body = self.github.issues[1]["body"]
        self.assertLess(len(body), 60000)
        self.assertRegex(body, r"Còn \d+ tin, xem trong Admin")
        self.assertNotIn("0912", body)

    def test_once_for_each_source(self):
        self.github.fail("POST", "/issues", applied=True)
        self.assertEqual("error", self.put("Ảnh bị méo")["status"])
        self.assertEqual({"status": "done", "number": 1}, self.put("Ảnh bị méo"))
        self.assertEqual({"status": "done", "number": 2}, self.put("Khác", source="tg:-100/6"))
        self.assertEqual(2, len(self.github.issues))

    def test_find_only_looks(self):
        self.assertEqual({"status": "missing"}, self.do("find", source="tg:-100/5"))
        self.put("Ảnh bị méo")
        self.assertEqual({"status": "done", "number": 1}, self.do("find", source="tg:-100/5"))
        self.assertEqual({"status": "missing"}, self.do("find", source="tg:-100/6"))
        self.assertEqual([("POST", "/issues")], self.github.writes("/issues"))

    def test_retry_finds_the_source_mark_even_if_the_label_was_removed(self):
        self.github.fail("POST", "/issues", applied=True)
        self.assertEqual("error", self.put("Ảnh méo")["status"])
        self.github.issues[1].update(labels=[], state="closed")
        self.github.add_issue(2, body=self.github.issues[1]["body"])
        self.github.issues[2]["pull_request"] = {}
        self.assertEqual({"status": "done", "number": 1}, self.put("Ảnh méo"))
        self.assertEqual([("POST", "/issues")], self.github.writes("/issues"))

    def test_issue_and_pr_remove_private_link_suffixes_but_keep_ordinary_questions(self):
        for link in ("www.example.org/p", "example.org/p", "EXAMPLE.org:8443", "//example.org/p",
                     "/don-hang", "./don-hang", "../don-hang", "orders/view", "page.html", "https://example.org/p"):
            with self.subTest(link=link):
                self.setUp()
                text = f"Đúng chưa? ({link}?client=PrivateA&value=B#PrivateB), xem {link}#PrivateC rồi báo lại."
                self.put(text, title=text)
                self.ask["report"]["agent"]["cause"] = text
                done = self.do("deliver", title=text)
                issue, pull = self.github.issues[1], self.github.pulls[done["pr"]]
                for field in (issue["title"], issue["body"], pull["title"], pull["body"], self.github.commits[done["head"]]["message"]):
                    self.assertNotIn("Private", field)
                    self.assertIn("Đúng chưa?", field)
                    self.assertIn("rồi báo lại.", field)
        self.assertEqual("Đồng ý không? Có/không? C# và #42", github_cli.clean("Đồng ý không? Có/không? C# và #42"))

    def test_a_quote_or_a_bare_query_does_not_end_what_is_removed(self):
        for link in ("https://example.org/p?name=O'Neil&client=PrivateA", 'example.org/p?q="a"&client=PrivateA', "https://example.org/p?q=<b>&client=PrivateA",
                     "https://example.org/p?q=`x`&client=PrivateA", "?client=PrivateA&order=PrivateB", "#token=PrivateA",
                     "orders?preview&client=PrivateA", "?preview&client=PrivateA", "orders#x&client=PrivateA", "orders?client%3DPrivateA"):
            with self.subTest(link=link):
                self.assertNotIn("Private", github_cli.clean(f"Xem {link} rồi báo lại."))
                self.assertIn("rồi báo lại.", github_cli.clean(f"Xem {link} rồi báo lại."))
        self.assertEqual("'https://example.org/p', nhé", github_cli.clean("'https://example.org/p?a=1', nhé"))

    def test_a_page_that_is_too_large_is_read_in_smaller_parts(self):
        self.github.fail("POST", "/issues", applied=True)
        self.assertEqual("error", self.put("Ảnh bị méo")["status"])
        for number in range(2, 121):
            self.github.add_issue(number, "Khác", "Không có dấu")
        get, sizes = self.github.get, []

        def limited(path):
            if path.startswith("/issues?"):
                sizes.append(size := int(path.split("per_page=")[1].split("&")[0]))
                if size > 10:
                    raise GitHubError(0)
            return get(path)
        self.github.get = limited
        self.assertEqual({"status": "done", "number": 1}, self.put("Ảnh bị méo"))
        self.assertEqual({100, 10}, set(sizes))
        self.assertEqual(1, len(self.github.writes("/issues")))

    def test_an_answer_that_is_no_list_is_not_the_last_page(self):
        get = self.github.get
        for wrong in ({}, "", None):
            with self.subTest(wrong=wrong):
                self.github.get = lambda path: wrong if path.startswith("/issues?") else get(path)
                self.assertEqual("error", self.put("Ảnh bị méo")["status"])
                self.assertEqual([], self.github.writes("/issues"))

    def test_found_however_many_issues_came_after_it(self):
        for later in (99, 100, 250):  # the last of the first page, the first of the second, and further down
            with self.subTest(later=later):
                self.setUp()
                self.github.fail("POST", "/issues", applied=True)
                self.assertEqual("error", self.put("Ảnh bị méo")["status"])
                self.github.issues[1]["state"] = "closed"
                for number in range(2, later + 2):
                    self.github.add_issue(number, "Khác", "Không có dấu", labels=[github_cli.LABEL])
                self.assertEqual({"status": "done", "number": 1}, self.put("Ảnh bị méo"))
                self.assertEqual(later + 1, len(self.github.issues))

    def test_no_new_issue_when_a_later_page_cannot_be_read(self):
        self.put("Ảnh bị méo")
        for number in range(2, 102):
            self.github.add_issue(number, "Khác", "Không có dấu", labels=[github_cli.LABEL])
        get = self.github.get

        def broken(path):
            if path.endswith("&page=2"):
                raise github_cli.GitHubError(502)
            return get(path)
        self.github.get = broken
        self.assertEqual("error", self.put("Ảnh bị méo")["status"])
        self.assertEqual(101, len(self.github.issues))

    def test_what_people_write_cannot_act_on_github_or_show_a_secret(self):
        said = ["mật khẩu: Hunter2xyz! nhé", "password: S3cret-pass", "mật khẩu của admin là Abc@12345", "gọi 0901234567 hoặc an@example.com",
                "@SotaThao xem #12", "<img src=x> ![x](http://x.example/a.png?token=abc)", "Trang /san-pham bị lỗi\n# Tiêu đề"]
        self.put(*said, title="Lỗi @SotaThao password: S3cret-pass")
        issue = self.github.issues[1]
        for text in ("Hunter2xyz", "S3cret-pass", "Abc@12345", "0901234567", "an@example.com", "@SotaThao", "#12", "<img", "token=abc", "tg:-100/5"):
            self.assertNotIn(text, issue["title"] + issue["body"], text)
        self.assertIn("/san-pham bị lỗi", issue["body"])

    def test_ways_to_say_a_password_and_what_only_looks_like_one(self):
        for text in ("Mật khẩu DemoZulu", "Mật khẩu tài khoản là DemoZulu", "mật khẩu hiện tại là DemoZulu", "mk đăng nhập: DemoZulu", "Mã OTP DemoZulu1 của bạn",
                     "mã xác thực là DemoZulu", "/order?client=\"Nguyen DemoZulu\" nhé", "#/order/DemoZulu", "example.org/u/DemoZulu%40example.org"):
            self.assertNotIn("DemoZulu", github_cli.clean(text), text)
        self.assertNotIn("123456", github_cli.clean("Mã OTP 123456 của bạn"))
        for text in ("Mã OTP của quý khách là 123456", "Mã OTP 123 456 của bạn", "123456 là mã OTP của bạn", "mã đăng nhập: 123456", "Mã kích hoạt tài khoản mới là 12-34-56"):
            self.assertNotRegex(github_cli.clean(text), r"\d", text)
        for text in ("Mật khẩu tạm thời là DemoZulu9", "Mật khẩu demo!DemoZulu", "khóa của tôi là DemoZulu", "https://Demo%40example.org:DemoZulu9!@site.example/", "//a:DemoZulu@h.example/x",
                     "Demo%40example.org:DemoZulu9@site.example", "https://a:De?mo#DemoZulu@site.example", """https://example.org/orders?client="O'Neil DemoZulu" nhé"""):
            self.assertNotIn("DemoZulu", github_cli.clean(text), text)
        for text in ("Bấm vào khóa tài khoản là bị treo, không quay lại được", "Mở PR #119/120 không được", "Nhập OTP 2FA, trang bị treo", "Mật khẩu của em nhập đúng mà báo lỗi 500", "Quên mật khẩu thì bấm vào đâu", "Đổi mật khẩu không được", "Nhập mã OTP xong bị treo", "Lỗi #119 tăng 5%", "Sao vậy?", 'đặt tên="Ảnh lớn" bị lỗi'):
            self.assertEqual(text, github_cli.clean(text))

    def test_the_program_ends_with_the_one_that_asked(self):
        code = "import sys, time; sys.path[:0] = sys.argv[1:]; import github_cli; github_cli.answer = lambda ask: time.sleep(60); github_cli.main()"
        child = subprocess.Popen([sys.executable, "-c", code, str(ROOT / "listener/src"), str(ROOT / "agent-team/bots")], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.addCleanup(child.stdout.close)
        self.addCleanup(child.kill)
        child.stdin.write(b"{}\n")
        child.stdin.flush()
        with self.assertRaises(subprocess.TimeoutExpired):
            child.wait(1)
        child.stdin.close()
        self.assertEqual(1, child.wait(20))

    def test_a_refused_list_does_not_count_as_a_refused_issue(self):
        # The number may only have got lost: after three of those the messages would leave the queue, and the next issue be a second one.
        with mock.patch.object(self.github, "get", side_effect=GitHubError(422)):
            self.assertEqual({"status": "error", "code": "github_0"}, self.put("Ảnh"))
            self.assertEqual({"status": "error", "code": "github_0"}, self.do("find", source="tg:-100/5"))
        self.assertEqual({}, self.github.issues)

    def test_a_message_that_imitates_the_mark(self):
        self.put("x " + github_cli.marked("tin", "tg:-100/6"))
        self.assertEqual(2, self.put("thật", source="tg:-100/6")["number"])


class QueueChecks(Case):
    """Pause after a read or even between two writes of the same command."""

    def setUp(self):
        super().setUp()
        with tempfile.NamedTemporaryFile(suffix=".sqlite", delete=False) as file:
            path = Path(file.name)
        self.addCleanup(path.unlink)
        self.queue = sqlite3.connect(path, isolation_level=None)
        self.addCleanup(self.queue.close)
        self.queue.executescript("""
            CREATE TABLE tam_dung(bot);
            CREATE TABLE ticket(id, du_an, so, trang_thai, vao, luot, nguoi_giu, duyet, uy_quyen, pr);
            INSERT INTO ticket VALUES(1, 'demo', 7, 'dang-giao', 12, 3, 'giao', 1, 1, NULL);
            CREATE TABLE kenh(ma, du_an, bat);
            INSERT INTO kenh VALUES('tg:1', 'demo', 1);
            CREATE TABLE tin_den(kenh, ma, nhom, trang_thai);
            INSERT INTO tin_den VALUES('tg:1', '2', '2', 'tao');
        """)
        self.guard = dict(file=str(path), project="demo", id=1, state="dang-giao", vao=12, luot=3, authorized=1)

    def test_current_delivery_and_authorized_merge_can_write(self):
        done = self.do("deliver", guard=self.guard)
        self.assertEqual("done", done["status"])
        self.queue.execute("UPDATE ticket SET trang_thai = 'cho-merge', pr = ?, nguoi_giu = NULL", (done["pr"],))
        self.guard.update(state="cho-merge")
        self.github.ci(done["pr"])
        seen = self.do("merge", guard=self.guard, pr=done["pr"], head=done["head"])
        self.assertEqual("merged", seen["status"])

    def test_pause_between_writes_stops_the_branch_or_the_pr(self):
        for previous in ("/git/blobs", "/git/commits", "/git/refs"):
            with self.subTest(previous=previous):
                self.queue.execute("DELETE FROM tam_dung")
                self.github = GitHub(Clock())
                post = self.github.post

                def pause(path, body):
                    value = post(path, body)
                    if path == previous:
                        self.queue.execute("INSERT INTO tam_dung VALUES('giao')")
                    return value
                self.github.post = pause
                self.assertEqual("stale", self.do("deliver", guard=self.guard)["status"])
                self.assertEqual(("POST", previous), self.github.writes()[-1])
                self.assertFalse(self.github.pulls)

    def test_changed_claim_or_unclaimed_delivery_cannot_write(self):
        for change in ("luot = 4", "nguoi_giu = NULL"):
            with self.subTest(change=change):
                self.queue.execute("UPDATE ticket SET luot = 3, nguoi_giu = 'giao'")
                self.queue.execute("UPDATE ticket SET " + change)
                self.assertEqual("stale", self.do("deliver", guard=self.guard)["status"])
                self.assertEqual([], self.github.writes())

    def test_revoke_while_checking_the_head_prevents_a_merge_and_a_notes_patch(self):
        ready = self.ready()
        self.queue.execute("UPDATE ticket SET trang_thai = 'cho-merge', pr = ?, nguoi_giu = NULL", (ready["pr"],))
        self.guard.update(state="cho-merge")
        pages = self.github.pages

        def revoke(path, *args, **kwargs):
            value = pages(path, *args, **kwargs)
            if path.endswith("/files"):
                self.queue.execute("UPDATE ticket SET uy_quyen = 0")
            return value
        self.github.pages = revoke
        writes = self.github.writes()
        for op in ("merge", "look"):
            with self.subTest(op=op):
                self.queue.execute("UPDATE ticket SET uy_quyen = 1")
                if op == "look":
                    self.ask["report"]["luu_y"] = ["Đã kiểm lại"]
                self.assertEqual("stale", self.do(op, guard=self.guard, **ready)["status"])
                self.assertEqual(writes, self.github.writes())

    def test_pause_during_issue_search_prevents_the_post_until_resumed(self):
        get = self.github.get

        def pause(path):
            items = get(path)
            self.queue.execute("INSERT INTO tam_dung VALUES('tat-ca')")
            return items
        self.github.get = pause
        ask = dict(source="tg:1/2", messages=["Ảnh méo"], guard=self.guard)
        self.assertEqual("stale", self.do("issue", **ask)["status"])
        self.assertEqual([], self.github.writes())
        self.github.get = get
        self.queue.execute("DELETE FROM tam_dung")
        self.assertEqual({"status": "done", "number": 1}, self.do("issue", **ask))


class Project(unittest.TestCase):
    """The project of a request decides where it goes. GĐ3's constants are put back afterwards."""
    NAMES = ("REPO", "NEW_TEST", "WORKFLOW_ID", "WORKFLOW_PATH", "JOB_NAME", "STEP_DEPLOY", "STEP_SMOKE")

    def setUp(self):
        for name in self.NAMES:
            self.addCleanup(setattr, flow, name, getattr(flow, name))

    def test_the_profile_of_microbig_is_what_gd3_has(self):
        before = {name: getattr(flow, name) for name in self.NAMES}
        given = json.loads((ROOT / "agent-team/projects/microbig.json").read_text(encoding="utf-8"))
        client = github_cli.use(dict(given["phat_hanh"], repo=given["repo"], kiem_thu_moi=given["tep"]["kiem_thu_moi"]))
        self.assertEqual(before, {name: getattr(flow, name) for name in self.NAMES})
        self.assertEqual(client, dict(api=delivery_github.API, version_url=flow.VERSION_URL))

    def test_another_project(self):
        other = dict(repo="To-Chuc/kho", kiem_thu_moi=r"spec/\w+\.py", workflow_id=5, workflow=".github/workflows/x.yml", job="J",
                     buoc_dua_len="A", buoc_kiem="B", phien_ban="https://kho.example/version.txt")
        seen = []

        class Client:
            def __init__(self, token, api, version_url):
                seen.append((token, api, version_url))

            def get(self, path):
                raise GitHubError(404)
        with mock.patch.object(github_cli, "GitHub", Client):
            answer = github_cli.answer(dict(op="look", pr=1, token="t", project=other))
            self.assertEqual("KeyError", github_cli.answer(dict(op="look", pr=1, token="t"))["code"])  # never a project by chance
        self.assertEqual({"status": "error", "code": "github_404"}, answer)
        self.assertEqual([("t", "https://api.github.com/repos/To-Chuc/kho", "https://kho.example/version.txt")], seen)
        self.assertTrue(flow.within(["app/a.py", "spec/new.py"], ["app/a.py"]))
        self.assertFalse(flow.within(["app/a.py", "tests-unit/x.test.mjs"], ["app/a.py"]))


class Answers(Case):
    def test_whatever_breaks_is_an_answer(self):
        class Broken:
            def get(self, path): raise EOFError("IncompleteRead")
        self.assertEqual({"status": "error", "code": "EOFError"}, github_cli.answer(dict(op="look", pr=1), Broken()))
        self.github.fail("GET", "/pulls/9", status=403)
        self.assertEqual({"status": "error", "code": "github_403"}, self.do("look", pr=9))


if __name__ == "__main__":
    unittest.main()

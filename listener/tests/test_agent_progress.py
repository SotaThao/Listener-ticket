"""Live progress and pictures of the Agent on Admin: bounded, redacted, only for tickets of this project."""
import hashlib
import json
import time
import unittest
from functools import partial
from pathlib import Path
from unittest.mock import patch

from tg_triage import admin
from tests import test_agent_reports as reports

PNG = b"\x89PNG\r\n\x1a\n"
JOB = "34-fix-" + "a" * 16
LIVE = "34-live-" + "b" * 16
SECRET = "ghp_" + "A1b2C3d4E5" * 4


def progress(**values):
    data = dict(ticket_key=JOB, issue_number=34, intent="fix", status="running", stage="reproduce", provider="codex",
                model="gpt-6.3-astra", started_at=100, updated_at=160, finished_at=None, turn=2, tool_calls_count=1,
                thinking_count=1, last_action="browser_navigate", last_detail="Mở trang", evidence_count=1,
                usage=dict(tokens_in=1200, tokens_out=30, reasoning_tokens=9), publish=None, verdict=None,
                result_summary=None, error=None, private="MUST_NOT_RETURN",
                trace_steps=[dict(item_id="1", seq=1, round=1, kind="thinking", subtype="reasoning", text="Xem trang", summary="Xem trang", ts=101),
                             dict(item_id="2", seq=2, round=2, kind="tool", tool="shell", status="completed", summary="npm test",
                                  args=dict(command="echo " + SECRET), result="token " + SECRET + " " + "x" * 9000, exit_code=0, duration_ms=1500,
                                  secret="MUST_NOT_RETURN", ts=102)])
    return dict(data, **values)


class ProgressApiTests(reports.ReportApiTests):
    def setUp(self):
        super().setUp()
        self.save("start.json", reports.BASE)
        for name in ("jobs", "progress", "progress/gd2", "progress/gd3"):
            (self.root / name).mkdir()

    def raw(self, path, data):
        path = self.root / path
        path.write_bytes(data)
        path.chmod(0o600)

    def report(self, state="executing", **values):
        self.save("issue-34.json", dict(number=34, state=state, plan=reports.PLAN, main="a" * 40, **values))

    def get(self, suffix="/34/progress", status=200):
        got, headers, body = self.http.request(self.api + suffix, cookie=self.cookie)
        self.assertEqual(got, status, body[:200])
        return json.loads(body) if headers["Content-Type"].startswith("application/json") else body

    def test_progress_is_bounded_redacted_and_needs_a_login(self):
        self.report()
        self.save("progress/gd3/ticket-34.json", progress())
        self.assertEqual(self.http.request(self.api + "/34/progress")[0], 401)
        data = self.get()
        self.assertEqual((data["number"], data["state"], data["gd2"]), (34, "executing", None))
        shown = data["gd3"]
        self.assertEqual((shown["status"], shown["stage"], shown["intent"], shown["evidence_count"]), ("running", "reproduce", "fix", 1))
        self.assertEqual(shown["usage"], dict(tokens_in=1200, tokens_out=30))
        thinking, tool = shown["trace_steps"]
        self.assertEqual((thinking["text"], tool["tool"], tool["exit_code"]), ("Xem trang", "shell", 0))
        self.assertLessEqual(len(tool["result"]), 2100)
        for hidden in (SECRET, "MUST_NOT_RETURN"):
            self.assertNotIn(hidden, json.dumps(data))
        self.assertEqual(self.get("/34")["progress"], ["gd3"])
        self.assertEqual(self.get("")["items"][0]["progress"], ["gd3"])

    def test_old_progress_only_exposes_bounded_fields_cost_and_publish_result(self):
        record = progress(ticket_ref="own/shop#34", ticket_url="javascript:bad()", last_detail="x" * 300,
                          publish=dict(commentId=41, uploadedImages=3, secret="MUST_NOT_RETURN"),
                          recent_steps=[dict(turn=i, action="call", detail=SECRET, private="MUST_NOT_RETURN") for i in range(30)])
        record["usage"]["secret"] = "MUST_NOT_RETURN"
        record["trace_steps"] *= 80
        view = admin._gd2_enrich_record(record)
        self.assertEqual((len(view["trace_steps"]), len(view["recent_steps"]), len(view["last_detail"])), (150, 25, 200))
        self.assertEqual(view["ticket_url"], "https://github.com/own/shop/issues/34")
        fallback = admin._gd2_enrich_record(dict(record, ticket_ref="MUST_NOT_RETURN", ticket_url=view["ticket_url"]))
        self.assertEqual(fallback["ticket_ref"], "own/shop#34")
        self.assertEqual(view["publish"], dict(skipped=False, commentId=41, uploadedImages=3))
        self.assertIsNotNone(view["cost_estimate"])
        self.assertNotIn("ticket_key", view)
        for hidden in (SECRET, "MUST_NOT_RETURN", "javascript:"):
            self.assertNotIn(hidden, json.dumps(view))
        old = admin._gd2_enrich_record(dict(record, usage=None, issue_number=35, trace_steps=[1], recent_steps=None,
                                            publish={"skipped": True}))
        self.assertIsNone(old["ticket_url"])
        self.assertIsNone(old["cost_estimate"])
        self.assertEqual((old["trace_steps"], old["recent_steps"], old["publish"]), ([], [], {"skipped": True}))

    def test_an_old_result_file_does_not_prove_publication_or_zero_cost(self):
        ticket = self.root / "ticket-34"
        (ticket / "logs").mkdir(parents=True)
        (ticket / "RESULT.md").write_text("Analysis")
        (ticket / "logs" / "uploaded-images.json").write_text("[]")
        item = admin._gd2_ticket_progress(ticket, "test", {"test": "ok"}, {})
        self.assertEqual((item["status"], item["usage"], item["publish"], item["cost_estimate"]), ("done", {}, None, None))
        self.assertIn("Chưa có thông tin", item["last_detail"])

    def test_the_report_list_counts_the_eligible_files_but_does_not_limit_the_detail(self):
        for n in range(32, 135):
            self.save(f"issue-{n}.json", dict(number=n, state="running", seen=100, started=120))
        listing = self.get("")
        self.assertEqual((len(listing["items"]), listing["total"], listing["items"][-1]["number"]), (100, 101, 35))
        item = self.get("/34")
        self.assertEqual((item["project_id"], item["number"], item["updated_at"]), ("1498903305", 34, 120))
        self.assertEqual(listing["items"][0]["project_id"], item["project_id"])
        self.assertEqual(self.get()["project_name"], item["project_name"])
        self.get("/33", 404)

    def test_a_dead_or_cancelled_run_is_not_shown_as_running(self):
        self.report()
        self.save("progress/gd3/ticket-34.json", progress())
        for suffix, reason in ((".result", "interrupted"), (".cancel", "cancelled")):
            self.raw("jobs/" + JOB + suffix, b"{}")
            self.assertEqual([self.get()["gd3"][k] for k in ("status", "error")], ["failed", reason])

    def line(self):
        return self.get("")["items"][0].get("line")

    def test_the_list_says_for_which_agent_a_ticket_waits(self):
        waits = dict(stage="gd2", running=False)
        self.report("waiting-gd2", gd2_state="pending", seen=100)
        self.assertEqual(self.line(), waits)
        for status, expected in (("running", dict(waits, running=True)), ("publishing", dict(waits, running=True)), ("queued", waits),
                                 ("failed", waits), ("published", None)):
            self.save("progress/gd2/ticket-34.json", progress(status=status, finished_at=150))
            self.assertEqual(self.line(), expected, status)
        # A new answer of the Owner: what the Agent finished before that says nothing about its turn.
        self.report("waiting-gd2", gd2_state="pending", seen=200)
        self.assertEqual(self.line(), waits)
        self.raw("progress/gd2/ticket-34.json", b"{")
        self.assertEqual(self.line(), waits)
        self.report("waiting-gd2", gd2_state="failed")
        self.assertIsNone(self.line())
        self.report(job=JOB)
        self.assertEqual(self.line(), dict(stage="gd3", running=False))
        self.raw("jobs/" + JOB + ".started", b"")
        self.assertEqual(self.line(), dict(stage="gd3", running=True))
        self.report("rejected")
        self.assertIsNone(self.line())
        self.assertNotIn("line", self.get("/34"))

    def test_the_owner_sorts_the_line_without_the_password_but_only_from_this_page(self):
        self.report("waiting-gd2", gd2_state="pending")
        self.save("issue-35.json", dict(number=35, state="waiting-gd2"))
        self.assertNotIn("order", self.get(""), "no decisions folder, nothing to change")
        (self.root / "decisions").mkdir(mode=0o700)
        shown = self.get("")
        self.assertEqual(shown["order"], [])
        good = {"Origin": "http://127.0.0.1:" + str(self.http.server.server_address[1]), "X-CSRF-Token": shown["csrf_token"]}

        def post(body, headers=good, cookie=self.cookie):
            status, _, answer = self.http.request(self.api + "/order", method="POST", cookie=cookie, body=body, headers=headers)
            return status, json.loads(answer).get("error")

        move = dict(order=[35, 34], seen=[])
        self.assertEqual(post(move, cookie=""), (401, "unauthorized"))
        self.assertEqual(post(move, headers=dict(good, Origin="http://evil.example")), (403, "csrf"))
        self.assertEqual(post(move, headers=dict(good, **{"X-CSRF-Token": "0" * 64})), (403, "csrf"))
        for bad in (dict(order=[35]), dict(move, extra=1), dict(move, order=[35, 35]), dict(move, order=["35"]), dict(move, order=[True]),
                    dict(move, order=[[35]]), dict(move, order={"35": 1}), dict(move, order=[-1]), dict(move, order=[36]), dict(move, order=[32]),
                    dict(move, order=list(range(34, 135)))):
            self.assertEqual(post(bad), (400, "bad_request"), bad)
        self.assertEqual(self.get("")["order"], [])
        self.assertEqual(post(move), (200, None))
        self.assertEqual(self.get("")["order"], [35, 34])
        saved = self.root / "decisions" / "queue-order.json"
        self.assertEqual(json.loads(saved.read_bytes())["order"], [35, 34])
        # Another page still shows the earlier order.
        self.assertEqual(post(dict(order=[34], seen=[])), (409, "order_changed"))
        self.assertEqual(post(dict(order=[], seen=[35, 34])), (200, None))
        # A damaged file is no order, and can be replaced.
        self.raw("decisions/queue-order.json", b"[")
        self.assertEqual(self.get("")["order"], [])
        self.assertEqual(post(move), (200, None))
        self.assertEqual([p.name for p in (self.root / "decisions").iterdir()], ["queue-order.json"])

    def test_waiting_for_quota_is_shown_with_its_reason(self):
        self.report("waiting-gd2", gd2_state="quota")
        self.save("progress/gd2/ticket-34.json", progress(status="queued", last_detail="Hết hạn mức Codex, dùng lại được từ 21:05 ngày 24/12."))
        shown = self.get()["gd2"]
        self.assertEqual((shown["status"], shown["last_detail"]), ("queued", "Hết hạn mức Codex, dùng lại được từ 21:05 ngày 24/12."))
        self.assertEqual(self.get("")["items"][0]["gd2_state"], "quota")

    def test_board_retries_a_partial_write_and_signals_persistently_bad_records(self):
        folder = self.root / "progress/gd2"
        index = partial(admin._gd2_progress_index, root=None, state_path=None, progress_dir=folder)
        self.enterContext(patch.object(admin, "_gd2_progress_index", index))
        self.enterContext(patch.object(admin, "GD2_USAGE_PATH", self.root / "usage.jsonl"))
        self.raw("progress/gd2/ticket-34.json", b"{")

        def board():
            status, _, body = self.http.request("/api/gd2/progress?board=1", cookie=self.cookie)
            self.assertEqual(status, 200)
            return json.loads(body)

        broken = board()
        self.assertTrue(broken["records_incomplete"])
        self.assertTrue(broken["complete"])
        self.raw("progress/gd2/ticket-34.json", b"{}")
        self.assertTrue(board()["records_incomplete"])
        with patch.object(Path, "read_text", side_effect=["{", json.dumps(progress())]):
            recovered = board()
        self.assertFalse(recovered["records_incomplete"])
        self.assertEqual([row["number"] for row in recovered["items"]], [34])
        self.assertNotIn("MUST_NOT_RETURN", json.dumps(recovered))
        self.raw("progress/gd2/ticket-34.json", json.dumps(progress()).encode())
        self.raw("usage.jsonl", b"{\n")
        self.assertTrue(board()["records_incomplete"])

    def test_broken_progress_never_breaks_the_report(self):
        self.report()
        for data in (b"{", b"[]", b"null", json.dumps(progress(issue_number=35)).encode(), json.dumps(progress(status="odd")).encode(),
                     json.dumps(progress(trace_steps=7)).encode(), json.dumps(progress(trace_steps=["x"])).encode(),
                     json.dumps(progress(usage=None)).encode(), b" " * ((4 << 20) + 1)):
            self.raw("progress/gd3/ticket-34.json", data)
            self.assertIsNone(self.get()["gd3"], data[:40])
            self.assertEqual(self.get("/34")["state"], "executing")
        (self.root / "progress/gd3/ticket-34.json").unlink()
        self.assertNotIn("progress", self.get("/34"))

    def test_only_tickets_of_this_project(self):
        self.save("issue-32.json", dict(number=32, state="executing", plan=reports.PLAN))
        self.save("progress/gd3/ticket-32.json", progress(issue_number=32))
        for suffix in ("/32/progress", "/35/progress", "/progress", "/34/progress/", "/34/other.png", "/34/before.png/x"):
            self.get(suffix, 404)

    def test_pictures_and_the_account_of_the_agent(self):
        agent = dict(job=JOB, cause="Sai phép tính", change="Đổi " + SECRET, page="/san-pham", steps=["Mở trang"],
                     images={}, checks=[dict(name="lint", ok=True, seconds=9)])
        self.report("review-ready", agent=agent, changed=["a.js"], patch_sha=hashlib.sha256(b"diff").hexdigest())
        self.raw("issue-34.patch", b"diff")
        self.raw("jobs/" + JOB + "-before.png", PNG + b"1")
        self.raw("jobs/" + LIVE + "-live.png", PNG + b"3")
        self.get("/34/after.png", 404)
        self.get("/34/live.png", 404)
        self.save("live-34.json", dict(number=34, state="done", verdict="fixed", code="", note="Hết lỗi", job=LIVE))
        view = self.get("/34")
        self.assertTrue(view["native"])
        self.assertEqual((view["agent"]["cause"], view["agent"]["images"]), ("Sai phép tính", ["before"]))
        self.assertEqual(view["agent"]["checks"], [dict(name="lint", ok=True, seconds=9)])
        self.assertEqual(view["live"], dict(state="done", verdict="fixed", code="", note="Hết lỗi", image=True))
        self.assertNotIn(SECRET, json.dumps(view))
        self.assertEqual(self.get("/34/before.png"), PNG + b"1")
        self.assertEqual(self.get("/34/live.png"), PNG + b"3")
        self.assertEqual(self.http.request(self.api + "/34/before.png")[0], 401)
        self.raw("jobs/" + JOB + "-before.png", b"<html>")
        self.get("/34/before.png", 503)
        for job in ("../../passwd", "35-fix-" + "a" * 16, None, 7):
            self.report("review-ready", agent=dict(agent, job=job), changed=["a.js"], patch_sha=hashlib.sha256(b"diff").hexdigest())
            self.get("/34/before.png", 404)

    def test_an_unclear_gd2_shows_its_questions(self):
        self.report("gd2-unclear", note="Thiếu ảnh")
        view = self.get("/34")
        self.assertEqual((view["state"], view["plan"]["questions"], view["note"]), ("gd2-unclear", reports.PLAN["questions"], "Thiếu ảnh"))

    def test_a_full_trace_is_quick_to_read(self):
        self.report()
        step = progress()["trace_steps"][1]
        self.save("progress/gd3/ticket-34.json", progress(trace_steps=[dict(step, seq=i, text="y" * 6000, result="const a = 1; " * 150) for i in range(150)]))
        started = time.monotonic()
        self.assertEqual(len(self.get()["gd3"]["trace_steps"]), 150)
        self.assertLess(time.monotonic() - started, 2)

    def test_reports_without_the_new_folders_are_unchanged(self):
        import shutil
        for name in ("jobs", "progress"):
            shutil.rmtree(self.root / name)
        self.report()
        self.assertFalse({"native", "progress", "agent", "live", "note"} & set(self.get("/34")))
        self.assertEqual([self.get()[k] for k in ("gd2", "gd3")], [None, None])


# The inherited cases already run in their own module.
for _name in [n for n in dir(reports.ReportApiTests) if n.startswith("test_")]:
    setattr(ProgressApiTests, _name, None)

if __name__ == "__main__":
    unittest.main()

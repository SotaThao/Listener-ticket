"""One overview of every project: runs, batches and costs from the main database and from each project's own."""

import json
import sqlite3
import unittest
from unittest.mock import patch

from tg_triage import admin, admin_sources
from tg_triage.collection_log import init_store

from tests import test_admin_service as service

GROUP, OPS = -700, -900
PROJECT, GENERATION = 1498903305, "ac9e9f70348e4c04bd11cca287804e3b"
IDLE = "0" * 32
SLOT = int(GENERATION[:5], 16) + 1
REPO = "own/shop"


class AdminProjectTests(service.AdminServiceTests):
    # Only the new tests of this class: the others already run on their own.
    def setUp(self):
        super().setUp()
        self.other = self.project_db(GENERATION)
        row = dict(id=PROJECT, repo=REPO, token="t" * 20, name="Shop", groups=[GROUP], titles={str(GROUP): "Shop DEV"},
                   mode="live", ops_chat_id=OPS, ops_title="Ops", since=1, generation=GENERATION)
        idle = dict(row, id=2, repo="own/idle", name="Idle", groups=[-701], titles={"-701": "x"}, mode="paused",
                    ops_chat_id=None, generation=IDLE)
        self.routes = self.root / "project-routes.json"
        self.routes.write_text(json.dumps(dict(version=1, revision="a" * 32, legacy=[service.CHAT], projects=[row, idle])))
        self.agents = self.root / "agents"
        self.agents.mkdir()
        self.nexora_usage = self.root / "nexora-usage.jsonl"
        self.enterContext(patch.object(admin, "_REPORTS", self.agents))
        self.enterContext(patch.object(admin, "GD2_USAGE_PATH", self.nexora_usage))
        self.login_cookie = self.cookie()

    def project_db(self, generation):
        folder = self.root / "projects" / generation
        folder.mkdir(parents=True)
        db = sqlite3.connect(folder / "triage.sqlite3", isolation_level=None)
        self.addCleanup(db.close)
        db.executescript(service.BASE_SCHEMA)
        return db

    def run_in(self, db, **values):
        main, self.db = self.db, db
        try:
            return self.add_run(**values)
        finally:
            self.db = main

    def read(self, path, status=200):
        got, _, body = self.request(path, cookie=self.login_cookie)
        self.assertEqual(got, status, body)
        return json.loads(body)

    def runs(self, query=""):
        page = self.read("/api/runs?" + query)
        return [(run.get("project_name"), run["run_id"]) for run in page["runs"]], page

    def usage(self, path, **values):
        line = dict(ts=self.now - 5, provider="codex", model="gpt-6.3-astra", model_calls=1, tokens_in=1000,
                    cache_hit_tokens=0, tokens_out=100, reasoning_tokens=0)
        with path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(line | values) + "\n")

    def test_runs_of_all_projects_come_newest_first_page_by_page(self):
        expected = []
        for step in range(6):
            db, name = (self.other, "Shop") if step % 2 else (self.db, None)
            number = self.run_in(db, created_at=self.now - 60 + step, chat_id=GROUP if step % 2 else service.CHAT)
            expected.insert(0, (name, number + (SLOT * admin.RUN_BASE if step % 2 else 0)))
        self.assertEqual(self.runs()[0], expected)
        seen, query = [], "limit=2"
        while True:
            rows, page = self.runs(query)
            seen += rows
            if page["next_before"] is None:
                break
            self.assertLess(len(seen), 7)
            query = f"limit=2&before={page['next_before']}"
        self.assertEqual(seen, expected)
        self.assertEqual(self.runs(f"project={PROJECT}")[0], [row for row in expected if row[0]])
        self.assertEqual(self.runs("project=legacy")[0], [row for row in expected if not row[0]])
        self.assertEqual(self.runs("project=2")[0], [])
        self.read("/api/runs?project=77", 400)
        self.read("/api/runs?before=1:2:3", 400)

    def test_runs_from_before_a_group_was_handed_over_belong_to_the_project(self):
        old = self.add_run(chat_id=GROUP, created_at=self.now - 9)
        self.assertEqual(self.runs()[0], [("Shop", old)])
        self.assertEqual(self.runs(f"project={PROJECT}")[0], [("Shop", old)])
        self.assertEqual(self.runs("project=legacy")[0], [])

    def test_hold_and_errors_are_one_filter(self):
        held = self.add_run(final_state="HOLD", error_class=None)
        broken = self.run_in(self.other, final_state="READY", error_class="infra", chat_id=GROUP)
        self.add_run(final_state="READY", error_class=None)
        self.assertCountEqual(self.runs("state=hold-errors")[0], [(None, held), ("Shop", SLOT * admin.RUN_BASE + broken)])

    def test_a_run_opens_from_the_database_it_is_in(self):
        self.assertEqual((self.add_run(provider="main"), self.run_in(self.other, provider="shop", chat_id=GROUP,
                                                                     ticket_ref=f"https://github.com/{REPO}/issues/12")), (1, 1))
        folder = self.agents / "progress" / "gd2"
        folder.mkdir(parents=True)
        (folder / "ticket-12.json").write_text(json.dumps(dict(ticket_ref=REPO + "#12", issue_number=12, status="published")))
        public = SLOT * admin.RUN_BASE + 1
        self.assertLess(public, 2**53)
        for path in (f"/api/runs/{public}", f"/api/rounds/{public}"):
            run = self.read(path)["run"]
            self.assertEqual((run["run_id"], run["provider"], run["project"], run["project_name"]),
                             (public, "shop", PROJECT, "Shop"))
            self.assertEqual(run["gd2_progress"]["ticket_url"], f"https://github.com/{REPO}/issues/12")
        self.assertEqual(self.read("/api/runs/1")["run"]["provider"], "main")
        self.assertNotIn("project", self.read("/api/runs/1")["run"])
        self.read(f"/api/runs/{admin.RUN_BASE + 1}", 404)
        self.assertEqual(self.read(f"/api/gd2/progress/12?project={PROJECT}")["progress"]["issue_number"], 12)
        self.assertIsNone(self.read("/api/gd2/progress/12")["progress"])

    def test_board_lists_each_project_and_only_a_short_summary_of_each_main_ticket(self):
        item = dict(issue_number=12, status="running", last_detail="x" * 300, updated_at=100, trace_steps=["private"])
        items = [item, item, dict(item, issue_number=True)] + [dict(item, issue_number=n) for n in range(13, 80)]
        with patch.object(admin, "_gd2_progress_index", return_value=({12: item}, items)):
            board = self.read("/api/gd2/progress?board=1")
            self.assertEqual(board["report_project"], PROJECT)
            self.assertTrue(board["complete"])
            self.assertEqual(board["projects"], [dict(project=PROJECT, project_name="Shop"), dict(project=2, project_name="Idle")])
            self.assertEqual([row["number"] for row in board["items"]], list(range(12, 62)))
            self.assertEqual(board["items"][0], dict(number=12, status="running", title="x" * 180, updated_at=100))
            self.assertNotIn("t" * 20, json.dumps(board))
            self.assertEqual(self.read("/api/gd2/progress/12?project=legacy")["progress"], item)
            self.assertEqual(self.read("/api/gd2/progress")["items"], items[:50])

    def test_batches_of_a_project_with_what_its_agents_cost(self):
        for db, name, started, chat in ((self.db, "main", 10, service.CHAT), (self.other, "shop", 20, GROUP)):
            init_store(db, recover_pending=False)
            db.execute("INSERT INTO collection_batches VALUES (?,?,?,?,'finished')", (name, chat, name, self.now - started))
            db.execute("INSERT INTO collection_batch_messages VALUES (?,1,0)", (name,))
        self.other.execute("INSERT INTO messages VALUES (?,1,'2025-01-01T01:00:00+01:00','An','Lỗi','issue',?,'Shop')",
                           (GROUP, f"https://github.com/{REPO}/issues/12"))
        self.other.execute("INSERT INTO collection_batches VALUES ('open',?,'shop',?,'collecting')", (GROUP, self.now - 90))
        rows = self.read("/api/batches")["batches"]
        self.assertEqual([(row["batch_id"], row.get("project")) for row in rows],
                         [("open", PROJECT), ("main", None), ("shop", PROJECT)])
        for state in ("failed", "done"):
            self.usage(self.agents / "gd3-usage.jsonl", ticket_ref=REPO + "#12", phase="gd3_fix", state=state)
        self.usage(self.agents / "gd3-usage.jsonl", ticket_ref=REPO + "#13", phase="gd3_fix")
        detail = self.read("/api/batches/shop")
        self.assertEqual((detail["batch"]["project_name"], detail["messages"][0]["text"]), ("Shop", "Lỗi"))
        cost = detail["cost_summary"]
        self.assertEqual((cost["gd3_tickets"], cost["gd3_tokens_in"], cost["total_tokens_in"]), (["#12"], 2000, 2000))
        self.assertAlmostEqual(cost["total_cost_usd"], 2 * (1000 * 8 + 100 * 40) / 1e6)
        self.read("/api/batches/none", 404)

    def test_costs_of_three_stages_and_every_project(self):
        tokens = dict(provider="codex", model="gpt-6.3-astra", tokens_in=1000, tokens_out=100, model_calls=1)
        self.add_run(ticket_ref="#12", **tokens)
        run = self.run_in(self.other, ticket_ref="#12", chat_id=GROUP, **tokens)
        self.usage(self.nexora_usage, ticket_ref="own/main#12")
        self.usage(self.agents / "gd2-usage.jsonl", ticket_ref=REPO + "#12")
        self.usage(self.agents / "gd3-usage.jsonl", ticket_ref=REPO + "#12", phase="gd3_fix", state="failed")
        self.usage(self.agents / "gd3-usage.jsonl", ticket_ref=REPO + "#12", phase="gd3_live", state="done")
        each = 0.012
        data = self.read("/api/costs?days=7")
        self.assertEqual(data["missing"], [])
        self.assertAlmostEqual(data["summary"]["total_cost_usd"], 6 * each)
        self.assertEqual([(row["stage"], row["turns"]) for row in data["by_stage"]], [("gd1", 2), ("gd2", 2), ("gd3", 2)])
        self.assertEqual([(row["project_name"], row["turns"], row["gd3_cost_usd"]) for row in data["by_project"]],
                         [("Shop", 4, 2 * each), ("Dự án hiện tại", 2, 0)])
        shop = next(row for row in data["by_ticket"] if row["project"] == PROJECT)
        self.assertEqual((shop["ticket_url"], shop["gd1_turns"], shop["gd2_turns"], shop["gd3_turns"], shop["latest_run_id"]),
                         (f"https://github.com/{REPO}/issues/12", 1, 1, 2, SLOT * admin.RUN_BASE + run))
        self.assertAlmostEqual(shop["total_cost_usd"], 4 * each)
        self.assertIn("GĐ3 · Kiểm website thật", [row["activity_label"] for row in data["by_activity"]])
        self.assertIn("FAILED", [row["final_state"] for row in data["recent_turns"]])
        stage = self.read("/api/costs?stage=gd3")
        self.assertEqual((stage["summary"]["total_turns"], [row["stage"] for row in stage["by_stage"]]), (2, ["gd3"]))
        self.assertEqual(self.read("/api/costs?project=legacy")["summary"]["total_turns"], 2)
        self.assertEqual(self.read(f"/api/costs?project={PROJECT}")["summary"]["total_turns"], 4)
        self.assertEqual(self.read("/api/costs?project=2")["summary"]["total_turns"], 0)
        for bad in ("stage=gd4", "project=x", "project=77"):
            self.read("/api/costs?" + bad, 400)

    def test_a_project_that_cannot_be_read_is_named_and_the_rest_still_shows(self):
        run = self.add_run()
        self.other.execute("BEGIN EXCLUSIVE")
        try:
            rows, page = self.runs()
            self.assertEqual((rows, page["missing"]), ([(None, run)], ["Shop"]))
            self.assertEqual(self.read("/api/costs")["missing"], ["Shop"])
            self.assertEqual(self.runs(f"project={PROJECT}")[0], [])
        finally:
            self.other.execute("ROLLBACK")
        self.assertNotIn("missing", self.runs()[1])
        self.routes.write_text("{}")
        self.assertEqual(self.runs()[1]["missing"], ["các dự án khác"])
        self.assertNotIn(b"t" * 20, self.request("/api/costs", cookie=self.login_cookie)[2])

    def test_the_live_stream_follows_every_database_and_resumes_in_each(self):
        main = self.add_run()
        connection, response = self.request("/api/stream", cookie=self.login_cookie, stream=True)
        self.assertEqual(self.sse(response)[:2], ("hello", f"{main},{SLOT}:0"))
        run = self.run_in(self.other, chat_id=GROUP)
        event, cursor, data = self.sse(response)
        self.assertEqual((event, cursor, data["run_id"], data["project"]),
                         ("run.created", f"{main},{SLOT}:{run}", SLOT * admin.RUN_BASE + run, PROJECT))
        response.close()
        connection.close()
        missed = [self.add_run(), self.run_in(self.other, chat_id=GROUP) + SLOT * admin.RUN_BASE]
        _, resumed = self.request("/api/stream", cookie=self.login_cookie, headers={"Last-Event-ID": cursor}, stream=True)
        self.assertEqual(self.sse(resumed)[:2], ("hello", cursor))
        self.assertEqual([self.sse(resumed)[2]["run_id"] for _ in missed], missed)

    def sse(self, response):
        fields = {}
        while True:
            line = response.readline()
            self.assertTrue(line, "SSE closed without an event")
            if line == b"\n" and fields:
                return fields["event"], fields["id"], json.loads(fields["data"])
            if line != b"\n" and not line.startswith(b":"):
                name, value = line.decode().rstrip("\n").split(": ", 1)
                fields[name] = value


class SourceTests(unittest.TestCase):
    def test_places_go_through_the_address_and_back(self):
        for places in ({0: 120}, {0: 0, 48213: 7}, {0: 5, 7: 0, 9: 1}):
            self.assertEqual(admin_sources.cursor_places(str(admin_sources.cursor_text(places))), places)
        for text in ("", "a", "-1", ":1", "1:", "1,2", "1:2,1:3", "1::2", "9" * 20):
            with self.subTest(text=text), self.assertRaises(ValueError):
                admin_sources.cursor_places(text)


def load_tests(loader, tests, pattern):
    """The base class brings its own tests along; they run in their own module."""
    suite = unittest.TestSuite(loader.loadTestsFromTestCase(SourceTests))
    own = [name for name in vars(AdminProjectTests) if name.startswith("test_")]
    suite.addTests(AdminProjectTests(name) for name in own)
    return suite


if __name__ == "__main__":
    unittest.main()

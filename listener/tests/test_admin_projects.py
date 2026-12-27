"""One overview of every project: runs, batches and costs from the main database and from each project's own."""

import json
import os
import sqlite3
import unittest
from datetime import datetime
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
        self.enterContext(patch.dict(os.environ, GH_REPO="own/Nexora"))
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
        page = self.read("/api/messages?" + query)
        return [(run.get("project_name"), run["run_id"]) for run in page["items"] if "run_id" in run], page

    def usage(self, path, **values):
        line = dict(ts=self.now - 5, provider="codex", model="gpt-6.3-astra", model_calls=1, tokens_in=1000,
                    cache_hit_tokens=0, tokens_out=100, reasoning_tokens=0)
        with path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(line | values) + "\n")

    def test_public_catalogue_has_only_the_logged_in_project_fields(self):
        self.assertEqual(self.request("/api/projects")[0], 401)
        main = dict(project_id="legacy", project_name="Nexora", repo="own/Nexora",
                    stages=["gd1", "gd2"], owner_decisions=False)
        self.assertEqual(self.read("/api/projects"), dict(complete=True, projects=[
            main, dict(project_id=str(PROJECT), project_name="Shop", repo=REPO,
                       stages=["gd1", "gd2", "gd3"], owner_decisions=True),
            dict(project_id="2", project_name="Idle", repo="own/idle", stages=["gd1"], owner_decisions=False),
        ]))
        self.routes.write_text("{}")
        with patch.dict(os.environ, GH_REPO=""):
            self.assertEqual(self.read("/api/projects"), dict(complete=False, projects=[
                dict(main, project_name="Dự án chính", repo="")]))

    def test_runs_of_all_projects_come_newest_first_page_by_page(self):
        expected = []
        for step in range(6):
            db, name = (self.other, "Shop") if step % 2 else (self.db, "Nexora")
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
        self.assertEqual(self.runs(f"project={PROJECT}")[0], [row for row in expected if row[0] == "Shop"])
        self.assertEqual(self.runs("project=legacy")[0], [row for row in expected if row[0] == "Nexora"])
        self.assertEqual(self.runs("project=2")[0], [])
        self.read("/api/messages?project=77", 400)
        self.read("/api/messages?before=1:2:3", 400)

    def test_runs_from_before_a_group_was_handed_over_belong_to_the_project(self):
        old = self.add_run(chat_id=GROUP, created_at=self.now - 9)
        self.assertEqual(self.runs()[0], [("Shop", old)])
        self.assertEqual(self.runs(f"project={PROJECT}")[0], [("Shop", old)])
        self.assertEqual(self.runs("project=legacy")[0], [])

    def test_message_detail_and_group_choices_obey_project_even_with_identical_batch_ids(self):
        for db, chat in [(self.db, service.CHAT), (self.other, GROUP)]:
            init_store(db, recover_pending=False)
            db.execute("INSERT INTO collection_batches VALUES ('same',?,NULL,?,'finished')", (chat, self.now))
        before = self.add_run(chat_id=GROUP)
        for path in ("runs", "rounds"):
            self.read(f"/api/{path}/{before}?project=legacy", 404)
            self.assertEqual(self.read(f"/api/{path}/{before}?project={PROJECT}")["run"]["project"], PROJECT)
        self.read(f"/api/batches/same?slot={SLOT}&project=legacy", 404)
        self.assertEqual(self.read(f"/api/batches/same?slot={SLOT}&project={PROJECT}")["batch"]["chat_id"], GROUP)
        self.assertEqual(self.read("/api/batches/same?slot=0&project=legacy")["batch"]["chat_id"], service.CHAT)
        page = self.read(f"/api/messages?project={PROJECT}&groups=1")
        self.assertEqual([group["chat_id"] for group in page["groups"]], [GROUP])
        self.assertEqual({row["project_id"] for row in page["items"]}, {str(PROJECT)})
        self.assertEqual({row["source_slot"] for row in page["items"]}, {0, SLOT})

    def test_transferred_runs_need_the_owning_repository_before_using_a_ticket_number(self):
        bare, wrong, qualified, from_message = [
            self.add_run(chat_id=GROUP, message_ids=json.dumps([i]), ticket_ref=ref,
                         provider="codex", model="gpt-6.3-astra", tokens_in=1000, tokens_out=100)
            for i, ref in enumerate(("#12", "own/Nexora#12", REPO + "#12", "#12"), 1)]
        self.db.execute("INSERT INTO messages VALUES (?,4,'2025-01-01T01:00:00+01:00','A','x','issue',?,'Shop')",
                        (GROUP, f"https://github.com/{REPO}/issues/12"))
        self.usage(self.agents / "gd2-usage.jsonl", ticket_ref=REPO + "#12", state="failed")
        self.usage(self.nexora_usage, ticket_ref="own/Nexora#12", published=True)
        for route in ("runs", "rounds"):
            for run_id in (bare, wrong):
                run = self.read(f"/api/{route}/{run_id}")["run"]
                self.assertEqual(run["project"], PROJECT)
                self.assertTrue(run["ticket_unresolved"])
                self.assertIsNone(run.get("gd2_progress"))
                self.assertIsNone(run.get("ticket_url"))
            for run_id in (qualified, from_message):
                run = self.read(f"/api/{route}/{run_id}")["run"]
                self.assertEqual(run["gd2_progress"]["status"], "failed")
        data = self.read(f"/api/costs?project={PROJECT}")
        self.assertAlmostEqual(data["summary"]["total_cost_usd"], .060)
        tickets = {row["ticket_key"]: row for row in data["by_ticket"]}
        self.assertEqual(data["ticket_totals"]["ticket_count"], 1)
        self.assertEqual(set(tickets), {None, REPO + "#12"})
        self.assertEqual(tickets[None]["ticket_label"], "Chưa xác định ticket")
        self.assertEqual(tickets[None]["gd1_turns"], 2)
        self.assertEqual(tickets[REPO + "#12"]["gd1_turns"], 2)
        self.assertAlmostEqual(self.read("/api/costs?project=legacy")["summary"]["total_cost_usd"], .012)

    def test_latest_usage_wins_without_inventing_publication(self):
        path = self.agents / "gd2-usage.jsonl"
        self.usage(path, ticket_ref="#12", state="done", published=True)
        self.usage(path, ticket_ref="#12", state="failed")
        self.usage(path, ticket_ref="#12", ts=self.now - 8, state="done")
        self.usage(path, ticket_ref="#13", published=False)
        self.usage(path, ticket_ref="#14", published=True)
        self.usage(path, ticket_ref="#15")
        for issue, status in ((12, "failed"), (13, "done"), (14, "published"), (15, "unknown")):
            item = self.read(f"/api/gd2/progress/{issue}?project={PROJECT}")["progress"]
            self.assertEqual(item["status"], status)
            self.assertEqual("GitHub" in item["last_detail"], status == "published")

    def test_the_board_gets_the_time_of_the_latest_usage_even_if_the_log_is_out_of_order(self):
        self.usage(self.nexora_usage, ticket_ref="#16", ts=self.now - 1.1, state="failed")
        self.usage(self.nexora_usage, ticket_ref="#16", ts=self.now - 1.9, published=True)
        board = self.read("/api/gd2/progress?board=1")
        latest = next(item for item in board["items"] if item["number"] == 16)
        self.assertEqual((latest["status"], latest["updated_at"]), ("failed", int(self.now - 1.1)))

    def test_progress_ignores_other_repositories_and_older_attempts(self):
        path = self.agents / "gd2-usage.jsonl"
        self.usage(path, ticket_ref=REPO + "#12", state="failed")
        self.usage(path, ticket_ref="own/Nexora#12", published=True, ts=self.now)
        folder = self.agents / "progress" / "gd2"
        folder.mkdir(parents=True)
        def write(name, issue, when, status):
            (folder / name).write_text(json.dumps(dict(ticket_ref=f"{REPO}#{issue}", issue_number=issue,
                                                       status=status, updated_at=when)))
        write("older.json", 12, self.now - 10, "done")
        write("a.json", 13, self.now, "failed")
        write("b.json", 13, self.now - 60, "published")
        for issue in (12, 13):
            result = self.read(f"/api/gd2/progress/{issue}?project={PROJECT}")
            self.assertEqual(result["progress"]["status"], "failed")
            self.assertEqual(result["progress"]["project_id"], str(PROJECT))

    def test_ticket_files_do_not_prove_queue_or_publication(self):
        folder = self.root / "ticket-17"
        folder.mkdir()
        (folder / "TASK.md").write_text("task")
        (folder / "RESULT.md").write_text("result")
        key = "bug/ticket-17"
        row = admin._gd2_ticket_progress(folder, key, {}, {})
        self.assertEqual(row["status"], "unknown")
        row = admin._gd2_ticket_progress(folder, key, {key: "rev"}, {})
        self.assertEqual(row["status"], "done")
        self.assertNotIn("GitHub", row["last_detail"])
        row = admin._gd2_ticket_progress(folder, key, {key: "rev"}, {key: {"lastError": "failed"}})
        self.assertEqual(row["status"], "failed")

    def test_unknown_price_does_not_count_as_a_free_model_turn(self):
        self.add_run(provider="other", model="no-rate", tokens_in=1000, ticket_ref="own/Nexora#12")
        data = self.read("/api/costs?project=legacy")
        for key in ("by_stage", "by_project", "by_activity", "by_ticket", "by_model"):
            row = data[key][0]
            self.assertEqual(row["unknown_model_turns"], 1, key)
            self.assertIsNone(row["total_cost_usd" if key == "by_ticket" else "cost_usd"], key)
        self.assertIsNone(data["summary"]["avg_cost_per_model_turn"])
        bar = data["trend"]["bars"][-1]
        self.assertIsNone(bar["total_cost_usd"])
        self.assertIsNone(bar["gd1_cost_usd"])
        self.assertEqual(bar["total_unknown_model_turns"], 1)
        self.usage(self.nexora_usage, ticket_ref="own/Nexora#12")
        data = self.read("/api/costs?project=legacy")
        self.assertEqual(data["summary"]["unknown_model_turns"], 1)
        self.assertAlmostEqual(data["summary"]["avg_cost_per_model_turn"], .012)
        self.assertAlmostEqual(data["by_project"][0]["avg_cost_usd"], .012)
        self.assertIsNone(data["by_ticket"][0]["gd1_cost_usd"])
        self.assertIsNone(data["ticket_totals"]["avg_cost_per_ticket"])

    def test_hold_and_errors_are_one_filter(self):
        held = self.add_run(final_state="HOLD", error_class=None)
        broken = self.run_in(self.other, final_state="READY", error_class="infra", chat_id=GROUP)
        self.add_run(final_state="READY", error_class=None)
        self.assertCountEqual(self.runs("state=hold-errors")[0], [("Nexora", held), ("Shop", SLOT * admin.RUN_BASE + broken)])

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
            self.assertEqual(board["projects"], [dict(project=PROJECT, project_id=str(PROJECT), project_name="Shop"),
                                                 dict(project=2, project_id="2", project_name="Idle")])
            self.assertEqual(board["total"], 68)
            self.assertEqual([row["number"] for row in board["items"]], list(range(12, 62)))
            main = dict(project_id="legacy", project_name=board["main"])
            self.assertEqual(board["items"][0], dict(main, number=12, status="running", title="Ticket #12",
                                                     last_detail="x" * 180, last_action="", stage="", updated_at=100))
            self.assertNotIn("t" * 20, json.dumps(board))
            self.assertEqual(self.read("/api/gd2/progress/12?project=legacy")["progress"], dict(item, **main))
            self.assertEqual(self.read("/api/gd2/progress")["items"], [dict(row, **main) for row in items[:50]])

    def test_ticket_detail_only_shows_the_original_request_and_images_bound_to_this_issue(self):
        for column in ("issue_number INTEGER", "title TEXT", "processed_at INTEGER", "has_image INTEGER"):
            self.db.execute("ALTER TABLE messages ADD COLUMN " + column)
        self.db.execute("CREATE TABLE followup_roots(chat_id INTEGER, source_message_id INTEGER, issue_number INTEGER, context_state TEXT)")
        url = "https://github.com/own/Nexora/issues/12"
        image = "https://github.com/user-attachments/assets/aaaaaaaa-1111-2222-3333-bbbbbbbbbbbb"
        self.db.executemany("INSERT INTO messages (chat_id,message_id,received_at,sender_name,text,decision,issue_number,issue_url,has_image) "
                            "VALUES (1,?,?,'A',?,'issue',12,?,1)", [
                                (10, "1", "other project", "https://github.com/own/shop/issues/12"),
                                (11, "2026-12-23T08:00:00Z", "Yêu cầu <script>", url)])
        snapshot = dict(repo="own/Nexora", issue_number=12, source_ids=[11],
                        images=[["Ảnh đầu", image], ["not here", "javascript:alert(1)"],
                                ["wrong repo", "https://github.com/own/shop/releases/download/i/sample.png"]])
        self.db.execute("INSERT INTO followup_roots VALUES (1,11,12,?)", (json.dumps(dict(managed_snapshot=snapshot)),))
        self.usage(self.nexora_usage, ticket_ref="own/Nexora#12", published=True)
        path = "/api/gd2/progress/12?project=legacy"
        original = self.read(path)["original"]
        self.assertEqual(original, dict(chat_id=1, message_id=11, has_image=True, text="Yêu cầu <script>",
                                        received_at="2026-12-23T08:00:00Z",
                                        images=[dict(label="Ảnh đầu", url=image)]))
        init_store(self.db, recover_pending=False)
        self.db.execute("INSERT INTO collection_batches VALUES ('images',1,'QA',?,'finished')", (self.now,))
        self.db.execute("INSERT INTO collection_batch_messages VALUES ('images',11,0)")
        run = self.add_run(chat_id=1, message_ids="[11]")
        for endpoint, key in (("/api/batches/images", "messages"), (f"/api/runs/{run}", "inputs")):
            self.assertEqual(self.read(endpoint)[key][0]["images"], original["images"])
        for changed in (dict(source_ids=[10]), dict(issue_number=13), dict(repo="other/project")):
            self.db.execute("UPDATE followup_roots SET context_state=?", (json.dumps(dict(managed_snapshot=snapshot | changed)),))
            self.assertEqual(self.read(path)["original"]["images"], [])
            self.assertEqual(self.read("/api/batches/images")["messages"][0]["images"], [])
            self.assertEqual(self.read(f"/api/runs/{run}")["inputs"][0]["images"], [])
        self.assertNotIn("original", self.read("/api/gd2/progress?board=1")["items"][0])

    def test_board_checks_the_repository_for_the_title_and_counts_before_limiting(self):
        for column in ("issue_number INTEGER", "title TEXT", "processed_at INTEGER"):
            self.db.execute("ALTER TABLE messages ADD COLUMN " + column)
        self.db.execute("UPDATE messages SET issue_number=1, title='thêm bộ lọc ngày — báo cáo doanh thu', issue_url='https://github.com/own/Nexora/issues/1'")
        self.db.execute("INSERT INTO messages (chat_id,message_id,received_at,sender_name,text,decision,issue_number,title,issue_url) "
                        "VALUES (1,2,'now','A','B','issue',2,'Wrong','https://github.com/own/shop/issues/2')")
        items = [dict(issue_number=n, status="queued", last_action="quota", last_detail="Chờ đến 21 giờ") for n in range(1, 52)]
        with patch.dict("os.environ", {"GH_REPO": "own/Nexora"}), patch.object(
                admin, "_gd2_progress_index", side_effect=lambda *args, source, **kwargs: ({}, []) if source.project is not None else (
                    {r["issue_number"]: r for r in items}, items)):
            board = self.read("/api/gd2/progress?board=1")
            self.assertEqual((len(board["items"]), board["total"]), (50, 51))
            one, two = board["items"][:2]
            self.assertEqual((one["project_name"], one["headline"], one["last_action"]),
                             ("Nexora", "Báo cáo doanh thu: thêm bộ lọc ngày", "quota"))
            self.assertEqual(two["title"], "Ticket #2")
            detail = self.read("/api/gd2/progress/1?project=legacy")
            self.assertEqual(detail["title"], "thêm bộ lọc ngày — báo cáo doanh thu")
            self.assertEqual(detail["headline"], one["headline"])
            self.assertEqual(self.read("/api/gd2/progress/51?project=legacy")["progress"]["issue_number"], 51)
            self.assertIsNone(self.read(f"/api/gd2/progress/51?project={PROJECT}")["progress"])

    def test_batches_of_a_project_with_what_its_agents_cost(self):
        for db, name, started, chat in ((self.db, "main", 10, service.CHAT), (self.other, "shop", 20, GROUP)):
            init_store(db, recover_pending=False)
            db.execute("INSERT INTO collection_batches VALUES (?,?,?,?,'finished')", (name, chat, name, self.now - started))
            db.execute("INSERT INTO collection_batch_messages VALUES (?,1,0)", (name,))
        self.other.execute("INSERT INTO messages VALUES (?,1,'2025-01-01T01:00:00+01:00','An','Lỗi','issue',?,'Shop')",
                           (GROUP, f"https://github.com/{REPO}/issues/12"))
        self.other.execute("INSERT INTO collection_batches VALUES ('open',?,'shop',?,'collecting')", (GROUP, self.now - 90))
        rows = self.read("/api/messages")["items"]
        self.assertEqual([(row["batch_id"], row.get("project")) for row in rows],
                         [("main", None), ("shop", PROJECT), ("open", PROJECT)])
        for state in ("failed", "done"):
            self.usage(self.agents / "gd2-usage.jsonl", ticket_ref=REPO + "#12", state=state)
            self.usage(self.agents / "gd3-usage.jsonl", ticket_ref=REPO + "#12", phase="gd3_fix", state=state)
        self.usage(self.agents / "gd3-usage.jsonl", ticket_ref=REPO + "#13", phase="gd3_fix")
        detail = self.read("/api/batches/shop")
        self.assertEqual((detail["batch"]["project_name"], detail["messages"][0]["text"]), ("Shop", "Lỗi"))
        cost = detail["cost_summary"]
        self.assertEqual((cost["gd3_tickets"], cost["gd3_tokens_in"], cost["total_tokens_in"]), (["#12"], 2000, 0))
        self.assertEqual(cost["total_cost_usd"], 0)
        self.assertAlmostEqual(cost["gd2_cost_usd"], .024)
        self.assertAlmostEqual(cost["gd3_cost_usd"], .024)
        self.read("/api/batches/none", 404)

    def test_batch_classification_with_an_unpriced_turn_stays_separate_from_related_tickets(self):
        from tg_triage import classification_log
        init_store(self.db, recover_pending=False)
        classification_log.init_store(self.db)
        self.db.execute("INSERT INTO collection_batches VALUES ('moved',?,'shop',?,'finished')", (GROUP, self.now))
        self.db.execute("INSERT INTO collection_batch_messages VALUES ('moved',1,0)")
        self.db.execute("INSERT INTO messages VALUES (?,1,'2025-01-01','A','x','issue',?,'Shop')",
                        (GROUP, "https://github.com/own/Nexora/issues/12"))
        run = self.add_run(chat_id=GROUP, ticket_ref="#12", provider="other", model="no-rate", tokens_in=1000)
        self.db.execute("INSERT INTO classification_run_sources VALUES (?,0,1,?,1)", (run, GROUP))
        self.usage(self.agents / "gd2-usage.jsonl", ticket_ref=REPO + "#12")
        self.usage(self.nexora_usage, ticket_ref="own/Nexora#12", tokens_in=5000)
        detail = self.read("/api/batches/moved")
        self.assertNotIn("issue_url", detail["messages"][0])
        self.assertEqual(self.read("/api/messages")["items"][0]["tickets"], [])
        cost = detail["cost_summary"]
        self.assertEqual(cost["gd2_tickets"], [])
        self.assertIsNone(cost["total_cost_usd"])
        self.assertEqual(cost["unknown_model_turns"], 1)
        self.db.execute("UPDATE messages SET issue_url=?", (f"https://github.com/{REPO}/issues/12",))
        detail = self.read("/api/batches/moved")
        self.assertEqual(detail["messages"][0]["issue_url"], f"https://github.com/{REPO}/issues/12")
        self.assertAlmostEqual(detail["cost_summary"]["gd2_cost_usd"], .012)
        self.assertIsNone(detail["cost_summary"]["cost_usd"])
        self.assertIsNone(detail["cost_summary"]["gd3_cost_usd"])
        self.assertEqual(detail["cost_summary"]["missing_sources"], [
            dict(project_id=str(PROJECT), project_name="Shop", stage="gd3")])

    def test_overview_stopped_services_ignore_paused_and_foreign_workers(self):
        from tg_triage import project_ipc
        self.enterContext(patch.object(project_ipc, "socket_path")).return_value.is_socket.return_value = True
        status = self.enterContext(patch.object(project_ipc, "request", return_value={"projects": [
            dict(id=PROJECT, mode="live", running=False), dict(id=2, mode="paused", running=False),
            dict(id=9, mode="live", running=False)]}))
        self.assertEqual(self.read("/api/overview")["stopped"], [str(PROJECT)])
        status.assert_called_once_with(self.db_path, "list", {})
        self.assertEqual(self.read("/api/overview?project=2")["stopped"], [])
        status.side_effect = OSError()
        data = self.read("/api/overview")
        self.assertIsNone(data["stopped"])
        self.assertIn("stopped", data["missing"])
        self.assertEqual(len(data["projects"]), 3)

    def test_overview_follows_transferred_groups_and_counts_only_selected_usage(self):
        self.enterContext(patch.object(admin.price_admin, "available", return_value=(admin.price_settings.Settings(), True)))
        tokens = dict(provider="codex", model="gpt-6.3-astra", tokens_in=1000, tokens_out=100, model_calls=1)
        self.add_run(**tokens)
        self.add_run(chat_id=GROUP, **tokens)
        self.run_in(self.other, chat_id=GROUP, **tokens)
        self.db.execute("INSERT INTO messages VALUES (?,1,'2025-01-03T00:00:00Z','x','private','created',NULL,'test')", (GROUP,))
        self.usage(self.nexora_usage)
        self.usage(self.agents / "gd2-usage.jsonl")
        self.usage(self.agents / "gd3-usage.jsonl")
        for scope, turns, last in (("legacy", 2, 1735689600), (str(PROJECT), 4, 1735862400), ("all", 6, 1735862400)):
            data = self.read("/api/overview?project=" + scope)
            self.assertEqual(data["last_message"], last)
            self.assertNotIn("private", str(data))
            self.assertEqual(data["costs"]["current"]["turns"], turns)
            self.assertAlmostEqual(data["costs"]["current"]["total"], turns * .012)
            self.assertEqual(len(data["projects"]), 3 if scope == "all" else 1)
        self.nexora_usage.write_text("invalid")
        self.assertIsNone(self.read("/api/overview")["costs"])
        self.assertEqual(self.read(f"/api/overview?project={PROJECT}")["costs"]["current"]["turns"], 4)

    def test_cost_bars_follow_vietnam_midnight_and_rolling_edges(self):
        midnight = datetime.fromisoformat("2026-12-27T00:00:00+07:00").timestamp()
        self.now = midnight + 10 * 3600 + 43 * 60
        tokens = dict(provider="codex", model="gpt-6.3-astra", tokens_in=1000, model_calls=1)
        for ts in (self.now - 7 * 86400, midnight - 60, midnight + 60, self.now + 1):
            self.run_in(self.other, created_at=ts, chat_id=GROUP, ticket_ref="#42", **tokens)
        self.usage(self.agents / "gd2-usage.jsonl", ts=midnight + 60, ticket_ref=REPO + "#42")
        self.usage(self.agents / "gd3-usage.jsonl", ts=midnight + 60, ticket_ref=REPO + "#43")
        self.add_run(**tokens)
        path = f"/api/costs?project={PROJECT}"
        data = self.read(path)
        bars = data["trend"]["bars"]
        self.assertEqual([b["turns"] for b in bars], [1, 0, 0, 0, 0, 0, 1, 3])
        self.assertEqual((bars[0]["start"], bars[-1]["start"], bars[-1]["end"]),
                         (self.now - 7 * 86400, midnight, self.now))
        self.assertTrue(bars[0]["partial_start"] and bars[-1]["partial_end"])
        self.assertAlmostEqual(sum(b["total_cost_usd"] for b in bars), data["summary"]["total_cost_usd"])
        for bar in bars:
            self.assertAlmostEqual(sum(bar[s + "_cost_usd"] for s in ("gd1", "gd2", "gd3")), bar["total_cost_usd"])
        top = bars[-1]["top_ticket"]
        self.assertEqual((top["ticket_label"], top["project_id"], top["cost_usd"]), ("#42", str(PROJECT), .02))
        hourly = self.read(path + "&days=1&stage=gd1")["trend"]
        self.assertEqual((hourly["unit"], len(hourly["bars"])), ("hour", 25))
        self.assertEqual([b["start"] for b in hourly["bars"] if b["turns"]], [midnight - 3600, midnight])
        history = self.read(path + "&days=0")
        self.assertIsNone(history["comparison"])
        self.assertEqual(history["trend"]["unit"], "day")
        self.add_run(chat_id=GROUP, created_at=midnight - 90 * 86400, **tokens)
        monthly = self.read(path + "&days=0")["trend"]
        self.assertEqual(monthly["unit"], "month")
        self.assertEqual([b["turns"] for b in monthly["bars"]], [1, 0, 0, 5])

    def test_cost_comparison_matches_overview_and_excludes_incomplete_windows(self):
        self.enterContext(patch.object(admin.price_admin, "available", return_value=(admin.price_settings.Settings(), True)))
        week = 7 * 86400
        path = "/api/costs?project=legacy"
        tokens = dict(provider="codex", model="gpt-6.3-astra", tokens_in=1000, model_calls=1)
        self.nexora_usage.touch()

        def compare():
            result = self.read(path)["comparison"]
            self.assertEqual(result, self.read("/api/overview?project=legacy")["costs"]["comparison"])
            return result

        self.add_run(created_at=self.now - week, **tokens)
        self.assertEqual(compare(), {"reason": "short_history"})
        self.add_run(created_at=self.now - 2 * week + 1)
        self.assertEqual(compare(), {"reason": "short_history"})
        self.add_run(created_at=self.now - 2 * week)
        self.assertEqual(compare(), {"reason": "zero_previous"})
        self.usage(self.nexora_usage, ts=self.now - week - 1)
        self.add_run(**tokens)
        self.assertEqual(compare(), dict(previous=.012, delta=.004, percent=33.3))
        with patch.object(admin.price_admin, "available", return_value=(admin.price_settings.Settings(), False)):
            self.assertEqual(self.read(path)["comparison"], {"reason": "missing_source"})
        self.usage(self.nexora_usage, ts=self.now - week - 1, model="no-rate")
        self.assertEqual(compare(), {"reason": "unpriced"})
        self.nexora_usage.write_text("broken")
        self.assertEqual(self.read(path)["comparison"], {"reason": "missing_source"})
        self.nexora_usage.write_text("")
        self.usage(self.nexora_usage, ts=self.now - week - 1, model=7)
        data = self.read(path)
        self.assertEqual((data["comparison"], data["summary"]["partial"]), ({"reason": "missing_source"}, False))
        self.nexora_usage.write_text("")
        self.add_run(model="no-rate", tokens_in=5)
        self.assertEqual(compare(), {"reason": "unpriced"})
        self.assertEqual(self.read(path)["trend"]["bars"][-1]["total_unknown_model_turns"], 1)

    def test_comparison_prices_each_window_at_the_turn_time_without_resolving_old_tickets(self):
        week = 7 * 86400
        settings = admin.price_settings.Settings()
        catalog = admin.pricing_catalog.Catalog([
            dict(model="timed", platform="openai", label="test", prices=[rate, 0, 0], start=ts, fill=False)
            for ts, rate in ((self.now - 2 * week, .75), (self.now - week, .25))
        ])
        self.enterContext(patch.object(settings, "catalog", return_value=catalog))
        self.enterContext(patch.object(admin.price_admin, "available", return_value=(settings, True)))
        for age in (2 * week, week, 0):
            self.add_run(created_at=self.now - age, model="timed", tokens_in=1, ticket_ref="#12")
        with patch.object(admin, "_project_ticket", wraps=admin._project_ticket) as resolve:
            data = self.read("/api/costs?project=legacy&stage=gd1")
        self.assertEqual(resolve.call_count, 2)
        self.assertAlmostEqual(sum(b["total_cost_usd"] for b in data["trend"]["bars"]), .0000005, places=9)
        self.assertEqual(data["summary"]["total_cost_usd"], .0000005)
        self.assertEqual(data["comparison"], dict(previous=.00000075, delta=-.00000025, percent=-33.3))

    def test_ticket_sort_precedes_limit_and_distinguishes_unpriced_from_free(self):
        path = "/api/costs?stage=gd1"
        self.add_run(created_at=self.now - 200, ticket_ref="#1", model="gpt-6.3-astra", tokens_in=1000000)
        for number in range(2, 105):
            self.add_run(created_at=self.now - 105 + number, ticket_ref=f"#{number}")
        self.add_run(ticket_ref="#105", model="unknown", tokens_in=100)
        rows = self.read(path)["by_ticket"]
        self.assertEqual((len(rows), rows[0]["ticket_label"]), (100, "#1"))
        self.assertNotIn("#105", [row["ticket_label"] for row in rows])
        rows = self.read(path + "&sort=latest")["by_ticket"]
        self.assertEqual((rows[0]["ticket_label"], rows[0]["unknown_model_turns"]), ("#105", 1))
        self.assertIsNone(rows[0]["total_cost_usd"])
        self.assertNotIn("#1", [row["ticket_label"] for row in rows])
        self.read(path + "&sort=other", 400)

    def test_costs_of_three_stages_and_every_project(self):
        tokens = dict(provider="codex", model="gpt-6.3-astra", tokens_in=1000, tokens_out=100, model_calls=1)
        self.add_run(ticket_ref="#12", **tokens)
        run = self.run_in(self.other, ticket_ref="#12", chat_id=GROUP, **tokens)
        self.usage(self.nexora_usage, ticket_ref="own/Nexora#12")
        self.usage(self.agents / "gd2-usage.jsonl", ticket_ref=REPO + "#12")
        self.usage(self.agents / "gd3-usage.jsonl", ticket_ref=REPO + "#12", phase="gd3_fix", state="failed")
        self.usage(self.agents / "gd3-usage.jsonl", ticket_ref=REPO + "#12", phase="gd3_live", state="done")
        each = 0.012
        data = self.read("/api/costs?days=7")
        self.assertEqual(data["missing"], [])
        self.assertAlmostEqual(data["summary"]["total_cost_usd"], 6 * each)
        self.assertEqual([(row["stage"], row["turns"]) for row in data["by_stage"]], [("gd1", 2), ("gd2", 2), ("gd3", 2)])
        self.assertEqual([(row["project_name"], row["turns"], row["gd3_cost_usd"]) for row in data["by_project"]],
                         [("Shop", 4, 2 * each), ("Nexora", 2, None)])
        shop = next(row for row in data["by_ticket"] if row["project"] == PROJECT)
        self.assertEqual((shop["ticket_url"], shop["gd1_turns"], shop["gd2_turns"], shop["gd3_turns"], shop["latest_run_id"]),
                         (f"https://github.com/{REPO}/issues/12", 1, 1, 2, SLOT * admin.RUN_BASE + run))
        self.assertAlmostEqual(shop["total_cost_usd"], 4 * each)
        self.assertIn("GĐ3 · Kiểm website thật", [row["activity_label"] for row in data["by_activity"]])
        self.assertIn("FAILED", [row["final_state"] for row in data["recent_turns"]])
        stage = self.read("/api/costs?stage=gd3")
        self.assertEqual((stage["summary"]["total_turns"], [row["stage"] for row in stage["by_stage"]]), (2, ["gd3"]))
        main = self.read("/api/costs?project=legacy")
        self.assertEqual(main["summary"]["total_turns"], 2)
        self.assertEqual([row["stage"] for row in main["by_stage"]], ["gd1", "gd2"])
        self.assertEqual(self.read("/api/costs?project=legacy&stage=gd3")["by_stage"], [])
        for key in ("by_project", "by_ticket", "recent_turns"):
            self.assertEqual({row["project_id"] for row in data[key]}, {"legacy", str(PROJECT)})
        self.assertEqual(self.read(f"/api/costs?project={PROJECT}")["summary"]["total_turns"], 4)
        self.assertEqual(self.read("/api/costs?project=2")["summary"]["total_turns"], 0)
        for bad in ("stage=gd4", "project=x", "project=77"):
            self.read("/api/costs?" + bad, 400)

    def test_costs_name_missing_and_broken_journals_and_keep_priced_records(self):
        path = self.agents / "gd2-usage.jsonl"
        self.usage(path, ticket_ref=REPO + "#19", state="done")
        with path.open("a") as stream:
            stream.write('{"ts":1,"tokens_in":"broken"}\nnot-json\n')
        data = self.read(f"/api/costs?days=0&project={PROJECT}")
        self.assertEqual(data["missing"], ["Shop"])
        self.assertEqual(data["missing_sources"], [
            dict(project_id=str(PROJECT), project_name="Shop", stage=stage) for stage in ("gd2", "gd3")])
        self.assertTrue(data["summary"]["partial"])
        self.assertAlmostEqual(data["summary"]["total_cost_usd"], .012)
        self.assertIsNone(data["by_project"][0]["gd3_cost_usd"])
        self.assertIsNone(data["by_stage"][2]["cost_usd"])
        self.assertEqual(self.read(f"/api/costs?stage=gd1&project={PROJECT}")["missing_sources"], [])

    def test_held_and_error_flags_are_the_same_on_a_page_and_in_the_stream(self):
        run = self.add_run(final_state="READY", error_class=None)
        self.assertFalse(self.runs()[1]["items"][0]["has_error"])
        _, stream = self.request("/api/stream", cookie=self.login_cookie, stream=True)
        self.assertEqual(self.sse(stream)[0], "hello")
        self.db.execute("UPDATE classification_runs SET error='private text' WHERE run_id=?", (run,))
        event, _, payload = self.sse(stream)
        self.assertEqual(event, "run.updated")
        self.assertTrue(payload["has_error"])
        self.assertNotIn("private text", json.dumps(payload))
        self.assertEqual(payload["project_id"], "legacy")
        self.assertTrue(self.runs("state=hold-errors")[1]["items"][0]["has_error"])

    def test_the_stream_reports_a_missing_source_and_its_recovery(self):
        _, stream = self.request("/api/stream", cookie=self.login_cookie, stream=True)
        self.assertEqual(self.sse(stream)[0], "hello")
        self.other.execute("BEGIN EXCLUSIVE")
        try:
            name, _, data = self.sse(stream)
            self.assertEqual(name, "sources")
            self.assertEqual(data["missing_sources"], [dict(project_id=str(PROJECT), project_name="Shop", stage="gd1")])
        finally:
            self.other.execute("ROLLBACK")
        name, _, data = self.sse(stream)
        self.assertEqual((name, data["missing_sources"]), ("sources", []))

    def test_transferred_group_costs_and_source_when_main_is_busy(self):
        self.add_run(chat_id=GROUP)
        self.run_in(self.other, chat_id=GROUP)
        self.assertEqual(self.db.execute("PRAGMA journal_mode=DELETE").fetchone()[0], "delete")
        self.db.execute("BEGIN EXCLUSIVE")
        try:
            scoped = self.read(f"/api/costs?stage=gd1&project={PROJECT}")
            self.assertTrue(scoped["summary"]["partial"])
            self.assertEqual(scoped["missing"], ["Nexora"])
            self.assertEqual(scoped["by_project"][0]["missing_stages"], ["gd1"])
            rows = self.read("/api/costs?stage=gd1")["by_project"]
            self.assertTrue(next(row for row in rows if row["project"] == PROJECT)["partial"])
        finally:
            self.db.execute("ROLLBACK")
        runs = self.read(f"/api/messages?project={PROJECT}")["items"]
        self.assertEqual({row.get("source_project_id", row["project_id"]) for row in runs}, {"legacy", str(PROJECT)})

    def test_a_busy_main_database_does_not_hide_the_other_project(self):
        self.assertEqual(self.db.execute("PRAGMA journal_mode=DELETE").fetchone()[0], "delete")
        init_store(self.other, recover_pending=False)
        self.other.execute("INSERT INTO collection_batches VALUES ('open',?,'shop',?,'collecting')", (GROUP, self.now))
        self.run_in(self.other, chat_id=GROUP, provider="codex", model="gpt-6.3-astra", tokens_in=1000, tokens_out=100)
        self.db.execute("BEGIN EXCLUSIVE")
        try:
            runs, page = self.runs()
            self.assertEqual(runs, [("Shop", SLOT * admin.RUN_BASE + 1)])
            self.assertEqual(page["missing"], ["Nexora"])
            self.assertEqual([r["batch_id"] for r in page["items"] if "batch_id" in r], ["open"])
            self.assertEqual(self.read("/api/batches/open")["batch"]["project_id"], str(PROJECT))
            self.read("/api/batches/unknown", 503)
            data = self.read("/api/costs?stage=gd1")
            self.assertTrue(data["summary"]["partial"])
            self.assertAlmostEqual(data["summary"]["total_cost_usd"], .012)
            self.assertEqual(data["missing_sources"], [
                dict(project_id="legacy", project_name="Nexora", stage="gd1", history_for=[str(PROJECT), "2"])])
        finally:
            self.db.execute("ROLLBACK")

    def test_a_project_that_cannot_be_read_is_named_and_the_rest_still_shows(self):
        run = self.add_run()
        self.nexora_usage.touch()
        self.usage(self.agents / "gd2-usage.jsonl", ticket_ref="#9")
        (self.agents / "gd3-usage.jsonl").touch()
        self.other.execute("BEGIN EXCLUSIVE")
        try:
            rows, page = self.runs()
            self.assertEqual((rows, page["missing"]), ([("Nexora", run)], ["Shop"]))
            costs = self.read("/api/costs")
            self.assertEqual(costs["missing"], ["Shop"])
            self.assertAlmostEqual(costs["summary"]["total_cost_usd"], .012)
            self.assertEqual(self.read("/api/costs?project=legacy")["missing"], [])
            self.assertEqual(self.read("/api/costs?stage=gd2")["missing"], [])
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

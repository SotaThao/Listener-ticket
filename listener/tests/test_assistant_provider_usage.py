"""Stream C: the provider of every classification call, `model_usage` rows for the decide/propose turns, and
what Admin shows for old and new databases.

Everything is synthetic: a temporary SQLite database, a fake relay or fake chats, fake clocks. No credential,
network, provider or production data is used.
"""
from dataclasses import replace
import json
import sqlite3
import unittest
from unittest.mock import patch

from tg_triage import admin, classification_log
from tg_triage.config import AssistantAppServerConfig, PricingConfig
from tg_triage.router_transport import RouterError
from tg_triage.app_server_quota import AppServerQuota
from tests import test_assistant_app_server_modes as modes
from tests import test_assistant_app_server_wiring as wiring

reply = wiring.reply

OLD_CALLS = '''CREATE TABLE classification_model_calls (
    run_id INTEGER NOT NULL, seq INTEGER NOT NULL, link TEXT NOT NULL,
    model TEXT, started_at REAL NOT NULL, latency_ms INTEGER NOT NULL DEFAULT 0,
    timeout_s REAL, finish_reason TEXT, prompt_tokens INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0, reasoning_tokens INTEGER,
    cached_tokens INTEGER NOT NULL DEFAULT 0, reasoning_text TEXT, content_text TEXT,
    tool_calls_json TEXT, error_class TEXT, schema_error_kind TEXT,
    PRIMARY KEY(run_id, seq))'''


def columns(db, table):
    return [row[1] for row in db.execute(f"PRAGMA table_info({table})")]


class MigrationTests(unittest.TestCase):
    def old_db(self):
        db = sqlite3.connect(":memory:")
        db.row_factory = sqlite3.Row
        db.execute(OLD_CALLS)
        db.execute("CREATE TABLE classification_tool_calls (run_id INTEGER NOT NULL, seq INTEGER NOT NULL, "
                   "tool TEXT NOT NULL, args_json TEXT, result_bytes INTEGER NOT NULL DEFAULT 0, "
                   "latency_ms INTEGER NOT NULL DEFAULT 0, error TEXT, PRIMARY KEY(run_id, seq))")
        for seq, link, model in ((1, "gemini", "ag/g"), (2, "gpt", "cx/g"), (3, "deepseek", "ds"),
                                 (4, "router", "cx/g"), (5, "codex_app_server", "gpt-x"), (6, "listener", "seed")):
            db.execute("INSERT INTO classification_model_calls (run_id, seq, link, model, started_at) "
                       "VALUES (1, ?, ?, ?, 1)", (seq, link, model))
        return db

    def test_the_column_is_added_once_and_old_rows_are_kept(self):
        db = self.old_db()
        self.assertNotIn("provider", columns(db, "classification_model_calls"))
        classification_log.init_store(db)
        classification_log.init_store(db)  # idempotent
        self.assertEqual(columns(db, "classification_model_calls").count("provider"), 1)
        self.assertEqual(columns(db, "classification_model_calls").count("auth_kind"), 1)
        self.assertEqual(db.execute("SELECT count(auth_kind) FROM classification_model_calls").fetchone()[0], 0)
        rows = db.execute("SELECT seq, link, provider FROM classification_model_calls ORDER BY seq").fetchall()
        self.assertEqual([tuple(row) for row in rows], [(1, "gemini", None), (2, "gpt", None), (3, "deepseek", None),
                                                        (4, "router", None), (5, "codex_app_server", None),
                                                        (6, "listener", None)])

    def test_a_new_database_has_the_column_and_nothing_else_changed(self):
        db = sqlite3.connect(":memory:")
        classification_log.init_store(db)
        self.assertEqual(columns(db, "classification_model_calls"),
                         columns(self.old_db(), "classification_model_calls") + ["provider", "auth_kind"])

    def test_old_rows_get_a_display_label_and_new_ones_keep_their_provider(self):
        label = classification_log.call_provider_label
        self.assertEqual([label(None, link) for link in ("gemini", "gpt", "router", "9router", "anything")],
                         ["router"] * 5)
        self.assertEqual(label(None, "deepseek"), "deepseek")
        self.assertEqual(label(None, "codex_app_server"), "app_server")
        self.assertIsNone(label(None, "listener"))  # the host's own pre-read has no provider
        self.assertEqual(label("app_server", "gemini"), "app_server")  # a stored provider always wins
        self.assertEqual(label("", "gpt"), "router")

    def test_record_model_call_stores_the_provider_and_tolerates_the_old_signature(self):
        class Store:
            def __init__(self, db):
                import threading
                self.connection, self._lock = db, threading.RLock()

        db = sqlite3.connect(":memory:")
        db.row_factory = sqlite3.Row
        classification_log.init_store(db)
        store = Store(db)
        classification_log.record_model_call(store, 1, 1, link="app_server", started_at=1.0, provider="app_server")
        classification_log.record_model_call(store, 1, 2, link="deepseek", started_at=1.0)  # no provider given
        classification_log.record_model_call(store, 1, 3, link="x", started_at=1.0, provider="bad provider!")
        self.assertEqual([row[0] for row in db.execute("SELECT provider FROM classification_model_calls ORDER BY seq")],
                         ["app_server", None, None])  # a value that is not a fixed code is dropped

    def admin_steps(self, db):
        models, tools = admin._step_rows(db, 1)
        return admin._steps(models, tools)

    def test_admin_reads_an_unmigrated_database_and_a_migrated_one(self):
        old = self.old_db()
        labels = [step["provider"] for step in self.admin_steps(old)]
        self.assertEqual(labels, ["router", "router", "deepseek", "router", "app_server", None])
        # The step keeps every field it had; only `provider` is new.
        self.assertTrue({"seq", "link", "model", "latency_ms"} <= set(self.admin_steps(old)[0]))
        migrated = self.old_db()
        classification_log.init_store(migrated)
        migrated.execute("UPDATE classification_model_calls SET provider='app_server' WHERE seq=1")
        labels = [step["provider"] for step in self.admin_steps(migrated)]
        self.assertEqual(labels, ["app_server", "router", "deepseek", "router", "app_server", None])


class Fixture(modes.Relay):
    def usage(self):
        with self.store._lock:
            return [dict(row) for row in self.store.connection.execute(
                "SELECT provider, model, role, outcome, prompt_tokens, completion_tokens, cache_hit_tokens, cost, effort"
                " FROM model_usage ORDER BY id")]

    def calls(self):
        return [(row["link"], row["provider"], row["error_class"]) for row in self.rows("classification_model_calls")]

    def priced(self, runtime):
        runtime.config = replace(runtime.config, model=replace(runtime.config.model, pricing=PricingConfig(
            input_cache_hit=0.0, input_cache_miss=1_000_000.0, output=1_000_000.0, offpeak_factor=1.0)))


class ProviderPerCallTests(Fixture):
    def test_a_run_over_two_links_records_each_calls_own_provider(self):
        runtime = self.runtime(self.relay(modes.failed("serverOverloaded")), hosted=True)
        with patch("tg_triage.assistant_extractor.read_key", return_value="test"), \
             patch("tg_triage.router_transport.deepseek_chat", return_value=reply()):
            self.assertEqual(self.decide(runtime, self.job())[2], "done")
        self.assertEqual(self.calls(), [("app_server", "app_server", "transient"), ("deepseek", "deepseek", None)])
        run, = self.rows()
        self.assertEqual(run["provider"], "deepseek")  # the run keeps naming the link that answered

    def test_the_provider_does_not_depend_on_the_run_succeeding(self):
        runtime = self.runtime(self.relay(modes.failed("modelNotFound")))
        self.decide(runtime, self.job())
        self.assertEqual(self.calls(), [("app_server", "app_server", "unsupported")])


class UsageRowTests(Fixture):
    def test_one_decide_row_per_real_call_with_fixed_codes_and_no_effort(self):
        runtime = self.runtime(self.relay(modes.step(reply().content)))
        self.assertEqual(self.decide(runtime, self.job())[2], "done")
        row, = self.usage()
        self.assertEqual((row["provider"], row["model"], row["role"], row["outcome"], row["cost"], row["effort"]),
                         ("app_server", "app-model", "decide", "ok", 0.0, None))  # the OAuth plan has no price table

    def test_repair_and_extra_calls_each_leave_a_row(self):
        step_call = {"text": json.dumps({"calls": [{"name": "get_messages", "arguments_json": '{"ids":[42]}'}],
                                         "result_json": None})}
        runtime = self.runtime(self.relay(step_call, modes.step("not json at all"), modes.final(json.loads(reply().content))))
        self.assertEqual(self.decide(runtime, self.job())[2], "done")
        self.assertEqual([row["outcome"] for row in self.usage()], ["ok", "schema", "ok"])
        self.assertEqual(len(self.rows("classification_model_calls")), 3)  # the capture and the usage agree

    def test_fallback_to_deepseek_adds_its_own_priced_row_and_the_failed_call_keeps_its_own(self):
        runtime = self.runtime(self.relay(modes.failed("serverOverloaded")), hosted=True)
        self.priced(runtime)
        hosted = replace(reply(), prompt_tokens=30, completion_tokens=12, cached_tokens=0)
        with patch("tg_triage.assistant_extractor.read_key", return_value="test"), \
             patch("tg_triage.router_transport.deepseek_chat", return_value=hosted):
            self.assertEqual(self.decide(runtime, self.job())[2], "done")
        failed_call, deepseek = self.usage()
        self.assertEqual((failed_call["provider"], failed_call["outcome"], failed_call["cost"]),
                         ("app_server", "transient", 0.0))
        self.assertEqual((deepseek["provider"], deepseek["model"], deepseek["role"], deepseek["outcome"]),
                         ("deepseek", "hosted", "decide", "ok"))
        self.assertEqual((deepseek["prompt_tokens"], deepseek["completion_tokens"]), (30, 12))
        self.assertAlmostEqual(deepseek["cost"], 42.0, places=3)  # DeepSeek's own table, per 1M tokens

    def test_error_outcomes_are_fixed_codes_never_text(self):
        for info, expected in (("cyberPolicy", "model_refused"), ("other", "other"), ("unauthorized", "auth"),
                               ("usageLimitExceeded", "rate_limited")):
            with self.subTest(info=info):
                self.setUp()
                runtime = self.runtime(self.relay(modes.failed(info)))
                self.decide(runtime, self.job())
                row, = self.usage()
                self.assertEqual(row["outcome"], expected)
                self.assertNotIn(modes.SENTINEL, json.dumps(self.usage()))

    def test_local_blocks_leave_no_row(self):
        # No consent, the shared quota cooling, images that do not fit: nothing reaches a provider.
        self.decide(self.runtime(self.relay(), consent=False), self.job())
        self.quota.note_limited(self.clock())
        self.decide(self.runtime(self.relay()), self.job(43))
        self.decide(self.runtime(self.relay(), app=AssistantAppServerConfig(model="app-model", max_images=0)),
                    self.job(46, image=True))
        self.assertEqual(self.usage(), [])
        self.assertEqual(self.rows("classification_model_calls"), [])

    def test_the_daily_cap_blocks_without_a_row(self):
        capped = self.runtime(self.relay(modes.step(reply(44).content)),
                              app=AssistantAppServerConfig(model="app-model", daily_cap=1))
        self.assertEqual(self.decide(capped, self.job(44))[2], "done")
        self.assertEqual(len(self.usage()), 1)  # the first call is a real one
        self.assertEqual(self.decide(capped, self.job(45))[2], "infra")
        self.assertEqual(len(self.usage()), 1)  # the second is blocked by the cap before any provider

    def test_the_adapter_marks_what_never_reached_the_app_server(self):
        messages = [{"role": "system", "content": "s"}, {"role": "user", "content": '{"x":1}'}]
        quota = AppServerQuota()
        quota.note_limited(0.0)
        bind = self.relay(modes.failed("serverOverloaded"))
        options = dict(workspace="/w", model="app-model", link_timeout_s=60, quota_clock=lambda: 0.0)
        with bind("/run/x.sock", quota=quota, **options) as bound:
            with self.assertRaises(RouterError) as caught:
                bound("app-model", messages, tools=(), tool_choice="auto", timeout=10)
            self.assertEqual(caught.exception.kind, "rate_limited")
            self.assertIs(bound.reached, False)  # the shared quota refused it locally
            quota._until = None
            with self.assertRaises(RouterError):
                bound("another-model", messages, tools=(), tool_choice="auto", timeout=10)
            self.assertIs(bound.reached, False)
            with self.assertRaises(RouterError) as caught:
                bound("app-model", messages, tools=(), tool_choice="auto", timeout=10)
            self.assertEqual(caught.exception.kind, "transient")
            self.assertIs(bound.reached, True)  # this one went to the server and failed there

    def test_a_failure_of_the_capture_does_not_stop_the_usage_and_the_reverse_is_harmless(self):
        runtime = self.runtime(self.relay(modes.step(reply().content)))
        with patch("tg_triage.classification_log.record_model_call", side_effect=RuntimeError("capture down")):
            self.assertEqual(self.decide(runtime, self.job())[2], "done")
        self.assertEqual(len(self.usage()), 1)
        runtime = self.runtime(self.relay(modes.step(reply(43).content)))
        with patch.object(self.store, "record_model_usage", side_effect=sqlite3.OperationalError("usage down")), \
             self.assertLogs("tg_triage.assistant_extractor", "WARNING") as logs:
            self.assertEqual(self.decide(runtime, self.job(43))[2], "done")
        self.assertEqual(len(self.usage()), 1)
        self.assertTrue(any("exception=OperationalError" in line for line in logs.output))
        self.assertFalse(any("usage down" in line for line in logs.output))  # the text of the error is never logged

    def test_the_propose_variant_uses_its_own_role_and_counts_once(self):
        snapshot = wiring.decide_tests._load_decision_rules()
        runtime = self.runtime(self.relay(modes.step(json.dumps(modes.proposal((42,))))),
                               authority="propose", mode="live")
        bodies, sources = [], [modes.message(42, text="POS kẹt giấy")]
        modes.partition_and_extract(modes.Provider(), snapshot, sources, body_out=bodies)
        job = dict(provider=modes.Provider(), snapshot=snapshot, sources=sources, body=bodies[0],
                   parse=lambda raw: modes.parse_grouped_facts(raw, snapshot, [42]),
                   data=dict(images={}, documents=[], read_context=()), deadline=self.clock() + 180)
        self.assertEqual(runtime.run(job).outcome, "ok")
        row, = self.usage()
        self.assertEqual((row["provider"], row["role"], row["outcome"]), ("app_server", "propose", "ok"))

    def test_the_propose_deepseek_call_is_one_priced_row(self):
        snapshot = wiring.decide_tests._load_decision_rules()
        runtime = self.runtime(self.relay(modes.failed("serverOverloaded")), hosted=True,
                               authority="propose", mode="live")
        self.priced(runtime)
        bodies, sources = [], [modes.message(42, text="POS kẹt giấy")]
        modes.partition_and_extract(modes.Provider(), snapshot, sources, body_out=bodies)
        job = dict(provider=modes.Provider(), snapshot=snapshot, sources=sources, body=bodies[0],
                   parse=lambda raw: modes.parse_grouped_facts(raw, snapshot, [42]),
                   data=dict(images={}, documents=[], read_context=()), deadline=self.clock() + 180)

        def sink(*args, **kwargs):
            kwargs["usage_sink"]({"prompt_tokens": 20, "completion_tokens": 5, "cache_hit_tokens": 4})
            return modes.proposal((42,))

        with patch("tg_triage.assistant_extractor.read_key", return_value="test"), \
             patch("tg_triage.thinking_transport.complete", side_effect=sink):
            self.assertEqual(runtime.run(job).link, "deepseek")
        app, deepseek = self.usage()
        self.assertEqual((app["provider"], app["outcome"], deepseek["provider"], deepseek["role"], deepseek["outcome"]),
                         ("app_server", "transient", "deepseek", "propose", "ok"))
        self.assertEqual((deepseek["prompt_tokens"], deepseek["completion_tokens"], deepseek["cache_hit_tokens"]),
                         (20, 5, 4))
        self.assertGreater(deepseek["cost"], 0)


if __name__ == "__main__":
    unittest.main()

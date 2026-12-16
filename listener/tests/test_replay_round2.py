"""GATE 0b round 2 for scripts/replay-assistant-decide.py: findings 2, 3 and 7.

2. a deadline of its own for every batch and every pass, and a denominator of graded batches only;
3. a cohort whose baselines are provably comparable (same evidence), with coverage by state;
7. `--compare` runs both passes on one frozen cohort and decides the exit status afterwards.

Fake clocks, fake runtimes and a scripted fake chat; nothing leaves the machine, no real data.
"""
import contextlib
import io
import json
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from tg_triage.__main__ import _load_decision_rules
from tg_triage.assistant_contract import GroupDecision
from tg_triage.assistant_loop import RateLimiter
from tg_triage.router_transport import RouterError
from tests import helpers
from tests import test_assistant_app_server_wiring as wiring
from tests.test_replay_assistant_decide import Base, RULES_FINGERPRINT, batch_rows, summaries


class FakeRuntime:
    """A decide runtime with its own clock; every batch uses `step` seconds of it."""

    def __init__(self, script, step=0.0):
        self.now = 1000.0
        self.step = step
        self.script = list(script)
        self.seen = []  # (seconds left on the deadline when the batch started, ids, read-context ids)

    def clock(self):
        return self.now

    def decide(self, job):
        ids = [m.message_id for m in job["sources"]]
        self.seen.append((job["deadline"] - self.clock(), ids, [m.message_id for m in job["data"]["read_context"]]))
        self.now += self.step
        item = self.script.pop(0) if self.script else "CHAT"
        if item == "CHAT":
            job["_sent_calls"] += 1
            group = GroupDecision(tuple(ids), "CHAT", "R7", None, None, None, None, None, (), .9, "", job["chat_id"])
            return [group], None, "done"
        return None, None, item  # an outcome without a decision: "infra", "model_error"


class Round2(Base):
    def replayed(self, source, runtime, extra=(), **options):
        real = self.replay.run_replay
        with patch.object(self.replay, "run_replay",
                          side_effect=lambda **kw: real(**kw, runtime_factory=lambda *a, **k: runtime)):
            return self.run_main(source, list(extra), synthetic=True)


class DeadlinePerBatch(Round2):
    def test_every_batch_gets_its_own_deadline_when_it_starts(self):
        budget = self.config().assistant.turn_deadline_s
        source = self.copy(states=("CHAT", "CHAT", "CHAT"))
        runtime = FakeRuntime(["CHAT"] * 3, step=budget * 2)  # each batch uses more than a whole budget
        status, out, err, output = self.replayed(source, runtime)
        self.assertEqual(status, 0, err)
        self.assertEqual([round(left, 6) for left, _, _ in runtime.seen], [budget] * 3)  # none inherited a used-up one
        self.assertEqual([row["comparable"] for row in batch_rows(output)], [True] * 3)

    def test_both_passes_of_a_compare_start_their_batches_with_a_full_budget(self):
        budget = self.config().assistant.turn_deadline_s
        source = self.copy(states=("CHAT", "CHAT"))
        runtime = FakeRuntime(["CHAT"] * 4, step=budget * 3)
        status, _, err, output = self.replayed(source, runtime, ["--compare"])
        self.assertEqual(status, 0, err)
        self.assertEqual(len(runtime.seen), 4)
        self.assertTrue(all(round(left, 6) == budget for left, _, _ in runtime.seen))

    def test_a_batch_that_was_never_sent_is_not_a_disagreement_and_not_a_sample(self):
        source = self.copy(states=("CHAT", "CHAT", "CHAT"))
        runtime = FakeRuntime(["CHAT", "infra", "model_error"])  # no decision, no turn: nothing was sent
        status, out, err, output = self.replayed(source, runtime, ["--min-agreement", "0.5", "--min-samples", "1"])
        rows = batch_rows(output)
        self.assertEqual(sorted(row["comparable"] for row in rows), [False, False, True])
        self.assertEqual(sorted(row["skipped"] for row in rows if row["skipped"]),
                         ["not_sent_infra", "not_sent_model_error"])
        closing_row, = summaries(output)
        self.assertEqual((closing_row["selected"], closing_row["sent"], closing_row["evaluated"]), (3, 1, 1))
        self.assertEqual(closing_row["agreement"], 1.0)  # 1 of 1 graded, not 1 of 3
        self.assertEqual(status, 0, err)
        self.assertIn("not_sent_infra\t1", out)
        self.assertNotIn(None, [row["passed"] for row in rows if row["comparable"]])

    def test_the_floor_counts_graded_batches_at_the_end_of_the_pass(self):
        source = self.copy(states=("CHAT", "CHAT", "CHAT"))
        runtime = FakeRuntime(["CHAT", "infra", "infra"])
        status, _, err, output = self.replayed(source, runtime, ["--min-agreement", "0.1", "--min-samples", "2"])
        self.assertEqual(status, 3)  # three were selected, one was graded: a small sample cannot pass
        self.assertIn("only 1 comparable samples, fewer than the minimum 2", err)
        closing_row, = summaries(output)
        self.assertEqual((closing_row["gate"], closing_row["evaluated"]), ("not_met", 1))

    def test_a_paced_turn_that_misses_its_slot_never_sends_or_spends_the_cap(self):
        from tests.test_assistant_turn_accounting import Accounting

        # Use the real adapter and RPC with its socketpair fixture. One rate slot was just consumed.
        fixture = Accounting()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        runtime = fixture.runtime(fixture.relay())
        limiter = RateLimiter(1, clock=fixture.clock)
        self.assertTrue(limiter.try_acquire())
        paced = self.replay.p8._PacedLimiter(limiter, clock=fixture.clock, sleep=fixture.clock.advance)
        runtime.pace_app_server = paced.acquire_until
        job = dict(fixture.job(), deadline_s=30)
        _, metrics = self.replay.p8.decide_result(runtime, fixture.store, job)
        self.assertEqual(metrics["error_class"], "turn_budget_exhausted")
        self.assertEqual(self.replay._classify(metrics), (False, False, "not_sent_deadline"))
        self.assertEqual(len(fixture.servers[0].sent("thread/start")), 1)
        self.assertEqual(fixture.turns(), 0)
        fixture.assert_nothing_counted(runtime)

    def test_a_sent_upstream_failure_remains_sent_if_capture_serialization_fails(self):
        source = self.copy()
        binder = wiring.Binder(RouterError("transient"))
        real = self.replay.run_replay
        with patch("tg_triage.classification_log.record_model_call", side_effect=TypeError("bad capture")), \
             patch.object(self.replay, "run_replay", side_effect=lambda **kw: real(**kw, bind=binder)):
            status, _, err, output = self.run_main(source, synthetic=True)
        self.assertEqual(status, 0, err)
        row, = batch_rows(output)
        self.assertEqual((row["sent"], row["sent_calls"], row["calls"], row["skipped"]),
                         (True, 1, [], "no_decision_transient"))
        summary, = summaries(output)
        self.assertEqual((summary["sent"], summary["unrecorded_calls"], summary["evaluated"]), (1, 1, 0))


class ProvableCohort(Round2):
    """Existing audit rows lack the evidence to qualify a batch, including the first message in a chat."""

    def select(self, source, **options):
        import sqlite3
        from contextlib import closing
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro&immutable=1", uri=True)) as original:
            original.row_factory = sqlite3.Row
            return self.replay.select_cohort(original, _load_decision_rules(), **options)

    def add_message(self, source, number, **extra):
        """An older message in a chat of the copy (the history the baseline may have seen)."""
        from tg_triage.store import Store
        store = Store(str(source))
        try:
            store.enqueue(helpers.message(number, text="earlier talk", mentions_listener=False, **extra))
        finally:
            store.close()

    def test_a_ready_batch_with_the_ticket_made_after_it_stays_in_a_batch_with_a_known_ticket_leaves(self):
        link = "https://github.com/o/r/issues/5"
        source = self.copy(states=("READY", "CHAT", "NEED_INFO", "READY"), extra={
            10: dict(run=dict(ticket_ref=link)),  # created after the decision: an output, not evidence
            11: dict(run=dict(ticket_ref=link)),  # a non-READY baseline that already named a ticket: input
            12: dict(run=dict(ticket_ref=link)),
        })
        cohort = self.select(source)
        self.assertEqual(sorted(item[0]["final_state"] for item in cohort.diagnostic), ["READY", "READY"])
        self.assertEqual(dict(cohort.excluded), {"needs_ticket_evidence": 2, "input_not_provable": 2})
        report = cohort.report(len(cohort.eligible))
        self.assertEqual(report["by_state"]["CHAT"]["excluded"], {"needs_ticket_evidence": 1})
        self.assertEqual(report["by_state"]["READY"]["eligible"], 0)

    def test_an_unreadable_outcome_or_other_rules_leave_a_baseline_out_with_its_state(self):
        source = self.copy(states=("CHAT", "CHAT", "READY"), extra={
            10: dict(run=dict(outcomes_json=None)),
            11: dict(run=dict(rules_fingerprint="some-older-rule-set")),
        })
        cohort = self.select(source)
        self.assertEqual(dict(cohort.excluded), {"needs_ticket_evidence": 1, "rules_changed_since_baseline": 1,
                                                "input_not_provable": 1})
        self.assertEqual([item[0]["final_state"] for item in cohort.diagnostic], ["READY"])
        report = cohort.report(0)
        self.assertEqual(report["coverage"], 0.0)
        self.assertEqual(report["by_state"]["CHAT"], dict(unique=2, eligible=0, coverage=0.0,
                         excluded={"needs_ticket_evidence": 1, "rules_changed_since_baseline": 1}))

    def test_a_batch_with_earlier_history_is_not_comparable_even_under_matching_rules(self):
        source = self.copy(states=("CHAT", "CHAT"), same_chat=True)  # 10 is the first of its chat, 11 is not
        cohort = self.select(source)
        self.assertEqual(cohort.eligible, [])
        self.assertEqual(dict(cohort.excluded), {"input_not_provable": 2})
        self.assertEqual([item[3] for item in cohort.diagnostic], ["reconstructed", "reconstructed"])
        report = cohort.report(0)
        self.assertEqual(report["diagnostic_candidates"], 2)
        self.assertEqual(report["by_state"]["CHAT"]["excluded"], {"input_not_provable": 2})
        self.assertEqual(report["coverage"], 0.0)

    def test_history_that_rebuilds_to_nothing_is_still_unproven(self):
        # An earlier message exists but was received after the batch, so the rebuilt context is empty. Looking
        # "empty" is not proof: the baseline's own sources/history cannot be established from the copy.
        from datetime import timedelta
        source = self.copy(states=("CHAT",))
        self.add_message(source, 5, received_at=helpers.message(10).received_at + timedelta(days=1))
        cohort = self.select(source)
        self.assertEqual(cohort.eligible, [])
        self.assertEqual(dict(cohort.excluded), {"input_not_provable": 1})
        self.assertEqual(cohort.diagnostic[0][2], ())  # the rebuilt context is empty, and still no proof

    def test_a_gate_run_sends_only_proven_batches_and_the_floor_counts_only_them(self):
        source = self.copy(states=("CHAT", "CHAT", "CHAT"), same_chat=True)
        binder = wiring.Binder(wiring.reply(10))
        real = self.replay.run_replay
        with self.synthetic_evidence(ids={10}), \
             patch.object(self.replay, "run_replay", side_effect=lambda **kw: real(**kw, bind=binder)):
            status, out, err, output = self.run_main(source, ["--min-agreement", "0.5", "--min-samples", "1"])
        self.assertEqual(status, 0, err)
        self.assertEqual(len(binder.calls), 1)  # the two unproven batches never left the machine
        rows = batch_rows(output)
        self.assertEqual([row["message_ids"] for row in rows], [[10]])
        self.assertEqual(rows[0]["history"], "proven")
        closing_row, = summaries(output)
        self.assertEqual((closing_row["selected"], closing_row["evaluated"], closing_row["gate"]), (1, 1, "met"))
        self.assertIn("diagnostic_candidates (input_not_provable, never in a gate)\t2", out)

    def test_the_floor_cannot_be_reached_with_unproven_batches(self):
        source = self.copy(states=("CHAT", "CHAT", "CHAT"), same_chat=True)
        binder = wiring.Binder(wiring.reply(10))
        real = self.replay.run_replay
        with patch.object(self.replay, "run_replay", side_effect=lambda **kw: real(**kw, bind=binder)):
            status, _, err, output = self.run_main(source, ["--min-agreement", "0.5", "--min-samples", "2"])
        self.assertEqual(status, 3)
        self.assertIn("only 0 comparable samples, fewer than the minimum 2", err)
        self.assertEqual((binder.binds, binder.calls), ([], []))  # decided from the copy, before any provider call
        self.assertFalse(output.exists())

    def test_with_no_provable_batch_the_gate_is_insufficient_before_any_provider_call(self):
        source = self.copy(states=("CHAT", "CHAT"))
        # A later message could have been read by the baseline tool. The second chat is empty apart from
        # its single source, but the audit still cannot establish what topics or tickets the baseline saw.
        self.add_message(source, 99, chat_id=helpers.message(10).chat_id)
        binder = wiring.Binder(wiring.reply(10))
        real = self.replay.run_replay
        with patch.object(self.replay, "run_replay", side_effect=lambda **kw: real(**kw, bind=binder)):
            gated, out, err, output = self.run_main(source, ["--min-agreement", "0.5", "--min-samples", "1"])
            plain, out2, err2, _ = self.run_main(source)
        self.assertEqual(gated, 3)
        self.assertIn("only 0 comparable samples", err)
        self.assertEqual(plain, 2)
        self.assertIn("cohort is empty (insufficient)", err2)
        self.assertIn("coverage is zero", out)
        self.assertEqual((binder.binds, binder.calls), ([], []))
        self.assertFalse(output.exists())

    def test_the_diagnostic_run_is_labelled_never_comparable_and_outside_every_count(self):
        source = self.copy(states=("CHAT", "CHAT"), same_chat=True)
        binder = wiring.Binder(wiring.reply(11), wiring.reply(10))
        real = self.replay.run_replay
        with patch.object(self.replay, "run_replay", side_effect=lambda **kw: real(**kw, bind=binder)):
            status, out, err, output = self.run_main(source, ["--diagnostic-reconstructed"])
        self.assertEqual(status, 0, err)
        rows = {tuple(row["message_ids"]): row for row in batch_rows(output)}
        self.assertEqual((rows[(10,)]["diagnostic"], rows[(10,)]["comparable"]), (True, False))
        diag = rows[(11,)]
        self.assertEqual((diag["diagnostic"], diag["comparable"], diag["passed"], diag["history"]),
                         (True, False, None, "reconstructed"))
        self.assertTrue(diag["diagnostic_passed"])
        closing_row, = summaries(output)
        self.assertEqual((closing_row["evaluated"], closing_row["sent"], closing_row["diagnostic_sent"],
                          closing_row["diagnostic_graded"], closing_row["diagnostic_agreement"]), (0, 2, 2, 2, 1.0))
        self.assertIn("DIAGNOSTIC ONLY (not comparable, not in any gate)", out)
        self.assertIn("eligible\t0", out)

    def test_a_diagnostic_run_is_refused_together_with_a_gate_before_anything_is_read_or_sent(self):
        source = self.copy(states=("CHAT", "CHAT"), same_chat=True)
        binder = wiring.Binder(wiring.reply(10))
        real = self.replay.run_replay
        with patch.object(self.replay, "run_replay", side_effect=lambda **kw: real(**kw, bind=binder)):
            status, _, err, output = self.run_main(
                source, ["--diagnostic-reconstructed", "--min-agreement", "0.5", "--min-samples", "1"])
        self.assertEqual(status, 2)
        self.assertIn("cannot be combined with a gate", err)
        self.assertFalse(output.exists())
        self.assertEqual((binder.binds, binder.calls), ([], []))

    def test_cohort_only_reports_the_diagnostic_candidates_without_sending_anything(self):
        source = self.copy(states=("CHAT", "CHAT"), same_chat=True)
        binder = wiring.Binder(wiring.reply(10))
        real = self.replay.run_replay
        with patch.object(self.replay, "run_replay", side_effect=lambda **kw: real(**kw, bind=binder)):
            status, out, err, _ = self.run_main(source, ["--cohort-only"])
        self.assertEqual(status, 0, err)
        self.assertIn("eligible\t0", out)
        self.assertIn("diagnostic_candidates (input_not_provable, never in a gate)\t2", out)
        self.assertIn("input_not_provable\t2", out)
        self.assertEqual((binder.binds, binder.calls), ([], []))

    def test_cohort_only_parses_config_without_opening_a_secret_store(self):
        source = self.copy()
        config = Path(__file__).resolve().parents[2] / "config" / "listener.example.toml"
        out = io.StringIO()
        with patch("tg_triage.config.secrets.SecretsStore", side_effect=AssertionError("secret access")) as secrets, \
             patch.object(self.replay.p8, "decide_runtime", side_effect=AssertionError("provider")) as runtime, \
             contextlib.redirect_stdout(out):
            status = self.replay.main(["--db", str(source), "--config", str(config), "--cohort-only"])
        self.assertEqual(status, 0)
        secrets.assert_not_called()
        runtime.assert_not_called()
        self.assertIn("eligible\t0", out.getvalue())

    def test_input_serialization_failure_is_counted_under_the_recorded_state(self):
        source = self.copy(states=("READY",))
        with patch.object(self.replay.p8, "decide_job", side_effect=self.replay.p8.FixtureError("synthetic")):
            status, out, err, output = self.run_main(source, ["--cohort-only"], synthetic=True)
        self.assertEqual((status, err), (0, ""))
        self.assertIn("  READY\t1\t0\t0.0\n    batch_cannot_be_serialized\t1", out)
        self.assertNotIn("UNRECORDED", out)
        self.assertFalse(output.exists())


class CompareDecidesAfterBothPasses(Round2):
    BAD = replace(wiring.reply(), content="not json")

    def compare(self, source, binder, extra=()):
        real = self.replay.run_replay
        with patch.object(self.replay, "run_replay", side_effect=lambda **kw: real(**kw, bind=binder)):
            return self.run_main(source, ["--compare", *extra], synthetic=True)

    def test_full_fails_the_gate_core_passes_and_both_passes_are_written(self):
        source = self.copy(states=("CHAT", "CHAT"))
        # full: one right answer, one unusable (and its repair); core: two right answers.
        binder = wiring.Binder(wiring.reply(11), self.BAD, self.BAD, wiring.reply(11), wiring.reply(10))
        status, out, err, output = self.compare(source, binder, ["--min-agreement", "0.75", "--min-samples", "2"])
        self.assertEqual(status, 3)
        self.assertIn("[full]", err)
        self.assertNotIn("[core]", err)
        self.assertEqual([(row["pack_mode"], row["gate"]) for row in summaries(output)],
                         [("full", "not_met"), ("core", "met")])
        self.assertEqual(sorted({row["pack_mode"] for row in batch_rows(output)}), ["core", "full"])
        self.assertEqual(len(batch_rows(output)), 4)
        self.assertIn("State agreement", out)  # the comparison table was printed

    def test_both_passes_failing_names_both(self):
        source = self.copy(states=("CHAT", "CHAT"))
        binder = wiring.Binder(*([wiring.reply(11), self.BAD, self.BAD] * 2))
        status, _, err, output = self.compare(source, binder, ["--min-agreement", "0.9", "--min-samples", "2"])
        self.assertEqual(status, 3)
        self.assertIn("[full]", err)
        self.assertIn("[core]", err)
        self.assertEqual([row["gate"] for row in summaries(output)], ["not_met", "not_met"])

    def test_a_cohort_below_the_floor_stops_a_compare_before_any_call_or_file(self):
        source = self.copy(states=("CHAT",))
        binder = wiring.Binder(wiring.reply(10))
        status, _, err, output = self.compare(source, binder, ["--min-agreement", "0.5", "--min-samples", "3"])
        self.assertEqual(status, 3)
        self.assertEqual((binder.binds, binder.calls), ([], []))
        self.assertFalse(output.exists())

    def test_a_fatal_error_in_the_second_pass_is_reported_and_the_file_says_how_far_it_got(self):
        source = self.copy(states=("CHAT",))
        binder = wiring.Binder(wiring.reply(10))
        real_runtime = self.replay.p8.decide_runtime
        calls = []

        def runtime(*args, **kwargs):
            calls.append(1)
            if len(calls) == 2:
                raise self.replay.p8.DecideRuntimeUnavailable("the second pass cannot start")
            return real_runtime(*args, **kwargs)

        with patch.object(self.replay.p8, "decide_runtime", side_effect=runtime):
            status, _, err, output = self.compare(source, binder)
        self.assertEqual(status, 2)
        self.assertIn("the second pass cannot start", err)
        self.assertEqual([row["pack_mode"] for row in batch_rows(output)], ["full"])  # what was done is kept
        self.assertEqual([(row["pack_mode"], row["status"]) for row in summaries(output)],
                         [("full", "complete"), ("core", "aborted")])
        self.assertEqual(summaries(output)[1]["error"], "DecideRuntimeUnavailable")

    def test_both_passes_use_the_one_cohort_that_was_frozen_first(self):
        source = self.copy(states=("CHAT", "CHAT"))
        seen = []
        real_select = self.replay.select_cohort

        def select(*args, **kwargs):
            seen.append(1)
            return real_select(*args, **kwargs)

        binder = wiring.Binder(*([wiring.reply(11), wiring.reply(10)] * 2))
        with patch.object(self.replay, "select_cohort", side_effect=select):
            status, _, err, output = self.compare(source, binder)
        self.assertEqual(status, 0, err)
        self.assertEqual(len(seen), 1)  # selected once, shared by both passes
        ids = [tuple(row["message_ids"]) for row in batch_rows(output)]
        self.assertEqual(ids[:2], ids[2:])


if __name__ == "__main__":
    unittest.main()

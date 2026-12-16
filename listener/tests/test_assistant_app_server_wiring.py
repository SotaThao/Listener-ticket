"""Classification (decide) wiring over the App Server: consent, one bind per turn, the breaker and the
daily cap, Owner Q1 (an infrastructure failure never spends an attempt) and Q2 (a waiting message keeps
priority on the shared quota).

The App Server itself is faked: `Binder` stands in for `bind_decide_chat`, and one test runs the real
adapter over a fake connection to prove that a rate limit reaches the shared quota. Times come from a fake
clock; nothing sleeps. No real data, credential or network is used.
"""
from contextlib import contextmanager
from dataclasses import replace
import time
import unittest
from unittest.mock import patch

from tg_triage.app_server_quota import COOLDOWN_S, AppServerQuota
from tg_triage.assistant_app_server import bind_decide_chat
from tg_triage.assistant_extractor import AssistantExtractor
from tg_triage.assistant_loop import CircuitBreaker
from tg_triage.config import AssistantAppServerConfig
from tg_triage.router_transport import RouterError
from tests import test_assistant_decide_turn as decide_tests
from tests.test_assistant_integration import Clock

reply = decide_tests.reply


def gate_busy():
    error = RouterError("transient")
    error.gate_busy = True
    return error


class Binder:
    """Stands in for `bind_decide_chat`: records each bind and each call, replays a script."""

    def __init__(self, *script):
        self.script = list(script)
        self.binds = []
        self.calls = []
        self.open = 0

    def __call__(self, socket_path, **options):
        self.binds.append((socket_path, options))
        return self._connection()

    @contextmanager
    def _connection(self):
        self.open += 1
        try:
            yield self.chat
        finally:
            self.open -= 1

    def chat(self, model, messages, **options):
        self.calls.append((model, messages, options))
        item = self.script.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


class Base(unittest.TestCase):
    job = decide_tests.AssistantDecideTurnTests.job
    rows = decide_tests.AssistantDecideTurnTests.rows

    def setUp(self):
        decide_tests.AssistantDecideTurnTests.setUp(self)
        self.clock = Clock()
        self.quota = AppServerQuota()

    def runtime(self, bind, *, hosted=False, consent=True, images=True, app=None, repro=False, **assistant):
        cfg = replace(self.settings, assistant=replace(
            self.settings.assistant, **({"app_server": app} if app is not None else {}), **assistant))
        cfg = replace(cfg, model=replace(cfg.model, cloud_consent=consent, cloud_image_consent=consent and images))
        if hosted:
            cfg = replace(cfg, model=replace(cfg.model, provider="deepseek", base_url="https://api.deepseek.com",
                                             name="hosted"))
        if repro:
            cfg = replace(cfg, code_repro=replace(cfg.code_repro, enabled=True))
        self.runtime_ = AssistantExtractor(cfg, self.store, self.pack, bind=bind, quota=self.quota,
                                           clock=self.clock, wall_clock=self.clock)
        self.addCleanup(self.runtime_.close)
        return self.runtime_

    def decide(self, runtime, job):
        """`decide`, with the job's turn deadline moved to the fake clock's present (a job outlives the clock)."""
        job["deadline"] = self.clock() + 180
        return runtime.decide(job)

    def attempt_failures(self, runtime, job):
        return runtime.attempts._batches[job["fingerprint"]].failures


class BindTests(Base):
    def test_one_bind_per_turn_with_the_configured_values_and_no_effort(self):
        binder = Binder(replace(reply(), content="broken"), reply())
        runtime = self.runtime(binder, repro=True)
        self.assertEqual(self.decide(runtime, self.job())[2], "done")
        self.assertEqual(len(binder.calls), 2)
        (path, options), = binder.binds
        host = runtime.config.code_repro.app_server
        self.assertEqual(path, host.socket)
        self.assertEqual(options, dict(
            workspace=host.workspace, model="app-model", link_timeout_s=120, max_images=4, upcoming=True,
            quota=self.quota, cancel=runtime._cancel, quota_clock=runtime.clock))
        self.assertNotIn("effort", options)
        self.assertEqual({call[0] for call in binder.calls}, {"app-model"})
        self.assertEqual(binder.open, 0)

    def test_upcoming_follows_the_code_repro_switch(self):
        binder = Binder(reply())
        self.runtime(binder).decide(self.job())
        self.assertFalse(binder.binds[0][1]["upcoming"])

    def test_every_turn_binds_its_own_connection_and_closes_it(self):
        binder = Binder(reply(), reply(43))
        runtime = self.runtime(binder)
        self.assertEqual(self.decide(runtime, self.job())[2], "done")
        self.assertEqual(self.decide(runtime, self.job(43))[2], "done")
        self.assertEqual(len(binder.binds), 2)
        self.assertEqual(binder.open, 0)

    def test_the_configured_link_budget_and_image_cap_reach_the_adapter(self):
        binder = Binder(reply())
        self.runtime(binder, app=AssistantAppServerConfig(model="other-model", link_timeout_s=90, max_images=2))
        self.runtime_.decide(self.job())
        _, options = binder.binds[0]
        self.assertEqual((options["model"], options["link_timeout_s"], options["max_images"]),
                         ("other-model", 90, 2))

    def test_an_invalid_bind_is_an_infrastructure_failure_not_a_crash(self):
        def refuse(*args, **options):
            raise RouterError("invalid_endpoint")

        runtime = self.runtime(refuse)
        job = self.job()
        self.assertEqual(self.decide(runtime, job), (None, 1, "infra"))
        self.assertEqual(self.attempt_failures(runtime, job), 0)
        self.assertEqual(self.rows()[0]["error_class"], "invalid_endpoint")


class ConsentTests(Base):
    def test_text_needs_cloud_consent(self):
        binder = Binder()
        runtime = self.runtime(binder, consent=False)
        job = self.job()
        self.assertEqual(self.decide(runtime, job), (None, 1, "infra"))
        self.assertEqual((binder.binds, binder.calls), ([], []))
        row, = self.rows()
        self.assertEqual((row["error_class"], row["provider"], row["final_state"]), ("cloud_consent", None, "HOLD"))
        self.assertEqual((runtime.attempts.status(job["fingerprint"]), self.attempt_failures(runtime, job)),
                         ("WAIT_INFRA", 0))
        self.assertFalse(self.quota.decide_waiting)  # no consent: nothing here waits on the App Server

    def test_an_image_needs_the_image_consent_too(self):
        binder = Binder()
        runtime = self.runtime(binder, images=False)
        self.assertEqual(self.decide(runtime, self.job(image=True)), (None, 1, "infra"))
        self.assertEqual((binder.binds, binder.calls), ([], []))
        self.assertEqual(self.rows()[0]["error_class"], "cloud_consent")
        self.assertFalse(self.quota.decide_waiting)

    def test_both_consents_send_the_pixels_with_the_first_turn(self):
        binder = Binder(reply())
        self.assertEqual(self.runtime(binder).decide(self.job(image=True))[2], "done")
        content = binder.calls[0][1][1]["content"]
        self.assertEqual([part["type"] for part in content if part["type"] == "image_url"], ["image_url"])

    def test_text_without_image_consent_still_goes(self):
        binder = Binder(reply())
        self.assertEqual(self.runtime(binder, images=False).decide(self.job())[2], "done")

    def test_images_that_do_not_all_fit_fail_before_any_call_and_spend_an_attempt(self):
        binder = Binder()
        runtime = self.runtime(binder, app=AssistantAppServerConfig(model="app-model", max_images=0))
        job = self.job(image=True)
        self.assertEqual(self.decide(runtime, job), (None, 1, "model_error"))
        self.assertEqual(binder.calls, [])
        self.assertEqual((runtime.attempts.status(job["fingerprint"]), self.attempt_failures(runtime, job)),
                         ("RETRY", 1))
        self.assertEqual(self.rows()[0]["error_class"], "too_large")
        self.assertFalse(self.quota.decide_waiting)
        self.assertEqual(runtime.breakers["app_server"].state, "closed")

    def test_deepseek_is_the_fallback_for_text_only(self):
        binder = Binder(RouterError("auth"), RouterError("transient"))
        runtime = self.runtime(binder, hosted=True)
        with patch("tg_triage.assistant_extractor.read_key", return_value="test"), \
             patch("tg_triage.router_transport.deepseek_chat", return_value=reply()) as hosted:
            self.assertEqual(self.decide(runtime, self.job())[2], "done")
            self.assertEqual(self.decide(runtime, self.job(43, image=True))[2], "infra")
        self.assertEqual(hosted.call_count, 1)  # the image case never reaches DeepSeek


class FlashVisionTests(Base):
    def flash(self, binder, **options):
        runtime = self.runtime(binder, hosted=True, flash_vision=True, **options)
        runtime.config = replace(runtime.config, model=replace(runtime.config.model, name="deepseek-flash"))
        self.enterContext(patch("tg_triage.assistant_extractor.read_key", return_value="synthetic"))
        self.send = self.enterContext(patch("tg_triage.router_transport.deepseek_chat", return_value=reply()))
        return runtime

    def test_quota_fallback_sends_flash_the_complete_image(self):
        runtime = self.flash(Binder(RouterError("rate_limited")))
        self.assertEqual(self.decide(runtime, self.job(image=True))[2], "done")
        self.assertEqual(self.send.call_count, 1)
        model, messages = self.send.call_args.args[2:4]
        self.assertEqual(model, "deepseek-flash")
        urls = [p["image_url"]["url"] for p in messages[1]["content"] if p["type"] == "image_url"]
        self.assertEqual(len(urls), 1)
        self.assertTrue(urls[0].startswith("data:image/png;base64,"))
        self.assertEqual(self.rows()[0]["provider"], "deepseek")

    def test_no_flash_vision_for_local_daily_cap(self):
        runtime = self.flash(Binder(reply()), app=AssistantAppServerConfig(model="app-model", daily_cap=1))
        self.assertEqual(self.decide(runtime, self.job())[2], "done")
        self.assertEqual(self.decide(runtime, self.job(43, image=True))[2], "infra")
        self.send.assert_not_called()
        self.clock.advance(30)
        self.assertFalse(runtime.waiting(self.job(43, image=True)["sources"], admit=False)[1])

    def test_quota_cooling_bypasses_app_and_maintains_consent(self):
        self.quota.note_limited(self.clock())
        binder = Binder()
        runtime = self.flash(binder)
        self.assertEqual(self.decide(runtime, self.job(image=True))[2], "done")
        self.assertEqual(binder.calls, [])
        self.assertEqual(self.send.call_count, 1)
        self.assertFalse(self.quota.decide_waiting)

    def test_no_vision_on_transient_or_missing_consent(self):
        runtime = self.flash(Binder(RouterError("transient")))
        self.assertEqual(self.decide(runtime, self.job(image=True))[2], "infra")
        self.quota.note_limited(self.clock())
        runtime.config = replace(runtime.config, model=replace(runtime.config.model, cloud_image_consent=False))
        self.assertEqual(self.decide(runtime, self.job(43, image=True))[2], "infra")
        self.send.assert_not_called()

    def test_missing_image_cannot_become_text(self):
        runtime = self.flash(Binder())
        self.quota.note_limited(self.clock())
        job = self.job(image=True)
        job["data"]["images"].clear()
        self.assertEqual(self.decide(runtime, job)[2], "infra")
        self.send.assert_not_called()

    def test_turn_off_text_does_not_enable_images(self):
        runtime = self.flash(Binder())
        self.quota.note_limited(self.clock())
        with patch("tg_triage.workflow_models.active_limits", return_value=dict(primary=None, fallback=None)):
            self.assertEqual(self.decide(runtime, self.job())[2], "infra")
            self.assertEqual(self.decide(runtime, self.job(43, image=True))[2], "infra")
        self.send.assert_not_called()


class BreakerAndQuotaTests(Base):
    def one_failure_opens(self, runtime):
        runtime.breakers["app_server"] = CircuitBreaker("app_server", clock=self.clock, threshold=1)
        return runtime.breakers["app_server"]

    def test_gate_busy_is_infrastructure_and_never_counted_by_the_breaker(self):
        runtime = self.runtime(Binder(gate_busy()))
        breaker = self.one_failure_opens(runtime)
        job = self.job()
        self.assertEqual(self.decide(runtime, job), (None, 1, "infra"))
        self.assertEqual(breaker.state, "closed")
        self.assertEqual(self.attempt_failures(runtime, job), 0)
        self.assertTrue(self.quota.decide_waiting)

    def test_a_plain_transient_failure_does_count(self):
        runtime = self.runtime(Binder(RouterError("transient")))
        breaker = self.one_failure_opens(runtime)
        self.assertEqual(self.decide(runtime, self.job()), (None, 1, "infra"))
        self.assertEqual(breaker.state, "open")

    def test_unsupported_opens_the_breaker_for_an_hour_and_is_not_a_schema_error(self):
        runtime = self.runtime(Binder(RouterError("unsupported")))
        job = self.job()
        self.assertEqual(self.decide(runtime, job), (None, 1, "infra"))
        self.assertEqual(self.rows()[0]["error_class"], "unsupported")
        self.assertEqual(self.attempt_failures(runtime, job), 0)
        breaker = runtime.breakers["app_server"]
        self.assertEqual(breaker.state, "open")
        self.clock.advance(3599)
        self.assertEqual(breaker.state, "open")
        self.clock.advance(1)
        self.assertEqual(breaker.state, "half_open")

    def test_a_server_rate_limit_opens_the_breaker_at_once_for_900_seconds(self):
        runtime = self.runtime(Binder(RouterError("rate_limited")))
        self.assertEqual(self.decide(runtime, self.job()), (None, 1, "infra"))
        breaker = runtime.breakers["app_server"]
        self.assertEqual(breaker.state, "open")
        self.clock.advance(899)
        self.assertEqual(breaker.state, "open")
        self.clock.advance(1)
        self.assertEqual(breaker.state, "half_open")

    def test_the_real_adapter_notes_a_server_rate_limit_in_the_shared_quota(self):
        class Client:
            def answer(self, request, schema, **options):
                raise RouterError("rate_limited")

        @contextmanager
        def connect(path, cancel, budget, *, not_after=None):
            yield Client(), time.monotonic() + budget

        runtime = self.runtime(lambda *args, **options: bind_decide_chat(*args, connect=connect, **options))
        job = self.job()
        self.assertEqual(self.decide(runtime, job), (None, 1, "infra"))
        now = runtime.clock()
        self.assertTrue(self.quota.blocked(now))
        self.assertEqual(self.quota.remaining(now), COOLDOWN_S)
        self.assertEqual(self.attempt_failures(runtime, job), 0)

    def test_a_refusal_by_the_shared_quota_is_not_noted_again_nor_counted_by_the_breaker(self):
        self.quota.note_limited(self.clock())
        self.clock.advance(100)
        binder = Binder()
        runtime = self.runtime(binder)
        self.assertEqual(self.decide(runtime, self.job()), (None, 1, "infra"))
        self.assertEqual(binder.binds, [])  # the link is not even tried while the quota cools down
        self.assertEqual(self.quota.remaining(self.clock()), COOLDOWN_S - 100)
        self.assertEqual(runtime.breakers["app_server"].state, "closed")

    def test_a_quota_blocked_error_from_the_adapter_does_not_open_the_breaker(self):
        refused = RouterError("rate_limited")
        refused.quota_blocked = True
        runtime = self.runtime(Binder(refused))
        breaker = self.one_failure_opens(runtime)
        self.assertEqual(self.decide(runtime, self.job()), (None, 1, "infra"))
        self.assertEqual(breaker.state, "closed")

    def test_text_falls_to_deepseek_while_the_quota_cools_down_and_does_not_wait(self):
        self.quota.note_limited(self.clock())
        runtime = self.runtime(Binder(), hosted=True)
        with patch("tg_triage.assistant_extractor.read_key", return_value="test"), \
             patch("tg_triage.router_transport.deepseek_chat", return_value=reply()):
            self.assertEqual(self.decide(runtime, self.job())[2], "done")
        self.assertFalse(self.quota.decide_waiting)  # DeepSeek answered: no priority to hold
        self.assertEqual(self.rows()[0]["provider"], "deepseek")


class DailyCapTests(Base):
    app = AssistantAppServerConfig(model="app-model", daily_cap=1)

    def test_the_cap_counts_app_server_calls_and_is_neither_a_breaker_failure_nor_a_quota_event(self):
        binder = Binder(reply())
        runtime = self.runtime(binder, app=self.app)
        self.assertEqual(self.decide(runtime, self.job())[2], "done")
        job = self.job(43)
        self.assertEqual(self.decide(runtime, job), (None, 2, "infra"))
        self.assertEqual(len(binder.calls), 1)
        self.assertEqual(self.rows()[1]["error_class"], "daily_cap")
        self.assertEqual(runtime.breakers["app_server"].state, "closed")
        self.assertFalse(self.quota.blocked(runtime.clock()))
        self.assertFalse(self.quota.decide_waiting)  # a local limit does not hold Code Repro back

    def test_deepseek_keeps_serving_text_while_the_app_server_cap_is_spent(self):
        binder = Binder(reply())
        runtime = self.runtime(binder, app=self.app, hosted=True)
        with patch("tg_triage.assistant_extractor.read_key", return_value="test"), \
             patch("tg_triage.router_transport.deepseek_chat", side_effect=[reply(43), reply(44)]) as hosted:
            self.assertEqual(self.decide(runtime, self.job())[2], "done")
            self.assertEqual(self.decide(runtime, self.job(43))[2], "done")
            self.assertEqual(self.decide(runtime, self.job(44))[2], "done")
        self.assertEqual((len(binder.calls), hosted.call_count), (1, 2))  # DeepSeek calls are not App Server calls
        self.assertEqual([row["provider"] for row in self.rows()], ["app_server", "deepseek", "deepseek"])

    def test_the_cap_resets_with_the_local_day(self):
        binder = Binder(reply(), reply(43))
        runtime = self.runtime(binder, app=self.app)
        self.assertEqual(self.decide(runtime, self.job())[2], "done")
        self.assertEqual(self.decide(runtime, self.job(43))[2], "infra")
        self.clock.advance(61201)  # local midnight (UTC+7) is 61200 s after the clock's zero
        self.assertEqual(self.decide(runtime, self.job(43))[2], "done")


class IncidentTests(Base):
    """08/12/2026: every attempt on the router failed (a usage limit, then a missing provider booked as
    `schema`), three attempts were spent and the message was escalated. Now none of it spends an attempt."""

    def test_infrastructure_waits_24_hours_without_spending_an_attempt_then_escalates(self):
        binder = Binder(RouterError("rate_limited"), RouterError("unsupported"), RouterError("rate_limited"))
        runtime = self.runtime(binder)
        job = self.job(image=True)  # an image case has no DeepSeek fallback
        fp = job["fingerprint"]
        seen = []
        for step in range(3):
            self.clock.advance(7201)  # past every breaker cooldown, so each pass really tries the link
            result = self.decide(runtime, job)
            seen.append((result[2], runtime.attempts.status(fp), self.attempt_failures(runtime, job)))
        self.assertEqual(seen, [("infra", "WAIT_INFRA", 0)] * 3)
        self.assertEqual(len(binder.calls), 3)
        self.assertEqual([row["error_class"] for row in self.rows()],
                         ["rate_limited", "unsupported", "rate_limited"])
        self.assertTrue(all(row["final_state"] == "HOLD" for row in self.rows()))
        self.clock.advance(86400)
        self.assertEqual(runtime.attempts.status(fp), "ESCALATED")

    def test_a_model_failure_after_repair_still_spends_attempts(self):
        binder = Binder(*[replace(reply(), content="broken")] * 6)
        runtime = self.runtime(binder)
        job = self.job()
        for advance in (0, 120, 600):
            self.clock.advance(advance)
            job["deadline"] = self.clock() + 180
            self.assertEqual(self.decide(runtime, job)[2], "model_error")
        self.assertEqual(runtime.attempts.status(job["fingerprint"]), "ESCALATED")
        self.assertEqual(self.attempt_failures(runtime, job), 3)
        self.assertFalse(self.quota.decide_waiting)


class PriorityTests(Base):
    """Q2: a message that waits on the App Server keeps classification's priority on the shared quota."""

    def wait_on_quota(self, *, hosted=False, binder=None):
        self.quota.note_limited(self.clock())
        runtime = self.runtime(binder or Binder(reply()), hosted=hosted)
        job = self.job()
        self.assertEqual(self.decide(runtime, job), (None, 1, "infra"))
        return runtime, job

    def test_sweep_peek_avoids_empty_retry_runs_until_quota_recovers(self):
        runtime, job = self.wait_on_quota()
        for _ in range(12):
            self.clock.advance(30)
            self.assertEqual(runtime.waiting(job["sources"], admit=False), ("WAIT_INFRA", False))
        self.assertTrue(self.quota.decide_waiting)
        self.assertEqual(len(self.rows()), 1)
        self.clock.advance(COOLDOWN_S)
        self.assertEqual(runtime.waiting(job["sources"], admit=False), ("WAIT_INFRA", True))
        self.assertEqual(self.decide(runtime, job)[2], "done")
        self.assertFalse(self.quota.decide_waiting)

    def test_the_waiting_flag_survives_the_end_of_the_cooldown(self):
        runtime, job = self.wait_on_quota()
        self.assertTrue(self.quota.decide_waiting)
        self.assertFalse(self.quota.repro_may_start(self.clock()))
        self.clock.advance(COOLDOWN_S + 1)
        self.assertFalse(self.quota.blocked(self.clock()))
        runtime.prune_pending()
        self.assertTrue(self.quota.decide_waiting)
        self.assertFalse(self.quota.repro_may_start(self.clock()))  # classification runs first

    def test_the_flag_clears_when_the_message_completes(self):
        runtime, job = self.wait_on_quota()
        self.clock.advance(COOLDOWN_S + 1)
        self.assertEqual(self.decide(runtime, job)[2], "done")
        self.assertFalse(self.quota.decide_waiting)
        self.assertTrue(self.quota.repro_may_start(self.clock()))

    def test_the_flag_clears_after_24_hours_even_if_nobody_looks_at_the_message(self):
        runtime, job = self.wait_on_quota()
        self.clock.advance(86400 - 1)
        runtime.prune_pending()
        self.assertTrue(self.quota.decide_waiting)
        self.clock.advance(1)
        runtime.prune_pending()
        self.assertEqual(runtime.attempts.status(job["fingerprint"]), "ESCALATED")
        self.assertFalse(self.quota.decide_waiting)
        self.assertTrue(self.quota.repro_may_start(self.clock()))

    def test_the_flag_clears_when_the_message_is_no_longer_eligible(self):
        runtime, job = self.wait_on_quota()
        runtime.config = replace(runtime.config, model=replace(runtime.config.model, cloud_consent=False,
                                                               cloud_image_consent=False))
        runtime.prune_pending()
        self.assertFalse(self.quota.decide_waiting)

    def test_the_flag_clears_on_shutdown(self):
        runtime, job = self.wait_on_quota()
        runtime.close()
        self.assertFalse(self.quota.decide_waiting)

    def test_a_message_that_failed_for_a_model_reason_does_not_hold_it(self):
        runtime = self.runtime(Binder(*[replace(reply(), content="broken")] * 2))
        self.decide(runtime, self.job())
        self.assertFalse(self.quota.decide_waiting)

    def test_several_waiting_messages_hold_one_flag_until_the_last_is_gone(self):
        self.quota.note_limited(self.clock())
        runtime = self.runtime(Binder(reply(), reply(43)))
        first, second = self.job(), self.job(43)
        self.decide(runtime, first)
        self.decide(runtime, second)
        self.assertEqual(len(runtime._app_waiting), 2)
        self.clock.advance(COOLDOWN_S + 1)
        self.assertEqual(self.decide(runtime, first)[2], "done")
        self.assertTrue(self.quota.decide_waiting)
        self.clock.advance(30)
        self.assertEqual(self.decide(runtime, second)[2], "done")
        self.assertFalse(self.quota.decide_waiting)


class VariantTests(Base):
    """Propose, shadow and topic_ref turns use the App Server with an explicit model, else only DeepSeek: never a router."""

    def test_the_propose_variant_uses_the_app_server_only_with_an_explicit_model(self):
        binder = Binder()
        runtime = self.runtime(binder, authority="propose", mode="shadow")
        source = self.job()["sources"][0]
        self.assertEqual(runtime._eligible([source]), ("app_server",))
        bare = self.runtime(binder, authority="propose", mode="shadow", app=AssistantAppServerConfig(model=""))
        self.assertEqual(bare._eligible([source]), ())
        self.assertEqual(binder.binds, [])

    def test_the_shadow_queue_waits_without_deepseek_consent_and_never_binds(self):
        binder = Binder()
        runtime = self.runtime(binder, authority="propose", mode="shadow", consent=False)
        runtime._drain_one()
        self.assertTrue(runtime._outage)
        self.assertEqual(binder.binds, [])

    def test_the_retired_router_names_are_gone_from_the_link_set(self):
        runtime = self.runtime(Binder())
        self.assertEqual(tuple(runtime.breakers), ("app_server", "deepseek"))


if __name__ == "__main__":
    unittest.main()


class LegacyHistoryTests(unittest.TestCase):
    """Rows written before the move (links named gemini/gpt, provider 9router) keep reading and displaying."""

    def test_old_link_names_and_providers_still_read_in_admin_steps(self):
        import sqlite3

        from tg_triage import admin, classification_log

        db = sqlite3.connect(":memory:")
        db.row_factory = sqlite3.Row
        classification_log.init_store(db)
        db.execute("""INSERT INTO classification_runs (created_at, turn_key, phase, batch_fingerprint, chat_id,
            message_ids, id_space, rules_fingerprint, provider, model, final_state)
            VALUES (1, 'k', 'assistant_live', 'f', 1, '[1]', 'message', 'r', '9router', 'cx/gpt-6.1-sol', 'HOLD')""")
        for seq, link, model in ((1, "gemini", "ag/gemini-3.8-flash-medium"), (2, "gpt", "cx/gpt-6.1-sol")):
            db.execute("INSERT INTO classification_model_calls (run_id, seq, link, model, started_at) VALUES (1, ?, ?, ?, 1)",
                       (seq, link, model))
        models, tools = admin._step_rows(db, 1)
        steps = admin._steps(models, tools)
        self.assertEqual([(step["link"], step["model"]) for step in steps],
                         [("gemini", "ag/gemini-3.8-flash-medium"), ("gpt", "cx/gpt-6.1-sol")])
        self.assertEqual(db.execute("SELECT provider FROM classification_runs").fetchone()[0], "9router")

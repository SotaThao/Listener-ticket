"""Finding 2 (GATE 0b round 1): the consent and completeness of a case's images follow where the case came
from (the sources that carry an image), not how many pixels happened to be prepared.

Fake relay and fake chats only; nothing leaves the machine.
"""
import json
import unittest
from unittest.mock import patch

from tg_triage.assistant_contract import GuardContext
from tg_triage.assistant_extractor import batch_fingerprint
from tg_triage.config import AssistantAppServerConfig
from tests import test_assistant_app_server_modes as modes
from tests import test_assistant_app_server_wiring as wiring
from tests.helpers import PNG, message
from tests.test_assistant_integration import Provider

reply = wiring.reply
Binder = wiring.Binder


class Admission(modes.Relay):
    def decide_job(self, ids, received):
        """A decide job whose sources all carry an image, of which only `received` were prepared."""
        sources = [message(i, text=f"Batch {i}", has_image=True) for i in ids]
        paths = {}
        for i in received:
            path = self.path.with_name(f"{i}.png")
            path.write_bytes(PNG)
            paths[i] = path
        bodies = []
        modes.partition_and_extract(Provider(), self.snapshot, sources, images=paths, body_out=bodies)
        packet = json.loads(bodies[0]["messages"][1]["content"])
        chat_id = sources[0].chat_id
        return dict(
            sources=tuple(sources), snapshot=self.snapshot,
            data=dict(packet, images=paths, documents=[], read_context=(message(min(ids) - 1),)),
            fingerprint=batch_fingerprint(sources), id_space="message", topic_id=f"topic:{ids[0]}",
            chat_id=chat_id,
            guard_ctx=GuardContext(frozenset(ids), chat_id, self.settings.gh_repo, {}, {},
                                   frozenset({"R7", "R6"}), lambda rule: f"{rule} text", frozenset(),
                                   seen_image_ids=frozenset(paths)),
            code_precheck=dict(handled_by_code=False, checks=[], decided_rule=None, rule_text=None,
                               handoff="assistant", reason="x"),
            log_thread_id=None, deadline=self.clock() + 180)

    def answer(self, ids):
        return reply(ids[0], message_ids=list(ids))

    def nothing_leaves(self, runtime, job, binder, *, klass):
        with patch("tg_triage.assistant_extractor.read_key", return_value="test"), \
             patch("tg_triage.router_transport.deepseek_chat", side_effect=AssertionError("image case to text")):
            result = self.decide(runtime, job)
        self.assertEqual((binder.binds, binder.calls), ([], []))
        self.assertEqual(self.usage_rows(), [])
        return result

    def usage_rows(self):
        with self.store._lock:
            return list(self.store.connection.execute("SELECT * FROM model_usage"))


class ConsentFollowsTheSourcesTests(Admission):
    def test_text_consent_alone_never_sends_the_caption_of_a_case_whose_image_was_lost(self):
        binder = Binder()
        runtime = self.runtime(binder, images=False, hosted=True)  # text consent only
        job = self.decide_job([42], received=[])  # the download failed: no pixels at all
        self.assertEqual(self.nothing_leaves(runtime, job, binder, klass=None), (None, 1, "infra"))
        self.assertEqual(self.rows()[0]["error_class"], "cloud_consent")
        self.assertEqual(self.attempt_failures(runtime, job), 0)
        self.assertEqual(runtime.attempts.status(job["fingerprint"]), "WAIT_INFRA")
        self.assertFalse(self.quota.decide_waiting)

    def test_with_image_consent_a_case_that_lost_every_image_waits_and_is_not_sent_as_text(self):
        binder = Binder()
        runtime = self.runtime(binder, hosted=True)
        job = self.decide_job([42], received=[])
        self.assertEqual(self.nothing_leaves(runtime, job, binder, klass=None), (None, 1, "infra"))
        self.assertEqual(self.rows()[0]["error_class"], "image_unavailable")
        self.assertEqual((self.attempt_failures(runtime, job), runtime.attempts.status(job["fingerprint"])),
                         (0, "WAIT_INFRA"))
        self.assertFalse(self.quota.decide_waiting)  # a missing image is not the shared quota's wait

    def test_one_of_two_images_missing_is_not_sent_with_the_other(self):
        binder = Binder()
        runtime = self.runtime(binder, hosted=True)
        job = self.decide_job([42, 43], received=[42])
        self.assertEqual(self.nothing_leaves(runtime, job, binder, klass=None), (None, 1, "infra"))
        self.assertEqual(self.rows()[0]["error_class"], "image_unavailable")
        self.assertEqual(self.attempt_failures(runtime, job), 0)

    def test_all_images_prepared_go_whole_at_the_boundary(self):
        binder = Binder(reply(42, message_ids=[42, 43]))
        runtime = self.runtime(binder, app=AssistantAppServerConfig(model="app-model", max_images=2))
        job = self.decide_job([42, 43], received=[42, 43])
        self.assertEqual(self.decide(runtime, job)[2], "done")
        content = binder.calls[0][1][1]["content"]
        self.assertEqual(sum(part["type"] == "image_url" for part in content), 2)

    def test_more_images_than_the_cap_use_the_existing_over_limit_rule_not_a_partial_send(self):
        binder = Binder()
        runtime = self.runtime(binder, app=AssistantAppServerConfig(model="app-model", max_images=2))
        job = self.decide_job([42, 43, 44], received=[42, 43])  # one lost to the cap
        self.assertEqual(self.decide(runtime, job), (None, 1, "model_error"))
        self.assertEqual((binder.binds, binder.calls), ([], []))
        self.assertEqual(self.rows()[0]["error_class"], "too_large")
        self.assertEqual(self.attempt_failures(runtime, job), 1)
        self.assertFalse(self.quota.decide_waiting)

    def test_more_images_than_the_vision_budget_are_over_limit_too(self):
        binder = Binder()
        runtime = self.runtime(binder)
        ids = [42, 43, 44, 45, 46, 47]
        job = self.decide_job(ids, received=ids[:5])
        self.assertEqual(self.decide(runtime, job)[2], "model_error")
        self.assertEqual((binder.binds, binder.calls), ([], []))
        self.assertEqual(self.rows()[0]["error_class"], "too_large")

    def test_a_text_case_is_not_affected(self):
        binder = Binder(reply())
        runtime = self.runtime(binder, images=False)
        self.assertEqual(self.decide(runtime, self.job())[2], "done")


class GroupedFactsAndTopicRefTests(Admission):
    def facts_job(self, ids, received, *, topic=False):
        sources = [message(i, text="POS kẹt giấy", has_image=True) for i in ids]
        paths = {}
        for i in received:
            path = self.path.with_name(f"f{i}.png")
            path.write_bytes(PNG)
            paths[i] = path
        bodies = []
        modes.partition_and_extract(Provider(), self.snapshot, sources, images=paths, body_out=bodies)
        job = dict(provider=Provider(), snapshot=self.snapshot, sources=sources, body=bodies[0],
                   parse=lambda raw: modes.parse_grouped_facts(raw, self.snapshot, list(ids)),
                   data=dict(images=paths, documents=[], read_context=()), deadline=self.clock() + 180)
        if topic:
            chat_id = sources[0].chat_id
            job.update(id_space="topic_ref", topic_id=f"{chat_id}:900",
                       source_keys=tuple((i, chat_id, 900 + n) for n, i in enumerate(ids)))
        return job

    def runtime(self, bind, **options):
        options.setdefault("authority", "propose")
        options.setdefault("mode", "live")
        return super().runtime(bind, **options)

    def test_grouped_facts_follow_the_same_rule(self):
        for label, kwargs, received in (("text consent only", dict(images=False), [1]),
                                        ("lost image", {}, []), ("one of two lost", {}, [1])):
            with self.subTest(label):
                self.setUp()
                binder = Binder()
                runtime = self.runtime(binder, hosted=True, **kwargs)
                with patch("tg_triage.assistant_extractor.read_key", return_value="test"), \
                     patch("tg_triage.thinking_transport.complete", side_effect=AssertionError("image to text")):
                    job = self.facts_job([1, 2], received) if label == "one of two lost" else \
                        self.facts_job([1], received)
                    job["deadline"] = self.clock() + 180
                    result = runtime.run(job)
                self.assertTrue(result.infra)
                self.assertNotEqual(result.outcome, "ok")
                self.assertEqual((binder.binds, binder.calls), ([], []))

    def test_topic_ref_images_are_matched_in_the_ref_id_space(self):
        # The refs are small numbers (1, 2) that are nobody's message id; the pixels are keyed by them.
        binder = self.relay(modes.step(json.dumps(modes.proposal((1,)))))
        runtime = self.runtime(binder)
        job = self.facts_job([1], [1], topic=True)
        result = runtime.run(job)
        self.assertEqual((result.outcome, result.link), ("ok", "app_server"))
        sent = self.servers[0].sent("turn/start")[0]["input"]
        self.assertEqual([part["type"] for part in sent], ["text", "image"])
        # The same case with its ref image lost is held, even if a plain message id 1 had pixels elsewhere.
        fake = Binder()
        lost = self.runtime(fake)
        held = lost.run(self.facts_job([1], [], topic=True))
        self.assertTrue(held.infra)
        self.assertEqual(held.error_class, "image_unavailable")
        self.assertEqual((fake.binds, fake.calls), ([], []))


if __name__ == "__main__":
    unittest.main()

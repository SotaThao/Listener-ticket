"""Microbig-only model preferences, receipts and authenticated Admin HTTP controls."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from tg_triage import microbig_models as models
from tests.delivery_support import agent_answer
from tests import test_agent_execution as execution, test_agent_reports as reports, test_admin_service as service

worker = reports.worker
PATH = "/api/agent-reports/models"
OPTIONS = {"gpt-6.3-astra": ["low", "high"], "gpt-6.2-sol": ["medium"]}
PAIR = dict(analysis=dict(model="gpt-6.2-sol", effort="medium"),
            execution=dict(model="gpt-6.3-astra", effort="low"))
SPARES = dict(analysis_fallback=None, execution_fallback=None)
OTHER = dict(model="kia:n", effort="high")
STAGES = "/api/agent-reports/stages"


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.cache = self.directory / "models_cache.json"
        self.target = self.directory / "catalog.json"
        self.enterContext(patch.object(models, "CATALOG", self.target))
        self.enterContext(patch.object(models, "VENDORS", self.directory / "vendors"))
        self.enterContext(patch.object(models, "active_home", return_value=self.directory))
        if os.name == "posix":
            self.enterContext(patch("pwd.getpwnam", return_value=type("User", (), {"pw_uid":os.getuid()})))

    def test_only_visible_supported_ids_and_efforts(self):
        def row(slug, visibility="list", levels=("low", "high", "xhigh")):
            return dict(slug=slug, visibility=visibility, instructions="private",
                        supported_reasoning_levels=[dict(effort=v) for v in levels])
        rows = [row("gpt-6.3-astra"), row("gpt-6.2-sol", levels=["medium"]), row("hidden", "hide"),
                row("bogus\n"), row("other", levels=["max"])]
        self.cache.write_text(json.dumps(dict(models=rows, account="private")))
        models.export_catalog()
        options, version = models.catalog()
        self.assertEqual(options, OPTIONS)
        self.assertEqual(len(version), 64)
        self.assertNotIn("private", self.target.read_text())
        with patch.object(models.time, "time", return_value=time.time()+245):
            self.assertEqual(models.catalog(), ({}, ""))
        self.target.write_text("broken")
        self.assertEqual(models.catalog(), ({}, ""))

    def test_switch_to_uncached_account_invalidates_old_catalog(self):
        self.cache.write_text(json.dumps(dict(models=[dict(slug="ok", visibility="list",
                              supported_reasoning_levels=[dict(effort="medium")])])))
        models.export_catalog()
        self.assertIn("ok", models.catalog()[0])
        models.active_home.return_value = self.directory / "uncached"
        with self.assertRaises(FileNotFoundError):
            models.export_catalog()
        self.assertEqual(models.catalog(), ({}, ""))
        self.assertFalse(self.target.exists())

    def test_profile_change_during_read(self):
        self.cache.write_text(json.dumps(dict(models=[dict(slug="ok", visibility="list",
                              supported_reasoning_levels=[dict(effort="medium")])])))
        models.active_home.side_effect = [self.directory, self.directory / "other"]
        with self.assertRaises(ValueError):
            models.export_catalog()
        self.assertFalse(self.target.exists())

    def vendor(self, name, text):
        folder = self.directory / "vendors" / name
        folder.mkdir(parents=True)
        (folder / "vendor.json").write_text(text if type(text) is str else json.dumps(text))

    def test_other_vendors_follow_codex(self):
        levels = [dict(effort="high")]
        self.cache.write_text(json.dumps(dict(models=[
            dict(slug=slug, visibility="list", supported_reasoning_levels=levels) for slug in ("gpt-6.3-astra", "claude:fake")])))
        self.vendor("claude", dict(models={"claude-opus-5-6": ["high", "max", "low"], "none": ["max"], "a b": ["low"], "none-2": 7}))
        self.vendor("qwen", dict(models={"qwen4-coder": ["medium"]}, command=["private"]))
        for name, text in (("broken", "{"), ("list", []), ("flat", dict(models=["x"])), (".new", dict(models={"x": ["low"]})),
                           ("codex", dict(models={"x": ["low"]})), ("Upper", dict(models={"x": ["low"]}))):
            self.vendor(name, text)
        models.export_catalog()
        # A vendor with one unreadable line is left out as a whole, the others stay.
        self.assertEqual(models.catalog()[0], {"gpt-6.3-astra": ["high"], "qwen:qwen4-coder": ["medium"]})
        (self.directory / "vendors/claude/vendor.json").write_text(
            json.dumps(dict(models={"claude-opus-5-6": ["high", "max", "low"], "none": ["max"], "a b": ["low"]})))
        before = models.catalog()[1]
        models.export_catalog()
        options, version = models.catalog()
        self.assertEqual(list(options.items()), [("gpt-6.3-astra", ["high"]), ("claude:claude-opus-5-6", ["low", "high"]), ("qwen:qwen4-coder", ["medium"])])
        self.assertNotEqual(version, before)
        self.assertNotIn("private", self.target.read_text())
        pair = dict(analysis=dict(model="claude:claude-opus-5-6", effort="high"), execution=dict(model="gpt-6.3-astra", effort="high"))
        self.assertEqual(models.validate(pair, options), pair)

    def test_other_vendors_do_not_wait_for_codex(self):
        self.vendor("claude", dict(models={"claude-opus-5-6": ["low"]}))
        models.export_catalog()
        self.assertEqual(models.catalog()[0], {"claude:claude-opus-5-6": ["low"]})

    def test_a_router_brings_hundreds_of_models(self):
        self.cache.write_text(json.dumps(dict(models=[dict(slug="gpt-6.3-astra", visibility="list", supported_reasoning_levels=[dict(effort="high")])])))
        many = {f"maker-{n}/model-{n}:free": ["low", "high"] for n in range(400)}
        self.vendor("openrouter", dict(models={"~google/gemini-latest": [], "x-ai/grok@4": ["high"], "a/../b c": ["low"], **many}))
        models.export_catalog()
        options, _ = models.catalog()
        # No efforts of its own: Admin shows one, the CLI is not given any.
        self.assertEqual(options["openrouter:~google/gemini-latest"], ["medium"])
        self.assertEqual(options["openrouter:x-ai/grok@4"], ["high"])
        self.assertEqual(len(options), 403)
        choice = dict(model="openrouter:maker-7/model-7:free", effort="low")
        pair = dict(analysis=choice, execution=dict(model="gpt-6.3-astra", effort="high"))
        self.assertEqual(models.validate(pair, options), pair)
        for bad in ("maker-7/model-7", "Openrouter:x", "openrouter:", "openrouter:a b", "openrouter:" + "x" * 91, "openrouter:x\n"):
            with self.subTest(bad), self.assertRaises(ValueError):
                models.validate(dict(pair, analysis=dict(model=bad, effort="low")))
        # Too many vendors never hide the models of Codex.
        with patch.object(models, "MOST", 5):
            models.export_catalog()
            self.assertEqual(list(models.catalog()[0])[0], "gpt-6.3-astra")
            self.assertEqual(len(models.catalog()[0]), 5)


class ModelTests(unittest.TestCase):
    def setUp(self):
        app = execution.DecisionTests("run")
        app.setUp()
        self.addCleanup(app.doCleanups)
        self.app = app
        self.root = app.root
        self.catalog = self.enterContext(patch.object(models, "catalog", return_value=(OPTIONS, "c"*64)))
        self.view = self.get()
        self.file = self.root / "decisions" / models.SETTINGS

    def get(self):
        status, _, body = self.app.http.request(PATH, cookie=self.app.cookie)
        self.assertEqual(status, 200)
        return json.loads(body)

    def submit(self, action="save", pair=PAIR, view=None, extra=None, **kwargs):
        data = view or self.view
        if action == "save" and type(pair) is dict:
            pair = {**SPARES, **pair}
        body = dict(action=action, selected=pair, catalog=data["catalog"],
                    revision=data["revision"], confirm_password=service.PASSWORD)
        body.update(extra or {})
        return self.app.post(body=body, path=PATH, **kwargs)

    def test_auth_scope_and_input(self):
        self.assertEqual(self.app.http.request(PATH)[0], 401)
        self.assertEqual(self.submit(cookie=""), 401)
        self.assertEqual(self.submit(headers={}), 403)
        self.assertEqual(self.submit(extra=dict(confirm_password="wrong")),401)
        self.assertEqual(self.submit(extra=dict(repo="Nexora")),400)
        self.assertEqual(self.submit("approve"),400)
        self.assertEqual(self.submit("restore"),409)
        self.assertEqual(self.submit(pair=dict(PAIR, execution=dict(model="x", effort="low"))),400)
        self.assertEqual(self.submit(pair=dict(PAIR, execution=dict(model="gpt-6.3-astra", effort="max"))),400)
        self.assertEqual(self.submit(pair=dict(PAIR, analysis=dict(model="gpt-6.2-sol", effort="high"))),400)
        self.assertEqual(self.submit(pair=dict(PAIR, extra="ignored")),400)
        self.assertEqual(self.submit(pair=[]),400)
        worker.save(self.root / "start.json", dict(reports.BASE, generation="other"))
        self.assertEqual(self.get(), {"configured":False})
        self.assertEqual(self.submit(),409)
        self.assertFalse(self.file.exists())
        self.assertEqual(self.app.runner.jobs(), [])

    def test_rotation_and_racing_tabs(self):
        self.assertEqual(self.view["selected"], models.defaults())
        self.assertEqual(self.view["csrf_token"], self.app.item["csrf_token"])
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda _: self.submit(), range(2)))
        self.assertEqual(sorted(results), [200,409])
        saved = self.get()
        self.assertEqual(saved["selected"], {**PAIR, **SPARES})
        self.assertEqual(saved["previous"], models.defaults())
        self.assertEqual((self.view["shared"], saved["shared"]), (False, True))
        self.assertNotIn(service.PASSWORD, self.file.read_text())
        self.assertNotIn(self.view["csrf_token"], self.file.read_text())
        self.assertEqual(self.submit("restore", models.defaults(), saved),200)
        self.assertEqual(self.get()["selected"], models.defaults())
        self.assertEqual(self.submit(),409)
        self.assertEqual(self.app.runner.jobs(), [])

    def test_missing_catalog_and_profile_change(self):
        self.catalog.return_value = (OPTIONS, "d"*64)
        self.assertEqual(self.submit(),409)
        self.catalog.return_value = ({}, "")
        self.assertEqual(self.submit(view=self.get()),409)
        self.assertEqual(self.get()["selected"], models.defaults())
        self.assertFalse(self.file.exists())

    def test_probe_is_idle_only_and_deduplicated(self):
        self.assertEqual(self.submit("check", models.defaults()),202)
        self.assertEqual(self.submit("check", PAIR, self.get()),409)
        self.assertEqual(self.app.post(),202)
        self.assertEqual(worker.tick(), "executing")
        self.assertEqual((self.get()["check"]["state"], self.app.runner.jobs("probe")), ("pending", []))
        for _ in range(3):
            self.assertEqual(worker.tick(), "idle")
        job, = self.app.runner.jobs("probe")
        self.assertEqual((job["number"], job["choices"]), (0, [models.defaults()["analysis"]]))
        self.assertNotIn("title", job)
        agent_answer(self.app.root, job)
        self.assertEqual(worker.tick(), "idle")
        self.assertEqual(self.get()["check"]["state"], "ok")
        self.assertEqual(worker.tick(), "idle")
        self.assertEqual(len(self.app.runner.jobs("probe")), 1)
        self.assertEqual(self.get()["selected"], models.defaults())

    def test_running_trial_and_cooldown_are_distinct_from_stale_settings(self):
        def request(view):
            body = dict(action="check", selected=PAIR, revision=view["revision"],
                        catalog=view["catalog"], confirm_password=service.PASSWORD)
            status, headers, raw = self.app.http.request(PATH, method="POST", cookie=self.app.cookie,
                                                         headers=self.app.headers, body=body)
            return status, headers, json.loads(raw)

        self.assertEqual(self.submit("check"), 202)
        pending = self.get()
        self.assertEqual(request(self.view)[2], {"error": "settings_changed"})
        self.assertEqual(request(pending)[2], {"error": "check_running"})
        self.assertNotIn("retry_after", pending["check"])
        self.assertEqual(worker.tick(), "idle")
        job, = self.app.runner.jobs("probe")
        agent_answer(self.app.root, job)
        self.assertEqual(worker.tick(), "idle")
        at = pending["check"]["at"]
        with patch.object(models.time, "time", return_value=at + 11):
            completed = self.get()
            self.assertEqual(completed["check"]["state"], "ok")
            self.assertEqual(completed["check"]["retry_after"], 19)
            status, headers, body = request(completed)
            self.assertEqual((status, body), (429, {"error": "check_cooldown", "retry_after": 19}))
            self.assertEqual(headers["Retry-After"], "19")
            self.assertEqual(self.get()["revision"], completed["revision"])
        with patch.object(models.time, "time", return_value=at + 30):
            self.assertNotIn("retry_after", self.get()["check"])
            self.assertEqual(request(completed)[0], 202)

    def test_a_trial_may_be_about_some_slots_only(self):
        model = next(name for name in OPTIONS if name != "gpt-6.3-astra" and ":" not in name)
        chosen = {**models.defaults(), **SPARES, "execution": dict(model=model, effort=OPTIONS[model][0])}
        for wrong in ([], ["execution", "execution"], ["other"], "execution", [["execution"]], ["analysis_fallback"], None):
            with self.subTest(only=wrong):
                self.assertEqual(self.submit("check", chosen, extra=dict(only=wrong)), 400)
        self.assertEqual(self.submit("save", chosen, extra=dict(only=["execution"])), 400)
        self.assertEqual(self.submit("check", chosen, extra=dict(only=["execution"])), 202)
        self.assertEqual(worker.tick(), "idle")
        job, = self.app.runner.jobs("probe")
        self.assertEqual(job["choices"], [chosen["execution"]])
        self.assertEqual((self.get()["check"]["only"], self.get()["check"]["selected"]), (["execution"], chosen))

    def test_failed_probe_does_not_leak_or_change_selection(self):
        self.assertEqual(self.submit("check"),202)
        self.assertEqual(worker.tick(),"idle")
        job, = self.app.runner.jobs("probe")
        agent_answer(self.app.root, job, "failed", code="private", reason="private")
        self.assertEqual(worker.tick(),"idle")
        data = self.get()
        self.assertEqual(data["check"]["state"], "failed")
        self.assertNotIn("private", json.dumps(data))
        self.assertEqual(data["selected"], models.defaults())

    def test_expired_probe_does_not_run(self):
        self.assertEqual(self.submit("check"),202)
        with patch.object(models.time, "time", return_value=time.time()+700):
            self.assertEqual(worker.tick(),"idle")
            self.assertEqual(self.get()["check"]["state"], "expired")
        self.assertEqual(self.app.runner.jobs("probe"), [])

    def test_pinned_across_save_restore_and_execution(self):
        self.assertEqual(self.submit(),200)
        # The existing proposal still uses the old default on approval.
        self.assertEqual(self.app.post(),202)
        self.assertEqual(self.app.run_agent(), "review-ready")
        first, = self.app.runner.jobs()
        self.assertEqual((first["model"], first["effort"]), models.DEFAULT)
        self.app.dest.unlink()
        self.assertEqual(worker.tick(), "awaiting-approval")
        detail = self.app.get()
        self.assertEqual(detail["models"], PAIR)
        self.assertFalse(detail["execution_verified"])
        self.assertEqual(self.app.post(dict(self.app.choice,revision=detail["revision"])),202)
        self.assertEqual(self.submit("restore", models.defaults(), self.get()),200)
        self.assertEqual(self.app.run_agent(), "review-ready")
        second, = [j for j in self.app.runner.jobs() if j["id"] != first["id"]]
        self.assertEqual(dict(model=second["model"], effort=second["effort"]), PAIR["execution"])
        self.assertEqual(self.app.get()["models"],PAIR)
        self.assertTrue(self.app.get()["execution_verified"])

    def test_legacy_report_keeps_original_model(self):
        doc = worker.load(self.app.dest)
        del doc["models"]
        worker.save(self.app.dest,doc)
        self.assertEqual(self.submit(),200)
        detail = self.app.get()
        self.assertEqual(detail["models"],models.defaults())
        self.assertEqual(self.app.post(dict(self.app.choice,revision=detail["revision"])),202)
        self.assertEqual(self.app.run_agent(),"review-ready")

    def test_github_retry_before_identification_can_use_new_selection(self):
        self.assertEqual(self.submit(),200)
        self.app.dest.unlink()
        with patch.object(worker, "identity", side_effect=TimeoutError), patch.object(worker, "print", create=True):
            self.assertEqual(worker.tick(),"idle")
        self.assertFalse(self.app.dest.exists())
        self.assertEqual(self.submit("restore", models.defaults(), self.get()),200)
        self.assertEqual(worker.tick(),"awaiting-approval")
        self.assertEqual(self.app.get()["models"],models.defaults())

    def test_a_ticket_blocked_by_the_earlier_version_needs_explicit_reanalysis(self):
        worker.save(self.app.dest, dict(worker.load(self.app.dest), state="model-blocked", error="ModelUnavailable"))
        self.assertEqual(worker.tick(), "idle")
        detail = self.app.get()
        self.assertEqual(detail["actions"],["refresh"])
        self.assertEqual(self.app.post(dict(self.app.choice,revision=detail["revision"],action="refresh")),202)
        self.assertEqual(worker.tick(),"new")
        self.assertEqual(worker.tick(),"awaiting-approval")

    def test_corrupt_pair_cannot_be_approved(self):
        doc = worker.load(self.app.dest)
        doc["models"] = deepcopy(PAIR)
        doc["models"]["execution"]["effort"] = "no"
        worker.save(self.app.dest,doc)
        detail = self.app.get()
        self.assertEqual(detail["actions"], ["refresh","reject"])
        self.assertEqual(self.app.post(dict(self.app.choice,revision=detail["revision"])),409)
        self.assertEqual(self.app.runner.jobs(), [])

    def test_the_model_behind_is_of_another_provider_and_no_part_of_a_proposal(self):
        self.catalog.return_value = (dict(OPTIONS, **{"kia:n": ["high"], "kia:m": ["low"]}), "c"*64)
        for bad in (dict(PAIR, analysis_fallback=dict(model="gpt-6.3-astra", effort="low")), dict(PAIR, execution_fallback=dict(OTHER, effort="max")),
                    dict(PAIR, analysis=OTHER, analysis_fallback=dict(model="kia:m", effort="low")), dict(PAIR, analysis=None)):
            with self.subTest(bad):
                self.assertEqual(self.submit(pair=bad), 400)
        # A page from before the common models does not know them, so it cannot save them away.
        self.assertEqual(self.submit(extra=dict(selected=PAIR)), 409)
        chosen = {**PAIR, **SPARES, "analysis_fallback": OTHER, "execution_fallback": OTHER}
        self.assertEqual(self.submit(pair=chosen), 200)
        self.assertEqual(self.get()["selected"], chosen)
        self.app.dest.unlink()
        self.assertEqual(worker.tick(), "awaiting-approval")
        detail = self.app.get()
        self.assertEqual((detail["models"], detail["actions"]), (PAIR, ["approve", "reject"]))
        self.assertEqual(self.app.post(dict(self.app.choice, revision=detail["revision"])), 202)
        self.assertEqual(self.app.run_agent(), "review-ready")
        self.assertEqual(self.submit("check", chosen, self.get()), 202)
        for _ in range(3):
            worker.tick()
        job, = self.app.runner.jobs("probe")
        self.assertEqual(job["choices"], [PAIR["analysis"], PAIR["execution"], OTHER], "each model once")

    def stages(self):
        return json.loads(self.app.http.request(STAGES, cookie=self.app.cookie)[2])

    def switch(self, project="1498903305", stage="gd3", on=False, password=service.PASSWORD, **kwargs):
        body = dict(project=project, stage=stage, on=on, confirm_password=password)
        return self.app.post(body={k: v for k, v in body.items() if v is not None}, path=STAGES, **kwargs)

    def test_a_stage_is_switched_for_one_project(self):
        everything = {"legacy": {"gd2": True}, "1498903305": {"gd2": True, "gd3": True}}
        self.assertEqual(self.app.http.request(STAGES)[0], 401)
        self.assertEqual(self.stages(), dict(configured=True, projects=everything, csrf_token=self.view["csrf_token"]))
        file = self.root / "decisions" / models.SWITCHES
        for expected, args in ((401, dict(cookie="")), (403, dict(headers={})), (401, dict(password="wrong")), (400, dict(password=None)),
                               (400, dict(project="legacy")), (400, dict(project="7")), (400, dict(stage="gd1")), (400, dict(on=0)), (400, dict(project=[]))):
            with self.subTest(args):
                self.assertEqual(self.switch(**args), expected)
        # The password of a ticket step does not carry over to a whole project.
        self.assertEqual(self.app.post(), 202)
        self.assertEqual(self.switch(password=None), 400)
        self.assertFalse(file.exists())
        reports_of = lambda: json.loads(self.app.http.request("/api/agent-reports", cookie=self.app.cookie)[2]).get("off")
        self.assertIsNone(reports_of())
        self.assertEqual(self.switch(), 200)
        self.assertEqual(self.switch("legacy", "gd2"), 200)
        self.assertEqual(json.loads(file.read_text())["off"], {"legacy": ["gd2"], "1498903305": ["gd3"]})
        self.assertEqual(self.stages()["projects"], {"legacy": {"gd2": False}, "1498903305": {"gd2": True, "gd3": False}})
        self.assertEqual(reports_of(), ["gd3"])
        self.assertNotIn(service.PASSWORD, file.read_text())
        self.assertEqual(self.switch(on=True), 200)
        self.assertEqual(json.loads(file.read_text())["off"], {"legacy": ["gd2"]})
        file.write_text("{")
        self.assertEqual(self.app.http.request(STAGES, cookie=self.app.cookie)[0], 503)
        self.assertEqual(reports_of(), ["gd2", "gd3"])
        worker.save(self.root / "start.json", dict(reports.BASE, generation="other"))
        self.assertEqual(self.stages()["configured"], False)
        self.assertEqual(self.switch(), 409)

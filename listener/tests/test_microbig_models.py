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
from tests import test_agent_execution as execution, test_agent_reports as reports, test_admin_service as service

worker = reports.worker
PATH = "/api/agent-reports/models"
OPTIONS = {"gpt-6.3-astra": ["low", "high"], "gpt-6.2-sol": ["medium"]}
PAIR = dict(analysis=dict(model="gpt-6.2-sol", effort="medium"),
            execution=dict(model="gpt-6.3-astra", effort="low"))


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.cache = self.directory / "models_cache.json"
        self.target = self.directory / "catalog.json"
        self.enterContext(patch.object(models, "CATALOG", self.target))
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
        self.app.runner.loop.assert_not_called()

    def test_rotation_and_racing_tabs(self):
        self.assertEqual(self.view["selected"], models.defaults())
        self.assertEqual(self.view["csrf_token"], self.app.item["csrf_token"])
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda _: self.submit(), range(2)))
        self.assertEqual(sorted(results), [200,409])
        saved = self.get()
        self.assertEqual(saved["selected"], PAIR)
        self.assertEqual(saved["previous"], models.defaults())
        self.assertNotIn(service.PASSWORD, self.file.read_text())
        self.assertNotIn(self.view["csrf_token"], self.file.read_text())
        self.assertEqual(self.submit("restore", models.defaults(), saved),200)
        self.assertEqual(self.get()["selected"], models.defaults())
        self.assertEqual(self.submit(),409)
        self.app.runner.loop.assert_not_called()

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
        worker.available.return_value = False
        self.assertEqual(worker.tick(), "idle")
        self.assertEqual(self.get()["check"]["state"], "pending")
        self.app.runner.loop.assert_not_called()
        worker.available.return_value = True
        def synthetic(app, model, effort, prompt, images, callback, deadline):
            self.assertNotIn("issue", prompt)
            self.assertEqual(images, [])
            self.assertEqual(json.loads(callback("finish", "{}")), {"finished":True})
        self.app.runner.loop.side_effect = synthetic
        self.assertEqual(worker.tick(), "idle")
        self.assertEqual(self.get()["check"]["state"], "ok")
        self.assertEqual(worker.tick(), "idle")
        self.app.runner.loop.assert_called_once()
        self.assertEqual(self.get()["selected"], models.defaults())
        self.assertEqual(self.app.item["revision"], self.app.get()["revision"])

    def test_failed_probe_does_not_leak_or_change_selection(self):
        self.assertEqual(self.submit("check"),202)
        self.app.runner.loop.side_effect = RuntimeError("private")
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
        self.app.runner.loop.assert_not_called()

    def test_pinned_across_save_restore_and_execution(self):
        self.assertEqual(self.submit(),200)
        # The existing proposal still uses the old default on approval.
        self.assertEqual(self.app.post(),202)
        self.assertEqual(worker.tick(), "review-ready")
        self.app.runner.loop.assert_called_once()
        self.app.dest.unlink()
        observed = []
        def route(app, model, effort, *args):
            observed.append((model,effort))
            fn = self.app.runner.model if len(observed)==1 else self.app.model
            return fn(app, *models.DEFAULT, *args)
        self.app.runner.loop.side_effect = route
        self.assertEqual(worker.tick(), "awaiting-approval")
        detail = self.app.get()
        self.assertEqual(detail["models"], PAIR)
        self.assertTrue(detail["analysis_verified"])
        self.assertFalse(detail["execution_verified"])
        self.assertEqual(self.app.post(dict(self.app.choice,revision=detail["revision"])),202)
        self.assertEqual(self.submit("restore", models.defaults(), self.get()),200)
        self.assertEqual(worker.tick(), "review-ready")
        self.assertEqual(observed,[("gpt-6.2-sol","medium"),("gpt-6.3-astra","low")])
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
        self.assertEqual(worker.tick(),"review-ready")

    def test_account_without_selected_models_waits_without_spending_attempts(self):
        self.assertEqual(self.submit(),200)
        self.app.dest.unlink()
        self.catalog.return_value = ({"gpt-6.3-astra":["high"]}, "f"*64)
        for _ in range(5):
            self.assertEqual(worker.tick(), "idle")
        self.app.runner.loop.assert_not_called()
        self.assertEqual(self.app.get()["state"], "waiting-model")
        self.assertEqual(worker.load(self.app.dest)["attempts"],0)
        self.assertNotIn("models", worker.load(self.app.dest))
        self.assertEqual(self.submit("restore", models.defaults(), self.get()),200)
        self.app.runner.loop.side_effect = self.app.runner.model
        self.assertEqual(worker.tick(),"awaiting-approval")
        self.assertEqual(self.app.get()["models"], models.defaults())

    def test_github_retry_before_identification_can_use_new_selection(self):
        self.assertEqual(self.submit(),200)
        self.app.dest.unlink()
        with patch.object(worker, "identity", side_effect=TimeoutError):
            self.assertEqual(worker.tick(),"retry")
        retry = worker.load(self.app.dest)
        self.assertNotIn("issue_id",retry)
        self.assertNotIn("models",retry)
        self.catalog.return_value = ({"gpt-6.3-astra":["high"]}, "d"*64)
        with patch.object(worker.time, "time", return_value=retry["next"]+1):
            self.assertEqual(worker.tick(),"idle")
            self.assertEqual(self.app.get()["state"], "waiting-model")
            self.assertEqual(self.submit("restore", models.defaults(), self.get()),200)
            self.app.runner.loop.side_effect = self.app.runner.model
            self.assertEqual(worker.tick(),"awaiting-approval")
            self.assertEqual(self.app.get()["models"],models.defaults())

    def test_unavailable_pinned_model_needs_explicit_reanalysis(self):
        self.app.dest.unlink()
        unavailable = RuntimeError("unavailable")
        unavailable.model_unavailable = True
        self.app.runner.loop.side_effect = unavailable
        self.assertEqual(worker.tick(), "model-blocked")
        self.assertEqual(worker.tick(), "idle")
        detail = self.app.get()
        self.assertEqual(detail["actions"],["refresh"])
        self.assertEqual(self.app.post(dict(self.app.choice,revision=detail["revision"],action="refresh")),202)
        self.assertEqual(worker.tick(),"new")
        self.app.runner.loop.side_effect = self.app.runner.model
        self.assertEqual(worker.tick(),"awaiting-approval")

    def test_corrupt_pair_cannot_be_approved(self):
        doc = worker.load(self.app.dest)
        doc["models"] = deepcopy(PAIR)
        doc["models"]["execution"]["effort"] = "no"
        worker.save(self.app.dest,doc)
        detail = self.app.get()
        self.assertEqual(detail["actions"], ["refresh","reject"])
        self.assertEqual(self.app.post(dict(self.app.choice,revision=detail["revision"])),409)
        self.app.runner.loop.assert_not_called()

"""Scope selection never grants access or reuses evidence from another screen."""

import json
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch
from dataclasses import replace

from tg_triage import code_catalog, evidence_format
from tg_triage.code_repro_store import TerminalRun
from tg_triage.code_tools import ALLOWED_REFS, GITHUB_REPOS
from tg_triage.runtime_scope import preview_job, resolve_terminal_scope, select_scope


class WebappScopeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = code_catalog.load(live=False)

    def resolve(self, actor, route, ids, actions=()):
        return self.catalog.resolve_webapp(candidate_ids=ids, actor=actor, route=route, action_ids=actions)

    def test_three_different_booking_surfaces(self):
        ids = ["staff-work-orders-calendar", "pos-booking", "public-booking"]
        for actor, route, expected in [
            ("staff", "/staff/calendar", ids[0]), ("merchant", "/dashboard/pos?tab=booking", ids[1]),
            ("public", "/b/example", ids[2]), ("customer", "/booking/example", ids[2]),
        ]:
            matches = self.catalog.prefilter("Webapp " + route, platform="webapp")["fe_webapp"]
            self.assertEqual(matches[0]["id"], expected)
            self.assertEqual(self.resolve(actor, route, ids).module_id, expected)
            self.assertEqual(self.resolve(actor, route, ids[::-1]).module_id, expected)

    def test_dashboard_and_staff_require_the_active_role_even_with_action(self):
        for route, allowed, key in [
            ("/staff/sponsor", "staff", "sponsor-program"),
            ("/dashboard/sponsor", "merchant", "sponsor-program"),
            ("/dashboard/pos?tab=booking", "merchant", "pos-booking"),
            ("/staff/calendar", "staff", "staff-work-orders-calendar"),
        ]:
            for actor in ("merchant", "staff", "public", "customer"):
                for actions in ((), (key,)):
                    with self.subTest(route=route, actor=actor, actions=actions):
                        result = self.resolve(actor, route, [key], actions)
                        if actor == allowed:
                            self.assertEqual(result.module_id, key)
                        else:
                            self.assertEqual((result.module_id, result.reason, result.candidates),
                                             (None, "no_match", ()))

    def test_role_guard_uses_exact_first_target_segment(self):
        roles = ["merchant", "staff", "customer", "public"]
        for pattern, route, allowed in [
            ("/dashboard", "/dashboard", ["merchant"]),
            ("/staff", "/staff", ["staff"]),
            ("/staff/salons/:id/restaurant", "/staff/salons/demo/restaurant", ["staff"]),
            ("/:section/sponsor", "/DASHBOARD/sponsor", ["merchant"]),
            ("/:section/sponsor", "/Staff/sponsor", ["staff"]),
            ("/pay/staff/:id", "/pay/staff/demo", roles),
            ("/staffing", "/staffing", roles),
            ("/dashboard-help", "/dashboard-help", roles),
            ("/", "/", roles),
        ]:
            modules = [dict(id="shared", actors=roles, routes=[pattern])]
            for role in roles:
                with self.subTest(route=route, actor=role):
                    result = select_scope(modules, actor=role, route=route,
                                          candidate_ids=["shared"], action_ids=["shared"])
                    self.assertEqual(result.module_id, "shared" if role in allowed else None)

    def test_staff_invite_keeps_other_catalog_routes_and_does_not_echo_token(self):
        key = "staff-registration-invite"
        for route in ("/staff/invite/fixture", "/invite", "/invite/fixture",
                      "/invite/public/fixture", "/join/fixture"):
            for role in ("public", "staff"):
                result = self.resolve(role, route, [key])
                self.assertEqual(result.module_id, key)
                self.assertNotIn("fixture", repr(result))

    def test_staff_invite_exception_is_narrower_than_the_catalog(self):
        invite = "staff-registration-invite"
        exact = "/staff/invite/:token"
        route = "/staff/invite/fixture"
        roles = ["merchant", "staff", "customer", "public"]
        for key, pattern, path, actors, allowed in [
            (invite, exact, route, roles, ["public", "staff"]),
            (invite, exact, route, ["staff"], ["staff"]),
            ("alias", exact, route, roles, []),
            (invite, "/staff/invite/:id", route, roles, []),
            (invite, "/staff/:action/:token", route, roles, []),
            (invite, "/:root/:action/:id", "/Staff/Invite/fixture", roles, []),
            (invite, "/staff/invite/:token?", "/staff/invite", roles, []),
            (invite, exact + "/more", route + "/more", roles, []),
            (invite, exact + "?tab=x", route + "?tab=x", roles, []),
            (invite, "/staff/*", route, roles, []),
        ]:
            modules = [dict(id=key, actors=actors, routes=[pattern])]
            for actor in roles:
                with self.subTest(key=key, pattern=pattern, actor=actor):
                    result = select_scope(modules, actor=actor, route=path,
                                          candidate_ids=[key], action_ids=[key])
                    self.assertEqual(result.module_id, key if actor in allowed else None)

    def test_invite_guard_does_not_promote_an_ambiguous_match_or_dynamic_fallback(self):
        key = "staff-registration-invite"
        pattern = "/staff/invite/:token"
        invite = dict(id=key, actors=["public"], routes=[pattern])
        alias = dict(id="alias", actors=["public"], routes=[pattern])
        args = dict(actor="public", route="/staff/invite/fixture", candidate_ids=[key])
        self.assertEqual(select_scope([invite, alias], **args).reason, "ambiguous")
        self.assertEqual(select_scope([invite, alias], **args, action_ids=[key]).module_id, key)
        literal = dict(alias, routes=["/staff/invite/fixture"])
        for rows in ([invite, literal], [literal, invite]):
            self.assertEqual(select_scope(rows, **args, action_ids=[key]).reason, "no_match")

    def test_tab_and_section_narrow_only_ui_routes(self):
        for query, expected in [
            ("/community?tab=jobs", "community-jobs"),
            ("/community?tab=deals", "community-deals"),
            ("/dashboard/touchpoints?section=one-qr", "oneqr-merchant-config"),
        ]:
            rows = self.catalog.prefilter("https://fixture.invalid" + query, platform="webapp")["fe_webapp"]
            self.assertEqual([r["id"] for r in rows if r["score"] >= 100], [expected])
        rows = self.catalog.prefilter("/community?tab=connect", platform="webapp")["fe_webapp"]
        self.assertEqual({r["id"] for r in rows if r["score"] >= 100}, {"community-calls", "community-chat"})
        self.assertNotIn("actors", self.catalog._get_module("fe_webapp", "community-calls"))
        query = "/api/v1/merchant/pos/demo/orders/tips"
        for suffix in ("", "?tab=connect"):
            self.assertEqual(self.catalog.prefilter(query + suffix, platform="be")["be"][0]["id"],
                             "pos-front-desk-tickets")

    def test_shared_url_requires_independent_action(self):
        ids = ["community-calls", "community-chat"]
        route = "/community?tab=connect"
        for candidates in (ids, ids[:1], ids[::-1]):
            self.assertEqual(self.resolve("merchant", route, candidates).reason, "ambiguous")
        for key in ids:
            self.assertEqual(self.resolve("staff", route, ids, [key]).module_id, key)
        for actions in (ids, ids * 2, ["community-shell"], ["unknown"]):
            self.assertIsNone(self.resolve("staff", route, ids, actions).module_id)
        self.assertIsNone(self.resolve("staff", route, ids[:1], ids[1:]).module_id)

    def test_missing_or_conflicting_tab_has_no_pos_default(self):
        ids = ["pos-front-desk-checkin"]
        route = "/dashboard/pos"
        self.assertEqual(self.resolve("merchant", route, ids).reason, "ambiguous")
        self.assertEqual(self.resolve("merchant", route, ids, ids).module_id, ids[0])
        for suffix in ("?tab=unknown", "?tab=booking", "?t=checkin", "?tab=checkin&tab=checkin",
                       "?tab=checkin#x", "?tab=checkin&section=tip", "?tab=", "/kitchen"):
            self.assertIsNone(self.resolve("merchant", route + suffix, ids, ids).module_id)

    def test_role_and_module_conflict(self):
        for ids in ([], None, "public-booking", ["public-booking", []], ["public-booking"] * 2,
                    ["unknown", "public-booking"], ["pos-booking"]):
            self.assertIsNone(self.resolve("public", "/b/demo", ids).module_id)
        for actor in ("staff", "merchant", "admin", "", None, [], "PUBLIC"):
            self.assertIsNone(self.resolve(actor, "/b/demo", ["public-booking"]).module_id)

    def test_route_input_is_never_navigated_or_returned(self):
        ids = ["public-booking"]
        for bad in ("//example", "/b/", "/b/.", "/b/..", "/b/%2e", "/b/abc\n", "/b/@demo",
                    "https://fixture.invalid/b/demo", "/b/a\\b", "/b/a#b", "/b/a?token=t",
                    "/b/" + "x" * 1024, None, [], "/b/:slug", "/b/a/b"):
            self.assertIsNone(self.resolve("public", bad, ids).module_id)
        chosen = self.resolve("customer", "/b/do-not-store-this", ids)
        self.assertEqual(chosen.module_id, ids[0])
        self.assertNotIn("do-not-store-this", repr(chosen))

    def test_public_handle_and_root_use_explicit_urls(self):
        for route, key in [("/@demo", "public-handle-links"), ("/", "homepage-public")]:
            rows = self.catalog.prefilter("https://fixture.invalid" + route, platform="webapp")["fe_webapp"]
            self.assertEqual(self.resolve("public", route, [r["id"] for r in rows]).module_id, key)
        self.assertIsNone(self.resolve("public", "/@", ["public-handle-links"]).module_id)

    def test_optional_parameters_and_wildcards(self):
        key = "staff-work-orders-calendar"
        for suffix in ("", "/salon", "/salon/item"):
            self.assertEqual(self.resolve("staff", "/staff/work-orders" + suffix, [key]).module_id, key)
        for route in ("/staff/work-orders/a/b/c", "/staff/unknown", "/dashboard/other"):
            self.assertIsNone(self.resolve("staff", route, [key, "community-chat"]).module_id)

    def test_overlay_requires_more_than_a_wildcard(self):
        key = "merchant-ai-assistant"
        for path in ("/dashboard/pos/services", "/dashboard/anything", "/dashboard/*"):
            self.assertIsNone(self.resolve("merchant", path, [key], [key]).module_id)

    def test_static_route_precedes_dynamic_before_role_filter(self):
        literal = dict(id="one", actors=["merchant"], routes=["/staff/calendar"])
        dynamic = dict(id="two", actors=["staff"], routes=["/staff/:slug"])
        for modules in ([literal, dynamic], [dynamic, literal]):
            self.assertIsNone(select_scope(modules, actor="staff", route="/staff/calendar",
                                           candidate_ids=["two"]).module_id)

    def test_malformed_catalog_fails_closed(self):
        row = dict(id="a", actors=["staff"], routes=["/example"])
        for bad in (row, dict(row, id="b", actors=[]), dict(row, id="b", routes=[None]),
                    dict(row, id="b", routes=["/other?next=path"]), dict(row, id="b", routes=["/*"])):
            self.assertEqual(select_scope([row, bad], actor="staff", route="/example",
                                          candidate_ids=["a"]).reason, "invalid_catalog")


class TerminalScopeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        doc = json.loads(code_catalog._packaged_path().read_bytes())
        cls.expected = {"fe_webapp": "a" * 40, "be": "b" * 40}
        doc["fe"]["webapp"]["commit"] = cls.expected["fe_webapp"]
        doc["be"]["commit"] = cls.expected["be"]
        cls.catalog = code_catalog.load_document(doc, source="fixture")
        cls.pin_rows = {k: dict(target=k, sha40=sha, ref=ALLOWED_REFS[k], stale=False)
                        for k, sha in cls.expected.items()}
        cls.fe = dict(target="fe_webapp", id="public-booking", reason="ignored")
        cls.be = dict(target="be", id="auth-login")
        cls.path = "src/components/public/booking/PublicBookingPage.jsx"
        cls.result = dict(platform="webapp", modules=(cls.fe, cls.be),
                          flow=(dict(target="fe_webapp", path=cls.path, line=1),))
        cls.run_record = TerminalRun("test-run", "ok", result=cls.result, pins=cls.pin_rows,
                                     catalog_sha=cls.catalog.sha256)

    def resolve(self, *, expected=None, **kw):
        return resolve_terminal_scope(self.catalog, replace(self.run_record, **kw),
                                      expected_pins=self.expected if expected is None else expected,
                                      actor="public", route="/b/do-not-store")

    def test_separate_validated_fe_citation_required(self):
        self.assertEqual(self.resolve().module_id, "public-booking")
        result = dict(self.result, flow=[], excerpts=[dict(target="fe_webapp", path=self.path)])
        self.assertEqual(self.resolve(result=result).module_id, "public-booking")
        for target, path in [
            ("be", self.path), ("fe_app", self.path), ("fe_webapp", "src/app/AppRouter.tsx"),
            ("fe_webapp", self.path.replace("booking/", "booking-2/")),
            ("fe_webapp", self.path.replace("booking/", "booking/../")),
            ("fe_webapp", self.path.upper()), ("fe_webapp", "src/.env"),
        ]:
            candidate = dict(self.result, flow=[dict(target=target, path=path)])
            self.assertEqual(self.resolve(result=candidate).reason, "unverified_source")
        self.assertNotIn(self.path, repr(self.resolve()))

    def test_unknown_and_cross_module_citations_do_not_qualify(self):
        staff = dict(target="fe_webapp", id="staff-work-orders-calendar")
        for modules in ([], [self.be], [self.fe, self.fe], [self.fe, staff],
                        [dict(self.fe, id="unmapped")], [dict(self.fe, target="fe_app")]):
            self.assertIsNone(self.resolve(result=dict(self.result, modules=modules)).module_id)
        self.assertIsNone(self.resolve(result=dict(self.result, flow=[])).module_id)
        self.assertIsNone(self.resolve(result=dict(self.result, platform="app")).module_id)

    def test_stale_wrong_mixed_or_missing_source(self):
        self.assertIsNone(self.resolve(outcome="timeout").module_id)
        self.assertIsNone(self.resolve(catalog_sha="c" * 64).module_id)
        for target in self.expected:
            self.assertIsNone(self.resolve(expected={target: self.expected[target]}).module_id)
            for field, value in [("target", "fe_app"), ("ref", "refs/heads/test"), ("stale", True),
                                 ("stale", 0), ("stale", None), ("sha40", "f" * 40)]:
                pin = dict(self.pin_rows[target], **{field: value})
                self.assertIsNone(self.resolve(pins={**self.pin_rows, target: pin}).module_id)
            changed = {**self.expected, target: "c" * 40}
            pins = {**self.pin_rows, target: dict(self.pin_rows[target], sha40=changed[target])}
            self.assertIsNone(self.resolve(expected=changed, pins=pins).module_id)

    def test_listener_parked_bug_to_scope_with_no_runtime_grant(self):
        from tests import test_code_repro_worker as workers

        fixture = workers.WorkerTests()
        self.addCleanup(fixture.doCleanups)
        make_message = workers.message
        with patch.object(workers, "message", side_effect=lambda *args, **kwargs: make_message(
                *args, **dict(kwargs, text="Webapp /b/fixture bị trống lịch hẹn"))):
            fixture.setUp()
        fixture.bundle.catalog = self.catalog
        target = "fe_webapp"
        location = dict(target=target, path=self.path)
        expected = self.expected

        class Reader(workers.Reader):
            def verify_commit(self, sha):
                return sha if sha == expected.get(self.target.name) else None

            def read_file(self, sha, path, *, cancel):
                if (sha, path) != (expected[target], location["path"]):
                    raise AssertionError("Unexpected read")
                return ["function showCalendar() {}", "fixture"]

        def turn(case, tools, **kwargs):
            self.assertTrue(tools.call("get_module", dict(target=target, id="public-booking"))["ok"])
            span = dict(location, **{"from": 1, "to": 2})
            self.assertTrue(tools.call("read_file", dict(span, scope="modules"))["ok"])
            result = evidence_format.ReproResult(
                evidence_format.CONTRACT, "webapp", "Public booking", (self.fe,), "modules", "matched",
                "high", (dict(location, line=1, symbol="showCalendar", note="Load calendar"),),
                "Fixture filter", (), "", (span,), (), True)
            return SimpleNamespace(outcome="ok", result=result, prompt_sha="d" * 64, counters={})

        worker = fixture.worker(turn)
        worker._reader_factory = Reader
        worker._reported_pins = lambda: dict(expected)
        self.assertTrue(worker._work_once("scope-test"))
        job_id = fixture.job()["job_id"]
        run = fixture.run_record()
        self.assertEqual(run["outcome"], "ok")
        status_path = fixture.root / "sync.json"
        now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        repos = {}
        for key in ALLOWED_REFS:
            repo = repos.setdefault(GITHUB_REPOS[key], dict(code="ok", refs={}))
            repo["refs"][ALLOWED_REFS[key]] = expected.get(key, "d" * 40)
        status_path.write_text(json.dumps(dict(v=1, started_at=now, finished_at=now, repos=repos)))

        def preview(**override):
            args = dict(job_id=job_id, run_id=run["run_id"], status_path=status_path,
                        actor="public", route="/b/fixture")
            return preview_job(fixture.store, fixture.config, self.catalog, **(args | override))

        before = fixture.store.connection.total_changes
        self.assertEqual(preview().module_id, "public-booking")
        for wrong in (dict(job_id="other"), dict(run_id="other"), dict(actor="staff"),
                      dict(route="/dashboard/pos?tab=booking")):
            self.assertIsNone(preview(**wrong).module_id)
        self.assertEqual(fixture.store.connection.total_changes, before)
        # Tamper one column at a time in this disposable fixture, then restore.
        for column, value in (("worker_epoch", "different"), ("repo", "owner/other"),
                              ("issue_number", 101), ("outcome", "timeout"),
                              ("published_at", now), ("catalog_sha", "f" * 64)):
            with self.subTest(column=column):
                with fixture.store.transaction() as db:
                    db.execute(f"UPDATE code_repro_runs SET {column}=? WHERE run_id=?", (value, run["run_id"]))
                cursor = fixture.store.connection.total_changes
                self.assertIsNone(preview().module_id)
                self.assertEqual(fixture.store.connection.total_changes, cursor)
                with fixture.store.transaction() as db:
                    db.execute(f"UPDATE code_repro_runs SET {column}=? WHERE run_id=?", (run[column], run["run_id"]))
        self.assertEqual(preview().module_id, "public-booking")
        before = fixture.store.connection.total_changes
        status_path.write_text("{}")
        self.assertIsNone(preview().module_id)
        self.assertEqual(fixture.store.connection.total_changes, before)
        self.assertFalse(fixture.job()["runtime_required"])
        self.assertEqual(fixture.store.connection.execute(
            "SELECT count(*) FROM code_repro_runtime").fetchone()[0], 0)
        self.assertEqual(fixture.github.mock_calls, [])
        self.assertEqual(fixture.sender.mock_calls, [])

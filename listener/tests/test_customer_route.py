"""Customer paths, active roles, and the read-only GĐ2 preview."""
import json
import unittest
from dataclasses import replace

from tg_triage import code_catalog
from tg_triage.code_repro_store import TerminalRun
from tg_triage.code_tools import ALLOWED_REFS
from tg_triage.runtime_scope import ScopeResult, resolve_terminal_scope, select_scope


ROLES = ("merchant", "staff", "customer", "public")
RESERVED = ("apps", "messages", "community")


def row(key, *routes, actors=ROLES):
    return {"id": key, "actors": list(actors), "routes": list(routes)}


class RewardsScopeTests(unittest.TestCase):
    def resolve(self, modules, actor, route, ids=None, actions=()):
        return select_scope(
            modules,
            candidate_ids=ids if ids is not None else [m["id"] for m in modules],
            actor=actor,
            route=route,
            action_ids=actions,
        )

    def test_explicit_reserved_routes_require_customer(self):
        for name in RESERVED:
            route = f"/rewards/{name}"
            modules = [row("fixture", route)]
            for actor in ROLES:
                with self.subTest(route=route, actor=actor):
                    result = self.resolve(modules, actor, route, actions=("fixture",))
                    self.assertEqual(result.module_id, "fixture" if actor == "customer" else None)

    def test_generic_routes_cannot_claim_reserved_names(self):
        for pattern in ("/rewards/:businessId", "/:parent/:name"):
            for name in RESERVED:
                for actor in ROLES:
                    with self.subTest(pattern=pattern, name=name, actor=actor):
                        result = self.resolve(
                            [row("generic", pattern)], actor, f"/rewards/{name}",
                            actions=("generic",),
                        )
                        self.assertEqual(result, ScopeResult(None, "no_match"))

    def test_case_variants_do_not_bypass_reserved_names(self):
        modules = [row("generic", "/rewards/:businessId", "/:parent/:name")]
        for name in RESERVED:
            for route in (f"/Rewards/{name}", f"/rewards/{name.upper()}"):
                for actor in ROLES:
                    with self.subTest(route=route, actor=actor):
                        self.assertIsNone(self.resolve(modules, actor, route).module_id)
                        self.assertIsNone(self.resolve([row("case", route)], actor, route).module_id)

    def test_descendant_requires_two_explicit_literal_segments(self):
        route = "/rewards/community/posts/fixture-post-847"
        for pattern in (
            "/rewards/:businessId/posts/:postId",
            "/:parent/community/posts/:postId",
            "/:parent/:name/posts/:postId",
        ):
            with self.subTest(pattern=pattern):
                result = self.resolve([row("generic", pattern)], "customer", route)
                self.assertIsNone(result.module_id)
        modules = [row("fixture", "/rewards/community/posts/:postId")]
        for actor in ROLES:
            result = self.resolve(modules, actor, route)
            self.assertEqual(result.module_id, "fixture" if actor == "customer" else None)
            self.assertNotIn("fixture-post-847", repr(result))

    def test_customer_role_cannot_be_added_by_guard(self):
        route = "/rewards/messages"
        modules = [
            row("restricted", route, actors=("merchant",)),
            row("generic", "/rewards/:businessId", actors=("customer",)),
        ]
        for key in ("restricted", "generic"):
            result = self.resolve(modules, "customer", route, [key], (key,))
            self.assertIsNone(result.module_id)

    def test_spin_actor_route_pairs_and_cross_product(self):
        routes = {
            "merchant": "/dashboard/community?tab=spin",
            "staff": "/staff/community?tab=spin",
            "customer": "/rewards/community?tab=spin",
        }
        modules = [row("fixture", *routes.values(), actors=tuple(routes))]
        for allowed, route in routes.items():
            for actor in ROLES:
                for actions in ((), ("fixture",)):
                    with self.subTest(route=route, actor=actor, actions=actions):
                        result = self.resolve(modules, actor, route, actions=actions)
                        self.assertEqual(result.module_id, "fixture" if actor == allowed else None)

    def test_regular_business_ids_and_similar_names_remain_available(self):
        modules = [row("generic", "/rewards/:businessId")]
        for name in ("fixture-847", "apps2", "messages-old", "community-center"):
            with self.subTest(name=name):
                result = self.resolve(modules, "customer", f"/rewards/{name}")
                self.assertEqual(result.module_id, "generic")

    def test_unrelated_public_routes_remain_available(self):
        modules = [row("public-page", "/b/:slug", "/pay/staff/:id", actors=("public",))]
        for route in ("/b/community", "/pay/staff/fixture-847"):
            with self.subTest(route=route):
                self.assertEqual(self.resolve(modules, "public", route).module_id, "public-page")

    def test_shared_route_needs_independent_action_even_with_one_candidate(self):
        pattern = "/rewards/community/posts/:postId"
        route = "/rewards/community/posts/fixture-private-847"
        modules = [row("first", pattern), row("second", pattern)]
        result = self.resolve(modules, "customer", route, ["first"])
        self.assertIsNone(result.module_id)
        self.assertEqual(result.reason, "ambiguous")
        self.assertNotIn("fixture-private-847", repr(result))
        resolved = self.resolve(modules, "customer", route, ["first"], ("first",))
        self.assertEqual(resolved.module_id, "first")


class CustomerPreviewTests(unittest.TestCase):
    key = "customer-loyalty-app"

    @classmethod
    def setUpClass(cls):
        cls.packaged = code_catalog.load(live=False)
        doc = json.loads(code_catalog._packaged_path().read_bytes())
        cls.pins = {"fe_webapp": "a" * 40, "be": "b" * 40}
        doc["fe"]["webapp"]["commit"] = cls.pins["fe_webapp"]
        doc["be"]["commit"] = cls.pins["be"]
        modules = {m["id"]: m for m in doc["fe"]["webapp"]["modules"]}
        # Use an unrelated ID for the explicit screens to exercise route-based holds.
        modules[cls.key]["routes"].extend([
            "/rewards/messages", "/rewards/messages?section=contacts", "/rewards/apps",
        ])
        cls.catalog = code_catalog.load_document(doc, source="fixture")
        pins = {k: dict(target=k, sha40=sha, ref=ALLOWED_REFS[k], stale=False)
                for k, sha in cls.pins.items()}
        result = dict(platform="webapp", modules=[dict(target="fe_webapp", id=cls.key)],
                      flow=[dict(target="fe_webapp", path="src/components/customer-flow/loyalty/CustomerLoyaltyApp.tsx")])
        cls.run_record = TerminalRun("example", "ok", pins=pins, result=result, catalog_sha=cls.catalog.sha256)

    def preview(self, route, actions=(), **changes):
        return resolve_terminal_scope(self.catalog, replace(self.run_record, **changes),
                                      expected_pins=self.pins, actor="customer", route=route,
                                      action_ids=actions)

    def test_missing_literal_never_becomes_a_business(self):
        for name in ("apps", "messages", "Messages", "COMMUNITY"):
            route = "/rewards/" + name
            result = self.packaged.resolve_webapp(actor="customer", route=route,
                                                   candidate_ids=[self.key], action_ids=[self.key])
            with self.subTest(name=name):
                self.assertEqual(result, ScopeResult(None, "no_match"))

    def test_no_dynamic_path_score_for_reserved_screen(self):
        for name in ("apps", "messages", "MESSAGES", "%61pps"):
            with self.subTest(name=name):
                hits = self.packaged.prefilter("Webapp /rewards/" + name, platform="webapp")
                scores = {r["id"]: r["score"] for r in hits["fe_webapp"]}
                self.assertLess(scores.get(self.key, 0), 100)
        for name in ("community", "messages-other", "fixture"):
            hits = self.packaged.prefilter("Webapp /rewards/" + name, platform="webapp")
            self.assertGreaterEqual({r["id"]: r["score"] for r in hits["fe_webapp"]}[self.key], 100)

    def test_correct_action_cannot_bypass_review(self):
        for route in ("/rewards/community", "/rewards/community/posts/private-847",
                      "/rewards/messages?section=contacts", "/rewards/messages"):
            with self.subTest(route=route):
                expected = ScopeResult(None, "customer_link_review", (self.key,))
                self.assertEqual(self.preview(route, [self.key]), expected)
                self.assertNotIn("private-847", repr(self.preview(route, [self.key])))
                if route != "/rewards/messages":
                    self.assertEqual(self.preview(route), expected)

    def test_review_preserves_existing_stops(self):
        route = "/rewards/messages?section=contacts"
        self.assertEqual(self.preview("/rewards/messages").reason, "ambiguous")
        self.assertEqual(self.preview(route, ["public-booking"]).reason, "action_conflict")
        self.assertEqual(self.preview(route, catalog_sha="0" * 64), ScopeResult(None, "unverified_source"))
        self.assertEqual(self.preview(route, result=dict(self.run_record.result, flow=[])),
                         ScopeResult(None, "unverified_source"))
        for suffix in ("/", "?tab=spin&tab=spin", "?tab=spin&prize=abc", "#post", "%2Fpost"):
            self.assertIsNone(self.preview("/rewards/community" + suffix).module_id)

    def test_apps_and_business_links_are_not_the_link_gate(self):
        for route in ("/rewards/apps", "/rewards/fixture", "/rewards/community-center"):
            self.assertEqual(self.preview(route).module_id, self.key)


class CommunitySpinTests(unittest.TestCase):
    routes = {"merchant": "/dashboard/community", "staff": "/staff/community",
              "customer": "/rewards/community"}
    key = "community-spin"
    path = "src/components/platform-spin/PlatformSpinTab.tsx"

    @classmethod
    def setUpClass(cls):
        doc = json.loads(code_catalog._packaged_path().read_bytes())
        cls.pins = {"fe_webapp": "a" * 40, "be": "b" * 40}
        doc["fe"]["webapp"]["commit"] = cls.pins["fe_webapp"]
        doc["be"]["commit"] = cls.pins["be"]
        modules = doc["fe"]["webapp"]["modules"]
        example = next(m for m in modules if m["id"] == "community-feed")
        modules.append(dict(example, id=cls.key, name_vi="Vòng quay cộng đồng",
                            name_en="Community Spin", actors=list(cls.routes), platforms=["webapp"],
                            routes=[base + "?tab=spin" for base in cls.routes.values()],
                            fe_paths=["src/components/platform-spin"], keywords=["platform spin"],
                            related=[], api_endpoints=[], be_modules=[]))
        cls.catalog = code_catalog.load_document(doc, source="fixture")
        pins = {key: dict(target=key, sha40=sha, ref=ALLOWED_REFS[key], stale=False)
                for key, sha in cls.pins.items()}
        result = dict(platform="webapp", modules=[dict(target="fe_webapp", id=cls.key)],
                      excerpts=[dict(target="fe_webapp", path=cls.path)])
        cls.record = TerminalRun("fixture", "ok", pins=pins, result=result, catalog_sha=cls.catalog.sha256)

    def score(self, text):
        hints = self.catalog.prefilter("Webapp " + text, platform="webapp")
        return {row["id"]: row["score"] for row in hints["fe_webapp"]}.get(self.key, 0)

    def test_only_exact_tab_adds_route_score(self):
        for base in self.routes.values():
            self.assertGreaterEqual(self.score(base + "?tab=spin"), 200)
            for suffix in ("", "?tab=", "?section=spin", "?tab=Spin", "?TAB=spin",
                           "?tab=spin&x=1", "?x=1&tab=spin", "?tab=spin&tab=spin",
                           "?tab=%73pin", "?tab=feed", "?tab=spin#x"):
                with self.subTest(base=base, suffix=suffix):
                    self.assertEqual(self.score(base + suffix), 0)
        self.assertGreater(self.score("platform spin"), 0)

    def test_role_and_customer_review_survive_explicit_action(self):
        for role, base in self.routes.items():
            for actor in (*ROLES, "admin", None):
                for actions in ((), (self.key,)):
                    with self.subTest(role=role, actor=actor, actions=actions):
                        found = resolve_terminal_scope(
                            self.catalog, self.record, expected_pins=self.pins,
                            actor=actor, route=base + "?tab=spin", action_ids=actions)
                        if actor != role:
                            self.assertIsNone(found.module_id)
                            self.assertNotIn(self.key, found.candidates)
                        elif role == "customer":
                            self.assertEqual(found, ScopeResult(None, "customer_link_review", (self.key,)))
                        else:
                            self.assertEqual(found, ScopeResult(self.key, "selected", (self.key,)))

    def test_unrelated_sources_cannot_confirm_spin(self):
        for role, base in self.routes.items():
            for target, path in (("fe_webapp", "src/components/community/feed/FeedPage.tsx"),
                                 ("be", "backend/src/Web/Controllers/PlatformSpinController.cs")):
                with self.subTest(role=role, target=target):
                    result = dict(self.record.result, excerpts=[dict(target=target, path=path)])
                    found = resolve_terminal_scope(
                        self.catalog, replace(self.record, result=result), expected_pins=self.pins,
                        actor=role, route=base + "?tab=spin", action_ids=[self.key])
                    self.assertEqual(found, ScopeResult(None, "unverified_source"))

    def test_bad_backend_search_marker_cannot_hide_real_app_links(self):
        for value in (True, False, 1, "true", None):
            doc = json.loads(code_catalog._packaged_path().read_bytes())
            doc["fe"]["webapp"]["commit"] = self.pins["fe_webapp"]
            doc["be"]["commit"] = self.pins["be"]
            backend = next(m for m in doc["be"]["modules"] if m["fe_modules"]["app"])
            backend["webapp_search_only"] = value
            with self.subTest(value=value), self.assertRaises(code_catalog.CatalogError):
                code_catalog.load_document(doc, source="fixture")

    def test_marker_rejected_on_frontend(self):
        doc = json.loads(code_catalog._packaged_path().read_bytes())
        doc["fe"]["webapp"]["modules"][0]["webapp_search_only"] = True
        with self.assertRaises(code_catalog.CatalogError):
            code_catalog.load_document(doc, source="fixture")

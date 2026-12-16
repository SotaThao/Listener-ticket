"""An embedded Webapp surface needs its own evidence, not just the containing route."""
import copy
import json
from pathlib import Path
from types import SimpleNamespace
import unittest

from tg_triage import code_catalog
from tg_triage.code_tools import ALLOWED_REFS
from tg_triage.runtime_scope import resolve_terminal_scope


DESK = "/staff/salons/:businessId/front-desk?tab=estimate"
CASES = (
    ("reviews", "oneqr-public-page", "public", "/o/:businessSlug", "/o/demo",
     "src/components/public/reviews/BusinessReviewsPanel.tsx"),
    ("pos-services-catalog", "pos-tickets-checkout", "staff", DESK,
     DESK.replace(":businessId", "demo"),
     "src/components/dashboard/views/pos/PosServiceCatalogPanel.tsx"),
    ("merchant-ai-assistant", "dashboard-shell", "merchant", "/dashboard", "/dashboard",
     "src/components/ai-assistant/AiAssistantLauncher.tsx"),
)


def rows(doc):
    return {r["id"]: r for r in doc["fe"]["webapp"]["modules"]}


def primary(doc):
    return rows(doc)["reviews"]["embedded"][0]


class EmbeddedScopeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        doc = json.loads((Path(__file__).resolve().parents[1] / "assistant/nexora-modules.json").read_bytes())
        doc["fe"]["webapp"]["commit"] = "f" * 40
        doc["be"]["commit"] = "b" * 40
        # Keep just the six real scopes. No BE links are needed for ranking tests.
        doc["fe"]["app"]["modules"] = []
        doc["be"]["modules"] = []
        web = doc["fe"]["webapp"]
        wanted = {key for case in CASES for key in case[:2]}
        web["modules"] = [m for m in web["modules"] if m["id"] in wanted]
        assert len(web["modules"]) == 6
        for m in web["modules"]:
            m.update(be_modules=[], related=[], api_endpoints=[])
        for child, host, role, pattern, _, path in CASES:
            module = rows(doc)[child]
            if pattern not in rows(doc)[host]["routes"]:
                rows(doc)[host]["routes"].append(pattern)
            if path not in module["fe_paths"]:
                module["fe_paths"].append(path)
        cls.legacy = code_catalog.load_document(doc, source="fixture")
        for child, host, role, pattern, _, path in CASES:
            rows(doc)[child]["embedded"] = [dict(actor=role, host=host, route=pattern, source=path)]
        cls.doc = doc
        cls.catalog = code_catalog.load_document(doc, source="fixture")

    def attempt(self, case, **opts):
        child, host, actor, _, route, path = case
        kw = dict(candidate_ids=[child], actor=actor, route=route, action_ids=[child], cited_paths={path})
        return self.catalog.resolve_webapp(**(kw | opts))

    def test_explicit_child_action_and_source(self):
        for case in CASES:
            child, host = case[:2]
            for ids in ([child], [host, child], [child, host]):
                with self.subTest(child=child, ids=ids):
                    self.assertEqual(self.attempt(case, candidate_ids=ids).module_id, child)

    def test_missing_candidate_or_action(self):
        for case in CASES:
            child, host = case[:2]
            for ids, actions in (([child], []), ([host, child], []), ([host], [child]), ([], [child]),
                                 ([child, host], [child, host]), ([child], [host]), ([child], [child, child])):
                self.assertIsNone(self.attempt(case, candidate_ids=ids, action_ids=actions).module_id)
            self.assertEqual(self.attempt(case, action_ids=()).reason, "ambiguous")

    def test_no_cross_role_or_cross_source_selection(self):
        for idx, case in enumerate(CASES):
            for actor in {"public", "customer", "staff", "merchant", "admin"} - {case[2]}:
                self.assertIsNone(self.attempt(case, actor=actor).module_id)
            for paths in [set(), {CASES[idx-1][-1]}, {"src/app/AppRouter.tsx"},
                          {case[-1].lower()}, case[-1], None]:
                self.assertIsNone(self.attempt(case, cited_paths=paths).module_id)
            self.assertIsNone(self.attempt(case, route=CASES[idx-1][4]).module_id)

    def test_host_may_be_selected_explicitly_without_child(self):
        for case in CASES:
            child, host = case[:2]
            self.assertEqual(self.attempt(case, candidate_ids=[host, child], action_ids=[host],
                                          cited_paths=()).module_id, host)
            self.assertIsNone(self.attempt(case, candidate_ids=[host], action_ids=[]).module_id)

    def test_same_host_wrong_tab(self):
        for tail in ("", "?tab=booking", "?tab=gift-card-center", "?tab=estimate&tab=estimate",
                     "?tab=ESTIMATE", "?tab=estimate#fragment", "?tab=%65stimate", "?tab=estimate&k=v"):
            self.assertIsNone(self.attempt(CASES[1], route=CASES[1][4].split("?")[0]+tail).module_id)

    def test_legacy_routes_and_model_hints_preserved(self):
        for case in CASES:
            child, _, actor, _, route, _ = case
            self.assertIsNone(self.legacy.resolve_webapp(candidate_ids=[child], actor=actor,
                                                        route=route, action_ids=[child]).module_id)
            for text in [route, route + " Webapp " + child]:
                self.assertEqual(self.legacy.prefilter(text, platform="webapp"),
                                 self.catalog.prefilter(text, platform="webapp"))
            m = self.catalog._get_module("fe_webapp", child)
            self.assertEqual(m, self.legacy._get_module("fe_webapp", child))
            self.assertNotIn("embedded", m)
        self.assertEqual(self.catalog.resolve_webapp(candidate_ids=["reviews"], actor="merchant",
                                                     route="/dashboard/reviews").module_id, "reviews")

    def test_forged_metadata_rejected_at_load(self):
        for field, val in [("host", "missing-host"), ("host", "reviews"), ("host", "dashboard-shell"),
                           ("actor", "merchant"), ("actor", "customer"), ("actor", "admin"),
                           ("route", "/o/*"), ("route", "/dashboard/*"), ("route", "/o/demo"),
                           ("source", "src/app/AppRouter.tsx"), ("source", "src/components/public/reviews"),
                           ("source", "src/components/public/reviews/../Wrong.tsx"),
                           ("source", "src/components/public/reviews/*.tsx"),
                           ("source", None), ("run", True)]:
            doc = copy.deepcopy(self.doc)
            primary(doc)[field] = val
            with self.subTest(field=field, val=val), self.assertRaises(code_catalog.CatalogError):
                code_catalog.load_document(doc, source="fixture")

    def test_duplicate_partial_empty_or_wrong_platform_metadata(self):
        for variant in ("empty", "duplicate", "missing", "app", "pin"):
            doc = copy.deepcopy(self.doc)
            items = rows(doc)["reviews"]["embedded"]
            if variant == "duplicate":
                items.extend(copy.deepcopy(items))
            elif variant == "empty":
                items.clear()
            elif variant == "missing":
                del items[0]["source"]
            elif variant == "pin":
                doc["fe"]["webapp"]["commit"] = "f" * 7
            else:
                other = copy.deepcopy(rows(doc)["reviews"])
                other["platforms"] = ["app"]
                doc["fe"]["app"]["modules"].append(other)
            with self.subTest(variant=variant), self.assertRaises(code_catalog.CatalogError):
                code_catalog.load_document(doc, source="fixture")

    def test_reject_nested_cycle_and_reused_child_source(self):
        for variant in ("cycle", "nested", "reused", "same_host"):
            doc = copy.deepcopy(self.doc)
            modules = rows(doc)
            public = primary(doc)
            if variant in ("cycle", "nested"):
                host = modules["oneqr-public-page"]
                parent = "reviews" if variant == "cycle" else "dashboard-shell"
                parent_route = "/dashboard/reviews" if variant == "cycle" else "/dashboard"
                host["actors"].append("merchant")
                host["embedded"] = [dict(actor="merchant", host=parent, route=parent_route,
                                         source="src/components/public/oneqr/OneQrLandingPage.tsx")]
                host["fe_paths"].append(host["embedded"][0]["source"])
            else:
                other = modules["pos-services-catalog"]
                other["actors"].append("public")
                other["fe_paths"].append(public["source"])
                if variant == "reused":
                    other["embedded"][0]["source"] = public["source"]
                else:
                    other["embedded"].append(dict(public, source=CASES[1][-1]))
            with self.subTest(variant=variant), self.assertRaises(code_catalog.CatalogError):
                code_catalog.load_document(doc, source="fixture")

    def test_literal_host_route_shadows_slug_before_role_matching(self):
        doc = copy.deepcopy(self.doc)
        rows(doc)["dashboard-shell"]["routes"].append("/o/reserved")
        catalog = code_catalog.load_document(doc, source="fixture")
        self.assertIsNone(catalog.resolve_webapp(candidate_ids=["reviews"], actor="public", route="/o/reserved",
                                                action_ids=["reviews"], cited_paths={CASES[0][-1]}).module_id)

    def test_terminal_resolution_uses_exact_child_excerpt_with_current_pins(self):
        cat = self.catalog
        pins = {t:dict(target=t, ref=ALLOWED_REFS[t], stale=False, sha40=cat.commits[t]) for t in ("be", "fe_webapp")}
        for child, _, actor, _, route, path in CASES:
            result = dict(platform="webapp", modules=[dict(target="fe_webapp", id=child)],
                          flow=[dict(target="fe_webapp", path=path)], excerpts=[])
            run = SimpleNamespace(outcome="ok", pins=pins, result=result, catalog_sha=cat.sha256)
            def resolve():
                return resolve_terminal_scope(cat, run, expected_pins=cat.commits,
                                              actor=actor, route=route, action_ids=[child])
            self.assertIsNone(resolve().module_id)
            result["excerpts"] = [dict(target="be", path=path)]
            self.assertIsNone(resolve().module_id)
            result["excerpts"] = [dict(target="fe_webapp", path=path)]
            self.assertEqual(resolve().module_id, child)
            run.catalog_sha = self.legacy.sha256
            self.assertIsNone(resolve().module_id)


class StaffCheckoutScopeTests(unittest.TestCase):
    host = "pos-tickets-checkout"
    origin = "src/components/dashboard/views/pos/"
    caller = origin + "PosOrderWorkspace.tsx"
    route = DESK.replace("estimate", "orderlist")
    parts = {"pos-loyalty": origin + "RewardRedemptionPanel.tsx",
             "pos-card-payments-refunds": origin + "PosPaymentStationPanel.tsx"}

    @classmethod
    def setUpClass(cls):
        doc = json.loads(code_catalog._packaged_path().read_bytes())
        doc["fe"]["webapp"]["commit"] = "f" * 40
        doc["be"]["commit"] = "b" * 40
        doc["fe"]["app"]["modules"] = []
        doc["be"]["modules"] = []
        web = doc["fe"]["webapp"]
        web["modules"] = [m for m in web["modules"] if m["id"] in [cls.host, *cls.parts]]
        for m in web["modules"]:
            m.update(be_modules=[], related=[], api_endpoints=[])
        scopes = rows(doc)
        scopes[cls.host]["routes"].append(cls.route)
        for key, path in cls.parts.items():
            scopes[key]["embedded"] = [dict(actor="staff", host=cls.host, route=cls.route, source=path,
                                             host_source=cls.caller)]
        cls.doc = doc

    def resolve(self, child, **changes):
        cat = code_catalog.load_document(self.doc, source="test")
        args = dict(actor="staff", route=self.route.replace(":businessId", "sample"),
                    candidate_ids=[self.host, *self.parts], action_ids=[child],
                    cited_paths=[self.caller, self.parts[child]])
        return cat.resolve_webapp(**(args | changes))

    def test_two_controls_need_independent_sources_and_action(self):
        for child, source in self.parts.items():
            other = next(v for k, v in self.parts.items() if k != child)
            self.assertEqual(self.resolve(child).module_id, child)
            for bad in (dict(action_ids=[]), dict(action_ids=list(self.parts)),
                        dict(candidate_ids=[self.host]), dict(candidate_ids=[child]),
                        dict(cited_paths=[source]), dict(cited_paths=[self.caller, other]),
                        dict(cited_paths=[self.caller]), dict(cited_paths=[]),
                        dict(actor="merchant"), dict(actor="customer"),
                        dict(route="/staff/salons/sample/front-desk?tab=completed"),
                        dict(route="/staff/salons/sample/front-desk?tab=orderlist&orderId=private")):
                with self.subTest(child=child, change=bad):
                    self.assertIsNone(self.resolve(child, **bad).module_id)

    def test_same_route_without_explicit_host_proof_is_rejected(self):
        for bad in (None, "", self.parts["pos-loyalty"], self.origin + "PosCompletedOrdersPanel.tsx",
                    "src/app/AppRouter.tsx", "src/../src/stub.tsx", "src/*", False):
            doc = copy.deepcopy(self.doc)
            entry = rows(doc)["pos-loyalty"]["embedded"][0]
            if bad is None:
                del entry["host_source"]
            else:
                entry["host_source"] = bad
            with self.subTest(bad=bad), self.assertRaises(code_catalog.CatalogError):
                code_catalog.load_document(doc, source="test")

    def test_terminal_record_cannot_substitute_a_flow_note_for_either_file(self):
        cat = code_catalog.load_document(self.doc, source="test")
        pins = {t: dict(target=t, ref=ALLOWED_REFS[t], stale=False, sha40=cat.commits[t])
                for t in ("be", "fe_webapp")}
        for child, source in self.parts.items():
            both = [dict(target="fe_webapp", path=p) for p in (source, self.caller)]
            result = dict(platform="webapp", modules=[dict(target="fe_webapp", id=k) for k in (self.host, child)],
                          flow=both, excerpts=[])
            run = SimpleNamespace(outcome="ok", pins=pins, result=result, catalog_sha=cat.sha256)
            for excerpts in ([], both[:1], both[1:], both):
                result["excerpts"] = excerpts
                selected = resolve_terminal_scope(cat, run, expected_pins=cat.commits, actor="staff",
                                                  route=self.route.replace(":businessId", "sample"),
                                                  action_ids=[child])
                self.assertEqual(selected.module_id, child if excerpts == both else None)

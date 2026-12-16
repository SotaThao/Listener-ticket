"""An explicit staff tab narrows source hints, never account or execution rights."""
import json
from pathlib import Path
import unittest

from tg_triage import code_catalog


TABS = {
    "booking": "pos-booking", "customer": "pos-customers", "report": "pos-reports",
    "turnboard": "pos-turn-board", "staff": "pos-turn-board",
    "orderlist": "pos-tickets-checkout", "estimate": "pos-tickets-checkout",
    "completed": "pos-tickets-checkout", "checkoutcustomer": "pos-tickets-checkout",
}
DESK = "/staff/salons/:businessId/front-desk"
ROOT = DESK.replace(":businessId", "fixture")


class StaffEntryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.baseline = code_catalog.load(live=False)
        path = Path(__file__).resolve().parents[1] / "assistant/nexora-modules.json"
        data = json.loads(path.read_bytes())
        modules = {item["id"]: item for item in data["fe"]["webapp"]["modules"]}
        for tab, key in TABS.items():
            modules[key]["routes"].append(f"{DESK}?tab={tab}")
        cls.review = code_catalog.load_document(data, source="fixture")

    def suggest(self, catalog, msg, limit=10):
        return catalog.prefilter("Webapp " + msg, platform="webapp", limit=limit)["fe_webapp"]

    def test_preserve_bare_links_and_keyword_scores(self):
        for msg in (ROOT, "/dashboard/pos", "POS booking", "Khách hàng và lịch hẹn",
                    ROOT + " pos-booking", ROOT + " báo cáo"):
            with self.subTest(msg=msg):
                self.assertEqual(self.suggest(self.review, msg), self.suggest(self.baseline, msg))

    def test_bare_front_desk_must_not_displace_the_other_screen(self):
        for second in ("/staff/calendar", "/staff/work-orders/fixture", "/dashboard/pos?tab=booking",
                       "/community", "/booking/fixture", "/dashboard/pos/settings/services"):
            for msg in (ROOT + " và " + second, second + " rồi " + ROOT):
                for limit in (1, 4, 10):
                    with self.subTest(msg=msg, limit=limit):
                        self.assertEqual(self.suggest(self.review, msg, limit),
                                         self.suggest(self.baseline, msg, limit))

    def test_explicit_staff_tab_ranks_first(self):
        for tab, expected in TABS.items():
            route = f"{ROOT}?tab={tab}"
            for msg in (route, "https://fixture.invalid" + route, route + ".", "(" + route + "),"):
                with self.subTest(route=msg):
                    hits = self.suggest(self.review, msg)
                    self.assertEqual(hits[0]["id"], expected)
                    self.assertGreaterEqual(hits[0]["score"], 200)
                    self.assertEqual(self.review.resolve_webapp(
                        actor="staff", route=route, candidate_ids=[h["id"] for h in hits]).module_id, expected)

    def test_two_tabs_remain_separate(self):
        for x, y in (("booking", "report"), ("staff", "customer"), ("estimate", "booking")):
            for a, b in ((x, y), (y, x)):
                msg = f"{ROOT}?tab={a} {ROOT}?tab={b}"
                hits = self.suggest(self.review, msg)
                self.assertEqual({h["id"] for h in hits[:2]}, {TABS[x], TABS[y]})

    def test_staff_and_matching_candidate_required(self):
        ids = sorted(set(TABS.values()))
        for tab, expected in TABS.items():
            route = f"{ROOT}?tab={tab}"
            wrong = [key for key in ids if key != expected]
            for candidates, actions in (([], ()), (wrong, ()), (wrong, (expected,)),
                                        (ids, (wrong[0],)), (ids, (expected, wrong[0]))):
                with self.subTest(tab=tab, candidates=candidates, actions=actions):
                    result = self.review.resolve_webapp(actor="staff", route=route,
                                                        candidate_ids=candidates, action_ids=actions)
                    self.assertIsNone(result.module_id)
            for other in ("merchant", "customer", "public", "", None):
                for actions in ((), (expected,)):
                    self.assertIsNone(self.review.resolve_webapp(
                        actor=other, route=route, candidate_ids=ids, action_ids=actions).module_id)

    def test_malformed_or_conflicting_selector_gets_no_new_route_bonus(self):
        for tail in ("?tab=", "?tab=unknown", "?tab=booking&tab=staff", "?section=booking",
                     "?tab=%62ooking", "?tab=booking&section=booking", "?tab=gift-card-center",
                     "?tab=Booking", "?TAB=booking", "?tab=booking&other=value", "?tab=booking#part"):
            with self.subTest(tail=tail):
                route = ROOT + tail
                self.assertEqual(self.suggest(self.review, route), self.suggest(self.baseline, route))
                self.assertIsNone(self.review.resolve_webapp(
                    actor="staff", route=route, candidate_ids=["pos-booking"], action_ids=["pos-booking"]
                ).module_id)

    def test_incomplete_paths_cannot_select(self):
        for route in (None, "", ROOT, ROOT.replace("fixture", "") + "?tab=booking",
                      ROOT.replace("fixture", "..") + "?tab=booking", DESK + "?tab=booking",
                      ROOT + "/extra?tab=booking", ROOT + "2?tab=booking"):
            with self.subTest(route=route):
                self.assertIsNone(self.review.resolve_webapp(
                    actor="staff", route=route, candidate_ids=["pos-booking"], action_ids=["pos-booking"]
                ).module_id)

    def test_no_misattribution_to_another_booking_surface(self):
        for path, role, expected in (
            ("/dashboard/pos?tab=booking", "merchant", "pos-booking"),
            ("/staff/calendar", "staff", "staff-work-orders-calendar"),
            ("/booking/fixture", "public", "public-booking"),
        ):
            hits = self.suggest(self.review, path)
            self.assertEqual(hits, self.suggest(self.baseline, path))
            found = self.review.resolve_webapp(actor=role, route=path, candidate_ids=[x["id"] for x in hits])
            self.assertEqual(found.module_id, expected)

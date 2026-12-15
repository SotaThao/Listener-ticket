"""Module association for the offline CodeGraph counter. No file or HTTP access."""
import unittest
from pathlib import Path
from unittest.mock import patch

import compare_codegraph as cg

CTRL = "backend/src/Web/Controllers/Merchant/SalesController.cs"
SALE = "backend/src/Application/Features/Sales/GetSale.cs"
OTHER = "backend/src/Application/Features/Orders/GetOrder.cs"
VIEW = "src/views/SalesView.tsx"
ROUTER = "src/router.tsx"


def part(target, modules):
    repo, branch, _ = cg.TARGETS[target]
    return {"repo": repo, "branch": branch, "commit": "a" * 40, "modules": modules}


class CompareCodegraphTests(unittest.TestCase):
    def setUp(self):
        self.catalog = {
            "be": part("be", [
                {"id": "sales", "be_paths": [SALE], "controllers": [CTRL]},
                {"id": "orders", "be_paths": [OTHER]},
            ]),
            "fe": {
                "webapp": part("fe_webapp", [{"id": "sales", "fe_paths": [VIEW]}]),
                "app": part("fe_app", [{"id": "orders", "fe_paths": ["src/Order.tsx"]}]),
            },
        }
        self.catalog["fe"]["webapp"]["router_files"] = [ROUTER]
        self.path = Path("unused-projection.json")

    def counts(self, anchor, edge, *, target="be", status="observed"):
        targets = {key: {"anchors": []} for key in cg.TARGETS}
        targets[target]["anchors"].append({
            "anchor": {"path": anchor}, "status": status,
            "edges": [{"path": edge}],
        })
        with patch.object(cg, "read_projection", return_value={"targets": targets}):
            report = cg.compare(self.path, self.catalog)
        self.assertEqual(report["http_links"], "unverified_by_codegraph")
        return report["targets"][target]

    def test_controller_and_feature_share_module(self):
        counts = self.counts(CTRL, SALE)
        self.assertEqual(counts["same_module"], 1)
        self.assertEqual(counts["different_modules"], 0)
        self.assertEqual(counts["unmapped_paths"], 0)
        self.assertEqual(self.counts(SALE, CTRL)["same_module"], 1)

    def test_duplicate_controller_is_counted_once(self):
        self.catalog["be"]["modules"][0]["be_paths"].append(CTRL)
        self.assertEqual(self.counts(CTRL, SALE)["same_module"], 1)
        self.assertEqual(self.counts(CTRL.replace("Merchant/", "Admin/"), SALE)["unmapped_paths"], 1)

    def test_edge_into_legacy_module(self):
        self.assertEqual(self.counts(CTRL, OTHER)["different_modules"], 1)
        self.assertEqual(self.counts(OTHER, OTHER)["same_module"], 1)

    def test_controller_case_and_sibling_are_not_owned(self):
        for path in (CTRL.lower(), CTRL.replace("Sales", "SalesHistory")):
            with self.subTest(path=path):
                self.assertEqual(self.counts(path, SALE)["unmapped_paths"], 1)

    def test_unverified_anchor_does_not_count_edges(self):
        counts = self.counts(CTRL, SALE, status="unverified")
        self.assertEqual(counts["unverified_anchors"], 1)
        self.assertEqual(counts["same_module"], 0)
        self.assertEqual(counts["different_modules"], 0)

    def test_shared_router_is_not_fe_ownership(self):
        self.assertEqual(self.counts(ROUTER, VIEW, target="fe_webapp")["unmapped_paths"], 1)

    def test_projection_pin_rejection_stops_comparison(self):
        with patch.object(cg, "read_projection", return_value=None) as read:
            self.assertEqual(cg.compare(self.path, self.catalog), {"status": "projection_expired_or_pin_mismatch"})
            read.assert_called_once_with(self.path, {k: "a" * 40 for k in cg.TARGETS})

    def test_controller_must_be_a_list_of_paths(self):
        for invalid in (CTRL, None, [None], {"file": CTRL}):
            with self.subTest(invalid=invalid), self.assertRaises((ValueError, TypeError)):
                self.catalog["be"]["modules"][0]["controllers"] = invalid
                self.counts(CTRL, SALE)


if __name__ == "__main__":
    unittest.main()

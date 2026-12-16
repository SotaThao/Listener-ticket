"""TC-21 negative controls for the inventory review command."""

from copy import deepcopy
from unittest.mock import patch
import unittest

from webapp_inventory import inspect_inventory
from audit_webapp import compare, matrix_rows, revision, tree, unique


HEADER = """| Mã module | Vai tham khảo | Điểm vào mẫu | TC-23 |
|---|---|---|---|
"""
BODY = """| `one` | public | `/one` | Chờ |
| `two` | staff | `/two` | Chờ |
"""


class CoverageTests(unittest.TestCase):
    def setUp(self):
        self.web = dict(router_files=["src/App.tsx"], shared_paths=["src/base.ts"],
                        modules=[dict(id=key, actors=[actor], routes=["/" + key],
                                      fe_paths=["src/" + key], be_modules=[{"be": "common"}])
                                 for key, actor in [("one", "public"), ("two", "staff")]])
        self.tree = dict.fromkeys(["src/App.tsx", "src/base.ts", "src/one/OneView.tsx",
                                   "src/two/TwoPage.tsx"], "oid")
        self.rows = matrix_rows(HEADER + BODY)

    def findings(self, *, web=None, rows=None, tree=None):
        return compare(self.web if web is None else web, self.rows if rows is None else rows,
                       self.tree, self.tree if tree is None else tree)[1]

    def test_complete_and_reordered(self):
        self.assertFalse(self.findings(rows=self.rows[::-1]))

    def test_embedded_source_must_exist_and_binding_changes_require_review(self):
        prior = deepcopy(self.web)
        entry = dict(host="two", actor="public", route="/two", source="src/one/Lost.tsx")
        self.web["modules"][0]["embedded"] = [entry]
        issues = compare(self.web, self.rows, self.tree, self.tree, prior=prior)[1]
        self.assertEqual(issues["missing_embedded_source"], ["src/one/Lost.tsx"])
        self.assertEqual(issues["changed_embedded_review"], ["one"])
        entry["source"] = "src/one/OneView.tsx"
        self.assertFalse(self.findings())
        self.assertEqual(compare(prior, self.rows, self.tree, self.tree, prior=self.web)[1],
                         {"changed_embedded_review": ["one"]})

    def test_missing_extra_and_duplicate_rows(self):
        self.assertEqual(self.findings(rows=self.rows[1:])["missing_matrix"], ["one"])
        broken = self.findings(rows=[self.rows[0]] * 2)
        self.assertEqual(broken["duplicate_matrix"], ["one"])
        self.assertEqual(broken["missing_matrix"], ["two"])
        self.web["modules"] += self.web["modules"][:1]
        self.assertEqual(self.findings()["duplicate_catalog"], ["one"])

    def test_same_count_substitution_and_swap(self):
        swapped = matrix_rows(HEADER + BODY.replace("`one`", "`other`"))
        broken = self.findings(rows=swapped)
        self.assertEqual((broken["extra_matrix"], broken["missing_matrix"]), (["other"], ["one"]))
        rows = [(name, *self.rows[1-i][1:]) for i, (name, *_) in enumerate(self.rows)]
        self.assertEqual(self.findings(rows=rows)["actor_or_sample_mismatch"], ["one", "two"])

    def test_empty_inputs_do_not_pass(self):
        self.web["modules"] = []
        self.assertEqual(self.findings(rows=[])["empty"], ["catalog", "matrix"])

    def test_new_module_or_screen_outside_catalog(self):
        new = "src/other/NewView.tsx"
        issues = self.findings(tree={**self.tree, new: "oid2"})
        self.assertEqual(issues["unowned_views_review"], [new])
        self.assertEqual(issues["unowned_code_changes_review"], [new])
        self.assertEqual(issues["added_components_review"], [new])

    def test_router_renamed_and_screen_deleted(self):
        tree = dict(self.tree)
        tree["src/routes/new.ts"] = tree.pop("src/App.tsx")
        tree.pop("src/two/TwoPage.tsx")
        issues = self.findings(tree=tree)
        self.assertEqual(issues["no_source_module"], ["two"])
        self.assertEqual(issues["missing_source"], ["src/App.tsx", "src/two"])
        self.assertEqual(issues["routing_review"], ["src/App.tsx", "src/routes/new.ts"])

    def test_malformed_rows_and_duplicate_keys(self):
        for text in (BODY, HEADER + BODY.replace("`one`", " "), HEADER + BODY.replace("public", "staff, staff")):
            with self.assertRaises(ValueError):
                matrix_rows(text)
        with self.assertRaises(ValueError):
            unique([("id", "one"), ("id", "two")])

    def test_shared_bucket_cannot_claim_a_view(self):
        view = "src/components/loose/NewView.tsx"
        widget = "src/components/loose/Widget.tsx"
        files = {**self.tree, view: "v", widget: "w"}
        web = deepcopy(self.web)
        web["shared_paths"].append("src/components/loose/")
        _, issues = compare(web, self.rows, self.tree, files, prior=self.web)
        self.assertEqual(issues["unowned_views_review"], [view])
        self.assertEqual(issues["shared_unowned_views_review"], [view])
        for key in ("added_components_review", "unowned_code_changes_review", "unowned_components_review"):
            self.assertEqual(issues[key], [view, widget])
        # A fresh generator at the current tree hides no view, even with no diff.
        _, same = compare(web, self.rows, files, files)
        self.assertEqual(same["unowned_views_review"], [view])
        self.assertEqual(same["unowned_components_review"], [view, widget])
        self.assertNotIn("added_components_review", same)
        web["modules"][0]["fe_paths"].append("src/components/loose")
        self.assertFalse(compare(web, self.rows, files, files)[1])

    def test_router_is_not_an_owner(self):
        new = "src/app/AuthRoute.tsx"
        web = dict(self.web, router_files=["src/App.tsx", new])
        files = {**self.tree, new: "oid"}
        issues = compare(web, self.rows, files, files)[1]
        self.assertEqual(issues["unowned_views_review"], [new])
        self.assertNotIn("shared_unowned_views_review", issues)

    def test_id_replaced_in_both_inputs_is_still_detected(self):
        web = deepcopy(self.web)
        web["modules"][0]["id"] = "new"
        rows = [("new", *self.rows[0][1:]), self.rows[1]]
        _, issues = compare(web, rows, self.tree, self.tree, prior=self.web)
        self.assertEqual(issues, {"added_module_ids_review": ["new"], "lost_module_ids_review": ["one"]})

    def test_baseline_paths_and_current_ownership_are_separate(self):
        web = deepcopy(self.web)
        web["modules"][1]["fe_paths"] = ["src/other", "src/absent"]
        files = {p: oid for p, oid in self.tree.items() if "/two/" not in p}
        files["src/other/TwoView.tsx"] = "new"
        _, issues = compare(web, self.rows, self.tree, files, prior=self.web)
        self.assertEqual(issues["missing_source"], ["src/absent"])
        self.assertEqual(issues["baseline_missing_source_review"], ["src/two"])
        self.assertEqual(issues["changed_bindings_review"], ["two"])
        self.assertNotIn("unowned_views_review", issues)

    def test_swapped_paths_and_empty_prior(self):
        web = deepcopy(self.web)
        first, second = web["modules"]
        first["fe_paths"], second["fe_paths"] = second["fe_paths"], first["fe_paths"]
        _, issues = compare(web, self.rows, self.tree, self.tree, prior=self.web)
        self.assertEqual(issues["changed_bindings_review"], ["one", "two"])
        with self.assertRaises(ValueError):
            compare(web, self.rows, self.tree, self.tree, prior=dict(self.web, modules=[]))

    def test_reject_unsafe_baseline_and_tree_names(self):
        with patch("audit_webapp.git", return_value="b" * 40) as reader:
            with self.assertRaises(ValueError):
                revision("repo", {"commit": "--all"})
            reader.assert_not_called()
            with self.assertRaises(ValueError):
                revision("repo", {"commit": "a" * 7})
            reader.assert_called_once_with("repo", "rev-parse", "--verify", "--end-of-options",
                                           "aaaaaaa^{commit}")
        for name in ("src/../escape", "src/x\ninjected", "src/.env"):
            with patch("audit_webapp.git", return_value="100644 blob oid\t" + name + "\0"):
                with self.assertRaises(ValueError):
                    tree("repo", "b" * 40)

    def test_roles_routes_and_path_boundaries(self):
        web = deepcopy(self.web)
        web["modules"][1].update(actors=["merchant"], fe_paths=["src/tw"])
        issues = self.findings(web=web)
        self.assertEqual(issues["actor_or_sample_mismatch"], ["two"])
        self.assertEqual(issues["no_source_module"], ["two"])
        self.assertEqual(issues["unowned_views_review"], ["src/two/TwoPage.tsx"])


class InventoryTests(unittest.TestCase):
    def setUp(self):
        self.a = "src/components/alpha/AlphaView.tsx"
        self.b = "src/components/common/SharedView.tsx"
        self.web = {"commit": "a" * 40, "shared_paths": ["src/components/common/"],
                    "modules": [{"id": "alpha", "fe_paths": [self.a]},
                                {"id": "beta", "fe_paths": ["src/beta/"]}]}
        self.now = {p: "100644 blob " + oid * 40
                    for p, oid in ((self.a, "b"), (self.b, "c"))}
        self.inv = {"pin": self.web["commit"], "entries": {
            self.a: {"kind": "module", "owners": ["alpha"], "blob": "b" * 40},
            self.b: {"kind": "shared", "owners": ["alpha", "beta"], "blob": "c" * 40},
        }}

    def test_control_and_no_mutation(self):
        args = self.web, self.now, self.inv
        before = deepcopy(args)
        self.assertFalse(inspect_inventory(*args))
        self.assertEqual(args, before)

    def test_wrong_pin_or_missing_entry(self):
        bad = deepcopy(self.inv)
        bad["pin"] = "d" * 40
        self.assertTrue(inspect_inventory(self.web, self.now, bad))
        bad = deepcopy(self.inv)
        del bad["entries"][self.b]
        self.assertTrue(inspect_inventory(self.web, self.now, bad))

    def test_reject_unsubstantiated_ownership(self):
        for path, patch in (
            (self.a, {"blob": "f" * 40}), (self.a, {"owners": ["beta"]}),
            (self.a, {"owners": ["unknown"]}), (self.a, {"kind": "other"}),
            (self.a, {"kind": "test", "owners": []}),
            (self.b, {"owners": ["alpha", "alpha"]}),
            (self.b, {"kind": "module", "owners": ["alpha"]}),
            (self.b, {"owners": []}), (self.b, {"kind": "dev"}), (self.b, {"kind": "no-entry"}),
        ):
            with self.subTest(path=path, patch=patch):
                bad = deepcopy(self.inv)
                bad["entries"][path].update(patch)
                self.assertTrue(inspect_inventory(self.web, self.now, bad))

    def test_broad_parent_must_not_take_over_shared_files(self):
        self.web["modules"][0]["fe_paths"].append("src/components")
        self.assertTrue(inspect_inventory(self.web, self.now, self.inv))


if __name__ == "__main__":
    unittest.main()

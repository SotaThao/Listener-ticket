import hashlib
import json
import os
import tempfile
import unittest
import unicodedata
from pathlib import Path
from unittest.mock import patch

from tg_triage import code_catalog
from tg_triage.code_catalog import CatalogError, load, normalize_vi
from tg_triage.code_tools import ALLOWED_REFS, GITHUB_REPOS, TARGETS, CaseTools


def _section(target, modules):
    result = dict(repo=GITHUB_REPOS[target],
                  branch=ALLOWED_REFS[target].rsplit("/", 1)[1],
                  commit="a" * 7, modules=modules)
    if target != "be":
        result["platform"] = target.removeprefix("fe_")
    return result


def example():
    be = dict(id="server-fixture", name_vi="Đặt lịch", keywords=["lễ tân"],
              be_paths=["backend/{Bookings,Appointments*}"],
              api_routes=["/api/v1/salon/{id:guid}/bookings"], entities=["BookingSlot"],
              fe_modules={"app": ["app-fixture"], "webapp": ["web-fixture"]})
    web = dict(id="web-fixture", name_vi="Đặt hẹn", keywords=["đặt lịch"], platforms=["webapp"],
               fe_paths=["src/Booking.tsx"], routes=["/booking/:businessSlug"],
               api_endpoints=["POST /api/v1/salon/:id/bookings"], be_modules=[dict(be=be["id"], endpoints=1)])
    app = dict(id="app-fixture", name_vi="Đặt hẹn trên App", keywords=["đặt lịch"], platforms=["app"],
               fe_paths=["src/AppBooking.tsx"], native_paths=["android/", "ios/"], routes=["/booking/:businessSlug"],
               api_endpoints=["POST /api/v1/salon/:id/bookings"], be_modules=[dict(be=be["id"], endpoints=1)])
    return dict(version=2, be=_section("be", [be]),
                fe=dict(webapp=_section("fe_webapp", [web]), app=_section("fe_app", [app])))


class PackagedCatalogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = load(live=True)

    def test_packaged_catalog_tracks_exact_source_bytes(self):
        self.assertEqual(self.catalog.source, "packaged")
        packaged = code_catalog._packaged_path()
        self.assertEqual(self.catalog.sha256, hashlib.sha256(packaged.read_bytes()).hexdigest())
        docs = Path(__file__).resolve().parents[2] / "Docs" / "02-engineering"
        canonical = docs / "code-repro-noissue_module-catalog_261202_v1.0.0.json"
        if canonical.is_file():  # the installed test layout has no design docs
            self.assertEqual(packaged.read_bytes(), canonical.read_bytes())
        self.assertEqual(set(self.catalog.commits), set(TARGETS))
        self.assertIsNotNone(self.catalog._get_module("fe_app", "app-native-shell"))

    def test_normalized_text_routes_api_entities_and_platform_limit(self):
        self.assertEqual(normalize_vi("  ĐẶT   LỊCH cho thợ  "), "dat lich cho tho")
        accented = self.catalog.prefilter("quầy lễ tân thêm dịch vụ", platform="both")
        self.assertEqual(accented, self.catalog.prefilter("quay le tan them dich vu", platform="both"))
        self.assertIn("pos-front-desk-tickets", [row["id"] for row in accented["be"]])
        scores = [row["score"] for row in accented["be"]]
        self.assertTrue(all(type(score) is int and score > 0 for score in scores))
        self.assertEqual(scores, sorted(scores, reverse=True))
        web = self.catalog.prefilter("https://fixture.invalid/login?next=/ignored", platform="webapp")
        self.assertNotIn("fe_app", web)
        self.assertEqual(web["fe_webapp"][0]["id"], "auth-login")
        be = self.catalog.prefilter("POST /api/v1/merchant/pos/fake-fixture/orders/tips", platform="be")
        self.assertEqual(be["be"][0]["id"], "pos-front-desk-tickets")
        entity = self.catalog.prefilter("PosOrderStaffTip", platform="be")
        self.assertEqual(entity["be"][0]["id"], "pos-front-desk-tickets")
        app = self.catalog.prefilter("pos", platform="app", limit=90)
        self.assertEqual(app.keys(), {"be", "fe_app"})
        self.assertTrue(all(len(rows) <= 10 for rows in app.values()))

    def test_selection_expands_known_catalog_links_and_preserves_paths(self):
        ids = self.catalog.expand_links({"fe_webapp": ["pos-tickets-checkout"]})
        self.assertIn("pos-front-desk-tickets", ids["be"])
        self.assertFalse(ids["fe_app"])
        paths = self.catalog.scope_paths("be", ids["be"])
        self.assertIn("backend/src/Application/Features/Pos/Orders", paths)
        self.assertEqual(paths, tuple(sorted(set(paths))))

    def test_market_keyword_requires_the_accented_word(self):
        modules = {"be": "community-groups-marketplace", "fe_webapp": "community-marketplace",
                   "fe_app": "community-marketplace"}
        for query, scores in (
            ("cho khách", []),
            ("Điểm tích lũy và quà không cộng cho khách", []),
            ("Bán thẻ cho khách xong không thấy số dư", []),
            ("chợ cho khách", [6]),
            ("cho khach", [6]),
        ):
            with self.subTest(query=query):
                rows = self.catalog.prefilter(query, platform="both")
                for target, module in modules.items():
                    self.assertEqual([row["score"] for row in rows[target] if row["id"] == module], scores)

    def test_accent_ratio_counts_only_vietnamese_letter_words(self):
        noise = (" 50 0$ POS123 8cff70ab choKhach ChoKhach cho_khach cho-khach "
                 "https://cho.vn/cho/khach cho.vn/cho server click checkout")
        exact_boundary = unicodedata.normalize("NFD", "chợ cho bán thue")
        self.assertTrue(code_catalog._uses_accented_keywords(exact_boundary))
        self.assertTrue(code_catalog._uses_accented_keywords(exact_boundary + noise))
        self.assertFalse(code_catalog._uses_accented_keywords(exact_boundary + " nhom" + noise))
        self.assertFalse(code_catalog._uses_accented_keywords(noise))

    def test_single_words_keep_diacritics_and_multiword_phrases_fold(self):
        document = example()
        document["be"]["modules"][0]["keywords"] = ["bán", "thẻ quà tặng"]
        catalog = code_catalog._catalog(document, source="fixture", digest="")
        for query in ("bán", "BÁN", unicodedata.normalize("NFD", "bán"), "ban"):
            with self.subTest(query=query):
                row, = catalog.prefilter(query, platform="be")["be"]
                self.assertEqual((row["score"], row["matched_keyword_words"]), (6, 1))
        for query in ("bạn", "ban ơn", "bánh"):
            with self.subTest(query=query):
                self.assertEqual(catalog.prefilter(query, platform="be")["be"], [])
        row, = catalog.prefilter("the qua tang", platform="be")["be"]
        self.assertEqual((row["score"], row["matched_keyword_words"]), (12, 3))

    def test_packaged_controller_is_in_scope_and_tool_metadata(self):
        module = "pos-front-desk-tickets"
        controller = "backend/src/Web/Controllers/Merchant/PosOrdersController.cs"
        self.assertIn(controller, self.catalog.scope_paths("be", (module,)))
        tools = CaseTools({}, {}, self.catalog)
        result = tools.call("get_module", {"target": "be", "id": module})
        self.assertIn(controller, result["untrusted_data"]["module"]["controllers"])

    def test_clean_paths_keeps_every_packaged_code_path(self):
        document = json.loads(code_catalog._packaged_path().read_bytes())
        sections = {"be": document["be"], **{"fe_" + k: v for k, v in document["fe"].items()}}
        expected = {
            "be": {"be_paths": 1146, "controllers": 325},
            "fe_webapp": {"fe_paths": 1411, "router_files": 22, "shared_paths": 81},
            "fe_app": {"fe_paths": 1421, "native_paths": 2, "router_files": 23, "shared_paths": 79},
        }
        for target, fields in expected.items():
            section = sections[target]
            for field, count in fields.items():
                with self.subTest(target=target, field=field):
                    raw = section.get(field, [p for row in section["modules"] for p in row.get(field, ())])
                    cleaned = code_catalog._clean_paths(raw)
                    self.assertEqual(len(raw), count)
                    self.assertEqual(len(cleaned), count)
                    self.assertEqual(cleaned, [p.removesuffix("/") for p in raw])
            if target != "be":
                for row in section["modules"]:
                    self.assertTrue(set(section["router_files"]) <= set(self.catalog.scope_paths(target, [row["id"]])))
                self.assertEqual(self.catalog.scope_paths(target, ()), ())

    def test_slash_in_prose_is_not_a_root_route_but_an_explicit_url_is(self):
        query = "thanh toán hoàn tiền"
        self.assertEqual(self.catalog.prefilter(query, platform="both"),
                         self.catalog.prefilter("thanh toán / hoàn tiền", platform="both"))
        self.assertFalse(any(self.catalog.prefilter("/", platform="both").values()))
        self.assertTrue(self.catalog.prefilter("https://fixture.invalid/", platform="webapp")["fe_webapp"])


class OverrideCatalogTests(unittest.TestCase):
    def setUp(self):
        fixture = tempfile.TemporaryDirectory(prefix="catalog-fixture-")
        self.addCleanup(fixture.cleanup)
        self.root = Path(fixture.name).resolve()
        self.file = self.root / "fixture-catalog.json"

    def write(self, document, path=None):
        raw = json.dumps(document, ensure_ascii=False).encode("utf-8")
        (path or self.file).write_bytes(raw)
        return hashlib.sha256(raw).hexdigest()

    def test_override_requires_matching_live_digest_and_fingerprints_exact_bytes(self):
        digest = self.write(example())
        with self.assertRaisesRegex(CatalogError, "^digest_required$"):
            load(self.file, live=True)
        for live in (False, True):
            with self.assertRaisesRegex(CatalogError, "^digest_mismatch$"):
                load(self.file, expected_sha256="0" * 64, live=live)
        valid = load(self.file, expected_sha256=digest, live=True)
        self.assertEqual((valid.source, valid.sha256), ("override", digest))
        self.assertEqual(load(self.file, live=False).sha256, digest)
        self.file.write_bytes(self.file.read_bytes() + b"\n")
        with self.assertRaisesRegex(CatalogError, "^digest_mismatch$"):
            load(self.file, expected_sha256=digest, live=True)
        self.assertEqual(valid.sha256, digest)

    def test_schema_duplicates_bad_paths_and_broken_links_fail_closed(self):
        document = example()
        document["be"]["modules"].append(document["be"]["modules"][0])
        self.write(document)
        with self.assertRaisesRegex(CatalogError, "^duplicate_id$"):
            load(self.file, live=False)
        document = example()
        document["fe"]["app"]["modules"][0]["be_modules"][0]["be"] = "missing-fixture"
        self.write(document)
        with self.assertRaisesRegex(CatalogError, "^missing_link$"):
            load(self.file, live=False)
        for path in ("/outside", "backend/../outside", "src\\sample", "backend/{one,,two}", "backend//"):
            document = example()
            document["be"]["modules"][0]["be_paths"] = [path]
            self.write(document)
            with self.assertRaisesRegex(CatalogError, "^invalid_path$"):
                load(self.file, live=False)
        self.file.write_bytes(b'{"be": {}, "be": {}}')
        with self.assertRaisesRegex(CatalogError, "^duplicate_key$"):
            load(self.file, live=False)

    def test_metadata_paths_routes_and_free_text_are_filtered(self):
        document = example()
        row = document["be"]["modules"][0]
        row["be_paths"] += ["backend/{safe,.eNv}/fake", "src/.git/config", "src/Password=fake",
                            "src/user@example.invalid"]
        row["controllers"] = ["safe/FixtureController.cs", "unsafe/ApiKey=fake"]
        row["api_routes"] += ["/src/%2EEnv", "https://fake:pretend@fixture.invalid/api",
                              "/api/sample?sig=fake-sas&r=read"]
        row["keywords"] += ["ClientSecret: fake-short", "user@example.invalid"]
        self.write(document)
        catalog = load(self.file, live=False)
        clean = catalog._get_module("be", "server-fixture")
        self.assertEqual(clean["be_paths"], ["backend/{Bookings,Appointments*}", "src/user@example.invalid"])
        self.assertEqual(clean["controllers"], ["safe/FixtureController.cs"])
        rendered = json.dumps(clean, ensure_ascii=False)
        for omitted in (".eNv", "%2EEnv", ".git/config", "Password=fake", "pretend", "fake-sas", "fake-short"):
            self.assertNotIn(omitted, rendered)
        self.assertIn("user@example.invalid", clean["keywords"])
        self.assertIn("[ĐÃ CHE]", rendered)
        self.assertEqual(catalog.scope_paths("fe_app", ("app-fixture",)), ("android", "ios", "src/AppBooking.tsx"))
        self.assertEqual(catalog.expand_links({"be": ["server-fixture"]}), {
            "be": ("server-fixture",), "fe_app": ("app-fixture",), "fe_webapp": ("web-fixture",),
        })

    def test_relative_directory_and_noncanonical_override_paths_are_denied(self):
        self.write(example())
        (self.root / "alias").mkdir()
        for path in (self.file.name, self.root, self.root / "alias" / ".." / self.file.name):
            with self.subTest(path=path), self.assertRaisesRegex(CatalogError, "^invalid_override_path$"):
                load(path, live=False)

    @unittest.skipUnless(os.name == "posix", "POSIX ownership modes and unprivileged symlink fixtures")
    def test_override_denies_symlink_and_group_writable_file(self):
        self.write(example())
        alias = self.root / "link.json"
        alias.symlink_to(self.file)
        self.file.chmod(0o664)
        for path in (alias, self.file):
            with self.assertRaisesRegex(CatalogError, "^invalid_override_path$"):
                load(path, live=False)

    def test_installed_catalog_uses_prefix_share_when_source_absent(self):
        installed = self.root / "prefix" / "share" / "tg-triage" / "assistant" / "nexora-modules.json"
        installed.parent.mkdir(parents=True)
        digest = self.write(example(), installed)
        fake_module = self.root / "site" / "lib" / "tg_triage" / "code_catalog.py"
        with (patch.object(code_catalog, "__file__", str(fake_module)),
              patch.object(code_catalog.sys, "prefix", str(self.root / "prefix"))):
            self.assertEqual(load(live=True).sha256, digest)

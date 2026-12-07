import copy
import unittest
from dataclasses import asdict, fields
from functools import partial

from tg_triage.code_tools import ALLOWED_REFS, Pin, ReadLedger
from tg_triage.evidence_format import (
    BODY_MAX_CHARS, CONTRACT, EVIDENCE_MAX_BYTES, MAX_EXCERPTS, MAX_EXCERPT_LINES,
    MAX_FLOW, MAX_QUESTIONS, MAX_TEXT, EvidenceContractError, EvidenceTooLarge, ReproResult,
    code_link, compose_body, compute_delta, evidence_marker, render_evidence, render_update,
    published_create_projection, status_target, update_marker, validate_result,
)


SHA = "0123456789abcdef0123456789abcdef89abcdef"
PATH = "src/Lịch hẹn #?% (m).ts"
SOURCE = "<!-- tg:-1001234567890:42 -->"


def location(*, path=PATH, line=3, target="be", symbol="BookSlot", note="Xử lý lịch hẹn"):
    return dict(target=target, path=path, line=line, symbol=symbol, note=note)


def raw_result():
    return dict(
        contract=CONTRACT, platform="webapp", platform_reason="Báo lỗi trên web",
        modules=[dict(target="be", id="fixture", reason="Điểm nối")], searched_scope="repo",
        conclusion="matched", confidence="high", flow=[location()], cause="Lỗi tiền điều kiện.",
        change_points=[], impact="", excerpts=[], questions=["Ca xảy ra khi nào?"],
        needs_runtime_check=True,
    )


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.pins = {"be": Pin("be", SHA, ALLOWED_REFS["be"], True)}
        self.ledger = ReadLedger()
        self.ledger._record("be", SHA, PATH, 1, 45)

    def validate(self, raw, **kwargs):
        kwargs.setdefault("selected_modules", {"be": ("fixture",)})
        return validate_result(raw, self.ledger, pins=kwargs.pop("pins", self.pins), **kwargs)

    def render(self, result, **kwargs):
        return render_evidence(result, run_id="fixture-1", pins=self.pins, ledger=self.ledger, **kwargs)

    def update(self, previous, current, **kwargs):
        return render_update(previous, current, job_id="fixture-job", pins=self.pins, ledger=self.ledger, **kwargs)

    def test_contract_is_strict_and_scope_is_host_owned(self):
        result = self.validate(raw_result(), kind="bug")
        self.assertEqual({field.name for field in fields(ReproResult)}, set(raw_result()))
        self.assertEqual(result.searched_scope, "modules")  # the model claimed repo
        self.assertEqual(self.validate(raw_result(), searched_scope="repo").searched_scope, "repo")
        for overrides in (
            {"contract": "code_repro/v2"}, {"status": "Todo"}, {"platform": "live"},
            {"confidence": True}, {"searched_scope": "all"}, {"needs_runtime_check": 1},
            {"cause": "x" * (MAX_TEXT + 1)}, {"flow": [location()] * (MAX_FLOW + 1)},
            {"questions": ["?"] * (MAX_QUESTIONS + 1)}, {"flow": [location(line=True)]},
            {"flow": [location(line=0)]}, {"modules": [{"target": "be", "id": "x y", "reason": ""}]},
            {"conclusion": "technical_error"},
        ):
            with self.subTest(overrides=list(overrides)), self.assertRaises(EvidenceContractError):
                self.validate(raw_result() | overrides)
        with self.assertRaisesRegex(EvidenceContractError, "^invalid_contract$"):
            self.validate(raw_result(), kind="task")
        with self.assertRaisesRegex(EvidenceContractError, "^missing_questions$"):
            self.validate(raw_result() | {"conclusion": "need_info", "questions": []})
        one = self.validate(raw_result(), selected_modules={"be": ["unrelated-fixture"]})
        self.assertEqual(one.modules, ())

    def test_published_baseline_ignores_locations_omitted_from_the_body(self):
        result = self.validate(raw_result() | {'flow': [location(), location(line=4, symbol='OtherSlot')]})
        full = self.render(result)
        omitted = next(line for line in full.splitlines() if 'OtherSlot' in line)
        guarded = full.replace(omitted + '\n', '').replace(evidence_marker('fixture-1'),
                    '```\n' + omitted + '\n```\n\n' + evidence_marker('fixture-1'))
        stored_pins = {name: asdict(pin) for name, pin in self.pins.items()}
        published = published_create_projection(result, stored_pins, guarded)
        self.assertEqual(len(published.flow), 1)
        self.assertEqual(compute_delta(published, result)['added'][0]['symbol'], 'OtherSlot')
        self.assertEqual(published_create_projection(result, stored_pins, None).flow, ())

    def test_cause_and_impact_are_optional_but_must_be_strings_when_present(self):
        for omitted in (("cause",), ("impact",), ("cause", "impact")):
            with self.subTest(omitted=omitted):
                raw = raw_result()
                for name in omitted:
                    del raw[name]
                result = self.validate(raw)
                for name in ("cause", "impact"):
                    self.assertEqual(getattr(result, name), raw.get(name, ""))
        for name in ("cause", "impact"):
            with self.subTest(name=name), self.assertRaises(EvidenceContractError) as caught:
                self.validate(raw_result() | {name: None})
            self.assertEqual((caught.exception.detail, caught.exception.fields), ("bad_value", (name,)))

    def test_contract_errors_identify_only_known_top_level_fields(self):
        raw = raw_result()
        missing = {key: value for key, value in raw.items() if key != "flow"}
        module = dict(target="be", id="fixture", reason="Fixture")
        for value, detail, names in (
            (missing, "missing_field", ("flow",)),
            (raw | {"invented_fixture_key": True}, "unknown_field", ()),
            (raw | {"flow": [location() | {"invented_fixture_key": True}]}, "unknown_field", ("flow",)),
            (raw | {"cause": "x" * 601}, "text_too_long", ("cause",)),
            (raw | {"modules": [module] * 4}, "too_many_items", ("modules",)),
        ):
            with self.subTest(detail=detail, names=names), self.assertRaises(EvidenceContractError) as caught:
                self.validate(value)
            self.assertEqual((str(caught.exception), caught.exception.detail, caught.exception.fields),
                             ("invalid_contract", detail, names))

    def test_only_proven_exact_locations_and_ranges_survive(self):
        payload = raw_result()
        payload["flow"] += [location(path="src/made-up.ts"), location(line=46),
                            location(target="fe_app"), location(path="SRC/Lịch hẹn #?% (m).ts"),
                            location(path="src/DB_PASSWORD=fake")]
        self.ledger._record("be", SHA, "src/.env", 1, 1)
        self.ledger._record("be", SHA, "src/DB_PASSWORD=fake", 1, 20)
        payload["change_points"] = [location(path="src/.env", line=1)]
        payload["excerpts"] = [
            dict(target="be", path=PATH, **{"from": 1, "to": 30}),
            dict(target="be", path=PATH, **{"from": 44, "to": 46}),
        ]
        safe = self.validate(payload)
        self.assertEqual(len(safe.flow), 1)
        self.assertEqual(safe.change_points, ())
        self.assertEqual(safe.excerpts, (dict(target="be", path=PATH, **{"from": 1, "to": 15}),))
        with self.assertRaisesRegex(EvidenceContractError, "^unproven_conclusion$"):
            self.validate(payload, pins={"be": Pin("be", "a" * 40, ALLOWED_REFS["be"], False)})
        with self.assertRaisesRegex(EvidenceContractError, "^unproven_conclusion$"):
            self.validate(raw_result() | {"flow": [location(line=999)]})
        self.assertEqual(self.validate(raw_result() | {
            "conclusion": "not_found", "flow": [location(line=999)],
        }).flow, ())

    def test_module_rows_require_host_selection_and_stop_at_three_entries(self):
        with self.assertRaisesRegex(EvidenceContractError, "^missing_selected_modules$"):
            validate_result(raw_result(), self.ledger, pins=self.pins)
        with self.assertRaisesRegex(EvidenceContractError, "^invalid_selected_modules$"):
            self.validate(raw_result(), selected_modules={"be": "fixture"})
        self.assertEqual(self.validate(raw_result(), selected_modules={}).modules, ())
        rows = [dict(target="be", id=f"fixture-{i}", reason="Mẫu") for i in range(4)]
        approved = {"be": [row["id"] for row in rows]}
        self.assertEqual(len(self.validate(raw_result() | {"modules": rows[:3]}, selected_modules=approved).modules), 3)
        with self.assertRaisesRegex(EvidenceContractError, "^invalid_contract$"):
            self.validate(raw_result() | {"modules": rows}, selected_modules=approved)

    def test_short_body_keeps_module_ids_but_drops_optional_reasons(self):
        why = "Lý do chi tiết " * 40
        row = dict(target="be", id="fixture", reason=why)
        result = self.validate(raw_result() | {"modules": [row]})
        roomy = self.render(result)
        compact = self.render(result, max_chars=len(roomy) - len(why) // 2)
        self.assertIn("Lý do chi tiết", roomy)
        self.assertNotIn("Lý do chi tiết", compact)
        self.assertIn("BE fixture", compact)
        self.assertIn("#L3", compact)
        self.assertTrue(compact.endswith(evidence_marker("fixture-1")))

    def test_links_escape_segments_without_changing_separators_or_fragments(self):
        link = code_link("be", SHA, PATH, 2, 14)
        self.assertEqual(link, "https://github.com/vlink-group/vlink-nexora/blob/" + SHA +
                         "/src/L%E1%BB%8Bch%20h%E1%BA%B9n%20%23%3F%25%20%28m%29.ts#L2-L14")
        self.assertEqual(code_link("fe_app", SHA, "src/test.ts", 1),
                         "https://github.com/vlink-group/vlink-nexora-fe/blob/" + SHA + "/src/test.ts#L1")
        for target, sha, path in (("unknown", SHA, PATH), ("be", "HEAD", PATH),
                                  ("be", SHA, ".env"), ("be", SHA, "src/../file"),
                                  ("be", SHA, "src/ghp_FAKE-link.ts")):
            with self.subTest(target=target, path=path), self.assertRaises(EvidenceContractError):
                code_link(target, sha, path, 1)

    def test_markers_are_host_owned_and_technical_fallback_is_minimal(self):
        self.assertEqual(evidence_marker("r2"), "<!-- tg-evidence:v1:r2 -->")
        self.assertEqual(update_marker("j2"), "<!-- tg-evidence-update:j2 -->")
        for value in ("", "fake\nid", "fake -->", "fake--id", "a" * 129):
            for marker in (evidence_marker, update_marker):
                with self.assertRaisesRegex(EvidenceContractError, "^invalid_marker$"):
                    marker(value)
        technical = self.render(None)
        self.assertEqual(technical, "## 🔎 Evidence từ source code (bot)\n\n"
                         "Chưa tái hiện được trên code\n\n<!-- tg-evidence:v1:fixture-1 -->")
        self.assertIsNone(self.update(self.validate(raw_result()), None))

    def test_host_fetches_at_most_3_by_15_and_prevents_code_fence_and_marker_injection(self):
        def excerpt(first, last):
            return dict(target="be", path=PATH, **{"from": first, "to": last})

        payload = raw_result() | {"excerpts": [excerpt(1, 40), excerpt(2, 42), excerpt(3, 45), excerpt(4, 44)]}
        result = self.validate(payload)
        calls = []

        def reader(target, path, first, last):
            calls.append((target, path, first, last))
            return (["`" * 4, "DB_PASSWORD=z", 'contact = "dev@example.com" phone = "0901234567"',
                     'merchantId = "0123456789abcdef0123456789abcdef"', evidence_marker("fixture-1")]
                    + ["fixture"] * 10)

        block = self.render(result, read_excerpt=reader)
        self.assertEqual(len(calls), MAX_EXCERPTS)
        self.assertTrue(all(last - first + 1 == MAX_EXCERPT_LINES for _, _, first, last in calls))
        self.assertEqual(block.splitlines().count("`````"), 2 * MAX_EXCERPTS)
        self.assertEqual(block.splitlines().count(evidence_marker("fixture-1")), 1)
        self.assertNotIn("DB_PASSWORD=z", block)
        self.assertIn('contact = "dev@example.com" phone = "0901234567"', block)
        self.assertIn('merchantId = "0123456789abcdef0123456789abcdef"', block)
        self.assertTrue(block.endswith(evidence_marker("fixture-1")))

    def test_free_text_neutralizes_markdown_mentions_and_credentials(self):
        raw = raw_result()
        raw["cause"] = ("### fake-heading\n---\n    indented\n```language\n"
                        "<img> @fixture [fake](https://fixture.invalid) #42\n"
                        "gh\u200bp_FAKEcredential\nDB_PASSWORD=z\n0901234567")
        raw["flow"][0]["symbol"] = '"ClientSecret": "fake-symbol"'
        result = self.validate(raw)
        self.assertNotIn("fake-symbol", str(result))
        block = self.render(result, tool_calls=7, elapsed_s=80)
        for unsafe in ("fake-symbol", "ghp_FAKEcredential", "DB_PASSWORD=z", "<img>",
                       "@fixture", "(https://fixture.invalid)", "\n### fake-heading", "Status:"):
            self.assertNotIn(unsafe, block)
        self.assertIn("0901234567", block)
        self.assertIn(SHA, block)  # host-typed SHA is not free text
        self.assertIn("code có thể cũ", block)
        self.assertIn("chưa chạy app", block)
        self.assertIn("7 lượt tool · 1 phút 20 giây", block)

    def test_o9_evidence_and_update_keep_account_details_but_mask_secrets_in_the_same_text(self):
        merchant_id = "0123456789abcdef" * 2
        text = (f'Tài khoản dev@example.com, SĐT 0901234567, Merchant ID {merchant_id}; '
                'DB_PASSWORD="fake-o9-password"; token=ghp_FAKEo9token')
        raw = raw_result() | dict(cause=text, change_points=[location(line=4, note=text)], questions=[text])
        raw["flow"][0]["note"] = text
        result = self.validate(raw)
        self.assertIn("dev@example.com", result.cause)
        for block in (self.render(result), self.update(None, result)):
            self.assertIn("dev@\u200bexample.com", block)  # readable address, no active mention
            self.assertIn("0901234567", block)
            self.assertIn(merchant_id, block)
            self.assertNotIn("fake-o9-password", block)
            self.assertNotIn("FAKEo9token", block)
            self.assertIn("ĐÃ CHE", block)

    def test_body_limits_measured_in_unicode_characters_and_evidence_in_bytes(self):
        fallback = self.render(None)
        base = SOURCE + "\n" + "ệ" * (BODY_MAX_CHARS - len(SOURCE) - 1 - len(fallback) - 2)
        final = compose_body(base, fallback)
        self.assertEqual(len(final), BODY_MAX_CHARS)
        self.assertGreater(len(final.encode("utf-8")), BODY_MAX_CHARS)
        self.assertEqual(final.splitlines()[0], SOURCE)
        self.assertTrue(final.endswith(fallback))
        with self.assertRaisesRegex(EvidenceTooLarge, "^body_too_large$"):
            compose_body(base + "ệ", fallback)
        exact = "ệ" * (EVIDENCE_MAX_BYTES // 3) + "x" * (EVIDENCE_MAX_BYTES % 3)
        self.assertEqual(compose_body(base_body="x", evidence=exact), "x\n\n" + exact)
        with self.assertRaises(EvidenceTooLarge):
            compose_body("x", exact + "ệ")

    def test_rerender_drops_whole_excerpts_and_never_breaks_source_marker(self):
        payload = raw_result() | {"excerpts": [dict(target="be", path=PATH, **{"from": 1, "to": 2})]}
        result = self.validate(payload)
        renderer = partial(self.render, result, read_excerpt=lambda *args: ["é " * 1500, "fixture"])
        huge = renderer()
        self.assertIn("### Trích dẫn", huge)
        trimmed = renderer(max_chars=2000)
        self.assertNotIn("### Trích dẫn", trimmed)
        self.assertIn("#L3", trimmed)
        base = SOURCE + "\n" + "b" * (BODY_MAX_CHARS - 1700 - len(SOURCE) - 1)
        final = compose_body(base, huge, render_smaller_evidence=lambda n: renderer(max_chars=n))
        self.assertNotIn("### Trích dẫn", final)
        self.assertTrue(final.startswith(SOURCE + "\n"))
        rendered_base = compose_body(base + "b" * 2000, trimmed, render_base=lambda n: SOURCE + "\ncore")
        self.assertTrue(rendered_base.startswith(SOURCE + "\ncore\n\n"))
        with self.assertRaisesRegex(EvidenceContractError, "^invalid_body$"):
            compose_body(base + "b" * 2000, trimmed, render_base=lambda n: "marker missing")
        with self.assertRaises(EvidenceTooLarge):
            self.render(None, max_chars=10)

    def test_byte_budget_also_discards_an_excerpt_that_cannot_fit(self):
        result = self.validate(raw_result() | {
            "excerpts": [dict(target="be", path=PATH, **{"from": 1, "to": 2})],
        })
        block = self.render(result, read_excerpt=lambda *args: ["ệ " * 6000, "fixture"])
        self.assertLessEqual(len(block.encode("utf-8")), EVIDENCE_MAX_BYTES)
        self.assertNotIn("### Trích dẫn", block)
        self.assertTrue(block.endswith(evidence_marker("fixture-1")))

    def test_delta_ignores_line_shifts_and_uses_target_path_symbol(self):
        before = self.validate(raw_result())
        shifted = self.validate(raw_result() | {"flow": [location(line=5)]})
        self.assertIsNone(compute_delta(before, shifted))
        self.assertIsNone(self.update(before, shifted, promoted=True))
        new_path = "src/Other.ts"
        self.ledger._record("be", SHA, new_path, 2, 4)
        changes = [location(line=6), location(path=new_path, line=2, symbol="WriteBooking")]
        after = self.validate(raw_result() | {"flow": changes, "confidence": "medium"})
        delta = compute_delta(before, after)
        self.assertEqual([item["path"] for item in delta["added"]], [new_path])
        self.assertEqual(delta["removed"], ())
        block = self.update(before, after)
        self.assertIn("Other.ts#L2", block)
        self.assertNotIn("BookSlot", block)
        self.assertIn("Độ tin cậy trước: Cao", block)
        self.assertNotIn("chuyển sang Todo", block)
        self.assertTrue(block.endswith(update_marker("fixture-job")))
        self.assertIn("Đã chuyển sang Todo.", self.update(before, after, promoted=True))
        self.assertIsNotNone(compute_delta(None, after))
        self.assertIsNone(compute_delta(before, None))
        no_symbol = copy.deepcopy(changes)
        del no_symbol[1]["symbol"]
        self.assertTrue(compute_delta(after, self.validate(raw_result() | {"flow": no_symbol})))

    def test_dropped_location_and_flip_flop_do_not_publish_an_update(self):
        path = "src/Other.ts"
        self.ledger._record("be", SHA, path, 1, 7)
        baseline = self.validate(raw_result() | {
            "flow": [location(symbol="BookSlot()"), location(path=path, line=2, symbol="WriteBooking ()")],
        })
        fewer = self.validate(raw_result() | {"flow": [location(line=4, symbol=" bookslot ( ) ")]})
        self.assertIsNone(compute_delta(baseline, fewer))
        self.assertIsNone(self.update(baseline, fewer, promoted=True))
        # No comment was written, so the published baseline still includes both.
        regained = self.validate(raw_result() | {
            "flow": [location(path=path, line=5, symbol=" WRITEbooking "),
                     location(line=3, symbol="BOOKslot")],
        })
        self.assertIsNone(compute_delta(baseline, regained))
        self.assertIsNone(self.update(baseline, regained))
        changed = self.validate(raw_result() | {"confidence": "medium"})
        self.assertEqual(compute_delta(baseline, changed)["added"], ())
        self.assertIn("Độ tin cậy trước: Cao", self.update(baseline, changed))

    def test_status_mapping_and_located_task(self):
        for conclusion in ("matched", "located", "need_info", "not_found", "technical_error"):
            for confidence in ("low", "medium", "high"):
                expected = ("Todo" if conclusion in ("matched", "located") and confidence != "low" else "Define")
                self.assertEqual(status_target(conclusion, confidence), expected)
        task = self.validate(raw_result() | dict(conclusion="located", flow=[], change_points=[location()],
                                                 cause="", impact="Đường dẫn đặt lịch."), kind="task")
        block = self.render(task)
        self.assertIn("Vùng code cần sửa", block)
        self.assertIn("Ảnh hưởng", block)
        self.assertNotIn("Nguyên nhân khả dĩ", block)
        self.assertNotIn("Status", block)

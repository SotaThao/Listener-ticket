import unittest
from dataclasses import replace
from pathlib import Path
from datetime import timedelta
from unittest.mock import patch

from tg_triage.issue_format import (MAX_QUOTED_MESSAGES, TOTAL_QUOTE_BUDGET, format_issue, plain_inline,
                                    plain_present, sanitize, strip_image_marker, telegram_link, ticket_headline)
from tg_triage.github_issues import GitHubIssues
from tg_triage.pipeline import Pipeline
from tg_triage.store import Store
from tests.helpers import (FAKE_TOKEN, NOW, Clock, FakeCaseModel, FakeGitHub, FakeHTTP, classification, config, message,
                           ticket)


class TicketHeadlineTests(unittest.TestCase):
    def test_legacy_chat_is_shortened_without_guessing_the_outcome(self):
        for title, expected in (
            ("[task] xem video này đã up dùng được ko — video này đã up", "Kiểm tra video đã tải lên"),
            ("[task] Anh ơi, nhờ anh kiểm tra giúp em lỗi đăng nhập với ạ — đăng nhập", "Kiểm tra lỗi đăng nhập"),
            ("[task] Chào anh, anh check giúp em cái này với — đơn hàng 123", "Kiểm tra đơn hàng 123"),
            ("[task] Em nhờ team check giúp em mã 500 với ạ — API", "API: Kiểm tra mã 500"),
            ("[feedback] Em muốn thêm bộ lọc ngày nhé — báo cáo", "Báo cáo: thêm bộ lọc ngày"),
            ("[bug] iOS 17.2: chưa nhận OTP. Đã thử lại.", "iOS 17.2: chưa nhận OTP"),
            ("[bug] .NET 8: không nhận cấu hình", ".NET 8: không nhận cấu hình"),
            ("[bug] Đăng nhập: Đăng nhập không gửi OTP", "Đăng nhập không gửi OTP"),
            ("[bug] Màn hình thanh toán sau khi chọn chuyển khoản ngân hàng: không lưu được hóa đơn",
             "Màn hình thanh toán: không lưu được hóa đơn"),
            ("[task] sửa — báo cáo PDF", "Sửa báo cáo PDF"),
            ("Kiểm tra mã P-001", "Kiểm tra mã P-001"),
            ("[bug] Check-in: ko nhận mã QR", "Check-in: không nhận mã QR"),
        ):
            with self.subTest(title=title):
                self.assertEqual(ticket_headline(title), expected)
                self.assertEqual(ticket_headline(expected), expected)

    def test_long_titles_keep_whole_words_and_do_not_expose_contact_details_or_links(self):
        text = "không xuất được hóa đơn điện tử của khách hàng dùng tài khoản doanh nghiệp"
        title = ticket_headline(text, subject="POS", bug=True)
        self.assertLessEqual(len(title), 64)
        self.assertTrue(title.startswith("POS: không xuất được hóa đơn") and title.endswith("…"), title)
        self.assertIn(title[:-1] + " ", "POS: " + text)
        self.assertNotIn("example", ticket_headline("Gửi tới qa@example.com tại https://example.org/a?token=hidden"))
        self.assertEqual(ticket_headline("Xem https:\u200b//example.org/a?token=hidden"), "Xem liên kết")
        self.assertEqual(ticket_headline(None), "")


class IssueFormatTests(unittest.TestCase):
    def test_public_repro_redacts_credentials_before_clipping_and_linking(self):
        sample = "ghp_" + "AbCd0123" * 5
        source = message(text=f"POS kẹt giấy, liên hệ test@example.com. "
                              f"https://example.com/report?token={sample}#case-key",
                         sender_name=f"QA {sample}")
        rendered = format_issue(
            source, classification(title="Lỗi POS " + "x" * 65 + " " + sample,
                                   summary=f"Token {sample}"), "rule", False,
            details={"actual": f"POS kẹt giấy {sample}"}, public_repro=True,
        )
        self.assertIn("POS kẹt giấy", rendered.body)
        self.assertIn("(https://example.com/report)", rendered.body)
        self.assertTrue(rendered.body.startswith("<!-- tg:"))
        self.assertNotIn(sample[4:], rendered.title + rendered.body)
        self.assertNotIn("example.com/report?", rendered.body)
        self.assertNotIn("case-key", rendered.body)
        self.assertNotIn("test@\u200bexample.com", rendered.body)

    def test_public_repro_omits_a_url_with_account_data_in_its_path(self):
        rendered = format_issue(
            message(text="POS kẹt giấy https://example.com/case/test@example.com "
                         "https://example.com/case/second%40example.com"),
            classification(), "rule", False, public_repro=True,
        )
        self.assertNotIn("example.com/case", rendered.body)
        self.assertIn("POS kẹt giấy", rendered.body)

    def test_public_repro_redacts_tokens_before_sanitizing_split_control_characters(self):
        fake = "p_" + "AbCd0123" * 5
        rendered = format_issue(message(text=f"POS gh\x00{fake} / gh\u200b{fake}"),
                                classification(), "rule", False, public_repro=True)
        self.assertNotIn(fake[2:], rendered.body)
        self.assertIn("ĐÃ CHE", rendered.body)

    def test_public_repro_redacts_attachment_display_names(self):
        fake = "ghp_" + "AbCd0123" * 5
        rendered = format_issue(
            message(), classification(), "rule", False, public_repro=True,
            documents=[(f"{fake}.txt", "https://example.com/fixture.txt")],
        )
        self.assertNotIn(fake[4:], rendered.body)
        self.assertIn("https://example.com/fixture.txt", rendered.body)

    def test_verified_private_chat_only_disables_redaction_and_clipping_in_quotes(self):
        fake = "ghp_" + "AbCd0123" * 5
        source = message(text="a" * 4200 + f" {fake} test@example.com. "
                              "https://example.com/report?secret=fixture. Cuối tin.",
                         sender_name=f"QA {fake}")
        rendered = format_issue(source, classification(title=f"Lỗi {fake}", summary=f"Chi tiết {fake}"),
                                "rule", False, details={"actual": f"Lỗi {fake}"},
                                clarify=[f"Chi tiết {fake}"], private_chat=True)
        self.assertNotIn(fake[4:], rendered.title)
        self.assertIn(sanitize(fake), rendered.body)
        self.assertEqual(rendered.body.count(fake[4:]), 1)
        self.assertNotIn("(https://example.com/report?secret=fixture", rendered.body)
        self.assertIn("test@\u200bexample.com", rendered.body)
        self.assertIn("Cuối tin.", rendered.body)
        self.assertNotIn("(đã cắt)", rendered.body)

    def test_private_body_guard_falls_back_if_repo_becomes_public(self):
        repo = "PersonalProjectJob/telegram-agent"
        meta = {"id": 1411467012, "full_name": repo, "private": True, "visibility": "private"}
        http = FakeHTTP(meta, meta, dict(meta, private=False, visibility="public"), OSError("fixture"))
        client = GitHubIssues(repo, FAKE_TOKEN, opener=http)
        base = config(mode="live")
        settings = replace(base, gh_repo=repo, code_repro=replace(base.code_repro, enabled=True))
        store = Store(":memory:")
        self.addCleanup(store.close)
        pipeline = Pipeline(settings, store, FakeCaseModel(), client,
                            private_chat_allowed=client.private_creation_destination_verified())
        self.assertTrue(pipeline.private_creation_chat_allowed)
        self.assertFalse(pipeline.private_creation_chat_allowed)
        self.assertFalse(pipeline.private_creation_chat_allowed)
        self.assertTrue(all(request.method == "GET" for request, _ in http.calls))

    def test_all_user_fields_are_sanitized(self):
        text = "@all -->\x00\t\r\u202e\nsecond"
        value = format_issue(message(text=text, sender_name=text),
                             classification(title=text, summary=text), "model", False)
        self.assertIn("@\u200ball", value.title)
        self.assertIn("@\u200ball", value.body)
        self.assertIn("--&gt;", value.body)
        self.assertEqual(value.body.count("-->"), 1)
        for control in ("\x00", "\t", "\r", "\u202e"):
            self.assertNotIn(control, value.body + value.title)
        self.assertIn("\n> second", value.body)
        self.assertEqual(sanitize("@x -->\n"), "@\u200bx --&gt;\n")

    def test_total_title_length_is_capped_for_both_paths(self):
        for human in (False, True):
            value = format_issue(message(text="x" * 500), classification(title="x" * 500), "model", human)
            self.assertEqual(len(value.title), 80)

    def test_body_text_is_capped_and_truncation_is_quoted(self):
        value = format_issue(message(text="x" * 4001), classification(), "model", False)
        self.assertIn("> " + "x" * 4000 + "\n> (đã cắt)", value.body)
        self.assertNotIn("x" * 4001, value.body)
        exact = format_issue(message(text="x" * 4000), classification(), "model", False)
        self.assertNotIn("(đã cắt)", exact.body)

    def test_public_private_supergroup_and_missing_links(self):
        self.assertEqual(telegram_link(message(chat_username="Team_Group")), "https://t.me/Team_Group/1")
        self.assertEqual(telegram_link(message()), "https://t.me/c/1234567890/1")
        value = format_issue(message(chat_id=-123), classification(), "rule", False)
        self.assertNotIn("không có link", value.body)
        self.assertNotIn("mở trên Telegram", value.body)
        self.assertIsNone(telegram_link(message(chat_id=-123, chat_username="bad](url)")))

    def test_fixed_label_mapping(self):
        for kind in ("bug", "feature", "question", "task"):
            value = format_issue(message(), classification(type=kind), "model", False)
            self.assertEqual(value.labels, (kind, "triage", "source:telegram"))
        value = format_issue(message(), None, "model", True)
        self.assertEqual(value.labels, ("needs-human", "source:telegram"))
        self.assertTrue(value.title.startswith("[cần phân loại] "))
        self.assertIn("### 1. Tóm tắt\n(agent không chắc chắn, cần người đọc)", value.body)

    def test_noise_and_invalid_types_cannot_format_confident_issue(self):
        for value in (None, classification(type="noise"), classification(type="admin")):
            with self.assertRaises(ValueError):
                format_issue(message(), value, "model", False)

    def test_marker_timestamp_and_vietnamese_template(self):
        msg = message()
        model = format_issue(msg, classification(), "model", False)
        self.assertTrue(model.body.startswith("<!-- tg:-1001234567890:1 -->\n### 1. Tóm tắt\n"))
        self.assertIn(msg.received_at.astimezone().strftime("%d/%m %H:%M"), model.body)
        self.assertNotIn(msg.received_at.astimezone().isoformat(), model.body)
        self.assertIn("<sub>Phân loại: tầng 2 qwen3.5:9b, confidence 0.83 · tạo tự động bởi tg-triage</sub>",
                      model.body)
        rule = format_issue(msg, classification(), "rule", False)
        self.assertIn("Phân loại: tầng 1 lệnh", rule.body)


def case(count, **extra):
    """`count` messages 1..count, one minute apart, each with a distinct text."""
    return [message(i, f"nội dung số {i}", received_at=NOW + timedelta(minutes=i), **extra)
            for i in range(1, count + 1)]


def render(messages, keys=None, **extra):
    return format_issue(messages[0], classification(), "model", False,
                        case_messages=messages, key_message_ids=keys, **extra).body


def quoted_chars(body):
    """Characters of quoted text: '> ' lines excluding the code-written truncation notice."""
    return sum(len(line) - 2 for line in body.split("\n")
               if line.startswith("> ") and line != "> (đã cắt)")


class WholeCaseTests(unittest.TestCase):
    def test_all_messages_rendered_and_only_key_marked(self):  # (a)
        body = render(case(3), keys=[2])
        for number in (1, 2, 3):
            self.assertIn(f"nội dung số {number}", body)
        self.assertEqual(body.count("**Người thử nghiệm · "), 3)
        marks = [line for line in body.split("\n") if "tin chính" in line]
        self.assertEqual(len(marks), 1)
        self.assertTrue(marks[0].startswith("**Người thử nghiệm · "))
        self.assertIn("\n> nội dung số 2", body.split(marks[0])[1][:40])   # the marked one is message 2

    def test_no_valid_key_means_no_marker(self):  # (b)
        for keys in (None, [], (), [999], [True]):
            body = render(case(3), keys=keys)
            for number in (1, 2, 3):
                self.assertIn(f"nội dung số {number}", body)
            self.assertNotIn("tin chính", body)

    def test_single_message_case_keeps_original_label_and_has_no_case_line(self):  # (c)
        body = render(case(1), keys=[1])
        self.assertIn("💬 Tin gốc (1 tin) — Người thử nghiệm, ", body)
        self.assertNotIn("Case:", body)
        self.assertNotIn("**Tin 1**", body)
        self.assertNotIn("case 1 tin", body)
        self.assertIn("<sub>Phân loại: tầng 2 qwen3.5:9b, confidence 0.83 · tạo tự động bởi tg-triage</sub>",
                      body)

    def test_multi_message_case_line_and_provenance(self):
        messages = case(3)
        body = render(messages)
        self.assertIn("### 1. Tóm tắt\nĐăng nhập thất bại.\n\n<details><summary>💬 Tin gốc (3 tin)", body)
        self.assertNotIn("Case:", body)
        self.assertTrue(body.endswith("confidence 0.83 · case 3 tin · tạo tự động bởi tg-triage</sub>"))
        self.assertTrue(body.startswith("<!-- tg:-1001234567890:1 -->\n"))

    def test_rule_footer_names_readiness_row_only_for_valid_rule_id(self):
        def footer(rule_id):
            return format_issue(message(), classification(), "rule", False, details={}, rule_id=rule_id).body.rsplit("---", 1)[1]
        self.assertIn("Phân loại: luật R10 (rules/readiness.md)", footer("R10"))
        self.assertIn("luật R100 (rules/readiness.md)", footer("R100"))
        for rejected in (None, "lifecycle_direct_recurrence", "R10a", "r10", "R", 10):
            self.assertIn("Phân loại: tầng 1 lệnh", footer(rejected))
        self.assertIn("xác nhận thủ công", format_issue(message(), classification(), "manual", False, details={}, rule_id="R10").body)

    def test_messages_are_ordered_by_received_time_then_id(self):  # (d)
        early = message(30, "sớm nhất", received_at=NOW)
        tie_low = message(5, "cùng giờ id thấp", received_at=NOW + timedelta(minutes=1))
        tie_high = message(9, "cùng giờ id cao", received_at=NOW + timedelta(minutes=1))
        late = message(1, "muộn nhất", received_at=NOW + timedelta(minutes=2))
        body = render([late, tie_high, early, tie_low], keys=[1])
        positions = [body.index(text) for text in
                     ("sớm nhất", "cùng giờ id thấp", "cùng giờ id cao", "muộn nhất")]
        self.assertEqual(positions, sorted(positions))
        marked = [line for line in body.split("\n") if "tin chính" in line]
        self.assertEqual(len(marked), 1)
        self.assertIn("\n> muộn nhất", body.split(marked[0])[1][:40])   # message 1 is the last in time order

    def test_every_message_is_sanitized(self):  # (e)
        hostile = "a --> @user https://evil.invalid <img src=x> #12 [x](y)"
        messages = [message(i, hostile, sender_name="@boss -->", received_at=NOW + timedelta(minutes=i))
                    for i in (1, 2, 3)]
        body = render(messages, keys=[2])
        self.assertEqual(body.count("-->"), 1)  # only the code-written marker
        self.assertNotIn("<img", body)
        self.assertNotIn("@user", body)
        self.assertNotIn("@boss", body)
        quote = body.split('<details>', 1)[1]
        self.assertNotIn("://evil", quote)
        self.assertEqual(body.count("://evil"), 1)
        self.assertIn('- 🔗 [evil.invalid](https://evil.invalid)', body.splitlines())
        self.assertEqual(body.count("--&gt;"), 7)  # text + sender, three messages, + sender in <summary>
        self.assertEqual(body.count("&lt;img"), 3)

    def test_overflow_is_announced_not_silent(self):  # (f)
        total = MAX_QUOTED_MESSAGES + 3
        body = render(case(total), keys=[total])
        self.assertIn("(còn 3 tin khác trong case, xem nhóm Telegram)", body)
        self.assertIn(f"💬 Tin gốc ({total} tin)", body)   # the title counts every message of the case
        self.assertIn(f"nội dung số {MAX_QUOTED_MESSAGES}", body)
        self.assertNotIn(f"nội dung số {MAX_QUOTED_MESSAGES + 1}", body)
        self.assertIn(f"case {total} tin", body)
        self.assertNotIn("còn", render(case(MAX_QUOTED_MESSAGES)))

    def test_total_quoted_text_stays_within_budget(self):  # (g)
        for count in (1, 3, MAX_QUOTED_MESSAGES, MAX_QUOTED_MESSAGES + 5):
            messages = [message(i, "x" * 9000, received_at=NOW + timedelta(minutes=i))
                        for i in range(1, count + 1)]
            body = render(messages)
            self.assertLessEqual(quoted_chars(body), TOTAL_QUOTE_BUDGET)
            self.assertEqual(body.count("(đã cắt)"), min(count, MAX_QUOTED_MESSAGES))
        self.assertNotIn("(đã cắt)", render(case(3)))


class PipelinePassesWholeCaseTests(unittest.TestCase):
    def make(self, analysis):
        clock = Clock()
        store = Store(":memory:", clock=clock)
        self.addCleanup(store.close)
        self.github = FakeGitHub()
        pipeline = Pipeline(config("live", 20, window=15), store, FakeCaseModel(analysis), self.github)
        for number in (1, 2, 3):
            pipeline.process(message(number, f"app nexora lỗi bước {number}", sender_id=1,
                                     received_at=NOW + timedelta(minutes=number)))
        clock.advance(60)
        return pipeline

    def test_model_choosing_one_key_still_gets_all_messages_rendered(self):  # (h)
        pipeline = self.make(ticket([2]))
        pipeline.close_due_cases()
        self.assertEqual(len(self.github.calls), 1)
        body = self.github.calls[0].body
        for number in (1, 2, 3):
            self.assertIn(f"bước {number}", body)
        self.assertEqual(body.count("tin chính"), 1)
        self.assertIn("Tin gốc (3 tin)", body)
        self.assertNotIn("Case:", body)

    def test_pipeline_passes_every_message_and_only_model_keys(self):
        pipeline = self.make(ticket([2, 77]))
        with patch("tg_triage.pipeline.format_issue", wraps=format_issue) as spy:
            pipeline.close_due_cases()
        kwargs = spy.call_args.kwargs
        self.assertEqual([item.message_id for item in kwargs["case_messages"]], [1, 2, 3])
        self.assertEqual(tuple(kwargs["key_message_ids"]), (2,))



class ImageMarkerTests(unittest.TestCase):
    """The system's "[kèm ảnh]" note must never reach a title or summary (but stays in the quote)."""
    HINT = "Dấu [kèm ảnh] chỉ là ghi chú của hệ thống, KHÔNG được đưa vào title hoặc summary."

    def title(self, title, **extra):
        return format_issue(message(), classification(title=title), "model", False, **extra).title

    def test_marker_is_removed_from_a_model_title(self):  # (a)
        self.assertEqual(self.title("Không quét được QR [kèm ảnh]"), "[bug] Không quét được QR")
        self.assertEqual(self.title("Lỗi đăng nhập có kèm ảnh"), "[bug] Lỗi đăng nhập")

    def test_every_variant_in_any_case_and_spacing(self):
        for raw in ("[kèm ảnh] Lỗi đăng nhập", "Lỗi đăng nhập (có kèm ảnh)", "Lỗi đăng nhập [có kèm ảnh]",
                    "Lỗi   đăng nhập KÈM ẢNH", "Lỗi đăng nhập  [ Kèm  Ảnh ]", "Lỗi đăng nhập - (Có kèm ảnh)",
                    "Có Kèm Ảnh: Lỗi đăng nhập", "Lỗi đăng nhập, kèm ảnh.", "Lỗi \t đăng nhập\nkèm ảnh",
                    "Lỗi đăng nhập kèm ảnh"):
            with self.subTest(raw=raw):
                self.assertEqual(strip_image_marker(raw), strip_image_marker(raw).strip())
                self.assertEqual(strip_image_marker(raw).split(), ["Lỗi", "đăng", "nhập"])
                self.assertNotIn("kèm ảnh", " ".join(self.title(raw).lower().split()))

    def test_decomposed_unicode_is_matched_too(self):
        import unicodedata
        raw = unicodedata.normalize("NFD", "Lỗi đăng nhập [kèm ảnh]")
        self.assertEqual(strip_image_marker(raw), "Lỗi đăng nhập")

    def test_text_without_the_marker_is_not_rewritten(self):
        for raw in ("Lỗi (QR) khi quét.", "  - x -  ", "Ảnh bị mờ", "Không kèm theo tệp", "Lỗixkèm ảnh"):
            self.assertEqual(strip_image_marker(raw), raw)

    def test_hanging_punctuation_left_by_the_removal_is_dropped(self):
        self.assertEqual(strip_image_marker("Lỗi QR ([kèm ảnh]"), "Lỗi QR")
        self.assertEqual(strip_image_marker("Lỗi (QR) (kèm ảnh)"), "Lỗi (QR)")
        self.assertEqual(strip_image_marker("Lỗi QR - [kèm ảnh] -"), "Lỗi QR")
        self.assertEqual(strip_image_marker("[kèm ảnh]"), "")
        self.assertEqual(strip_image_marker(None), "")

    def test_a_title_that_is_only_the_marker_falls_back_to_the_original_message(self):  # (b)
        value = format_issue(message(text="App treo khi mở camera [kèm ảnh]"),
                             classification(title="[kèm ảnh]"), "model", False)
        self.assertEqual(value.title, "[bug] App treo khi mở camera")
        self.assertNotIn("kèm ảnh", value.title)
        value = format_issue(message(text="[kèm ảnh]"), classification(title="(có kèm ảnh)"), "model", False)
        self.assertEqual(value.title, "[bug] (không có tiêu đề)")

    def test_fallback_skips_a_first_message_that_is_only_the_marker(self):
        first = message(1, "[kèm ảnh]", received_at=NOW)
        second = message(2, "Ứng dụng đóng đột ngột", received_at=NOW + timedelta(minutes=1))
        value = format_issue(first, classification(title="kèm ảnh"), "model", False,
                             case_messages=[first, second])
        self.assertEqual(value.title, "[bug] Ứng dụng đóng đột ngột")

    def test_summary_is_cleaned_too(self):  # (c)
        value = format_issue(message(), classification(summary="Người dùng báo lỗi có kèm ảnh [kèm ảnh]"),
                             "model", False)
        self.assertIn("### 1. Tóm tắt\nNgười dùng báo lỗi\n", value.body)
        value = format_issue(message(), classification(summary="có kèm ảnh"), "model", False)
        self.assertIn("### 1. Tóm tắt\n(không có tóm tắt)\n", value.body)

    def test_needs_human_branch_cleans_title_summary_and_fallback(self):  # (4)
        value = format_issue(message(text="Chưa rõ [kèm ảnh]"), None, "model", True,
                             text=("Cần xem lại (có kèm ảnh)", "Chỉ có ảnh, kèm ảnh"))
        self.assertEqual(value.title, "[cần phân loại] Cần xem lại")
        self.assertIn("### 1. Tóm tắt\nChỉ có ảnh\n", value.body)
        value = format_issue(message(text="Chưa rõ [kèm ảnh]"), None, "model", True, text=("[kèm ảnh]", ""))
        self.assertEqual(value.title, "[cần phân loại] Chưa rõ")
        typed = format_issue(message(), classification(), "rule", True, clarify=["?"],
                             text=("Lỗi QR [kèm ảnh]", "x"))
        self.assertEqual(typed.title, "[bug] Lỗi QR")

    def test_rule_tier_goes_through_the_same_cleaning(self):  # (4)
        value = format_issue(message(), classification(title="Lỗi in [kèm ảnh]", summary="kèm ảnh Lỗi in"),
                             "rule", False)
        self.assertEqual(value.title, "[bug] Lỗi in")
        self.assertIn("### 1. Tóm tắt\nLỗi in\n", value.body)

    def test_quoted_original_message_keeps_the_marker_verbatim(self):  # (d)
        value = format_issue(message(text="Lỗi này [kèm ảnh] xem giúp"),
                             classification(title="Lỗi [kèm ảnh]", summary="Tóm tắt [kèm ảnh]"),
                             "model", False)
        self.assertEqual(value.title, "[bug] Lỗi")
        self.assertIn("> Lỗi này \\[kèm ảnh\\] xem giúp", value.body)  # Markdown-escaped, same words
        many = [message(1, "một [kèm ảnh]", received_at=NOW),
                message(2, "hai kèm ảnh", received_at=NOW + timedelta(minutes=1))]
        body = format_issue(many[0], classification(), "model", False, case_messages=many).body
        self.assertIn("> một \\[kèm ảnh\\]", body)
        self.assertIn("> hai kèm ảnh", body)

    def test_case_and_topics_prompts_carry_the_instruction(self):  # (e)
        folder = Path(__file__).resolve().parents[1] / "prompts"
        for name in ("case.md", "topics.md"):
            lines = (folder / name).read_text(encoding="utf-8").splitlines()
            self.assertEqual(lines.count(self.HINT), 1, name)


class PlainInlineTests(unittest.TestCase):
    SAMPLES = (
        "POS > Thẻ quà tặng", "a & b <c> \"d\"", "@team xem #123 gh-45 GitHub.com/x/y https://x.y www.z.vn",
        "a_b *c* [d](e) !f |g| `h` \\ i", "Đăng nhập — lỗi", "&lt; đã là thực thể &amp; &gt;", "",
    )

    def test_round_trip_of_inline_sanitize(self):
        for raw in self.SAMPLES:
            with self.subTest(raw=raw):
                once = sanitize(raw, inline=True)
                plain = plain_inline(once)
                self.assertEqual(sanitize(plain, inline=True), once)
                if "GitHub.com" not in raw:  # sanitize lower-cases that host; the case cannot come back
                    self.assertEqual(plain, " ".join(raw.split()))

    def test_decodes_the_entity_written_by_the_assistant_guard(self):
        self.assertEqual(plain_inline("POS &gt; Thẻ quà tặng"), "POS > Thẻ quà tặng")
        self.assertEqual(sanitize(plain_inline("POS &gt; Thẻ quà tặng"), inline=True), "POS &gt; Thẻ quà tặng")

    def test_decodes_entities_next_to_guard_redaction_placeholders(self):
        self.assertEqual(plain_inline("POS &gt; [email đã ẩn] và [số đã ẩn]"),
                         "POS > [email đã ẩn] và [số đã ẩn]")

    def test_text_that_was_not_sanitized_once_is_returned_unchanged(self):
        for value in ("AT&T", "[email đã ẩn] hỏi", "a\\b", "x &copy; y"):
            with self.subTest(value=value):
                self.assertEqual(plain_inline(value), value)
        self.assertIsNone(plain_inline(None))

    def test_plain_present_decodes_only_values(self):
        from tg_triage.decision_rules import Field
        result = plain_present({"object": Field("POS &gt; Thẻ", (1, 2))})
        self.assertEqual(result, {"object": Field("POS > Thẻ", (1, 2))})


class TitleEscapingTests(unittest.TestCase):
    def title(self, text, **extra):
        return format_issue(message(), classification(title=text), "model", False, **extra).title

    def test_title_has_no_html_entities_but_the_body_still_escapes_once(self):
        value = format_issue(message(), classification(title="POS > Thẻ quà tặng & <b>",
                                                       summary="POS > Thẻ quà tặng"), "model", False)
        self.assertEqual(value.title, "[bug] POS > Thẻ quà tặng & <b>")
        self.assertIn("POS &gt; Thẻ quà tặng", value.body)
        self.assertNotIn("&amp;gt;", value.title + value.body)

    def test_title_still_blocks_mentions_references_links_and_markdown(self):
        title = self.title("@admin #123 gh-9 github.com/a https://x www.z _y_ [x](u)")
        self.assertNotIn("@admin", title)
        self.assertNotIn("#123", title)
        self.assertNotIn("gh-9", title)
        self.assertNotIn("github.com/", title)
        self.assertNotIn("://", title)
        self.assertNotIn("www.", title)
        self.assertIn("\\_y\\_", title)
        self.assertIn("\\[x\\]\\(u\\)", title)

    def test_title_from_the_first_message_and_needs_human_text_also_skip_entities(self):
        source = message(text="POS > Thẻ & quà")
        value = format_issue(source, classification(title="[kèm ảnh]"), "model", False)
        self.assertEqual(value.title, "[bug] POS > Thẻ & quà")
        held = format_issue(source, None, "model", True, text=("POS > Thẻ", "tóm tắt"))
        self.assertEqual(held.title, "[cần phân loại] POS > Thẻ")

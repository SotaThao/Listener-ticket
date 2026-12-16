# Listener-ticket — Telegram triage → GitHub ticket

Bot đọc tin nhắn trong group Telegram của team (text, ảnh, caption, reply), hiểu hội thoại và:

- **tạo GitHub issue** cho việc cần làm (bug, task, feedback);
- **bổ sung** vào ticket đã có khi có Reply đúng nguồn;
- **hỏi lại** khi yêu cầu chưa rõ;
- **bỏ qua** chat thường, cảm ơn, câu hỏi thông tin.

> **Listener-ticket là nguồn chính độc lập từ ngày 2026-10-30.** Repo được khởi tạo từ bản sao `PersonalProjectJob/telegram-agent` (AgentBuilder), commit `d6e3ed8` (`main`); lịch sử commit trước đó không được mang sang.

> **Hiện tại (04/11/2026): bot đang vận hành thật theo rules mode — Owner ký GO cho release `7ba210b`.** Mọi tin chữ của bot vào group xử lý (ops), group nguồn chỉ nhận reaction. Tóm tắt đợt này: [Báo cáo tổng thể §1.1](Docs/04-tasks/listener-ticket-2178_report_261103_v1.0.2.md#11-cập-nhật-04112026--từ-kiểm-offline-tới-vận-hành-thật); phiếu bật: [`listener/rules/preflight.md`](listener/rules/preflight.md). Chưa có hướng dẫn cài từ đầu cho máy mới. Audit goal và giới hạn trước đợt vận hành: [`Docs/02-engineering/listener-installer-noissue_devex-audit_261030_v1.0.0.md`](Docs/02-engineering/listener-installer-noissue_devex-audit_261030_v1.0.0.md).

> **Đang dở (16/11/2026) — ranh giới repo #2178:** repo này chỉ giữ tính năng log ticket. Đợt 1 (gỡ console + docs Fleet) và đợt 2 (dùng package dùng chung `agentfleet-common` từ AgentBuilder) đã có PR: [#5](https://github.com/SotaThao/Listener-ticket/pull/5), [#6](https://github.com/SotaThao/Listener-ticket/pull/6), [PersonalProjectJob/telegram-agent#171](https://github.com/PersonalProjectJob/telegram-agent/pull/171) — chưa merge, chưa deploy. Việc còn lại, thứ tự merge/deploy, câu hỏi mở và bẫy đã gặp: [Bàn giao §0](Docs/04-tasks/listener-scope-cleanup-2178_plan_261116_v1.0.0.md#0-bàn-giao--đọc-mục-này-trước-cập-nhật-2026-11-16).

## Tiến độ và công việc để PM kiểm soát

- [Báo cáo tổng thể ngày 03/11/2026](Docs/04-tasks/listener-ticket-2178_report_261103_v1.0.2.md): tiến độ, phạm vi và estimate dev/AI.
- [Ba task chức năng PM-01…PM-03](Docs/04-tasks/listener-completion-2178_tasks_261103_v1.0.0.md): schema/lifecycle, ANALYZE/STATUS và SQLite/legacy; đầu ra và tiêu chí nghiệm thu để chạy từ source trước đóng gói.
- Mã cleanup `520a7de` đã được tích hợp theo yêu cầu Owner. Lượt hoàn thiện ba task trên `bugfix/2178_rules-functional-completion` đã qua source review High và full test (1648 pass/2 skip); code ba task đã publish lên `main` tại `c749d31` theo yêu cầu Owner. Hai rules mở rộng đã được Owner duyệt ACTIVE ngày 03/11/2026, cấu hình mặc định tắt, vận hành **NO_GO**. Publish source không đồng nghĩa nghiệm thu hoặc deploy.

## Bắt đầu đọc từ đâu

**Trước khi mở PR hoặc triển khai Evidence GĐ2 lên `gw-01`**, xem [bàn giao Codegraph cho main](Docs/04-tasks/code-repro-runtime-noissue_handoff_261216_v1.0.0.md). Mục 1 hướng dẫn kiểm tra `origin/PersonalProjectJob/Codegraph` ngay từ `main`. Mục 2 hướng dẫn tìm cặp ảnh theo issue.

| Bạn là… | Đọc |
|---|---|
| Agent hoặc người tiếp nhận | [`listener/AGENTS.md`](listener/AGENTS.md) — tra vai, quyền, cổng bật trước khi làm bất cứ việc gì · việc đang dở: [Bàn giao #2178 §0](Docs/04-tasks/listener-scope-cleanup-2178_plan_261116_v1.0.0.md#0-bàn-giao--đọc-mục-này-trước-cập-nhật-2026-11-16) |
| Vận hành | [`listener/README.md`](listener/README.md) (config, dry-run, trace, reformat) · [`deploy/README.md`](deploy/README.md) |
| Nghiệp vụ | [Business DOCS — TG-01…TG-33](Docs/01-product/telegram-triage-noissue_business_261015_v1.0.0.md) (nguồn nghiệp vụ duy nhất) · [Overview](Docs/00-master/telegram-triage-noissue_overview_261027_v1.0.0.md) · [Rulebook](Docs/01-product/telegram-triage-noissue_rulebook_261027_v1.0.0.md) · [Luồng nghiệp vụ](Docs/01-product/telegram-triage-noissue_business-flow_261028_v1.0.0.md) |
| Quy tắc quyết định (ACTIVE; bot chạy rules mode) | [`listener/rules/README.md`](listener/rules/README.md) |

## Cấu trúc

```
listener/                 code (src/tg_triage), prompts, templates/github-ticket, rules (8 ACTIVE; roles/preflight DRAFT), tests
Docs/                     tài liệu Telegram triage
scripts/                  policy checker, reformat ticket, smoke model (fake tools)
deploy/                   build_wheel.py, agentfleet_deploy.py (THINKPAD)
config/listener.example.toml, systemd/tg-triage.service, .env.example
```

## Kiểm tra

```bash
cd listener && PYTHONPATH=src python -m unittest discover -s tests -t .
python scripts/check-telegram-triage-policy.py
python scripts/test_telegram_triage_policy.py
python scripts/test_reformat_telegram_issue.py
```

Kết quả tại thời điểm tách: `Ran 1269 tests … OK (skipped=2)`, checker `PASS` (33 rule, 52 runtime file).

`deploy/test_deploy.py` **không** được mang sang: bộ test đó kiểm cả service NailHub (`nailhub/`), phần này ở lại repo gốc. Script deploy vẫn dùng được cho `--service listener`.

## Không commit

Session Telegram, file `.env`, config thật có token, database SQLite. Xem `.gitignore`.

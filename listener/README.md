# Telegram Triage Agent

**Documentation version**: v1.8.0 · **Updated**: 2026-10-21 (Asia/Saigon) · **Owner**: AlexChu

Runtime/operator guide. The single business authority is [Telegram triage TG-01..TG-33](../Docs/01-product/telegram-triage-noissue_business_261015_v1.0.0.md); this README does not define a second policy. Historical normalization baseline was `9746ef2`; the subsequent THINKPAD runtime release was `6e2c913`. Autonomous/topic/lifecycle changes below require pinned release and enablement evidence, recorded separately from source review. Release evidence distinguishes a commit-bound build from a reviewed worktree snapshot; ancestry alone does not identify deployed bytes. Default source configuration remains dry-run; actual installed mode depends on operator configuration.

Agents taking over triage or GitHub ticket logging start with [AGENTS.md](AGENTS.md).

## Rule pack trợ lý

Rule pack `assistant-triage` ghép [nguyên tắc trợ lý](assistant/principles.md)
với các quy tắc quyết định trong [rules/](rules/README.md), kèm fingerprint để
kiểm tra đúng bộ nguồn. Pack được sinh bằng `python scripts/build-assistant-pack.py`
từ repo root; CI kiểm tra bằng `python scripts/build-assistant-pack.py --check`.
Không sửa `listener/assistant/assistant-triage.md` bằng tay. Khi đổi rule hoặc
principles, phải dựng lại pack trong cùng PR; pack thiếu, không hợp lệ hoặc
lệch nguồn thì bot từ chối khởi động trong rules mode.

## Offline verification (Python >= 3.11)

From `listener/`, PowerShell:

```powershell
$env:PYTHONPATH="src;<AgentBuilder>\common\src"
python -m unittest discover -s tests -t . -v
python -m compileall -q src tests
```

Tests use standard-library unittest, temporary SQLite files and injected HTTP
openers. The shared `agentfleet_common` package must be importable; the source path
above avoids installing it. Windows separates PYTHONPATH entries with `;`; on
POSIX use `PYTHONPATH="src:<AgentBuilder>/common/src"`.
Tests do not need sockets, tokens, sessions or a local model.

Before deploying listener, place the `agentfleet-common==1.0.0` wheel in
`/var/cache/agentfleet/wheels` and install it into the listener venv first, using
the offline cache. See AgentBuilder's `common/README.md` for the wheel build command.
The listener deploy guard must explicitly allow the retired module paths:
`--allow-removed tg_triage/ai_transport.py --allow-removed tg_triage/model_lock.py`.

Preferred rollback: `agentfleet_deploy.py --service listener --rollback <backup from the deploy that introduced agentfleet-common>`.
That backup holds the previous code and venv and needs no uninstall.
Only if redeploying an older release stage instead, run `pip uninstall agentfleet-common`
in the listener venv immediately before the deploy command; the guard refuses the
older stage while the package is present. If that deploy fails and rolls back to
the newer listener, reinstall into the listener venv before relying on the unit:
`pip install --no-index --find-links /var/cache/agentfleet/wheels agentfleet-common==1.0.0`,
then check that the unit is active.


## Configuration and commands

Use `config/listener.example.toml` as the TOML template. Store deployment config
at `/etc/tg-triage/listener.toml`, root:root mode 644. Do not place it inside the
root-only `/etc/agentfleet` directory. `GH_REPO` and `TG_TRIAGE_MODE` stay in the
service's EnvironmentFile `/etc/agentfleet/tg-triage.env`. A non-empty mode
overrides TOML. `check-config` reports credential lengths and warns about
ignored legacy declarations. Use `--env-file` to check a staged config against
the unit's env file without exporting variables into your shell.

### Quản lý key

Các key chỉ được đọc từ `[secrets] dir` (mặc định `/etc/tg-triage/secrets`).
Admin → **Key & cấu hình** xem trạng thái, nhắc hết hạn trong 7 ngày và xem 10
thay đổi gần nhất, kể cả giá model và gói tháng. Nếu helper sẵn sàng, chọn **Thay key** hoặc **Quay về key
trước**, nhập lại mật khẩu Admin rồi xác nhận. Web chỉ hiện tùy chọn restart
khi bot đang chạy. Nếu đang dừng, Web lưu key cho lần khởi động tới, Owner
bật bot qua CLI sau GO. Đóng tab không hủy job. Khi mất kết nối hãy xem tiến độ
hoặc lịch sử trước khi gửi lại, không chạy lại CLI trong lúc job chưa rõ kết quả.

**Giá model.** Trong **AI & Provider → Giá model**, Chủ xem những lượt thiếu giá,
so sánh đề xuất hoặc **Thêm model** bằng tay. Mỗi lần lưu tạo một mức giá mới theo
giờ Việt Nam. Để trống ngày giờ để áp dụng khi lưu. Chọn ngày cũ để xem trước số
lượt thay đổi và chênh lệch. Với giá đầu tiên, có thể tính bù các lượt cũ chưa có
giá. Muốn sửa sai, mở **Lịch sử**, thu hồi mức giá đó rồi nhập lại. Mọi lần lưu
cần mật khẩu. Mất mạng hay thiếu dịch vụ đọc giá vẫn nhập tay được.

**Chi phí** tính từ token và mức giá có hiệu lực lúc chạy. Lượt thiếu giá được đếm
riêng và bỏ khỏi tổng. Kết nối bằng key là **API trực tiếp**, bằng tài khoản là
**Quy đổi API**. Với **Gói tháng**, chọn kết nối đăng nhập, số tài khoản và kỳ áp
dụng. So sánh chỉ dùng các lượt của Listener còn trong nhật ký, không dự báo phần
còn lại của tháng và không chia tiền gói cho từng ticket. Xem [cài đặt, kiểm tra và
quay lui](../deploy/README.md#giá-model-và-gói-tháng).

**Tài khoản Codex.** Owner vào **AI & Provider**, ở dòng **Codex** chọn **Thêm**,
đặt tên và nhập lại mật khẩu Admin. Mở OpenAI, nhập mã thiết bị và cấp quyền. Sau khi
xác minh, chọn **Chuyển sang** để dùng tài khoản cho kết nối App Server tiếp theo.
Thêm tài khoản đầu tiên cũng cần bước chọn này. Không cần khởi động lại bot.
CLI trên máy Linux dùng chung danh sách với Admin.

~~~sh
sudo tg-triage codex list
sudo tg-triage codex status
sudo tg-triage codex check
sudo tg-triage codex add work
sudo tg-triage codex check work
sudo tg-triage codex use work
~~~

`status` hiển thị thông tin đã lưu. `check` xác minh tài khoản đang dùng với OpenAI.
Thêm tên sau `check` để kiểm tra riêng tài khoản đó mà không chuyển.
Dùng `sudo tg-triage codex login work` khi cần đăng nhập lại đúng tài khoản. Chọn tài khoản khác
trước khi gỡ bằng `sudo tg-triage codex remove work`. Gỡ chỉ xóa phiên lưu trên máy chủ.
Không gửi mã cho người khác. Chọn **Hủy** hoặc nhấn Ctrl+C trên CLI khi muốn dừng đăng nhập.
Xem [giới hạn, tài khoản cũ và khôi phục](../deploy/README.md#quản-lý-nhiều-tài-khoản-codex).

CLI trên máy chạy vẫn là phương án dự phòng cho các key khác. Các lệnh ghi cần `sudo` và hỏi
giá trị hai lần, không hiện ký tự.
Nhóm lệnh `secrets` ưu tiên `GH_REPO` và `TG_TRIAGE_MODE` trong môi trường tiến
trình. Nếu thiếu, lệnh tự đọc đúng hai biến này từ file env của dịch vụ.
Dùng `--env-file PATH` nếu file nằm ở chỗ khác.

~~~sh
sudo tg-triage secrets status
sudo tg-triage secrets set gh-token --restart
sudo tg-triage secrets set model-key.json --expires YYYY-MM-DD --restart
sudo tg-triage secrets set admin-password --restart
sudo tg-triage secrets rollback gh-token --restart
~~~

- `tg-api-id` và `tg-api-hash` luôn cần. `gh-token` cần ở live, `tg-proxy-secret`
  cần khi có proxy, `model-key.json` cần khi bật model cloud, `router-key` cần
  ở assistant live, và `admin-password` cần khi bật Admin. Có thể dùng chung
  `assistant-github-token` với `gh-token`, hoặc tách hai token theo phạm vi quyền cần dùng.
- Model chỉ nhập giá trị key, CLI tạo scope từ `[model]`. Mật khẩu Admin chỉ
  đổi qua CLI. Phiên Telegram vẫn đăng nhập tương tác bằng `tg-triage login`
  dưới user `tglistener`.
- `--stdin` nhận một dòng. Chỉ `secrets verify NAME` hoặc `set … --verify` gọi
  dịch vụ ngoài qua CLI, tương ứng ô verify tùy chọn trên Web. GitHub không tạo
  issue thử. Verify vẫn cho lưu khi chỉ kiểm định dạng hoặc chưa xác nhận được
  quyền ghi của token fine-grained, nhưng lỗi xác thực/dịch vụ sẽ không ghi key.
- `status` cần `sudo` hoặc quyền đọc secrets qua nhóm `tglistener`. Dùng `sudo`
  nếu thiếu biến cấu hình trong shell và file env chỉ root đọc được.
- `--restart` kiểm config, dừng hẳn unit rồi khởi động lại và kiểm journal của
  PID mới. Nếu kiểm tra lỗi, CLI thử khôi phục key cũ. Nếu báo chưa khôi phục
  hoàn chỉnh, Owner cần xử lý thủ công. Mỗi key giữ một bản trong `.prev/`. Audit nằm ở
  `/var/lib/tg-triage-audit/secrets-audit.log` (file `0600 root:root`, thư mục
  `0700 root:root`), hoặc đường dẫn bảo vệ do `[secrets] audit_log` chỉ định.
  Giá trị mặc định cũ `/var/log/tg-triage/secrets-audit.log` nếu còn trong TOML
  được hiểu là mặc định mới. Log cũ chỉ dùng để nhập lịch sử, không ghi thêm.
  Vì `--restart` luôn khởi động lại unit kể cả khi bot đang dừng có chủ đích
  (halt H1–H7 hoặc chưa có phiếu GO), khi đó hãy thay key KHÔNG kèm `--restart`.
- `admin-passwd --out` là lệnh legacy của GĐ1. Lệnh ghi file trực tiếp, không tạo audit
  và không gửi tin ops. Để đổi mật khẩu Admin, dùng `sudo tg-triage secrets set admin-password`.
  Lệnh này tạo audit và xếp tin ops.
- Mỗi lần ghi đã nhận có audit không chứa giá trị. Bot gửi tin vào group ops
  khi có thể, chỉ gồm tên key, nhãn người thực hiện và kết quả. Nếu bot đang dừng
  thì để lại tin chờ tối đa 30 ngày. Không tự gửi lại ca không rõ đã gửi hay chưa.
  Dùng audit để đối soát. Khi helper không sẵn sàng, trang vẫn đọc metadata và
  có lệnh CLI dự phòng.
- Khi nâng cấp từ GĐ1, Owner làm theo [thứ tự cut-over GĐ2](../deploy/README.md#listener-key-cut-over-giai-đoạn-2).

Audit mặc định cần Owner chạy `sudo tg-triage secrets migrate-audit` bằng
wheel mới, trước khi bật helper và sau khi dừng các CLI ghi bản cũ. Chỉ khi
cài mới thật sự không có legacy mới dùng `--no-legacy`. Không writer nào tự
nhập log. Khi thiếu xác nhận hoặc fingerprint log cũ đã đổi, CLI, ACK và
Web đều chặn ghi. Lệnh không đổi key, không restart và không ghi đè log.
Sau rollback đổi path, Owner đối soát phần append thủ công theo [runbook](../deploy/README.md#chuyển-audit-listener-sang-varlib).
Không xóa, di chuyển, rotate hay truncate audit cũ ngoài quy trình
`migrate-audit --retire-legacy --archive <path>`. Không để rule logrotate phủ
`/var/log/tg-triage`. Nếu báo `audit_legacy_unsafe`, kiểm quyền và đường dẫn
theo runbook trước khi thử đối soát hoặc retire.
Nếu rollback tạo lại legacy sau retire, giữ nguyên file và đối soát theo
runbook. Archive dùng để retire phải là file riêng `0600 root:root`.

```text
sudo tg-triage check-config --config /etc/tg-triage/listener.toml --env-file /etc/agentfleet/tg-triage.env
python -m tg_triage login --config /etc/tg-triage/listener.toml
python -m tg_triage run --config /etc/tg-triage/listener.toml
python -m tg_triage export-csv --config /etc/tg-triage/listener.toml --out /var/lib/agentfleet/tg/review.csv
python -m tg_triage export-csv --db /var/lib/agentfleet/tg/triage.sqlite3 --out /var/lib/agentfleet/tg/review.csv
python -m tg_triage usage-daily --config /etc/tg-triage/listener.toml --days 30 --tz +07:00
python -m tg_triage usage-daily --db /var/lib/agentfleet/tg/triage.sqlite3 --days 30
```

For a dry-run, keep `mode = "dry-run"` or set `TG_TRIAGE_MODE=dry-run`.
Dry-run records classification and decisions; it never initializes or calls the
GitHub client. The owner CSV has a UTF-8 BOM and blank review columns. Formula
prefixes in cells are neutralized with an apostrophe; the file has mode 0600.
CSV export reads only the database path from TOML or `--db`; it does not load
Telegram/GitHub credentials and opens SQLite read-only without recovery or
schema changes. A missing database exits with code 2 without creating paths.

`usage-daily` prints JSON for local calendar days (including today), defaulting to
30 days and timezone `+07:00`. It reads only the database path from config (or uses
`--db`), opens SQLite read-only, and works with databases predating classification
logging. Per day/provider/model it reports model calls, ok/error counts, prompt,
completion and cache-hit tokens, and cost. Classification totals are grouped by
phase/final state, with runs using model calls and summed reasoning tokens (null
when unavailable). Calls come from `model_usage`; they are not double-counted from
classification rows. For negative offsets use `--tz=-07:00`.

Rules evaluations record one metadata-only `classification_runs` row per attempt,
including retries and zero-call early decisions. Several groups share a `MULTI`
row and structural outcomes. Decisions reflect evaluation time; later execution
overrides are excluded. Classic intake and the unread-document branch have no
classification run. Proposals retain IDs, field names and enums, never text or
field values. Provider/model identify the last recorded call; totals include all
calls and fallback. Early decisions in `process()` use phase `early`, zero model
calls and a null proposal; this includes ordinary chatter and `/question`.
Reasoning tokens and finish reason remain unavailable.
`classification_tool_calls` is reserved for later tooling and has no current
automatic writer. Tool arguments retain names, types/lengths and explicitly named
integer IDs; raw values and nested content are discarded. Logging failures warn
and leave classification behavior intact. If a caller's SQLite transaction is
open, completed run metadata waits in a per-Store memory queue (at most 500 rows).
Deferral emits an INFO queue-length notice at most once per minute. The next safe
classification write or periodic maintenance flushes oldest first, committing each
row separately. Row-specific binding/constraint failures drop that row with counted,
rate-limited warnings and continue; connection/storage failures retain rows for retry
without blocking retention/backfill. Maintenance returns quietly during an existing
transaction. Overflow drops oldest rows with counted warnings at most once per minute.
Shutdown attempts a safe flush before closing Store. Unflushed rows are lost on process
exit. Logging never commits or rolls back the caller's transaction.
Hourly maintenance uses `[assistant] retention_days` (default 90, range 1–3650)
for these two tables, deleting tool rows first. It backfills recent single-group
message-space ticket links from `messages.issue_url`; topic references are excluded.
`model_usage` keeps its separate 90-day retention rule.

On the ThinkPad, the provisioned environment must have the declared Telegram
dependency and the package (or `listener/src` on PYTHONPATH). The supplied systemd
unit assumes `/opt/agentfleet/listener/.venv/bin/python` can import `tg_triage`.
The prompts (`classify.md`, `case.md`, `topics.md`, `followup.md`) are loaded from `listener/prompts/` in a
source checkout or from `share/tg-triage/prompts/` under the installed Python prefix.
`run` loads `topics.md` at startup and exits if it is missing, so a bad install is not
discovered window by window. Keep the prompts fixed while processing messages.

Run interactive login as `tglistener` before starting the service; phone, OTP
and 2FA prompts do not echo input. The session file is set to mode 600. The
service never prompts for login. It requires a user account, ignores outgoing
and private messages, and processes only configured group IDs.

Ensure `/var/lib/agentfleet/tg` is owned by `tglistener` with mode 700, and
`/etc/agentfleet/tg-triage.env` is root-owned mode 600. Both session and database
contain sensitive data. SQLite files are set to mode 600. Run a single service
instance per database. On Linux, run/login reject data directories unless they
have mode 0700 and belong to the current user. The CLI sets umask 0077. Run and login hold
a non-blocking OS lock on `tg-triage.lock` in the database directory, acquired
before recovery; a contended lock exits with code 3. Linux uses flock and Windows locks byte zero.
CSV export does not perform recovery or change message decisions.

`[telegram] source_reactions` defaults to `true`. Set it to `false` to stop every reaction
the bot places in source groups (received heart, issue OK hand, command heart); text output
is unaffected. The key is read at startup, so restart the listener after changing it. The
Owner requested it off on 2026-11-05 until go-live (TG-13); the live-config change is a
separate deploy step. Turning it back on does not backfill reactions for items finished while off.

The experimental `[thinking] decision_rules_enabled` setting defaults to `false`.
With it off, existing intake and ANALYZE/STATUS behavior remain in use. With it on,
`check-config` requires thinking and autonomous mode, a separate `telegram.ops_chat_id`,
and a complete ACTIVE rules snapshot; it prints the rules fingerprint. `run` loads
the same validated snapshot once at startup. On 2026-10-30 the Owner approved the six
decision rules as ACTIVE and the eight ops template wordings. The bot remains off;
roles and preflight remain DRAFT and no operational GO has been granted. In rules mode, informational questions and
chat are CHAT; the separate legacy ANALYZE/STATUS behavior remains available with the
flag off. A closed target is conservatively held for Owner review. Unread PDF/Office
attachments may accompany a ticket when the caption independently supplies the required
facts; requests that depend on unread content, or failed/oversized text extraction, hold.
A later message may join an old pending
topic only through an actual Reply; similarity or timing alone does not grant binding.
An ops answer arriving while that topic has a reserved batch effect is retained in
pending review for Owner inspection; it is not silently merged into the executing plan.
In rules mode an unresolved reserved or ambiguous GitHub operation, batch group or
ops notice stops the worker and prevents restart. Inspect the relevant operation and
its external result with the Owner before recovery; untouched planned groups and queued
messages stay recorded. No automatic reset or retry is performed. A crash before a
warning is sent can leave only the startup halt diagnostic for the operator.
An attachment release/upload with an unknown outcome halts immediately and requires
Owner inspection; an internal batch checkpoint alone may be reconciled only when
the write ledgers prove either no effect or a completed effect and sent notice.

The 24-hour limit on extra context covers only messages added between the pulled
parent and the reply. Original reply targets keep the normal history rules, with no
age limit. If the expanded batch cannot retain `group_mood` or an original reply
target within the request budget, the bot runs the original batch without pulling.

### Owner runbook for ambiguous parent pulls

Keep the worker stopped. Back up SQLite and inspect the copy in read-only mode.
Find the affected batch group in `rules_batch_groups` and its `pulled_keys` and
`source_keys` in the saved plan. Cross-check those keys against the new source messages, the new topic's
`rules_sources`, and the historical rows marked
`rules_parent_pull_ambiguous`. A crash may leave those rows marked
`rules_parent_pull_claimed` instead. Check the configured GitHub repository for
the exact `<!-- tg:<chat_id>:<anchor_id> -->` marker. The anchor is the smallest
message ID in the group's `source_keys` (excluding `pulled_keys`), so the topic
is `<chat_id>:<anchor_id>`. For example, if 7133 was pulled and `source_keys`
contains 7134 and 7135, the marker uses 7134 even when 7135 is the Reply to 7133.
Verify the outcome of the anchor's reservation. If the result cannot be established,
leave the halt in place. An intact pre-POST checkpoint is different. On switching
to propose, the worker releases the temporary claim and retries only the original
sources with no completed effect.

- **Issue exists:** reconcile the anchor and its case/group against the
  verified issue first. For each pulled row, set `decision='issue'` and copy
  `issue_number`, `issue_url`, `case_key`, `group_key` and the settled classification
  metadata, including `reason`, from the anchor. Keep `github_called_at`
  on the original anchor only. Keep the new topic's source refs and reconcile the
  case/group membership counts. Never restore these rows to F2 if the issue exists.
- **No issue was created:** set the pulled rows to `decision='chat', reason='F2'`.
  Leave their unassigned `case_key`, `group_key`, `issue_number`, `issue_url` and
  `github_called_at` as NULL. Delete only their `rules_sources` refs from the new
  topic. Keep the old F2 topic and its refs intact.

Apply the Owner-reviewed reconciliation as one transaction, including the original
reservation and batch checkpoint based on the verified outcome. Recheck the
read-only startup gate on a reconciled copy before restarting. Do not clear a
reservation just to pass the gate or replay a POST or notice whose outcome is unknown.

## Knowledge MCP for code evidence

Set `knowledge_config` to the Knowledge MCP TOML and `knowledge_code_dir` to the
absolute release directory containing the `knowledge_mcp` Python package. On
Linux use the resolved release directory, for example `/opt/knowledge-mcp/<commit>`.
The Listener account needs read access to the published index and permission to
append to the Knowledge access log.

Set `knowledge_sha` to pin a published 40-character SHA across cases. With the
field empty, each case pins the current snapshot when it routes. The evidence
records the SHA it used. Leave `[code_repro].enabled` off until the release gate
and a dry run on the deployment host pass.

## Code Repro model transport

`[code_repro] transport` chooses how a Code Repro case reaches a model. `"router"` (default)
uses the assistant router. `"app_server"` opens one connection per case to a relay socket on
the same Linux host (user `codexapp`, group `tgcodex`, CLI pinned to 0.169.1). The Listener
still runs every tool and checks every piece of evidence; the App Server only carries the
conversation. The tools it offers the model are the read-only ones the Listener runs itself
(`find_modules`, `get_module`, `search_code`, `read_file`, `list_dir`, `file_history`,
`get_messages`, `get_ticket`, and `get_image` only while `max_images` is above 0); the
Listener-side `file_history` and `get_ticket` are plain reads, like the others.

The relay in front of the App Server (`tg_triage.codex_app_relay`) fixes the thread
configuration whatever the client sends: read-only sandbox, no approvals, and the 0.169.1
configuration keys that turn off the shell, `view_image`, goals, multi-agent, web search,
apps/connectors and `request_user_input`. Only `initialize`, `account/read`, `thread/start`
and `turn/start` pass through it. This was checked on 0.169.1 against a mock provider (the
model request then lists no tools); it was not checked with a real account or model, and
anything the CLI adds outside those keys is not covered. A model that still asks for such a
tool ends the turn as `unsupported`, which the deploy runbook counts before the first real
case. Images (at most `max_images`, newest first) travel as separate inputs, and are only
loaded at all when `model.cloud_consent` and `model.cloud_image_consent` are both true; code
read by the tools and those images go to OpenAI through the OAuth account the Owner
configured. There is no fallback to the router when the App Server fails: the case follows the
normal internal failure path.

```toml
[code_repro]
transport = "app_server"

[code_repro.app_server]
socket = "/run/tg-triage-codex-app/app.sock"
workspace = "/var/lib/tg-triage-codex-workspace"
model = "<App Server model id>"
case_timeout_s = 135
max_turns = 8
max_images = 2
```

| Key | Default | Meaning |
|---|---|---|
| `socket` | `/run/tg-triage-codex-app/app.sock` | Absolute POSIX path of the relay socket; its directory must belong to root and not be group/other writable |
| `workspace` | `/var/lib/tg-triage-codex-workspace` | Absolute POSIX path of the empty read-only directory the App Server starts in |
| `model` | empty | The App Server's own model id; 1..128 characters from `A-Za-z0-9._:-` (the same rule the relay applies, so a `/` or a space is refused at config time); required when `transport = "app_server"` |
| `case_timeout_s` | `135` | Wall-clock budget of one case: above 110 (twice the 55 s turn budget, so the first turn cannot use up the case), at most 900 |
| `max_turns` | `8` | Model turns per case, integer 3..16; the answer is forced two turns before the limit, and at any turn when less than 55 s of the case remains |
| `max_images` | `2` | Newest images sent per request, integer 0..4; older ones are replaced by a "not attached" marker, and `0` also withholds `get_image` |

Unknown keys are rejected. Parsing checks values only: `check-config` additionally exits with
code 2 when `transport = "app_server"` and `[code_repro].enabled = true` while the socket is
missing or the platform has no `AF_UNIX`, so enable the socket before switching.

Rollback: set `transport = "router"` (or `code_repro.enabled = false`) and restart the bot.
Machine setup, socket and unit installation and the longer rollback steps are in
[deploy/README.md](../deploy/README.md#owner-setup-for-codex-app-server-code-repro).

## Provider configuration and telemetry

Business/consent/reasoning boundaries: [TG-30..TG-32](../Docs/01-product/telegram-triage-noissue_business_261015_v1.0.0.md#tg-30--provider-và-privacy-reasoning). Provider fields below are technical examples, not the installed production profile.

```toml
[ollama]                   # server address and the "not sure" threshold
url = "http://127.0.0.1:11434"
confidence_threshold = 0.7

[model]
provider = "ollama"        # or a hosted provider, see below
model = "qwen3.5:9b"
think = true               # turn the model's reasoning on (Ollama "think": true)
timeout_seconds = 600      # reasoning is slow on CPU; measure on the real host before fixing the value
```

- **Provider layer** (`tg_triage/provider.py`): the pipeline talks to a provider with two calls,
  `classify_topics(transcript)` and `analyze_case(messages, forced_type=None)`, both returning the same
  records as before; code validates and decides everything. `OllamaProvider` (built on `classifier.py`) is
  the first one. `classify_topics` accepts the window's messages or an already built transcript string.
- **`provider = "claude"` is not supported yet:** it is a `ConfigError` ("unsupported provider"), as are unrecognized values outside the supported provider list. When it is built, e-mail and phone numbers must be redacted
  before text leaves the machine.
- **Old layout:** `model` and `timeout_seconds` under `[ollama]` are still read when `[model]` does not set
  them; `[model]` wins. Without any timeout the default is 600 seconds. No new dependency.
- **Hosted provider, images, backup, usage and price** (`provider = "deepseek" | "openai" | "anthropic" |
  "compatible"`, see `config/listener.example.toml`). Hosted calls need `cloud_consent = true`; e-mail and phone
  numbers in the text are redacted before it leaves the host.
  - **Images:** a hosted OpenAI-compatible provider (deepseek / openai / compatible) receives images only when
    `cloud_consent` AND `cloud_image_consent` are both `true` (default `false`). They are sent as
    `data:<mime>;base64,...` parts of a user message (mime sniffed from the bytes: jpeg, png or webp; any other
    type, or an `anthropic` provider, never leaves the host). A request with images may be up to 20 MiB; a text-only
    request stays limited to 128 KiB. Without the second consent the case is judged by local Ollama vision.
  - **Backup:** `[model] fallback = "ollama"` (default for a hosted provider; `"none"` keeps the old refusal),
    `fallback_model` (default `qwen3.5:9b`), `fallback_think` (default `true`); the Ollama address and timeout come
    from `[ollama]` / `[model] timeout_seconds`. When the hosted call fails (any provider error, broken JSON, an
    unusable answer after the usual retry, missing key or consent) the very same request runs on local Ollama with
    its local vision. If that fails too the answer is "none" as before (needs-human). The pipeline never sees the
    switch.
  - **Usage:** every model call, errors and fallbacks included, adds one row to the SQLite table `model_usage`
    (`ts`, `provider`, `model`, `role` = `primary` | `fallback`, `outcome` = `ok` or an error code such as
    `rate_limited`, `timeout`, `invalid_json`, `invalid_output`, token counts, `cache_hit_tokens`, `latency_ms`,
    `cost`). Rows are kept 90 days. Message text, images, prompts and keys are never stored or logged.
  - **Price in `model_usage`:** This counter is independent of the time-based estimates on the Admin cost page.
    `[model.pricing]` (per 1M tokens at peak): `currency` (`USD`), `input_cache_hit` (`0.006`),
    `input_cache_miss` (`0.3`), `output` (`1.2`), `offpeak_factor` (`0.5`), `peak_hours_utc`
    (`["01:00-04:00", "06:00-10:00"]`, Monday-Friday UTC; everything else is off-peak). The defaults are
    deepseek-flash (api-docs.deepseek.com/quick_start/pricing, measured 2026-10-15); openai / anthropic / compatible
    have no built-in price and cost 0 until set. `cost = (cache_hit * hit + (prompt - cache_hit) * miss +
    completion * output) / 1e6`, times `offpeak_factor` off-peak. Local Ollama costs 0.
- **Reasoning stays private:** with `think = true` Ollama returns the reasoning in `message.thinking` next to
  the JSON in `message.content`. Only `content` is parsed (a leading `<think>...</think>` block left in
  `content` is stripped first). The reasoning is never read, logged, stored in SQLite or put in an issue.
- **What the model returns** (topics and single case alike): `category` in `{bug, task, feedback, chat}`,
  `type` (kept for compatibility), `actionable` (bool), `confidence`, `title`, `summary`, `priority`,
  `missing_info` (list) and `reason` (a short why). `verdict` is optional: when absent it is derived
  (`chat` = noise, a ticket category = ticket, or needs-human when `actionable` is false).
- **`reason`** is stored for the reviewer only, in `messages.model_reason` (a new column added with a safe
  `ALTER`; the older `reason` column keeps the code's own reason such as `auto_needs_human`) and exported in the
  `model_reason` column of `export-csv`. It is bounded to 300 characters and is never put in an issue, a log
  line or a GitHub call. The model is told not to put e-mail or phone numbers in it.

## Listening scope and reactions (Engineering Doc B.16)

`[telegram] listen_all_groups` (boolean, default `false`). When `false`, only the
non-empty `chat_ids` list is listened to. When `true`, every basic group and
supergroup the account is in is listened to (private chats and broadcast channels
are ignored, as are outgoing messages), `chat_ids` must be empty or omitted
(otherwise `ConfigError`), and startup replay of queued messages covers all chats.
Enabling it stores content of every joined group in SQLite; decide deliberately.

The Owner may save an explicit group list and a verified same-ID GitHub rename in
**Dự án → Chi tiết**. If present, the root-owned `main-project.json` in the secrets
directory overrides the group scope above. A malformed or incorrectly owned file
stops startup. The original repository name remains the key for stored ticket
history. Transport and displayed ticket links follow the verified name. See the
[installation and rollback steps](../deploy/README.md#dự-án-chính-trong-listener-admin).


Text replies and reactions are defined by [TG-11..TG-13](../Docs/01-product/telegram-triage-noissue_business_261015_v1.0.0.md); live mode can send success, clarification, error and quota notices through the existing Telegram client.

## Delivery and failure behavior

Incoming content is committed as `queued` before metadata lookups and queueing.
The worker transitions it to `classifying`. Restart replays queued/classifying
records from stored content, retaining sender and public chat metadata. Each
classification increments `attempts`; startup quarantines queued/classifying
records with attempts >= 2 as error for human review. Invalid UTF-8 ingress
surrogates become U+FFFD; invalid model strings are rejected with a bounded retry.
Unexpected per-message failures are quarantined without classification fields
and the worker continues with the next message. Completed
keys are skipped. Only immediately before calling GitHub does it become `pending`.
The hourly issue quota counts reserved issue-creation attempts (including sibling creates and timeout/5xx outcomes; comments do not consume it)
and timestamps in the future if the clock moves backwards.
GitHub errors are recorded without retry. Old pending records are marked error
on startup and require manual review against their
`<!-- tg:chat:message -->` issue marker before any manual retry. This prevents
automatic duplicate creation after an ambiguous request outcome; it does not
promise delivery of every issue after a crash.
Errors after a durable GitHub reservation warn that an issue may already exist
and require a repository check before any manual retry, including errors while
writing the result to SQLite. Errors before reservation retain the exception
class without blaming GitHub. Failure quarantine clears classification fields.

A single queue worker runs synchronous pipeline work in a thread. SIGTERM and
SIGINT stop taking further queue entries. Incoming messages during shutdown are
still stored as queued without entering the memory queue. The handler remains
registered until Telegram disconnects. The
service waits up to 120 seconds for the active worker, then disconnects Telegram.
Remaining queued content stays durable for restart. If the active call exceeds
the deadline, the service disconnects and exits the process without closing
SQLite under that thread; queued/classifying records replay and pending records
require review on next startup. Systemd allows 150 seconds before forced stop.
Terminal disconnects exit nonzero for systemd restart. Configuration errors,
missing login sessions and bot accounts exit 2, which systemd does not restart automatically.
Startup calls `get_me()` directly: only a missing user means missing login;
RPC and network errors exit 1 so systemd can restart the service.
Queue backlogs and an alive heartbeat are logged without content. Exception
diagnostics include only class names. Transport warnings forward logger name,
severity and exception class, never the library's original message or traceback.
HTTP bodies, headers and raw exception text are never logged. Labels are mapped
exclusively from the fixed code allowlist.
User/model fields disable GitHub references, links and Markdown images; the
defense covers bare `www.` links regardless of case. The
code-generated Telegram source link stays clickable. CSV formula defenses also
cover leading whitespace and full-width formula characters.

Reconnect reference: [Telethon client documentation](https://docs.telethon.dev/en/stable/modules/client.html). The adapter checks the installed client signature before constructing it. Integration evidence is specific to the measured host/version; unit tests do not establish AI accuracy or uptime SLA.

## Storage and operator recovery APIs

For storage locations, table/key mapping, read-only SQL, failure diagnosis and recovery evidence, use the canonical [memory and debug procedure](../Docs/01-product/telegram-triage-noissue_business_261015_v1.0.0.md#bộ-nhớ-truy-vấn-và-debug-vận-hành). Confirm the active host/config before using deployment-specific paths.

See [TG-16..TG-27](../Docs/01-product/telegram-triage-noissue_business_261015_v1.0.0.md) for trusted routing, binding, split, ambiguity and recovery eligibility. `cases`, `groups` and `reconciliation` preserve original accounting; additive `followup_roots`, `followup_jobs`, `followup_operations` and `followup_analysis_retries` hold conversation state and auditable operations. Main SQLite contains original text and context; usage/log privacy does not mean the main database is content-free.

`Store.ensure_followup_job(chat_id, message_id)` is the explicit, single-message legacy seed API. `Store.retry_followup_analysis(chat_id, message_id, configured_repo, expected_notice_id)` is the narrowly guarded terminal-analysis retry API. Neither is a global replay command. Read the eligibility and no-POST-retry restrictions in the canonical rules before operator use. Preserve backups, original IDs and external-operation evidence; never reset original cases to recover uncertain GitHub outcomes.

Profile lookup is performed by `make_public_profile_address_resolver` at notice send/edit time; caches remain transient. See [TG-28..TG-29](../Docs/01-product/telegram-triage-noissue_business_261015_v1.0.0.md) for permitted evidence and fallback.

## Webapp scope review on gw-01

GĐ1 ranks Webapp screen matches by tab or section when present. The ranking is
a search hint. GĐ2 can review a completed, unpublished Webapp bug with
`runtime_scope.preview_job` in an isolated Listener store. Supply the job and
run IDs, the reviewed catalog used by that run, the host's current sync status
file and the independently checked actor and screen. An action ID identifies
a module confirmed by separate evidence of the action. Never derive it from
the top search hit. The function returns module IDs and a reason only.

Both Webapp and BE need fresh, matching full commit IDs for a selection.
Each Webapp candidate needs a cited source location under its module paths.
Mismatched inputs, wildcards and unresolved shared screens need QA review.
This preview creates no queue entry and gives no permission to navigate or
publish. The existing isolated POS transport remains a separate rehearsal.

Run the inventory check from the repository root with the Listener environment
and an explicit Webapp QA matrix. Set `MATRIX` to the reviewed Markdown file.

```sh
PYTHONPATH=listener/src python3 -B scripts/nexora-modules/audit_webapp.py \
  --catalog listener/assistant/nexora-modules.json --matrix "$MATRIX" \
  --status /var/lib/tg-triage-code-sync/status.json \
  --fe /data/repos/vlink-nexora-fe --be /data/repos/vlink-nexora
PYTHONPATH=listener/src python3 -B scripts/nexora-modules/test_audit_webapp.py
```

When checking a regenerated catalog, supply the last reviewed file via
`--baseline-catalog`. The audit keeps the source comparison from that revision
to the current sync separate from the candidate's freshness check. It reports
ID replacements and changed roles, routes or source paths even if both current
documents were updated together. The FE generator stores unassigned paths in
`shared_paths`. A shared or routing entry alone never proves module ownership.
The shared views are a subset of unowned views, so do not add their counts.

The audit compares the matrix with catalog IDs, roles and sample routes. It
reads pinned Git trees and flags changed entry points, added components and
unmapped views. File names and directories are review hints. A reviewer
must still trace navigation, tabs, overlays, roles and feature flags. Keep
the JSON internal. Exit 1 requests review and exit 2 indicates invalid inputs.
An empty queue cannot authorize rollout or substitute for a browser test.

## Runtime screenshot storage (isolated integration, disabled)

The default worker supplies no `evidence_policy`. Existing jobs and new v1-only
jobs keep their publication path. A trusted host can select an approved POS
services case by `(job_id, run_id)` and return a `runtime_evidence.Plan` for a
validated Webapp bug. Never obtain that decision, a file path or an account
from a ticket or model response. The v1 finish savepoint records the job flag
and the runtime row together. A missing or mismatched link requires inspection.

Call `runtime_evidence.step(store, transport)` outside the model worker and any
SQLite transaction. Each call claims at most one runtime. Its return value
indicates work, and `is_verified` checks storage only. The trusted supervisor
must authenticate its local peer, bind the producer to the issued capture ID
before capture, and attest that exact binding on each reply. Raw D2 receipts
alone do not prove ticket ownership. The supervisor must stop each operation
before returning, even on timeout. The storage process validates PNGs, masks,
quota and durable bytes, then a separate invocation verifies both files.

For the fixed POS services case, call `runtime_evidence.pos_result(store,
job_id=..., runtime_id=...)` to read the internal decision. A checked pair
and a separate matching storage verification are both required for a
conclusion about Wax. An explicit empty state preserves `EMPTY_ANOMALY` with
`NOT_REPRODUCED` for the specific Wax symptom. A capture or storage failure
returns a bounded `BLOCKED` reason. The step is null when the host cannot
prove how far the browser got. Pending, unbound and older terminal rows
without a decision return `None`. The additive SQLite migration leaves old
history intact. No raw DOM samples or error messages are stored.

The D2 producer currently attests only a valid pair followed by Gel. The
richer snapshot protocol and early UI stops require a trusted isolated
fixture transport, `Plan("rehearse", "pos-services-catalog")` and the explicit `rehearsal=True` call
option. The gateway envelope always identifies its producer and cannot use
that option to submit fixtures. Keep publication disabled for every result.

The queue waits up to 15 minutes. A claimed runtime has 5 minutes in total,
with at most three claims and one capture. Only interrupted or late store
operations may resume. A supervisor holding exclusive ownership can call
`recover_interrupted` after confirming that the exact prior operation stopped.
Time passing alone cannot reclaim its slot. An internal preview reader must
check access, retention and redaction. `get_screenshot` checks the job, run,
allowed name, proof and digest again.

All runtime rows stay on hold, including verified, failed and expired rows.
This integration includes no production transport, uploader or cleanup job.
A final reconciliation receipt is still required before a seven-day retention
clock can start. The test suite uses isolated fixtures only. Run
`python3 -m unittest -v tests.test_runtime_evidence` with the offline test
environment described above.

### Webapp fixture trials in an isolated worktree

Only the offline host may opt in to `runtime_scenarios.TrialPolicy(catalog, reviews)`
as the worker's `evidence_policy`. Pin a QA `Review` per job to the complete
case digest and the reviewed flow. The five fixed examples cover public booking
search and staff calendar changes. The sync refs, catalog, actor, route, action,
source lines and transport must match. A missing review or an unsupported
Webapp match in this policy keeps the job on hold. A legacy POS plan must name
its module explicitly. Reconcile unfinished rows without a scenario manually.
The additive migration preserves terminal history.

Exercise the fixture adapter with `runtime_evidence.step(store, transport,
rehearsal=True)`. Read `trial_result(store, job_id=..., runtime_id=...)` in
that module. Verify the identity and order of both captures, the control states
and the calendar response order. The internal verdict reports only whether
the final stale state was seen. It gives no permission to publish. The POS
socket cannot execute these Webapp trials. Test the ledger offline with
`python3 -m unittest tests.test_runtime_scenarios tests.test_runtime_evidence`.

### Webapp socket rehearsal on gw-01

For the five reviewed examples above, the isolated host can supply
`gd2_webapp.WebappGateway("/ipc/evidence.sock")` to the same rehearsal step.
The protocol `gd2-webapp-rehearsal/1` requires a case pinned to the actor,
flow, Git revisions and queue attempt. The supervisor under
`scripts/gd2_webapp/` accepts only the Listener process that it started.
Use a sealed test bundle, temporary storage and private systemd units with
loopback only. The browser sees fixture pages and mock API replies. Only the
storage process sees the reference images. It checks the image pair before
and after persistence. Keep the existing POS gateway for POS.

The recovery exercise suppresses one response after storage. A fresh Listener
may reuse that receipt once, after the original process has stopped. An unclear
outcome stays on hold. Verified images are readable only for the matching job.
The fixture result keeps `publication=false` and `hold=UNKNOWN`. This test path
does not configure a running Listener or authorize uploads. In `listener/` run
`python3 -m unittest tests.test_gd2_webapp` for the protocol tests.

### Internal runtime preview

The offline Listener in `scripts/gd2_webapp/listener.py` uses
`runtime_handoff.preview(store, key, read=gateway.read)`. Build its key from
the host job, source run, runtime, epoch and repository. Supply the creation
intent for CREATE or the issue number for APPEND. The result is an internal
`code_repro/v2` preview. It cannot authorize a send or prove a published
baseline. A blocked result carries the reason and no images. Missing or
inconsistent evidence returns `None` and leaves the case on hold.

The storage actor verifies the masked images. The Listener reads the pair
outside its transaction and rechecks the same checkpoint before returning
either image. It can preview a follow-up when the source comparison produced
no new Evidence text. Compare normalized decisions with `semantic_changes`.
A different run ID, timestamp or image digest alone is not a material change.
The real publication and board paths stay closed for the rehearsal.

Each temporary systemd role starts with its own root directory. A bind target
left by one role must not appear as a readable path for another. Run the unit
checks from `listener/` with `python3 -m unittest tests.test_runtime_handoff`.

### gw-01 rehearsal with the real service accounts

Use the isolated one-shot supervisor in `scripts/gd2_rehearse.py` with the
reviewed gateway harness. It accepts a sealed snapshot from the operator.
The normal service and its configuration stay unchanged. No user-provided
commands, accounts or destinations enter this path. Rehearsal is the only
supported mode. Never give the Listener systemd administration privileges.

The temporary Listener uses `gd2_transport.Gateway(socket_path)` as the
transport for `runtime_evidence.step`. The local socket authenticates the
supervisor by kernel UID and the Listener by UID and process ID. Before the
Playwright child may start, the supervisor records the job binding with the
native systemd invocation, then supplies the unmodified capture report to
the isolated storage process. Only a separate verified receipt enables
`get_screenshot(..., read=gateway.read)` for the two permitted names.

Use `scripts/gd2_pos_check.py` as `qa/listener.py` in the sealed
`gd2_rehearse.py` snapshot. It runs only as the temporary Listener in the
private PID namespace with the supervisor socket. Its two inputs are synthetic
Webapp follow-ups. It uses the normal gateway protocol and checks that both
the decision and images stay hidden after a lost ingest reply and immediately
before verification. The successor must prove the original operation stopped
and match the saved receipt. The pinned D2 demo can only prove Gel remains
after filtering. This check does not qualify other outcomes on a deployed UI.
Keep both tickets on hold throughout the rehearsal.

A lost response raises `OperationUncertain`. The caller must stop processing
and leave the busy row intact. Only a successor with exclusive ownership and
positive stop confirmation can call `recover_interrupted`. In this rehearsal
the supervisor keeps its private journal across the Listener restart and
can replay the exact acknowledged ingest. Supervisor loss requires operator
inspection. No automatic recovery, live credential handling, deployment or
publishing is enabled by this rehearsal.

#### Recovering the rehearsal when both processes stop

The optional operator tool in `scripts/gd2_recovery.py` extends that rehearsal
for a cold restart on the same boot. It requires the reviewed archive and
private scratch directory of the interrupted test. It never locates a run by
scanning for recent files. The normal service never starts this tool.

The first supervisor records its identity and Listener invocation, then seals
the completed ingest and hashes of the originating records. The next owns
the directory lock, checks both prior processes have gone, compares the
isolated Listener's SQLite proof with the sealed binding and manifest, and
runs a separate read-only verification under gd2store. Only the authenticated
successor may consume this acknowledgement once. The original ingest identity
survives. No image is recaptured to repair an interrupted response.

On an eligible retry, recovery advances the attempt and lease in one SQLite
transaction while retaining the busy slot. Call `step` on the same Store and
worker thread. With a bound stop callback, use its owner as the transport.
Only that process can consume the in-memory reservation. The retry counts
even if the worker exits before sending it. Losing both processes after the
transfer leaves the first job held, and the next job waits for reconciliation.
This does not repair an already released row from an older rehearsal.

A missing or inconsistent checkpoint, uncertain process state, expired or
different job, another owner or a second interruption during transfer requires
manual reconciliation. Keep the old queue and vault intact. A hold is not a
successful recovery. This path covers the first ingest of the synthetic pair
only. It is not installed, enabled on live traffic, or tested across a reboot.

## Media configuration and packaging

`[aggregation]` controls `window_minutes`, `max_messages_per_case`, `max_messages_per_window`. `[attachments]` controls `max_bytes`, `max_per_case`, `max_documents_per_case`, `max_per_hour`; use the checked [example TOML](../config/listener.example.toml) for current defaults. Image and document counters are separate per-case limits and share upload quota. Uploaded evidence belongs to the configured repository: verify its access before enabling media.

Allowlisted images are signature-checked JPG/PNG/WEBP; document metadata is checked by `attachments.document_extension`. The pipeline downloads into private temporary directories, reuses prepared images for initial vision/upload and deletes temporary files after processing. Playwright stages accepted media in the target GitHub editor. A separately authorized host is required. Followup scope planning reuses stored media provenance; only a new reply photo is prepared for multimodal enrichment, without re-reading old pixels. Detailed behavior/limits live in [TG-14..TG-15/TG-22](../Docs/01-product/telegram-triage-noissue_business_261015_v1.0.0.md).

## Topic memory and read-only trace

The [canonical foundation/lifecycle contract](../Docs/01-product/telegram-triage-noissue_business_261015_v1.0.0.md#nâng-cấp-harness-phạm-vi-foundation-và-quy-tắc-đích) defines authority and scope. This release adds opt-in autonomous semantic routing, batched followups and closed-ticket lifecycle. Original intake history remains separate from the validated `triage_current_topics` partition; partial siblings and unresolved membership are explicit. Legacy window routing remains available when autonomous is disabled.

```toml
[thinking]
enabled = true
topic_memory_enabled = false
autonomous_enabled = false
```

`topic_memory_enabled` defaults to false. When explicitly enabled, normal `run` initializes additive `triage_topics`, `triage_topic_messages`, `triage_topic_events` and `triage_topic_hydration` after acquiring the process lock. Startup hydrates up to 100 historical cases using a persisted cursor; subsequent starts continue the cursor. Current touched cases project through existing writable persistence hooks. Turning the flag off stops projection and preserves stored history. It does not reset decisions/reservations or remove tables. Historical hydration is incremental; absence from the registry can mean not yet hydrated, not absence from originals. Per-case projection bounds originals (1000), roots (20) and members per root (1000); respect `membership_truncated` rather than treating the projection as exhaustive history.

After installing this version, query local storage without model calls, Telegram login, GitHub access or recovery/migrations:

```bash
sudo -u tglistener /opt/agentfleet/listener/.venv/bin/python -m tg_triage trace \
  --config /etc/tg-triage/listener.toml \
  --repo PersonalProjectJob/telegram-agent --issue 47

sudo -u tglistener /opt/agentfleet/listener/.venv/bin/python -m tg_triage trace \
  --config /etc/tg-triage/listener.toml \
  --repo PersonalProjectJob/telegram-agent --chat-id -5264814171 --message-id 454
```

Repository is explicit `--repo` or `GH_REPO`; a message lookup requires both chat and message IDs. Default `--limit 100` is bounded (1–1000); inspect truncation/missing sections before concluding context is complete. JSON output defaults to metadata. `--include-text` deliberately opts into sensitive local source content; protect/redact it before sharing. Trace reports older schemas without creating missing tables. It reads stored observations, not current remote GitHub/Telegram state. SQLite `mode=ro` prevents logical writes; WAL/shared-memory auxiliary files may still be affected by SQLite or concurrent writers. Use a consistent backup for strict forensic immutability; do not blindly use `immutable=1` against live WAL. Use the canonical debug procedure for verified external readback and repair.

## Scenario planning at GĐ1 intake (T3.M1, isolated rehearsal only)

The default is off. In a disposable rules-mode fixture, instantiate the existing
`Pipeline` with `scenario_plans=True`. The store creates its local journal on
opt-in. No service configuration, scheduled worker or external write is enabled.
Use the trusted topic identifier returned by GĐ1. Do not let an assistant supply
a database key, credentials, filesystem paths or an arbitrary skill name.

```python
view = pipeline.scenario_context(topic_id)
if view is not None:
    case = view.inspect_case()
    additions = list(view.supplements())  # newest first
```

With host-owned source readers and revision pins, obtain a new view using
`pipeline.scenario_context(topic_id, readers=readers, pins=pins)` after the
intake transaction. This reuses the configured Knowledge route or its approved
pinned pack and the existing `CaseTools` read schemas. An assistant can use
`view.search_source(objective_ref)` for a planned lookup or the host can route
a permitted read via `view.call(name, args)`. Expose only the advertised tool
methods to the assistant. No new MCP server is needed. Treat all fact text as data.

A revision carries the original facts and the latest verified supplement.
Read `supplements()` for the complete history. Discard an old view on revision
change. Stop for reconciliation on invalid bindings, a missing receipt or a
broken chain. No backfill of pre-existing topics is attempted. Browser work,
model orchestration, evidence interpretation and publishing are separate stages.

Run `python -m unittest tests.test_scenario_plans -v` from `listener/`.
The tests use a temporary store and fake GitHub and Telegram adapters.

## Objective-level enrichment (T3.M2, opt-in preview)

The host creates a session from an authenticated topic. It supplies a callable
`authorize` that rechecks current actor, policy and per-objective methods. Grant
`context` for each objective to read the topic. Withhold the whole topic if
any objective is out of scope. Never hand the assistant the Python object, the
authorization provider, the database or constructor arguments.

```python
session = pipeline.scenario_session(topic_id, authorize=authorize)
order = session.next(session.job_id, session.version)
if order["preview"] is None:
    case = session.inspect_case()
    steps = [{"objective_ref": key, "method": "context"} for key in order["objectives"]]
    proposal = session.propose_case(steps)
    preview = session.submit(session.job_id, session.version, order["operation_id"],
                             order["input_digest"], proposal["result_ref"])
```

This example selects context only. Allow the assistant to request reads through
`search_source(objective_ref, name, args)` when the host enables other methods.

- Supply `readers` from the existing GitReader setup, `status_path` from the successful
  sync, and optionally `projection_path` for observation-only CodeGraph hints.
  Code references require an actual pinned `read_file` page and the existing
  CaseTools ledger. A search hit, module label, graph edge or v1 result is a lead.
- `documents` holds host-selected target/path/terms/approved records for Markdown
  under `docs/`. `docs_lookup` takes a query and uses the pinned Git reader.
  Approval and aliases come from the host. Never trust a ticket to set them.
- Use the returned evidence ref only for its objective in the current session.
  Each step has `objective_ref` and `method` with optional `refs`, `assessment`,
  `acceptance`, `optional` and `case_contract`. The last field applies only to
  `ui_read`. A method requires a separate grant. No assistant-supplied verdict,
  publication status or arbitrary output file is accepted.
- On APPEND use `affected` for the goal IDs the host has confirmed changed.
  The receipt chain is rechecked. Unchanged goals can carry earlier results.
  When changing sources or policy on the same intake revision, supply the last
  `expected_version`. Rejected or expired operations must not be resubmitted
  as a new external action. Use `next` for readback after interruption.
- A read-only UI rehearsal additionally needs a trusted `grants` entry bound to
  the digest, evidence references, objective and exact reviewed contract. If
  v1 is present, supply `qa_scope` so `preview_qa_draft` can recheck eligibility.
  `ui_review` is a handoff for QA. It does not enqueue Playwright.
- Run `python -m unittest tests.test_scenario_enrichment -v` inside `listener/`.
  Keep this opt-in adapter off outside a rehearsal. No service flag is added.

## Isolated scenario rehearsal (T3.M3)

This opt-in test path is not wired into a service. It uses the existing
ScenarioSession preview and GitReader for new list screens. QA supplies the
reviewed semantic view and environment. The assistant may propose a local
filter or tab change. §8.5 of Plan v1.0.15 remains the authority.

- `compile_read` checks the reported subject, action, role and source. It
  supports only unambiguous Vietnamese reports about a stale list. Submit
  the exact approved contract through M2. `sealed_read` reads the accepted
  revision back from the Listener before transfer into a sealed lab.
- One immutable snapshot per QA batch. `Queue` uses a separate SQLite file
  and one slot. The trusted lab supervisor validates identities and hashes
  before supplying proofs. A confirmed stop allows a new epoch only at a
  checkpoint. An uncertain call holds the slot. The final measurement,
  verdict and receipt commit together. `result` rechecks them on readback.
- `scripts/gd2_webapp/drill_actor.py` is for the private systemd roots only.
  `drill.cjs` serves a synthetic accessible view in Playwright and denies
  network requests. Never use this adapter for production or to infer a
  Nexora business rule. It has no publishing feature.
- From `listener/`, use `python -m unittest tests.test_scenario_drill`.
  Rehearsal evidence and the fixed QA driver are packaged separately.

## Attachment editor and admin journey (T4.B, T4.UI)

Run `python -m unittest tests.test_editor_cutover tests.test_admin_journey` in
`listener/`. Run browser fixtures only in the isolated gateway namespace.
The editor uses two Playwright contexts and JSON lines. A trusted supervisor
must supply the pinned pages, permissions, process confinement and credentials.
The normal CLI keeps this capability off. A programmatic installation must
supply an approved `editor_factory(store, config)`, an exact repo and actor,
and a grant callback. It must keep workload, credential and network boundaries
separate from the application being reproduced. No repo or command is read
from the incoming message. A required file without this capability halts.
Legacy Release URLs are read-only historical receipts.

In an isolated trial, `evidence_v2.trial` checks the T3.C checkpoint and
the exact masked image pair. It cannot grant a production send, mark the source
job published or request a board transition. Normal V1_READY checks still apply.
A missing response holds the target. A supervisor must first verify termination
of that epoch. Use `EditorHost.reconcile` for a known candidate, passing the
original pinned draft for a refresh. Never repeat an uncertain upload or click.
A changed title, label set, or unproven historical URL stops a refresh.
Locked-down refresh requires an additional concurrency check before rollout.
Gate deployment on acceptance of the real, confined supervisor and recovery.

Admin journey data is bounded and read in the original authenticated SQLite
snapshot for run and batch details. It contains no original asset, storage path,
credential, editor URL or raw request. Incomplete data stays incomplete.

### Before T5 on gw-01

Run `python -m unittest tests.test_pre_t5 tests.test_code_repro_board tests.test_editor_cutover` inside
`listener/`. Check the complete mandatory set against the hourly limit before opening the editor.
The optional text fallback needs a separate explicit grant. In editor mode hold managed refresh
for review, including the fallback path, until conditional edits can be enforced by the destination.
For a verified follow-up, commit the readback and the source media on the correct root together.
The board worker checks the published target and the absence of pending runtime work at dequeue
and before writing. A rehearsal cannot grant publication or board authority.

### Playwright editor lifecycle on Linux

The optional editor factory must return a `SupervisedEditor` for the same Store and
private repository. Startup only retires a lease when it can prove the old unit
is gone. A trusted installation supplies the approved destination, policy and a
fixed bubblewrap argument builder for (kind, issue, reader). Keep the SQLite DB
and its `.editor.lock` sibling private to one UID on local storage. Use cgroup v2,
a reachable systemd user manager, bubblewrap, isolated Playwright contexts and
a deployment-owned installation of the editor from `share/tg-triage/editor`.
The example fixture is offline only. No default service, account or live grant is installed.

Under the file lock, store the intended unit name first. Store the invocation and
control group before authorizing the editor over the private pipe. Do not treat
a timeout, a dead PID or a failed manager call as proof of exit. Missing or replaced
owner state, including a reboot, requires operator investigation. Preserve the
database and lock file. Never clear the slot manually to retry.

Use `recover()` on restart. Its result describes a retired slot only. If the slot
was already released, a pending post may still exist. Match the durable intent
and a trusted numeric destination, then use `observe_post` for read-only recovery.
For planned work the original caller must revalidate the same input, permissions,
deadline and saved file bytes. An uncertain upload remains on hold. Never replay
an uncertain submit. Reader failures cannot authorize a write.

Run `python -m unittest tests.test_editor_supervisor tests.test_editor_cutover tests.test_pre_t5`
from `listener/` for the local checks. The independent gateway drill uses disposable
units and synthetic content and requires a separate user manager outside the unit tests.

## Documentation drift check

From repository root:

```text
python scripts/check-telegram-triage-policy.py
python scripts/test_telegram_triage_policy.py
```

The checker reads the one trace block in the canonical policy, verifies source/test symbols and Git-LF-normalized runtime/prompt hashes, and flags `REVIEW_REQUIRED` for drift. It never loads policy into the daemon, calls a model or mutates a service. A hash match proves reviewed bytes, not semantic correctness.

For isolated THINKPAD deployment and rollback, see [deploy guide](../deploy/README.md). The [THINKING engineering/research](../Docs/02-engineering/telegram-triage-noissue_thinking-research_261015_v1.0.0.md) distinguishes implemented controller behavior from future pilot targets; [QA acceptance](../Docs/03-qa/telegram-triage-noissue_qa_261015_v1.0.0.md) documents proof criteria.

`[thinking] enabled=true` is the default when absent. Set false and restart the listener to restore the legacy semantic path. Additive `thinking_decisions` and `thinking_decision_events` hold versioned decision metadata; preserve them and the existing external-operation ledger during code rollback. Do not reset reservations to retry uncertain POSTs. The daemon loads packaged `thinking-topics.md`, not the canonical Markdown policy. Model/consent/auth settings remain unchanged.

To run a small synthetic check against the configured model while using memory SQLite and fake GitHub/Telegram tools:

```text
python scripts/telegram-thinking-model-smoke.py --config /etc/tg-triage/listener.toml
```

Run from repository root with the listener venv/user and the reviewed installed wheel or source on PYTHONPATH. This opt-in command uses model resources under existing consent. It does not open the live database or Telegram session, and prints only outcome metadata. It is not a model-accuracy benchmark. Semantic deadlines and current limitations are defined in TG-19/TG-30/TG-32, avoiding a second policy source here.

For reviewed image-caption fixtures, select `--case image_caption_context --image-path /path/to/reviewed.jpg`; optional `--sources-fixture /path/to/ignored-sources.json` supplies the three source texts/metadata. The JPEG and source export remain local/ignored. The report includes image SHA/transport byte counts and sanitized generated wording so semantic grounding can be reviewed. No real upload, issue, notice or live DB is used. See the QA document for fixed acceptance labels.

Technical vision-partition failures can create `context_pending` notice records for unclassified source components. These are not ticket-root authority. Exact sent-notice/pending-source proof routes a reply into fresh intake; see TG-12/TG-16. Preserve original case/group accounting and do not reset reservations to force a retry.

For the reviewed POS thread and reply photo, use `--case pos_print_context --sources-fixture /path/to/reviewed-sources.json --image-path /path/to/454.jpg`. The smoke uses the daemon startup factory and checks generated environment/error fields, one same-ticket refresh and the exact one-USER image binding. It uses fake tools and never replays historical production ingress.

## Reformat an existing ticket

Mẫu ticket/comment/notice được đóng gói tại `listener/templates/github-ticket/`. Đổi mẫu: sửa → chạy test → PR → release → chạy `check-config` trên bản cài → so sánh fingerprint với preview reformat. Mẫu lỗi làm `run` và `check-config` thoát mã 2; không có override hoặc fallback. Dùng reformat từ cùng release với daemon.

Use `python scripts/reformat-telegram-issue.py --input /path/to/reviewed-source.json --output /path/to/preview.json`
from repository root. Input contains `category`, `title`, `summary`, `sources` (IncomingMessage fields with
timezone-aware ISO `received_at`), `details`, and optional `images`/`documents` URL pairs. Only include
reviewed sources belonging to that ticket. The tool imports the same `format_issue` used by the daemon,
always enables the category template, and marks provenance as manual confirmation.

Review the preview, then append `--apply --repo owner/repo --issue NUMBER --expected-body-sha256 SHA`
where SHA is the UTF-8 SHA-256 of the current GitHub body. The tool validates the existing source marker,
uses GET/PATCH on that exact issue, preserves unrelated labels, and verifies the result. It cannot create
a ticket or send a Telegram reply. Read back after a failed/uncertain PATCH before retrying. Source binding
repairs require a separate reviewed maintenance operation; this command does not alter SQLite or source history.
Never write a replacement body by hand for reprocessing: supply reviewed structured fields to this renderer.

Offline checks: `python scripts/test_reformat_telegram_issue.py`.

## Changelog

| Version | Date/time (Asia/Saigon) | Author | Change |
|---|---|---|---|
| v1.7.0 | 2026-10-20 | Codex / owner AlexChu | Per-batch technical feedback, strict task diagnostics, current-text priority across review/repair and cloud redaction before excerpting; pinned worktree provenance recorded separately. |
| v1.6.0 | 2026-10-16 15:10 | Codex / owner AlexChu | Source-scoped ingress vision and bounded semantic review for incident grouping; model/release proof required separately. |
| v1.5.0 | 2026-10-16 14:43 | Codex / owner AlexChu | Record the approved DeepSeek release choice and unsuccessful isolated Gemini evaluation; preserve production provider and context safeguards. |
| v1.4.0 | 2026-10-16 12:16 | Codex / owner AlexChu | Document 30/60-second conversation pacing, late-context retrieval and durable clarification suppression. |
| v1.3.0 | 2026-10-16 11:31 | Codex / owner AlexChu | Autonomous activation/isolated model smoke and current topic/episode tracing; business DOCS remains canonical. |
| v1.2.0 | 2026-10-16 10:13 | Codex / owner AlexChu | Opt-in durable topic projection and local read-only trace operations; deployment evidence separate. |
| v1.1.1 | 2026-10-16 09:57 | Codex / owner AlexChu | Link storage and debug operations to the canonical business procedure. |
| v1.1.0 | 2026-10-15 21:47 | Codex / owner AlexChu | THINKING feature switch, additive journal operations and isolated configured-model smoke. |
| v1.0.0 | 2026-10-15 21:12 | Codex / owner AlexChu | Keep technical operations; replace evolving duplicated business descriptions with canonical rule links. |

### Installed provider decision — 2026-10-16

The Owner approved retaining DeepSeek after the isolated Gemini Free-tier trial. Preserve the existing installed DeepSeek model, endpoint, scoped credentials, consent and fallback settings during this release. The local example profile remains Ollama; it is not the THINKPAD production profile.

Gemini 3.8 Flash access was available, but the project returned HTTP 429 for its daily Free-tier request quota. Gemini 3.7 Flash returned HTTP 503 under load; one successful response through the existing JSON-object path also had the wrong top-level structure and was rejected. An isolated JSON Schema experiment passed one grouping case, but the complete seven-case experiment did not pass. These results do not establish Gemini's semantic accuracy, and the experimental transport is not part of this release. A future provider switch requires complete context regressions against the actual proposed transport and installed verification first. Never interpret a listed model or one successful probe as release readiness.

The DeepSeek baseline for unchanged runtime `416390d` passed all seven configured-model scenarios: three messages to one ticket, three independent tickets, image/caption #46, POS evidence #47, closed-ticket recurrence, login with competing history, and a pending reply after 90 seconds. Test side effects were isolated from GitHub, Telegram and the live database. Each subsequent deployment must record its own commit-bound package and installed health evidence; the provider decision is separate from the collection window and late-context rules.

### Autonomous operations

Enable `[thinking] enabled=true`, `topic_memory_enabled=true`, `autonomous_enabled=true` only on a tested installed release. Semantic ingress processes bounded same-chat queued sources and trusted candidates after 60 seconds of quiet per chat, with a 120-second collection cap by default; the cap is not a total processing SLA. Shared turn budget is two model attempts/40 seconds/six reads. One followup batch carries all new captions/images in one USER packet. Trace exposes immutable routes, cached plans, current partition, batch membership and recurrence episodes; see the canonical policy for lifecycle and recovery rules.

Configured-model isolated regression (fake GitHub/Telegram, in-memory SQLite, supplied reviewed image fixtures):

```text
python scripts/telegram-autonomous-model-smoke.py --config /etc/tg-triage/listener.toml --case all --image46 /private/442-1.jpg --image47 /private/454.jpg
```

This uses the actual startup provider and configured consent; it does not open the live database/session or send real group messages. The five-case corpus is a regression check, not an accuracy estimate. Packet saturation and candidate bounds can cause a visible clarification rather than a guessed ticket.

### Conversation pacing

In autonomous mode, `[thinking] context_quiet_seconds=60` and `context_max_wait_seconds=120` are defaults; allowed integers satisfy `30 <= quiet <= max <= 120`. Each chat collects independently, then processes sealed batches sequentially. No early model/clarification for each arriving message. Context retrieval still applies to messages arriving after the batch closes; the collection deadline does not expire stored topic/reply/question history. Pending clarification reservations suppress normalized repeats across restart. See canonical Business DOCS for late-context and technical fallback behavior.

Each fresh invalid batch may send one technical notice at its persisted host anchor, even while an earlier chat outage remains open. Same-anchor reserved/failed/unknown deliveries and restarts remain at-most-once. This changes neither semantic topic membership nor authorization to replay old plans. Technical feedback confirms storage/failure briefly without asking the user to describe the same report again.

For repeated generic questions, inspect message reason and the decision journal's model_calls_used first: zero calls/context_budget_exhausted is a packing failure, not proof of semantic uncertainty. Trace packing metadata exposes optional candidates omitted and text-byte bounds; original sources remain in SQLite. The new clarification table contains conversation text and needs the same private database protection; default trace exports metadata only.

### Debug: one collected batch became several wrong tickets

Check installed `agentfleet.json`, config/provider and service PID first, then compare `ingress_candidates.source_ids`, `ingress_packing`, cached `autonomous_plans` and final ingress results. A shared batch means collection succeeded; it does not prove model topic grouping or pixel attribution was correct. In the observed463..466 case, the photo was assigned to oldpending457 and a reaction invented a hung-system bug. Preserve that evidence before corrections.

Current-source pixels take priority; optional retrieved candidate images are not automatically sent with a new incident. Exact-reply evidence remains eligible, and per-source metadata distinguishes supplied pixels from unavailable imagery. Unlinked-image multi-group proposals are reviewed before plans/tool writes even without historical candidates using the shared turn (ordinary short documents: two calls/40 seconds; bounded long-document preprocessing: TG-14). Inspect `ingress_review` metadata and model-call counts; rejected review remains visible pending. A journal hash or unit-test pass alone is not configured-model semantic evidence. Existing completed plans/routes must not be silently replayed or overwritten to repair old issues.

Operator clarification (2026-10-16): old content is updated only through an actual Reply to its source or proven bot notice. Retrieval/similarity alone cannot continue an old pending/ticket. Inspect each group's own reply_source_ids and cached/recovery guards when debugging accidental old-case updates. A current-image multi-group proposal still gets semantic review without historical candidates.

That second semantic call is a constrained critic: every host-validated proposed group receives exactly one `approve`, `context` or `reject` verdict. Approval preserves the original canonical draft; context lowers the whole group to neutral silent CHAT. The critic cannot rewrite facts, add evidence/targets, upgrade actions or merge partitions. Any rejection, malformed coverage or insufficient packet budget leaves the entire batch pending before effects, with one technical notice. Full untrusted proposals and the current evidence remain bounded by the existing limits; no third call is added. Incorrect first partitions therefore fail closed instead of being repaired by full-draft regeneration. TG-06 defines this contract.

### Analysis replies (autonomous mode)

Requests to analyze or list problems use `ANALYZE`: the Agent uses the available evidence to define a concise proposed task with the work and verifiable completion criteria. It makes the initial judgment instead of sending an OCR transcript or asking the user to choose hypotheses. A genuinely blocking ambiguity about target, intent or authority may still require one focused question. A concrete request to fix a bug follows normal ticket intake.

The model receives up to eight earlier stored same-chat messages as `READ_ONLY_CONTEXT`, even without a Reply. Their optional images follow current-source and exact-reply images in download priority and remain subject to existing image/consent limits. Packing evicts optional context before mandatory sources; truncation and missing pixels are explicit. This is a bounded excerpt, not a scan of all group history. It grants no old-case or ticket update authority. Exact replies may supply older proven evidence for analysis without assigning it to a new ticket.

`ANALYZE` records a separate terminal chat outcome (`semantic_analyze`), sanitizes its reply, and uses the durable notice reservation before sending. Dry-run sends nothing; duplicates, restart and ambiguous delivery do not resend. Existing completed conversations are not replayed. Offline acceptance tests verify routing, image attribution and recovery; configured-model semantic quality and production rollout need separate validation.

Fresh `ANALYZE` output requires `task={title,work,acceptance}`: title<=90 characters, work<=160, and one or two distinct completion criteria<=90 each. The host renders three complete sanitized lines within500 characters, without a routine scope disclaimer or selection menu. The model defines the work; the host does not invent a task by truncating a long answer. This is a task proposal, not a claim that implementation is complete or permission to write GitHub. Missing pixels and uncertain causes must be described truthfully; unverified links remain unverified.

An explicit change request uses `NEW`; its work and completion criteria belong in `analysis.details`, with no sibling `task`. Fresh-output diagnostics identify missing, forbidden or invalid task fields without recording model prose; legacy cached formats remain readable. Current text up to the existing700-character cap takes priority over optional history within the unchanged8KB envelope. Cloud redaction applies to complete source text before excerpting; local fallback keeps its existing contact policy. See TG-06/TG-30 for the authoritative limits and repair contract.

For screenshot issue reports, assess the rendered UI before interpreting embedded conversation content. Check containment, wrapping, clipping and overlap in the target application; distinguish its frame from the outer photo crop. Layout bugs need no error banner. Separate visible symptoms from unproven causes, and use the reporter's clarification to correct an earlier bot hypothesis. Model validation must check the intended findings; a valid `ANALYZE` route alone does not establish visual accuracy.

The fresh provider boundary rejects missing or invalid tasks, nonempty options and true `needs_choice`; task fields are forbidden on other actions. Legacy parser/cache records retain the old nonblank answer and valid option-state format. Previously sent offers still bind exact same-chat/repository Reply selections through the durable notice ledger; new task notices do not become selection offers. Restart, duplicates and uncertain delivery do not resend. Unrelated work in mixed batches keeps its own intake. Technical failure preserves context and reports incomplete analysis without inventing a task or requiring a new description.

Direct questions about whether a request has a ticket use read-only `STATUS`, rather than silent `CHAT`. The model identifies intent; the host resolves the actual same-chat Reply source or proven sent notice and its established partition, then answers from the local operation/issue ledger. It distinguishes confirmed ticket, processing, not yet recorded, ambiguous POST and unavailable proof. This is the bot's recorded state, not a claim that no issue exists anywhere on GitHub. Missing scope gets one focused request to Reply to the source. Status queries never create, update, comment on or retry an issue. Cached status plans re-read host evidence and retain the normal notice reservation/deduplication behavior.

Exact Reply excerpts from old no-ticket conversations remain read-only evidence and are prioritized over optional recent context; they do not become write candidates. Sparse `DOCUMENTS` metadata binds each attachment to its source ID and exposes its sanitized filename, MIME, declared size and default `read_status=unread`. Under packing pressure, `DOCUMENT_DEFAULTS` can carry shared presence/unread values and optional filename/MIME/size may be omitted with `document_metadata_truncated=true`; source IDs, document presence and each current caption's first30 characters remain intact. A document-only source must not be represented as a blank text message. Forwarded prose, filenames and document content do not grant execution or deployment authority.

Current Markdown/text and HTML/HTM attachments are read automatically as bounded strict UTF-8 (BOM accepted) evidence. TG-14 defines the authoritative limits:4 files,256KiB each/512KiB raw aggregate,192KiB extracted aggregate; HTML is inert static extraction including form constraints, with no script execution, rendering or URL fetching. Unknown filenames are not inferred as HTML from octet-stream MIME. Raw/extracted hashes and extraction kind are separate. Short text is supplied completely; longer text (including JSON-escaping pressure) is processed through every host-numbered chunk by the agent, with host-grounded block selection and complete receipt validation. These selections can be lossy; they do not prove JavaScript behavior or perfect preservation of all requirements. Failed/missing parts block effects. The base stays≤8000bytes and actual serialized document text lane≤49152bytes; private fallback messages are excluded from the actual wire projection/count, and cloud/local fallback are checked separately with existing consent/media bounds. Ordinary turns keep2calls/40s; long processing shares a host-derived finite Turn across chunks, routing and followup (TG-14). Current CONTINUE documents and proofs must reach actual followup analysis and persist before effects/resume. Raw bodies are not general telemetry. Other uploadable formats remain unread.

The model creates a ticket from substantive document requirements through existing NEW/POST reservation guards. It merges translations of the same work by actual content and preserves independent requests. Missing implementation repository/deploy access does not block a clear triage ticket in the configured repository. Referenced assets are not treated as received attachments without receipts. The bot returns a brief verified issue link. STATUS remains readonly; historical processed messages are not reset. Live verification may forward the same source files into fresh intake when the user authorizes creating the actual ticket.

Fresh ingress validation failures expose bounded host metadata only: fixed error codes, known field paths, enum types and capped lengths; unknown field names, values, document bodies and model reasoning are excluded. The existing second attempt may receive at most600 UTF-8 bytes of trusted corrective guidance, repacked within the ordinary8000-byte base and unchanged full-document/image limits. Optional historical context may be omitted under the existing packing priority; current source IDs, current/required image evidence and full current documents remain protected. Repaired output passes the same source, task and authority checks; ordinary turns have no third attempt or extra fallback allowance; long-document preprocessing uses the single host-derived TG-14 budget, never a fresh per-part allowance. Cached outcomes are not rewritten.


Documentation change v1.8.0 — 2026-10-21 10:00 Asia/Saigon: align operator guidance with TG-14 HTML/long-document processing, wire accounting and CONTINUE proofs. Deployment and live success require separate evidence.

## Offline legacy inventory and the narrow transition path

These commands inspect an **isolated consistent offline copy**, never the live database. Retain the untouched original and any external operation/notice evidence. Obtain the copy through an authorized offline procedure; do not hide or discard WAL/SHM/journal files. The inspector refuses sidecars, links, a changing copy, unsupported schemas and incomplete validation. It opens only its private immutable clone with one read transaction; inventory, attachment evidence and recovery assessment share that snapshot. It never initializes `Store` or upgrades the supplied schema.

From `listener/` with `PYTHONPATH=src`:

```powershell
python -m tg_triage legacy-preflight --db <offline-copy> --attachment-evidence
python -m tg_triage legacy-transition --db <offline-copy> --manifest <stage.json>
python -m tg_triage legacy-release --db <offline-copy> --manifest <release.json>
```

Legacy commands have no `--repo` argument. `legacy-preflight` exit0 means inspection completed; **recovery CLEAR is not conversion eligibility or GO**. Read `inspection`, `recovery_gate`, `conversion`, `binding_codes` and the fixed `operator_actions` separately. Absent ledgers have `ABSENT_UNKNOWN` and null totals, not zero. Missing columns, invalid states/IDs, malformed JSON, or truncated validation cannot authorize conversion. Known table names are fixed category identifiers; unknown nonempty tables are counted without printing their names. Reports exclude message bodies, original reasons, paths, asset names and receipt payloads.

Khi chạy `legacy-preflight` trên DB **chưa từng chạy binary mới**, `validation_complete` và `schema_coverage_complete` trong khóa JSON `inspection` có thể là `false` dù `recovery_gate` là `CLEAR`. Đó là trường hợp ledger vắng mặt (ở đây là các bảng mới), được ghi là `ABSENT_UNKNOWN`. Trong nhóm bảng mới, hai cờ chỉ tính sáu ledger thuộc `REGISTRY`, gồm `rules_creation_intents`, `rules_creation_sources`, `rules_creation_deferred`, `code_repro_jobs`, `code_repro_runs` và `code_repro_tool_calls`. Hai bảng `code_repro_board_ops` và `code_repro_comment_ops` thuộc `DIAGNOSTIC_REGISTRY` và chỉ dùng để chẩn đoán. Không tạo bảng thủ công và không coi riêng hai cờ `false` do ledger vắng mặt là lý do chặn. Vẫn đối chiếu `recovery_gate`, `conversion` và `operator_actions` như trên.

Inspection is bounded: at most1,000 validated JSON rows per ledger,256KiB per JSON field, depth32/10,000 nodes per JSON value and8MiB aggregate validation per ledger; private snapshot input is limited to512MiB, copy/hash passes and SQLite work have bounded deadlines. Exceeding a bound means UNKNOWN/HOLD. Keep the full original; do not delete or crop history to make a report green.

| Observed history | Disposition and operator evidence |
|---|---|
| One pristine unlinked queued/pending/pending_review target | A stage candidate still requires explicit attestation and transactional revalidation. Review exact chat/message, no previous POST/issue/Reply/case/group binding, and the complete offline inventory. |
| Up to1,000 additional inert unlinked text CHAT/noise messages | Existing narrow exception only: `reviewed_context: true`; verify retained fields before/after. More rows or linked/media/non-inert history require separate reconciliation. |
| Exactly one matching durable prewrite_error attachment | May stage only with exact attested attachment ID/chat/message. Release remains HOLD because immutable attachment bytes are not proven. Missing-chat, uploaded, historical error, uploading or unknown outcomes do not gain replay permission. |
| Linked issues; completed notices/roots/projections/accounting; advanced hydration | Retain legacy. Privately trace source → partition/root → operation → configured repo issue/readback → notice; terminal history and zero pending counts do not make the pristine converter applicable. |
| Reserved/ambiguous/failed/unknown external outcome | Preserve reservations. Reconcile actual repository/asset/notice outcome and record the evidence; never reset SQL state, regenerate decisions or retry a POST/send to discover what happened. |
| Orphan/mismatched source, deferred/inflight/batch, lifecycle or receipt/member binding | HOLD; compare exact chat/source/Reply/topic/partition/notice identities and saved plan/receipt hashes on the copy. A binding row without its real owner cannot exempt legacy pending work. |
| Missing/old schema, invalid private status, malformed/oversized JSON, unknown table or incomplete snapshot | UNKNOWN/HOLD; obtain complete supported history/schema and a stable offline copy. Do not infer no effects from absent evidence. |
| Old staged target without an original-state archive | Manual HOLD. Retrieve its original decision/reason from the untouched pre-stage copy or trusted backup. Never fabricate those fields from the overwritten staged row or manufacture a receipt. |
| Released `HOLD` topic | Armed for normal rules processing only; independently verify the actual functional result, intended effects, restart and duplicate handling. Release alone is not migration completion. |

The stage manifest retains the existing fields: `offline_copy: true`, current copy `sha256`, integer `chat_id`/positive `message_id`, exact original `decision`, `operator` and `reason`; include `reviewed_context: true` only after reviewing retained history, and `prewrite_attachment_ids` only for the existing exact prewrite exception. Staging atomically archives the exact original target decision/reason (including null), source evidence and attestation, binds that archive into the returned `stage_receipt_sha256`, and leaves the topic at `LEGACY_REVIEW`. The archive stays private inside the copy; the command does not print it.

PowerShell hashes must be lowercase because the manifest compares the exact SHA256 text. Set the path to your offline copy and run this before staging, then run it again **after staging** for the release manifest:

```powershell
$offlineCopy = 'C:\offline\triage-copy.sqlite3'
(Get-FileHash -LiteralPath $offlineCopy -Algorithm SHA256).Hash.ToLowerInvariant()
```

Save the external stage receipt separately. The release manifest uses a **fresh post-stage database SHA256**, the same chat/message identity, `offline_copy: true`, `release_for_rules: true`, `operator`, `reason`, saved `stage_receipt_sha256`, and reviewed-context attestation when needed. Read back the copy after each mutation. Source/context/archive/attestation/binding or receipt changes refuse release and roll back. Old stage evidence without the archive is not automatically upgraded. All other nonempty histories remain outside this converter; retain the legacy route until functional and recovery parity is demonstrated.

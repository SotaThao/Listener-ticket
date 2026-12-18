"""Private, per-capture records. Only the worker writes these, under its single-instance lock."""
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import re
import secrets
import stat
import tempfile
import time


LOG = logging.getLogger(__name__)
NAMES = ("01-before.png", "02-after.png")
_ACTIONS = {"scenario": "Kịch bản theo ticket", "select_tab": "Chọn thẻ đã duyệt", "filter_local": "Lọc danh sách tại trình duyệt"}
_CAPTURE, _READ = "gd2play.capture", "gd2store.read"

# Temporary, worker-only recovery data. Never replay a command to repair a missing file.
SCHEMA = """CREATE TABLE IF NOT EXISTS gd2_runbooks(
    capture_id INTEGER PRIMARY KEY, source_sha TEXT, events TEXT NOT NULL, pending INTEGER NOT NULL)"""


class RunbookError(Exception):
    """No new browser request without a private run directory and a durable start record."""


def recover(db, db_path):
    """Retry failed file writes, including completed captures no longer in open_rows()."""
    rows = db.execute("""SELECT c.id,c.repo,c.issue_number,c.ticket FROM gd2_runbooks r
        JOIN gd2_captures c ON c.id=r.capture_id WHERE r.pending=1 ORDER BY c.id""").fetchall()
    for row in rows:
        try:
            CaptureRun(db, db_path, row["id"], row, json.loads(row["ticket"])).flush()
        except Exception:
            LOG.warning("gd2 runbook recovery pending capture=%s", row["id"])
    db.execute("""DELETE FROM gd2_runbooks WHERE pending=0 AND EXISTS
        (SELECT 1 FROM gd2_captures c WHERE c.id=capture_id AND c.outcome IS NOT NULL)""")


def _utc():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _private(path, *, directory=False):
    info = path.lstat()
    if (not (stat.S_ISDIR if directory else stat.S_ISREG)(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or (os.name == "posix" and (info.st_uid != os.geteuid() or info.st_mode & 0o077))
            or (not directory and info.st_nlink != 1)):
        raise RunbookError()


def _atomic(path, text):
    # mkstemp creates a private file on the same filesystem. Readers see a complete snapshot.
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as out:
            out.write(text)
            out.flush()
            os.fsync(out.fileno())
        os.replace(name, path)
        if os.name == "posix":
            directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
    finally:
        Path(name).unlink(missing_ok=True)


class _Call:
    def __init__(self):
        self.error = "actor_error"
        self.result = {}

    def verified(self, verdict=None, files=None, *, observation=None):
        if observation is None and verdict in ("OBSERVED", "NOT_OBSERVED"):
            outcome = {"verdict": verdict}
        elif verdict is None and observation in ("visible", "hidden"):
            outcome = {"observation": observation}
        else:
            raise RunbookError()
        self.result = dict(**outcome, files={
            name: dict(sha256=files[name]["sha256"], size=files[name]["size"]) for name in NAMES})


class CaptureRun:
    """Journal only worker calls, never packets, raw tool results, model text or exception messages."""

    def __init__(self, db, db_path, ident, row, ticket):
        self.db, self.ident = db, ident
        self.unsaved = False
        self.root = Path(db_path).absolute().parent
        self.repo, self.number = row["repo"], row["issue_number"]
        self.run, self.job = ticket["run"], ticket["job"]
        self.action = ticket["action"]["action"]
        self.role = "owner"
        self.steps = {}
        if self.action == "scenario":
            from .gd2_browser import is_staff_module
            scenario = ticket["action"]
            operations = [step["op"] for step in scenario["steps"]]
            # Journal observed verbs, never decide which browser actions constitute a test.
            if (not all(type(op) is str and re.fullmatch(r"[a-z][a-z0-9_]{0,31}", op) for op in operations)
                    or not re.fullmatch(r"[a-z0-9_-]{1,120}", scenario["module"])
                    or not re.fullmatch(r"[a-z_]{1,24}", scenario["check"]["state"])
                    or scenario["write"] not in ("none", "create", "edit")):
                raise RunbookError()
            if is_staff_module(scenario["module"]):
                if scenario["write"] != "none":
                    raise RunbookError()
                self.role = "staff"
            self.steps = dict(module=scenario["module"], operations=operations, write=scenario["write"],
                              check=scenario["check"]["state"])
        saved = db.execute("SELECT source_sha,events FROM gd2_runbooks WHERE capture_id=?", (ident,)).fetchone()
        if saved:
            self.source, self.events = saved[0], json.loads(saved[1])
        else:
            source = json.loads(row["plan"]).get("source_sha")
            self.source = source if isinstance(source, str) and re.fullmatch(r"[a-f0-9]{40}", source) else None
            self.events = []

    @property
    def expected_digest(self):
        return next((e["files_digest"] for e in self.events if "files_digest" in e), None)

    def flush(self, *, new=False):
        if not (re.fullmatch(r"[a-f0-9]{32}", self.run) and re.fullmatch(r"[a-f0-9]{64}", self.job)
                and re.fullmatch(r"[a-zA-Z0-9-]+/[a-zA-Z0-9_.-]+", self.repo)
                and self.repo.split("/")[1] not in (".", "..")
                and type(self.number) is int and self.number > 0 and self.action in _ACTIONS
                and self.root.resolve(strict=True) == self.root):
            raise RunbookError()
        folder = self.root
        for part in ("evidence", "tickets", *self.repo.split("/"), f"ticket-{self.number}"):
            folder = folder / part
            folder.mkdir(mode=0o700, exist_ok=True)
            _private(folder, directory=True)
        target = folder / f"run-{self.run}"
        if new:
            # Publish the first two files together. A failed second write must not invent a capture.
            if target.exists() or target.is_symlink():
                raise RunbookError()
            with tempfile.TemporaryDirectory(dir=folder) as staging:
                snapshot = Path(staging) / "run"
                snapshot.mkdir(mode=0o700)
                self._write(snapshot)
                snapshot.rename(target)
        else:
            target.mkdir(mode=0o700, exist_ok=True)
            self._write(target)
        self.db.execute("UPDATE gd2_runbooks SET pending=0 WHERE capture_id=?", (self.ident,))

    def _write(self, folder):
        _private(folder, directory=True)
        log, book = folder / "tool-calls.jsonl", folder / "RUNBOOK.md"
        for path in (log, book):
            if path.exists() or path.is_symlink():
                _private(path)
        # Disk is output only. Preserve a conflicting journal for investigation, never import its fields.
        content = "".join(json.dumps(e, separators=(",", ":")) + "\n" for e in self.events)
        if log.exists() and (log.stat().st_size > len(content) or not content.encode().startswith(log.read_bytes())):
            raise RunbookError()
        _atomic(log, content)
        _atomic(book, self._markdown())

    def checkpoint(self):
        if self.unsaved:
            self.db.execute("""INSERT OR REPLACE INTO gd2_runbooks(capture_id,source_sha,events,pending)
                VALUES(?,?,?,1)""", (self.ident, self.source, json.dumps(self.events)))
            self.unsaved = False

    def _record(self, event, *, required=False):
        self.events.append(event)
        self.unsaved = True
        try:
            self.checkpoint()
            self.flush(new=required)
        except Exception:
            if required:
                raise RunbookError() from None
            LOG.warning("gd2 runbook incomplete issue=%s run=%s", self.number, self.run)

    def capture(self):
        return self._call(_CAPTURE, False)

    def read(self, *, recovery):
        return self._call(_READ, recovery)

    def _call(self, tool, recovery):
        step = sum(e["event"] == "started" for e in self.events) + 1
        common = dict(run_id=self.run, job_id=self.job, env="webapp", step_id=f"{step:03}",
                      call_id=secrets.token_hex(8), tool=tool)
        self._record(dict(common, event="started", at=_utc(), args=dict(action=self.action, role=self.role, **self.steps),
                          recovery=recovery), required=tool == _CAPTURE)
        return self._invoke(common)

    @contextmanager
    def _invoke(self, common):
        start = time.monotonic_ns()
        call = _Call()
        try:
            yield call
        except Exception as exc:
            status = "timeout" if isinstance(exc, TimeoutError) else "error"
            self._finish(common, start, status, dict(code=call.error))
            raise
        else:
            self._finish(common, start, "ok", call.result)

    def _finish(self, common, start, status, result):
        self._record(dict(common, event="finished", at=_utc(), status=status,
                          duration_ms=(time.monotonic_ns() - start) // 1_000_000, **result))

    def _markdown(self):
        started = [e for e in self.events if e["event"] == "started"]
        finished = {e["call_id"]: e for e in self.events if e["event"] == "finished"}
        last = self.events[-1]
        verdict = last.get("verdict")
        observation = last.get("observation")
        state = observation or verdict or ("Đang xử lý" if last["event"] == "started" else "Chưa xác minh cặp ảnh")
        if self.steps:
            description = (f"Module {self.steps['module']}. Thao tác {' → '.join(self.steps['operations'])}. "
                           f"Chuẩn bị QA {self.steps['write']}. Đối chiếu {self.steps['check']}. "
                           "Nếu chưa có biên nhận, đối soát trước khi ghi tiếp.")
        else:
            description = (f"{_ACTIONS[self.action]} ({self.action}). So sánh đối tượng trước và sau khi thao tác, "
                           "giữ mục đối chứng hiển thị. Chỉ chạy lại với quyền còn hạn và mã lượt mới.")
        lines = [
            "# RUNBOOK.md · Evidence GĐ2", "", "## 1. Đọc nhanh", "",
            f"- Ticket `{self.repo}#{self.number}` · Webapp · vai `{self.role}`",
            f"- Job `{self.job}`", f"- Run `{self.run}`",
            f"- Commit Webapp đã đọc `{self.source or 'chưa xác định'}`",
            f"- Nhật ký UTC từ {started[0]['at']} đến {last['at']}",
            (f"- Quan sát **{state}**" if observation else f"- Kết quả **{state}**"), "",
            ("## 2. Quan sát" if observation else "## 2. Tái hiện"), "",
            description, "",
            "## 3. Agent thinking · Tóm tắt quyết định", "",
        ]
        for event in started:
            if event["tool"] == _CAPTURE:
                decision = "Kịch bản khớp phạm vi đã duyệt. Yêu cầu chụp cặp ảnh đã che."
            elif event["recovery"]:
                decision = "Chưa có kết quả chắc chắn. Đọc lại đúng job và run trước khi cân nhắc chụp tiếp."
            else:
                decision = "Actor báo đã chụp. Đọc lại để kiểm tra mẫu đo, hai ảnh và SHA-256."
            lines.append(f"- Bước {event['step_id']} · {decision}")
        lines.extend(["", "## 4. Nhật ký gọi tool", "", "[Sự kiện gốc](tool-calls.jsonl)", "",
                      "| UTC | Bước / call_id | Tool | Trạng thái | ms | Mã lỗi |",
                      "|---|---|---|---|---|---|"])
        for event in started:
            end = finished.get(event["call_id"], {})
            lines.append(f"| {event['at']} | {event['step_id']} / `{event['call_id']}` | `{event['tool']}` "
                         f"| {end.get('status', 'unknown')} | {end.get('duration_ms', '—')} | {end.get('code', '—')} |")
        lines.extend(["", "## 5. Xử lý ngoại lệ và bàn giao", "",
                      "Lệnh chưa có kết quả mang trạng thái `unknown`. Đối chiếu biên nhận và "
                      "`gd2_captures` theo mã lượt. Không suy ra lỗi ứng dụng từ lỗi thu thập.", "",
                      "## 6. Kiểm tra cặp ảnh", ""])
        if verdict or observation:
            visible = observation == "visible" if observation else verdict == "OBSERVED"
            if verdict and self.steps.get("check") == "absent":
                visible = not visible
            if self.steps.get("check") in ("observed", "not_observed"):
                lines.append("Assistant " + ("đã" if visible else "chưa") + " quan sát được hiện tượng cần kiểm.")
            elif self.steps.get("check") == "cropped":
                lines.append("Sau thao tác, ảnh " + ("bị cắt." if visible else "không bị cắt."))
            elif self.steps:
                lines.append("Sau thao tác, đối tượng " + ("hiển thị." if visible else "không hiển thị."))
            else:
                lines.append("Sau thao tác, đối tượng " + ("vẫn hiển thị." if visible else "đã ẩn."))
            lines.append("")
            for name in NAMES:
                item = last["files"][name]
                lines.append(f"- `pairs/{self.run}/{name}` · {item['size']} byte · SHA-256 `{item['sha256']}`")
        else:
            lines.append("Chưa có cặp ảnh được xác minh. Kiểm tra lần đọc kho gần nhất.")
        return "\n".join(lines) + "\n"


def description(plan, visible):
    from .gd2_browser import is_staff_module, label
    action = plan["scenario"]
    role_text = "vai nhân viên" if is_staff_module(action["module"]) else "vai chủ cửa hàng"
    lines = [f'Module {action["module"]} · Webapp · {role_text}.']
    if plan.get("source_path"):
        lines.append(f'Vị trí tham khảo — {plan["source_path"]} · dòng {plan["source_line"]} · Git {plan["source_sha"]}')
    labels = dict(read="Đọc", click="Chọn", tab="Mở thẻ", select="Chọn giá trị", fill="Nhập vào")
    labels.update(focus="Đặt tiêu điểm tại", mark="Đánh dấu", scroll="Cuộn", wait="Chờ", hover="Trỏ vào", press="Dùng phím tại")
    for index, step in enumerate(action["steps"], 1):
        op = step["op"]
        if op == "prepare":
            verb = "Tạo" if action["write"] == "create" else "Đổi tên"
            text = verb + " một danh mục QA qua API và đọc lại theo mã bản ghi."
        else:
            text = f'{labels.get(op, label(op))} “{label(step["label"])}”'
            if op == "select" and not action.get("live"):
                text += f' — “{label(step["value"])}”'
        lines.append(f"{index}. {text}")
    if action["check"]["state"] in ("observed", "not_observed"):
        status = "đã" if visible else "chưa"
        lines += ["", f"Assistant {status} quan sát được hiện tượng cần kiểm trong lượt này.",
                  "Ảnh đã che thông tin riêng tư. Kết quả chỉ áp dụng cho các thao tác trên."]
        return [text.replace("&", "và") for text in lines]
    if action.get("write") in ("create", "edit"):
        status = "Đã" if visible else "Chưa"
        lines += ["", f"{status} xác minh bản ghi QA qua API.",
                  "Ảnh đã che thông tin riêng tư. Danh sách có thể hiển thị một trang khác."]
        return [text.replace("&", "và") for text in lines]
    actual = "hiển thị" if visible else "không hiển thị"
    expected = "hiển thị" if action["check"]["state"] == "visible" else "không hiển thị"
    if action["check"]["state"] == "cropped":
        expected = "bị cắt trong khung ảnh"
        actual = "bị cắt trong khung ảnh" if visible else "không bị cắt trong khung ảnh"
    lines += ["", f'Trạng thái cần đối chiếu — “{label(action["check"]["label"])}” {expected}.',
              f"Quan sát sau các bước trên — mục này {actual} trên màn hình đang kiểm tra.",
              "Ảnh đã che thông tin riêng tư. Kết quả chỉ áp dụng cho các bước trên."]
    return [text.replace("&", "và") for text in lines]

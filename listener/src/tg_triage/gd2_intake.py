"""Minimal GĐ1 handoff writing per-ticket folders into /data/agentfleet/gd2 for the native Node.js GĐ2 runner."""
from contextlib import contextmanager
from datetime import datetime
import hashlib
import logging
import os
from pathlib import Path
import shutil
import stat
import tempfile

from .scenario_plans import _plans, _ref

_HOME = Path("/data/agentfleet/gd2")


def _check(ok):
    if not ok:
        raise ValueError("invalid gd2 handoff")


def folder(conn, topic, number, intent):
    since = os.getenv("TG_GD2_FOLDER_SINCE")
    if not since:
        return None
    _check(intent in ("bug", "task", "feedback") and type(number) is int and number > 0)
    stamp, = conn.execute("""SELECT min(m.received_at) FROM rules_sources s JOIN messages m
        USING(chat_id,message_id) WHERE s.topic_id=? AND m.issue_number=?""", (topic, number)).fetchone()
    if datetime.fromisoformat(stamp).timestamp() < int(since):
        return None
    return _HOME / intent / f"ticket-{number}"


def _private(path):
    info = path.lstat()
    _check(path.resolve(strict=True) == path and stat.S_ISDIR(info.st_mode)
           and info.st_uid == os.geteuid() and not info.st_mode & 0o077)


def _task(repo, number, plan):
    return (f"# {repo} · {plan['intent']} · #{number} · v{plan['revision']}\n\n"
            "Đọc context/request.md và ảnh của lần gửi này trong context/telegram/. "
            "Áp dụng AGENT.md và Business DOCS. Ghi kết quả vào RESULT.md.\n\n"
            f"<!-- {plan['binding_digest']} -->\n")


def _request(plans):
    facts = plans[0]["facts"] + [f for p in plans[1:] for f in p["facts"] if f["name"] == "append"]
    return "".join(f"- {f['name']} — {f['text']}\n" for f in facts)


@contextmanager
def _locked(parent):
    import fcntl
    fd = os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def handoff(pipeline, topic, message, number=None):
    """Write a complete per-ticket folder for the native Node.js GĐ2 runner."""
    if not os.getenv("TG_GD2_FOLDER_SINCE") or not pipeline.rules_pending.gd2_repro:
        return
    from .scenario_plans import _receipt
    from .attachments import sniff_extension
    from .assistant_local import MAX_IMAGE_BYTES
    try:
        conn, repo = pipeline.store.connection, pipeline.config.gh_repo
        chat, mid = message.chat_id, message.message_id
        root, append = topic, number is None
        if append:
            proof = _receipt(conn, chat, mid, topic, pipeline.config.telegram.ops_chat_id)
            _check(proof)
            root = proof["topic"]
            number, = conn.execute("SELECT issue_number FROM messages WHERE chat_id=? AND message_id=?",
                                   (chat, mid)).fetchone()
        plans = list(_plans(conn, root))
        plan = plans[-1]
        _check(plan["event_ref"] == (_ref("append", chat, mid) if append else _ref("ready", root)))
        path = folder(conn, root, number, plan["intent"])
        if path is None:
            return
        _private(_HOME)
        _private(path.parent)
        rows = conn.execute("""SELECT m.message_id,m.issue_number,m.issue_url,m.decision,m.has_image
            FROM rules_sources s JOIN messages m USING(chat_id,message_id)
            WHERE s.topic_id=? AND m.chat_id=? ORDER BY s.ref""", (topic, chat)).fetchall()
        _check(rows and any(row[0] == mid for row in rows))
        images = []
        for key, issue, url, decision, image in rows:
            _check(issue == number and decision == ("followup" if append else "issue")
                   and url.casefold() == f"https://github.com/{repo}/issues/{number}".casefold())
            if image:
                images.append((chat, key))
        _check(len(images) <= 4)
        prepared = getattr(pipeline, "_prepared_images", None)
        accepted = {(m.chat_id, m.message_id): p for m, p in prepared.accepted} if prepared else {}
        _check(shutil.disk_usage(_HOME).free > (len(images) * MAX_IMAGE_BYTES + 64 * 1024**2))
        with _locked(path.parent), tempfile.TemporaryDirectory(prefix=".stage-", dir=path.parent) as tmp:
            new = Path(tmp) / "new"
            for name in ("context/telegram", "analysis", "testing", "evidence", "logs"):
                (new / name).mkdir(parents=True, mode=0o700)
            new.chmod(0o700)
            (new / "context").chmod(0o700)
            (new / "context/request.md").write_text(_request(plans), encoding="utf8")
            task = _task(repo, number, plan)
            for i, key in enumerate(images, 1):
                src = accepted[key]
                ext = sniff_extension(src)
                _check(ext and not src.is_symlink() and src.is_file() and 0 < src.stat().st_size <= MAX_IMAGE_BYTES)
                dst = new / "context/telegram" / f"{i:02}.{ext}"
                shutil.copyfile(src, dst)
                task += f"- {dst.name} · {hashlib.sha256(dst.read_bytes()).hexdigest()}\n"
            (new / "TASK.md").write_text(task, encoding="utf8")
            if path.exists() or path.is_symlink():
                _private(path)
                old = path / "TASK.md"
                _check(append and old.is_file() and not old.is_symlink()
                       and old.read_text(encoding="utf8").startswith(_task(repo, number, plans[-2])))
                archive = Path(tmp) / "prior"
                path.rename(archive)
                try:
                    new.rename(path)
                except OSError:
                    archive.rename(path)
                    raise
                (archive / "logs").rename(path / "logs")
                previous = path / "logs" / f"v{plan['revision'] - 1}"
                previous.mkdir(mode=0o700)
                for name in ("RESULT.md", "analysis", "testing", "evidence"):
                    if (archive / name).exists():
                        (archive / name).rename(previous / name)
            else:
                new.rename(path)
    except Exception as error:
        logging.getLogger(__name__).warning("GĐ2 folder held issue=%s (%s)", number, type(error).__name__)

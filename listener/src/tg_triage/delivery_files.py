"""File contracts shared by the GĐ3 delivery processes.

Every exchange between processes is a small JSON file in a directory owned by
its single writer.  Readers accept only plain files that the directory owner
created, so a link or a file planted by another account is rejected.
"""
import hashlib
import json
import os
from pathlib import Path
import secrets
import stat
import sys

ROOT = Path("/var/lib/microbig-delivery")
SCHEMA = 1


class DeliveryFileError(ValueError):
    """A delivery file is missing its contract; callers fail closed."""


class Paths:
    def __init__(self, root=ROOT):
        self.root = Path(root)
        self.gate_lock = self.root / "gate.lock"
        self.db = self.root / "db"
        self.inbox = self.root / "inbox"
        self.commands = self.root / "commands"
        self.revoke = self.root / "revoke"
        self.pending = self.revoke / "pending"
        self.ledger = self.revoke / "ledger.json"
        self.policy = self.root / "policy"
        self.state = self.policy / "state.json"
        self.view = self.root / "view"
        self.tickets = self.view / "tickets"
        self.outbox = self.root / "outbox"
        self.claims = self.root / "claims"
        self.receipts = self.root / "receipts"
        # Requests from the worker to the Agent to repair a pull request whose CI failed.
        self.fixes = self.root / "fixes"

    def directories(self):
        return (self.db, self.inbox, self.commands, self.revoke, self.pending, self.policy,
                self.view, self.tickets, self.outbox, self.claims, self.receipts, self.fixes)

    def create(self):
        """Tests and isolated rehearsals only; installs use tmpfiles.d."""
        for folder in self.directories():
            folder.mkdir(parents=True, exist_ok=True)
        if not self.gate_lock.exists():
            self.gate_lock.write_bytes(b"")
        return self


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def digest(value):
    data = value if isinstance(value, bytes) else value.encode() if isinstance(value, str) else canonical(value)
    return hashlib.sha256(data).hexdigest()


def unsafe_file(meta, parent_uid, *, owner, mode):
    """POSIX facts that disqualify a file. `mode` is the widest permission its kind may carry."""
    if owner and meta.st_uid != parent_uid:
        return True
    return mode is not None and bool(stat.S_IMODE(meta.st_mode) & ~mode)


def read_bytes(path, limit, *, owner=True, mode=None):
    """Read one bounded regular file. Raises FileNotFoundError or DeliveryFileError.

    An exchange file (owner=True) is at most 0640. Files from outside the delivery
    tree are only bounded by the mode the caller names."""
    if mode is None and owner:
        mode = 0o640
    path = Path(path)
    if path.is_symlink() or path.parent.is_symlink():
        raise DeliveryFileError("link")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        meta = os.fstat(stream.fileno())
        if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1 or meta.st_size > limit:
            raise DeliveryFileError("file")
        # The directory owner is the only account allowed to publish into it.
        if os.name == "posix" and unsafe_file(meta, os.stat(path.parent).st_uid, owner=owner, mode=mode):
            raise DeliveryFileError("owner")
        return stream.read(limit + 1)[:limit]


def read_json(path, limit=131072, *, keys=None, owner=True):
    """A JSON object with the current schema and, when given, exactly these keys."""
    try:
        value = json.loads(read_bytes(path, limit, owner=owner))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        raise DeliveryFileError("json") from None
    if not isinstance(value, dict) or value.get("schema") != SCHEMA:
        raise DeliveryFileError("schema")
    if keys is not None and set(value) != set(keys):
        raise DeliveryFileError("keys")
    return value


def fsync_dir(folder):
    if os.name == "posix":
        fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def write_bytes(path, data, *, mode=0o640, exclusive=False):
    """Publish atomically. exclusive keeps an existing file and raises FileExistsError."""
    path = Path(path)
    tmp = path.parent / (".tmp-" + secrets.token_hex(12))
    try:
        with tmp.open("xb") as stream:
            if os.name == "posix":
                # Units run with UMask=0077; the group reader needs the explicit mode.
                os.fchmod(stream.fileno(), mode)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if exclusive:
            os.link(tmp, path)
        else:
            os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    fsync_dir(path.parent)


def write_json(path, value, **options):
    write_bytes(path, canonical(value) + b"\n", **options)


def names(folder, suffix=".json", limit=10000):
    """Published file names, oldest first; temporary files are never listed."""
    found = []
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                if entry.name.endswith(suffix) and not entry.name.startswith("."):
                    try:
                        found.append((entry.stat(follow_symlinks=False).st_mtime_ns, entry.name))
                    except FileNotFoundError:
                        continue
    except FileNotFoundError:
        return []
    return [name for _, name in sorted(found)[-limit:]]


def frames():
    """The fixed Telegram sentences shipped with the release, keyed by block name."""
    source = Path(__file__).resolve().parents[2] / "templates" / "delivery" / "replies.md"
    installed = Path(sys.prefix) / "share" / "tg-triage" / "templates" / "delivery" / "replies.md"
    path = source if source.is_file() else installed
    text = path.read_text(encoding="utf-8")
    result = {}
    for block in text.split("\n## ")[1:]:
        name, _, body = block.partition("\n")
        lines = [line.strip() for line in body.splitlines() if line.strip()]
        if len(lines) != 1:
            raise DeliveryFileError("frame")
        result[name.strip()] = lines[0]
    if set(result) != {"completion", "ops"}:
        raise DeliveryFileError("frame")
    return result

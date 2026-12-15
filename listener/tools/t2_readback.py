"""Recover T2.G synthetic PNG receipts on a disposable copy of the test ledger.

The browser receives no ledger or expected Markdown. It must independently read
the specified private issue and comment. No network or service DB in this module.
"""
from dataclasses import dataclass
import hashlib
import json
import re
import secrets
import time


class Hold(ValueError):
    """Inconclusive observation. Never resend or select the attachment again."""


def require(ok):
    if not ok:
        raise Hold("T2_READBACK_UNCERTAIN")


def compact(value):
    return json.dumps(value, separators=(",", ":"), sort_keys=True, allow_nan=False)


def sha(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs))
    return result


def decode(raw):
    require(type(raw) is str and len(raw) <= 16384)
    try:
        value = json.loads(raw, object_pairs_hook=unique, parse_constant=lambda _: require(False))
    except (ValueError, RecursionError):
        raise Hold("T2_INVALID_JSON") from None
    require(type(value) is dict)
    return value


def positive(n):
    return type(n) is int and 0 < n < 2**53


# The approved private T2 target. These are not Listener configuration defaults.
REPO = "PersonalProjectJob/telegram-agent"
REPO_ID = 1411467012
LOGIN = "SotaThao"
AUTH = dict(qaMode="same-account", qaAuth="shared-readonly")
TARGET = dict(repo=REPO, repoId=REPO_ID, writer=LOGIN, qa=LOGIN, label="triage", **AUTH)


@dataclass(frozen=True)
class Case:
    trial: str
    issue: int
    comment: int | None
    sha256: str
    size: int

    def check(self):
        require(isinstance(self.trial, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,80}", self.trial))
        require(positive(self.issue) and (self.comment is None or positive(self.comment)))
        require(isinstance(self.sha256, str) and re.fullmatch("[a-f0-9]{64}", self.sha256))
        require(positive(self.size) and self.size <= 10485760)

    @property
    def kind(self):
        return "comment" if self.comment is not None else "issue"

    @property
    def job(self):
        return f"{self.trial}:{self.kind}:png"

    @property
    def marker(self):
        return "[T2-E2E] " + self.job.replace(":", "-")

    @property
    def permalink(self):
        issue = f"https://github.com/{REPO}/issues/{self.issue}"
        return issue if self.comment is None else f"{issue}#issuecomment-{self.comment}"


def snapshot(db, job):
    # Include the hold, raw row order, timestamps and raw data in the CAS.
    rows = tuple(db.execute("SELECT stage,at,data FROM events WHERE job=? ORDER BY rowid", (job,)))
    held = tuple(db.execute("SELECT fingerprint FROM held WHERE job=?", (job,)))
    require(0 < len(rows) <= 18 and len(held) == 1)
    require(all(positive(stamp) for _, stamp, _ in rows))
    require(all(a[1] <= b[1] for a, b in zip(rows, rows[1:])))
    return rows, held[0][0]


def validate(case, rows, held):
    number = None if case.kind == "issue" else case.issue
    require(held == compact([REPO_ID, case.kind, number, "png", case.sha256]))
    data = unique([(stage, decode(raw)) for stage, _, raw in rows])
    asset = data.get("asset-candidate", {}).get("url")
    require(isinstance(asset, str) and re.fullmatch(
        r"https://github\.com/user-attachments/assets/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", asset))
    image = dict(sha256=case.sha256, bytes=case.size)
    draft = case.marker + "\n\nSynthetic attachment check.\n\n"
    body = draft + f'<img width="480" height="180" alt="sample" src="{asset}" />'
    upload = dict(repo=REPO, repoId=REPO_ID, writer=LOGIN, qa=LOGIN, kind=case.kind, issue=number,
                  marker=case.marker, body=draft, name="sample.png", **AUTH, **image)
    expected = {"upload": upload}
    if "selection_claimed" in data:
        require(case.kind == "comment")
        expected["selection_claimed"] = dict(version=rows[0][1], receipt=sha(rows[0][2]),
                                             code="OPEN_CONTROL", beforeFileChooser=True)
    phase = dict(phase="upload")
    candidate = dict(url=asset, sha256=case.sha256)
    expected.update({
        "forward-policy": phase, "asset-candidate": candidate, "response-policy": dict(status=201),
        "forward-asset": phase, "response-asset": dict(status=204), "forward-confirm": phase,
        "response-confirm": dict(status=200), "confirmed-candidate": candidate,
        "attached": dict(url=asset, body=body, **AUTH), "proved": image,
        "submit": dict(upload, url=asset, body=body), "forward-submit": dict(phase="submit"),
    })
    if "response-submit" in data:
        expected["response-submit"] = {"status": 200}
    # JSON equality is strict even for 1 vs true or 1.0.
    require(compact(list(data.items())) == compact(list(expected.items())))
    return dict(issue=case.issue, permalink=case.permalink, body=body, url=asset,
                author=LOGIN, marker=case.marker, bodyHash=sha(body), reconciled=True,
                repoId=REPO_ID, qa=LOGIN, label="triage", private=True,
                snapshotHash=sha(compact([rows, held])), **AUTH)


def check_observation(case, receipt, observe):
    request = dict(TARGET, job=case.job, nonce=secrets.token_hex(24), issue=case.issue,
                   comment=case.comment, marker=case.marker)
    proof = observe(request.copy())
    require(type(proof) is dict and "media" in proof)
    expected = dict(request, private=True, open=True, matches=1, author=LOGIN,
                    permalink=case.permalink, bodyHash=receipt["bodyHash"])
    require(compact({k: v for k, v in proof.items() if k != "media"}) == compact(expected))
    actual = proof["media"]
    verified = dict(sha256=case.sha256, bytes=case.size, width=480, height=180)
    if actual is not None:
        require(type(actual) is dict and actual.keys() == verified.keys())
        require(isinstance(actual["sha256"], str) and re.fullmatch("[0-9a-f]{64}", actual["sha256"]))
        require(all(positive(actual[k]) for k in ("bytes", "width", "height")))
    if compact(actual) != compact(verified):
        return "unverified"
    return "verified"


def media_event(case, state, receipt):
    event = dict(state=state, receipt=sha(compact(receipt)))
    if state == "verified":
        event.update(sha256=case.sha256, bytes=case.size, width=480, height=180)
    return event


def recover(db, case, observe):
    """Append at most one published/media pair. Caller owns the test DB connection."""
    case.check()
    require(not db.in_transaction)
    original = snapshot(db, case.job)
    rows, held = original
    previous = [s for s, _, _ in rows if s in ("published", "qa-media")]
    if previous:
        require([s for s, _, _ in rows[-2:]] == previous == ["published", "qa-media"])
        receipt = validate(case, rows[:-2], held)
        require(compact(decode(rows[-2][2])) == compact(receipt))
        media = decode(rows[-1][2])
        require(media.get("state") in ("verified", "unverified"))
        require(compact(media) == compact(media_event(case, media["state"], receipt)))
        return dict(added=False, permalink=case.permalink, media=media["state"], bodyHash=receipt["bodyHash"])

    receipt = validate(case, rows, held)
    # No DB lock during the browser read. No fallback writer on any exception.
    state = check_observation(case, receipt, observe)
    media = media_event(case, state, receipt)
    db.execute("BEGIN IMMEDIATE")
    try:
        require(snapshot(db, case.job) == original)
        stamp = time.time_ns() // 1_000_000
        require(stamp >= rows[-1][1])
        for stage, record in (("published", receipt), ("qa-media", media)):
            db.execute("INSERT INTO events(job,stage,at,data) VALUES(?,?,?,?)",
                       (case.job, stage, stamp, compact(record)))
        db.commit()
    except BaseException:
        db.rollback()
        raise
    return dict(added=True, permalink=case.permalink, media=state, bodyHash=receipt["bodyHash"])


def audit_copy(source, temp_path, cases, observe):
    """Back up via SQLite, exercise a reopen, then check the exact allowed delta."""
    from contextlib import closing
    import sqlite3

    def state(db):
        require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)])
        return (db.execute("SELECT * FROM events ORDER BY rowid").fetchall(),
                db.execute("SELECT * FROM held ORDER BY fingerprint").fetchall())

    def connect():
        db = sqlite3.connect(temp_path, isolation_level=None)
        db.execute("PRAGMA trusted_schema=OFF")
        return closing(db)

    def unexpected(_):
        raise Hold("T2_SECOND_READ")

    require(not temp_path.exists() and not temp_path.is_symlink())
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as origin:
        origin.execute("PRAGMA trusted_schema=OFF")
        origin.execute("PRAGMA query_only=ON")
        require(not origin.execute("SELECT 1 FROM sqlite_schema WHERE type='trigger'").fetchone())
        original, reservations = state(origin)
        with connect() as db:
            origin.backup(db)
            require(state(db) == (original, reservations))
            # Each editor received a separate link, even when the file hashes match.
            assets = []
            for case in cases:
                case.check()
                rows, _ = snapshot(db, case.job)
                links = [decode(raw).get("url") for name, _, raw in rows if name == "submit"]
                require(len(links) == 1 and isinstance(links[0], str))
                assets.append(sha(links[0]))
            require(len(set(assets)) == len(cases))
            results = [recover(db, c, observe) for c in cases]
            after, held = state(db)
            require(held == reservations and original == after[:len(original)])
            added = [(c.job, s) for c, r in zip(cases, results) if r["added"]
                     for s in ("published", "qa-media")]
            require([(row[0], row[1]) for row in after[len(original):]] == added)
        with connect() as db:
            for case, result in zip(cases, results):
                require(recover(db, case, unexpected) == dict(result, added=False))
            require(db.total_changes == 0 and state(db) == (after, held))
        require(state(origin) == (original, reservations))
    return dict(scope="T2.G disposable copy", receipts=results, addedRows=len(added),
                addedStages=added, assetHashes=assets,
                preservedRows=len(original), reservations=len(reservations),
                reopenedChanges=0, sourceUnchanged=True)


def main():
    import argparse
    import os
    from pathlib import Path
    import socket
    import subprocess
    from tempfile import TemporaryDirectory

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path, help="gw-01 T2 workspace")
    parser.add_argument("trial")
    parser.add_argument("issue", type=int)
    parser.add_argument("comment", type=int)
    parser.add_argument("sha256", help="approved synthetic PNG hash")
    parser.add_argument("size", type=int)
    args = parser.parse_args()
    os.umask(0o077)
    root = args.workspace.resolve(strict=True)
    folder = root / "private-t2"
    gate = folder / "gate"
    source = folder / "receipts/t2.sqlite"
    probe = Path(__file__).resolve().with_name("t2_qa.sh")

    def check_source():
        require(socket.gethostname().split(".")[0] == "gw-01")
        for path in (root, folder, source.parent, gate):
            require(path.is_dir() and not path.is_symlink() and path.stat().st_uid == os.getuid()
                    and path.stat().st_mode & 0o777 == 0o700)
        for path in (source, gate/"target.json"):
            info = path.stat()
            require(path.is_file() and not path.is_symlink() and info.st_uid == os.getuid()
                    and info.st_nlink == 1 and info.st_mode & 0o077 == 0)
        require(not os.path.lexists(gate/"approval.json"))
        require(compact(decode((gate/"target.json").read_text())) == compact(TARGET))
        return hashlib.sha256(source.read_bytes()).digest()

    def observe(request):
        require(check_source() == before)
        process = subprocess.run(["/bin/bash", str(probe), str(root)], text=True,
                                 input=compact(request), capture_output=True, timeout=180)
        if process.returncode:
            stage = process.stderr.strip()
            allowed = {"READ_ONLY_HOLD_" + name for name in
                       ("SANDBOX", "TARGET", "ISSUE", "MARKDOWN", "RECHECK")}
            if stage in allowed:
                raise SystemExit(stage)
            raise Hold("T2_QA_STOP")
        return decode(process.stdout)

    before = check_source()
    cases = [Case(args.trial, args.issue, comment, args.sha256, args.size)
             for comment in (None, args.comment)]
    with TemporaryDirectory(dir="/dev/shm", prefix="t2-readback-") as tmp:
        report = audit_copy(source, Path(tmp)/"copy.sqlite", cases, observe)
    require(check_source() == before)
    print(compact(report))
    return 0 if all(r["media"] == "verified" for r in report["receipts"]) else 2


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        raise SystemExit("T2_READBACK_HOLD") from None

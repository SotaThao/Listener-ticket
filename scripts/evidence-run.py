"""Prepare a local GĐ2 run or inventory its files. No network or cleanup."""

import argparse
import hashlib
import json
import re
import stat
import uuid
from datetime import datetime, timezone
from pathlib import Path


TEMPLATE = (Path(__file__).resolve().parents[1] / "Docs" / "templates"
            / "code-repro-runtime-noissue_runbook_261214_v1.0.0.md")


def safe_path(path):
    path = path.absolute()
    for part in reversed([path, *path.parents]):
        if part.name == ".." or part.is_symlink() or part.is_junction():
            raise ValueError(f"Unsafe path: {part}")
    return path


def identifier(value):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", value):
        raise argparse.ArgumentTypeError("Expected 1-64 ASCII letters, digits, _ or -")
    return value


def create_run(args):
    root = safe_path(args.root)
    if not root.is_dir():
        raise ValueError("Provide an existing private evidence root")
    if args.repo is None and args.ticket is None:
        parent = root / "pending" / f"job-{args.job}"
        target = "pending"
    else:
        if not args.repo or not args.ticket or args.ticket < 1:
            raise ValueError("Supply --repo owner/repo and a positive --ticket together")
        owner, repo = args.repo.split("/")
        identifier(owner)
        identifier(repo)
        parent = root / "tickets" / owner / repo / f"ticket-{args.ticket}"
        target = f"{args.repo}#{args.ticket}"

    now = datetime.now(timezone.utc)
    run = safe_path(parent / f"run-{now:%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex}")
    template = TEMPLATE.read_text(encoding="utf-8")
    if template.count("<!-- example:start -->") != 2 or template.count("<!-- example:end -->") != 2:
        raise ValueError("Unexpected runbook example markers")
    body = template.split("## 1. Đọc nhanh", 1)[1].split("## Related Documents", 1)[0]
    body = re.sub(r"<!-- example:start -->.*?<!-- example:end -->", "", body, flags=re.S)
    body = (body.replace("{job_id}", args.job).replace("{run_id}", run.name)
            .replace("{env}", args.env, 1)
            .replace("{repo và số issue hoặc pending, tra chỉ mục theo job_id}", target)
            .replace("{UTC ISO 8601}", now.isoformat()).replace("{UTC hoặc đang chạy}", "đang chạy"))

    folder = root
    for component in parent.relative_to(root).parts:
        folder = folder / component
        folder.mkdir(mode=0o700, exist_ok=True)
    run.mkdir(mode=0o700)
    (run / "RUNBOOK.md").write_text(f"# RUNBOOK.md · {run.name}\n\n## 1. Đọc nhanh{body}",
                                     encoding="utf-8")
    (run / "tool-calls.jsonl").touch(mode=0o600, exist_ok=False)
    for name in ("screenshots", "annotated"):
        (run / args.env / name).mkdir(parents=True, mode=0o700)
    print(run)


def entries(directory):
    for path in sorted(directory.iterdir()):
        if safe_path(path).is_dir():
            yield from entries(path)
        else:
            yield path


def inventory(run):
    run = safe_path(run)
    if not run.name.startswith("run-") or not safe_path(run / "RUNBOOK.md").is_file():
        raise ValueError("Expected a run directory with RUNBOOK.md")
    files = []
    for path in entries(run):
        info = path.stat()
        if path == run / "manifest.json":
            continue
        if not stat.S_ISREG(info.st_mode):
            raise ValueError(f"Expected regular file: {path}")
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        files.append({"path": path.relative_to(run).as_posix(), "bytes": info.st_size,
                      "sha256": digest})
    print(json.dumps({"run_id": run.name, "files": files,
                      "total_bytes": sum(item["bytes"] for item in files)}, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="Create a new offline run")
    init.add_argument("--root", type=Path, required=True)
    init.add_argument("--job", type=identifier, required=True)
    init.add_argument("--env", choices=("production", "staging", "test"), required=True)
    init.add_argument("--repo")
    init.add_argument("--ticket", type=int)
    commands.add_parser("inventory", help="Print file hashes as JSON").add_argument("run", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "init":
            create_run(args)
        else:
            inventory(args.run)
    except (ValueError, OSError, argparse.ArgumentTypeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()

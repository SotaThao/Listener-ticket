"""Build and read the private, observation-only CodeGraph projection."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
from itertools import islice
import json
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess
import tempfile
import time

from .code_redact import is_denied
from .code_sync_status import SyncStatusError, read_sync_status
from .code_tools import ALLOWED_REFS, GITHUB_REPOS

VERSION = "1.6.7"
LOCK_ROOT = Path("/run/tg-triage-codegraph-private")
WORK_ROOT = Path("/var/cache/tg-triage-codegraph-work")
PROJECTION = Path("/var/lib/tg-triage-codegraph/projection.json")
CODEGRAPH = ("/opt/codegraph/1.6.7/bin/codegraph",)
SYNC_STATUS_CREDENTIAL = "code-sync-status.json"
TARGETS = {
    "be": ("vlink-nexora", "master", "backend/src/"),
    "fe_webapp": ("vlink-nexora-fe", "master", "src/"),
    "fe_app": ("vlink-nexora-fe", "app-master", "src/"),
}
MAX_AGE = 86_400
MAX_FILE = 4 * 1024 * 1024
MAX_SNAPSHOT = 192 * 1024 * 1024
MAX_FILES = 20_000
MAX_ANCHORS = 12
MAX_EDGES = 8  # per anchor
MAX_PROJECTION = 128 * 1024
MAX_RUN_SECONDS = 300
MAX_CLEANUP_ENTRIES = 32
GENERATED_CLIENT = "backend/src/Web/wwwroot/api/web-api-client.ts"
EXTENSIONS = {".cs", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".vue", ".html", ".cshtml"}
SHA = re.compile(r"[0-9a-f]{40}")
SYMBOL = re.compile(r"[\w$][\w.$:<>`-]{0,119}", re.ASCII)
PATH = re.compile(r"[\w@+(). /-]{1,240}")


class IndexFailure(Exception):
    """A stable result code safe to print without source or subprocess diagnostics."""


def allowed_path(path, target):
    return (
        isinstance(path, str) and PATH.fullmatch(path) and path.startswith(TARGETS[target][2])
        and not any(part.startswith(".") or part.endswith((" ", ".")) for part in path.split("/"))
        and not is_denied(path) and not is_denied(path.lower())
        and path.casefold() != GENERATED_CLIENT.casefold() and Path(path).suffix.lower() in EXTENSIONS
    )


def read_json(path, limit):
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise IndexFailure("input_limit")
    return json.loads(data)


def read_pins(path):
    data = read_json(path, 32 * 1024)
    if type(data["schema"]) is not int or data["schema"] != 1 or set(data["targets"]) != TARGETS.keys():
        raise IndexFailure("invalid_pin")
    now = int(time.time())
    issued = data["issued_at"]
    if type(issued) is not int or not 0 <= now - issued < MAX_AGE:
        raise IndexFailure("stale_pin")
    pins = {}
    for target, (repo, _, _) in TARGETS.items():
        pin = data["targets"][target]
        ref = ALLOWED_REFS[target]
        commit = pin["commit"]
        if pin["repo"] != repo or pin["ref"] != ref or not SHA.fullmatch(commit):
            raise IndexFailure("invalid_pin")
        anchors = validate_anchors(pin["anchors"], target)
        pins[target] = {"repo": repo, "ref": ref, "commit": commit, "anchors": anchors}
    return issued, pins


def validate_anchors(anchors, target):
    if not isinstance(anchors, list) or len(anchors) > MAX_ANCHORS:
        raise IndexFailure("anchor_limit")
    for anchor in anchors:
        if (
            not isinstance(anchor, dict) or set(anchor) != {"path", "object", "kind"}
            or anchor["kind"] not in ("route", "controller", "spec", "symbol")
            or not isinstance(anchor["path"], str) or not PATH.fullmatch(anchor["path"])
            or is_denied(anchor["path"]) or is_denied(anchor["path"].lower())
            or not anchor["path"].startswith(TARGETS[target][2])
            or not isinstance(anchor["object"], str) or not SYMBOL.fullmatch(anchor["object"])
        ):
            raise IndexFailure("invalid_anchor")
    return anchors


def read_ready_sync_status(status_path):
    try:
        status = read_sync_status(status_path)
    except SyncStatusError as exc:
        raise IndexFailure(f"sync_status_{exc.code}") from None
    if status.repos.keys() != set(GITHUB_REPOS.values()):
        raise IndexFailure("sync_incomplete")
    if any(repo.code != "ok" for repo in status.repos.values()):
        raise IndexFailure("sync_repo_failed")
    issued = status.finished_at.timestamp()
    if not 0 <= time.time() - issued < MAX_AGE:
        raise IndexFailure("sync_stale")
    return status


def read_synced_pins(status_path, anchors_path):
    status = read_ready_sync_status(status_path)
    config = read_json(anchors_path, 32 * 1024)
    if (type(config) is not dict or config.keys() != {"schema", "targets"}
            or type(config["schema"]) is not int or config["schema"] != 1
            or type(config["targets"]) is not dict or config["targets"].keys() != TARGETS.keys()):
        raise IndexFailure("invalid_anchor_config")
    pins = {}
    for target, (repo, _, _) in TARGETS.items():
        ref = ALLOWED_REFS[target]
        pins[target] = {"repo": repo, "ref": ref, "commit": status.repos[GITHUB_REPOS[target]].refs[ref],
                        "anchors": validate_anchors(config["targets"][target], target)}
    return status.finished_at.timestamp(), pins


def sync_status_credential():
    directory = os.environ.get("CREDENTIALS_DIRECTORY")
    if not directory or not Path(directory).is_absolute():
        raise IndexFailure("sync_status_missing")
    return Path(directory) / SYNC_STATUS_CREDENTIAL


class Commands:
    def __init__(self, workspace):
        self.workspace = workspace
        self.deadline = time.monotonic() + MAX_RUN_SECONDS
        self.env = {
            "PATH": os.defpath, "HOME": str(workspace), "XDG_CONFIG_HOME": str(workspace),
            "XDG_DATA_HOME": str(workspace), "XDG_CACHE_HOME": str(workspace),
            "TMPDIR": str(workspace), "DO_NOT_TRACK": "1", "CODEGRAPH_TELEMETRY": "0",
            "CODEGRAPH_NO_DAEMON": "1", "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_NO_LAZY_FETCH": "1",
            "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0", "GIT_PROTOCOL_FROM_USER": "0",
        }
        if os.name == "nt":
            self.env.update({key: os.environ[key] for key in ("SystemRoot", "PATH")})
            self.env.update({key: str(workspace) for key in ("USERPROFILE", "APPDATA", "LOCALAPPDATA",
                                                            "TMP", "TEMP")})

    def run(self, args, *, env=None, limit=1024 * 1024, seconds=120, error="command_failed"):
        deadline = min(self.deadline, time.monotonic() + seconds)
        with tempfile.TemporaryFile(dir=self.workspace) as stdout:
            with subprocess.Popen(
                args, env=self.env | (env or {}), cwd=self.workspace, stdin=subprocess.DEVNULL,
                stdout=stdout, stderr=subprocess.DEVNULL, start_new_session=os.name == "posix",
            ) as process:
                try:
                    while process.poll() is None:
                        if time.monotonic() >= deadline:
                            raise IndexFailure("timeout")
                        if os.fstat(stdout.fileno()).st_size > limit:
                            raise IndexFailure("command_output_limit")
                        time.sleep(0.015)
                finally:
                    if process.poll() is None:
                        if os.name == "posix":
                            with contextlib.suppress(ProcessLookupError):
                                os.killpg(process.pid, signal.SIGKILL)
                        else:
                            process.kill()
                if process.returncode:
                    raise IndexFailure(error)
            stdout.seek(0)
            data = stdout.read(limit + 1)
            if len(data) > limit:
                raise IndexFailure("command_output_limit")
            return data


def object_reader(commands, objects, commit):
    # A synthetic Git directory uses only the mirror's object store. It has no
    # mirror config, working tree, refs, filters, hooks or promisor remote.
    gitdir = commands.workspace / "reader"
    if not gitdir.exists():
        (gitdir / "refs").mkdir(parents=True)
        (gitdir / "objects").mkdir()
        (gitdir / "HEAD").write_text("ref: refs/heads/unused\n", encoding="ascii")
    if not objects.is_dir():
        raise IndexFailure("object_store_unavailable")

    def git(*args, **kwargs):
        return commands.run(
            ("git", "--no-replace-objects", f"--git-dir={gitdir}", *args),
            env={"GIT_OBJECT_DIRECTORY": str(objects), "GIT_ALLOW_PROTOCOL": ""},
            **kwargs,
        )

    if git("cat-file", "-t", commit, seconds=5, limit=64, error="pin_missing").strip() != b"commit":
        raise IndexFailure("pin_mismatch")
    return git


def snapshot_entries(git, commit, target):
    entries = git("ls-tree", "-rlz", commit, "--", TARGETS[target][2],
                  limit=8 * 1024 * 1024, error="snapshot_failed", seconds=15)
    files = {}
    oversize = set()
    total = 0
    folded_paths = set()
    for entry in entries.split(b"\0"):
        if not entry:
            continue
        meta, path = entry.split(b"\t", 1)
        mode, kind, oid, length = meta.split()
        if mode not in (b"100644", b"100755") or kind != b"blob":
            continue
        try:
            path = path.decode("utf-8")
        except UnicodeDecodeError:
            raise IndexFailure("snapshot_non_utf8_path") from None
        if path == GENERATED_CLIENT:
            oversize.add(path)
            continue
        if not allowed_path(path, target):
            continue
        size = int(length)
        if size > MAX_FILE:
            oversize.add(path)
            continue
        total += size
        if total > MAX_SNAPSHOT or len(files) >= MAX_FILES:
            raise IndexFailure("snapshot_limit")
        if path.casefold() in folded_paths:
            raise IndexFailure("snapshot_collision")
        folded_paths.add(path.casefold())
        files[path] = (oid.decode("ascii"), size)
    if not files:
        raise IndexFailure("snapshot_empty")
    return files, oversize


def write_snapshot(git, snapshot, files):
    # Batch by byte budget to bound both the object stream and peak memory.
    lines = {}
    batch = []
    size = 0
    for path, (oid, length) in files.items():
        batch.append((path, oid, length))
        size += length
        if size >= 4 * MAX_FILE or len(batch) >= 512:
            write_blobs(git, snapshot, batch, lines)
            batch, size = [], 0
    if batch:
        write_blobs(git, snapshot, batch, lines)
    return lines


def write_blobs(git, snapshot, batch, lines):
    # Git show writes blob arguments verbatim with no separators.
    data = git("show", "--no-patch", "--no-ext-diff", "--no-textconv",
               *(oid for _, oid, _ in batch), limit=sum(length for _, _, length in batch),
               error="snapshot_failed", seconds=25)
    offset = 0
    for path, oid, length in batch:
        blob = data[offset:offset + length]
        offset += length
        header = f"blob {length}\0".encode("ascii")
        if hashlib.sha1(header + blob, usedforsecurity=False).hexdigest() != oid:
            raise IndexFailure("blob_mismatch")
        dest = snapshot / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("xb") as stream:
            stream.write(blob)
        lines[path] = blob.count(b"\n") + bool(blob and not blob.endswith(b"\n"))
    if offset != len(data):
        raise IndexFailure("blob_mismatch")


def strict_status(raw, snapshot):
    status = json.loads(raw)
    health = status["index"]
    if (
        status["initialized"] is not True or status["version"] != VERSION
        or Path(status["projectPath"]).resolve() != snapshot.resolve()
        or Path(status["indexPath"]).resolve() != snapshot.resolve() / ".codegraph"
        or status["worktreeMismatch"] is not None or status["rebuildInProgress"] is not False
        or status["fileCount"] <= 0 or status["nodeCount"] <= 0 or status["unparsedLanguages"]
        or status["pendingChanges"] != {"added": 0, "modified": 0, "removed": 0}
        or health["builtWithVersion"] != VERSION or health["state"] != "complete"
        or health["reindexRecommended"] is not False or health["filesNeedingReindex"] != 0
        or health["filesWithParseErrors"] != 0 or health["filesOverSizeLimit"] != 0
    ):
        raise IndexFailure("index_incomplete")


def query_anchor(graph, snapshot, anchor, lines, oversize):
    path, symbol = anchor["path"], anchor["object"]
    if path not in lines:
        reason = "source_oversize" if path in oversize else "source_unavailable"
        return {"anchor": anchor, "status": "unverified", "reason": reason, "edges": []}
    # The search command returns JSON even when the symbol is missing. The
    # callees command prints text for a missing symbol and may broaden --file.
    matches = json.loads(graph("query", symbol, "--path", str(snapshot), "--limit", "32",
                               "--json", error="query_failed", seconds=8))
    if not isinstance(matches, list):
        raise IndexFailure("query_invalid")
    exact = [node for row in matches if (node := row["node"])["filePath"] == path
             and symbol in (node.get("qualifiedName"), node["name"])]
    if len(exact) != 1:
        return {"anchor": anchor, "status": "unverified", "reason": "definition_unverified", "edges": []}
    query = json.loads(graph("callees", symbol, "--file", path, "--path", str(snapshot),
                             "--limit", str(MAX_EDGES), "--json", error="query_failed", seconds=8))
    if query.get("changedOnDisk"):
        raise IndexFailure("index_stale")
    groups = query["definitions"]
    if (query["ambiguous"] is not False or query["filteredOut"] is not False or len(groups) != 1
            or groups[0]["definition"]["filePath"] != path or groups[0]["roots"] != [exact[0]["id"]]):
        return {"anchor": anchor, "status": "unverified", "reason": "definition_unverified", "edges": []}
    group = groups[0]
    destinations = {node["id"]: node for node in group["callees"]}
    edges = []
    omitted = False
    for edge in group["edges"]:
        node = destinations.get(edge["target"])
        if (edge["source"] != exact[0]["id"] or edge["kind"] != "calls" or not node
                or node["filePath"] not in lines or not SYMBOL.fullmatch(node["name"])):
            omitted = True
            continue
        dest_line = node["startLine"]
        call_line = edge.get("line")
        if (type(dest_line) is not int or not 1 <= dest_line <= lines[node["filePath"]]
                or type(call_line) is not int or not 1 <= call_line <= lines[path]):
            omitted = True
            continue
        item = {"path": node["filePath"], "kind": "calls", "object": node["name"],
                "range": [dest_line, dest_line], "source_range": [call_line, call_line]}
        if item not in edges:
            edges.append(item)
        if len(edges) == MAX_EDGES:
            break
    return {"anchor": anchor, "status": "observed" if edges else "unverified",
            "truncated": omitted or query["truncated"] or group["truncated"] or len(group["edges"]) > MAX_EDGES,
            "edges": edges}


def build(commands, codegraph, stores, pins):
    def graph(*args, **kwargs):
        return commands.run((*codegraph, *args), **kwargs)

    if graph("--version", limit=64, seconds=5).strip() != VERSION.encode():
        raise IndexFailure("version_mismatch")
    graph("telemetry", "off", seconds=5)
    result = {}
    readers = {target: object_reader(commands, stores[pin["repo"]], pin["commit"])
               for target, pin in pins.items()}
    for target, pin in pins.items():
        with tempfile.TemporaryDirectory(dir=commands.workspace, prefix=f"{target}-") as tmp:
            snapshot = Path(tmp)
            git = readers[target]
            files, oversize = snapshot_entries(git, pin["commit"], target)
            lines = write_snapshot(git, snapshot, files)
            graph("init", "-y", "--local-only", str(snapshot), error="index_failed")
            strict_status(graph("status", "--strict", "--json", str(snapshot),
                                error="index_incomplete", seconds=15), snapshot)
            anchors = [query_anchor(graph, snapshot, anchor, lines, oversize) for anchor in pin["anchors"]]
            result[target] = {key: pin[key] for key in ("repo", "ref", "commit")}
            result[target]["anchors"] = anchors
            if target == "be":
                result[target]["generated_api_client"] = {
                    "status": "unverified", "reason": "use_approved_route_controller_or_spec_anchors",
                }
    return result


def atomic_publish(path, value):
    content = json.dumps(value, ensure_ascii=True, separators=(",", ":")).encode()
    if len(content) > MAX_PROJECTION:
        raise IndexFailure("projection_limit")
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".projection-", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(content)
            stream.flush()
            if os.name == "posix":
                os.fchmod(stream.fileno(), 0o640)
            os.fsync(stream.fileno())
            stream.close()
            temporary.replace(path)
            sync_directory(path.parent)
        finally:
            temporary.unlink(missing_ok=True)


def sync_directory(directory):
    if os.name != "posix":
        return
    dir_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(dir_fd)
    finally:
        os.close(dir_fd)


def cleanup_abandoned(directory, *, build):
    """Remove only this service's abandoned temporary nodes while holding the index lock."""
    mode = 0o700 if build else 0o2710
    root = directory.lstat()
    if (not stat.S_ISDIR(root.st_mode) or root.st_uid != os.geteuid()
            or stat.S_IMODE(root.st_mode) != mode):
        raise IndexFailure("unsafe_work_directory")
    pattern = r"build-[a-z0-9_]{8}" if build else r"\.projection-[a-z0-9_]{8}"
    with os.scandir(directory) as scan:
        entries = list(islice(scan, MAX_CLEANUP_ENTRIES + 1))
    if len(entries) > MAX_CLEANUP_ENTRIES:
        raise IndexFailure("cleanup_limit")
    abandoned = []
    for entry in entries:
        if not re.fullmatch(pattern, entry.name):
            continue
        node = entry.stat(follow_symlinks=False)
        valid_kind = stat.S_ISDIR(node.st_mode) if build else stat.S_ISREG(node.st_mode) and node.st_nlink == 1
        valid_mode = stat.S_IMODE(node.st_mode) in ((0o700,) if build else (0o600, 0o640))
        if not valid_kind or not valid_mode or node.st_uid != os.geteuid():
            raise IndexFailure("unsafe_temporary_node")
        abandoned.append(Path(entry.path))
    for path in abandoned:
        if build:
            if not shutil.rmtree.avoids_symlink_attacks:
                raise IndexFailure("unsafe_work_directory")
            shutil.rmtree(path)
        else:
            path.unlink()


@contextlib.contextmanager
def exclusive_run(root):
    import fcntl

    with (root / "index.lock").open("ab") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise IndexFailure("overlap") from None
        yield


def run(pin_path, root, projection, stores, codegraph=CODEGRAPH, *, sync_status_path=None):
    def read_inputs():
        if sync_status_path is not None:
            return read_synced_pins(sync_status_path, pin_path)
        return read_pins(pin_path)

    issued, pins = read_inputs()
    with tempfile.TemporaryDirectory(dir=root, prefix="build-") as tmp:
        commands = Commands(Path(tmp))
        targets = build(commands, codegraph, stores, pins)
        if read_inputs() != (issued, pins):
            raise IndexFailure("pin_changed")
        atomic_publish(projection, {"schema": 1, "mode": "observe", "codegraph_version": VERSION,
                                    "issued_at": issued, "expires_at": issued + MAX_AGE, "targets": targets})


def read_projection(path, expected_commits, *, now=None):
    """Return the observation only if all host-provided pins and expiry match."""
    try:
        data = read_json(path, MAX_PROJECTION)
        now = time.time() if now is None else now
        if (
            data["schema"] != 1 or data["mode"] != "observe" or data["codegraph_version"] != VERSION
            or data["expires_at"] != data["issued_at"] + MAX_AGE
            or not data["issued_at"] <= now < data["expires_at"]
            or set(data["targets"]) != TARGETS.keys() or set(expected_commits) != TARGETS.keys()
        ):
            return None
        for target, (repo, branch, _) in TARGETS.items():
            pin = data["targets"][target]
            if (pin["repo"] != repo or pin["ref"] != f"refs/remotes/origin/{branch}"
                    or pin["commit"] != expected_commits[target] or not SHA.fullmatch(pin["commit"])):
                return None
        return data
    except (OSError, ValueError, KeyError, IndexFailure, TypeError):
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--pins", type=Path)
    mode.add_argument("--sync-anchors", type=Path)
    args = parser.parse_args()
    if os.name != "posix" or os.geteuid() == 0:
        print("unsupported_identity")
        return 1
    os.umask(0o077)
    stores = {repo: Path("/data/repos") / repo / ".git/objects" for repo, _, _ in TARGETS.values()}
    try:
        with exclusive_run(LOCK_ROOT):
            cleanup_abandoned(WORK_ROOT, build=True)
            cleanup_abandoned(PROJECTION.parent, build=False)
            if args.sync_anchors is not None:
                run(args.sync_anchors, WORK_ROOT, PROJECTION, stores, sync_status_path=sync_status_credential())
            else:
                run(args.pins, WORK_ROOT, PROJECTION, stores)
    except IndexFailure as exc:
        print(str(exc))
        return 1
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError):
        print("index_input_or_io_failure")
        return 1
    print("observation_published")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

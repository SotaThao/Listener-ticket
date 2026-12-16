"""Upload an actor-verified pair, then refresh only the managed GĐ1 issue body."""
import base64
from contextlib import contextmanager
from dataclasses import replace
import json
import os
from pathlib import Path, PurePosixPath
import secrets
import stat
import time

from . import bug_actor, editor_receipts as e
from .editor_live import NAMES, UID, _pinned, sandbox_argv
from .editor_supervisor import UserUnits
from .gd2_section import END, START, insert_section, split_section
from .github_issues import GitHubConflict, GitHubError, GitHubIssues, GitHubNotSent
from .issue_format import Issue
from .models import LABELS
from .published_evidence import checked_suffix, digest, prove_snapshot
from .scenario_drill import measure_list
from .scenario_enrichment import _opaque


def sandbox(cfg, number):
    e.need(cfg.publish and e.positive(number))
    return sandbox_argv(PurePosixPath(cfg.root), PurePosixPath(cfg.state_dir), "upload", number, False,
                        cfg.repo, cfg.repo_id, cfg.actor, {})


@contextmanager
def session(cfg, number, deadline):
    """Use the editor supervisor's transient unit, without a submit-capable intent or grant."""
    root, state = Path(cfg.root), Path(cfg.state_dir)
    e.need(os.getuid() == UID)
    for name in ("node", "node_modules", "browsers", "kit/editor.mjs", "kit/live.mjs", "kit/boundary.mjs"):
        _pinned(root / name)
    _pinned(state)
    e.need(stat.S_ISSOCK((state / "github.sock").lstat().st_mode))
    for name in ("qa.json", "writer.json"):
        item = (state / name).lstat()
        e.need(item.st_uid == UID and item.st_nlink == 1 and stat.S_ISREG(item.st_mode)
               and stat.S_IMODE(item.st_mode) == 0o600 and 0 < item.st_size <= 2**20)
    units = UserUnits()
    monitor = dict(unit="tg-editor-" + secrets.token_hex(16) + ".service", invocation=None)
    timeout = min(300, int(deadline - time.time()))
    e.need(timeout > 0)
    process = units.launch(monitor, sandbox(cfg, number), timeout)
    try:
        invocation = units.identify(monitor["unit"], process.call("identity"))
        monitor["invocation"] = invocation
        process.call("begin", invocation=invocation["id"])
        yield process
    finally:
        e.need(process.close())
        for _ in range(16):
            if units.gone(monitor):
                break
            time.sleep(.1)
        else:
            raise e.Hold()


def upload_pair(cfg, number, frames, deadline, *, check):
    with session(cfg, number, deadline) as process:
        target = dict(repo=cfg.repo, repo_id=cfg.repo_id, actor=cfg.actor, visibility="private",
                      issue=number, labels=[])
        opened = process.call("open", kind="upload", rehearsal=False, marker=START, restored=[],
                              deadline=deadline, **target)
        e.need(opened["opened"] is True and opened["body"] == opened["title"] == ""
               and all(opened[k] == v for k, v in target.items()))
        files = []
        for data in frames:
            e.need(check() is True and time.time() < deadline)
            request = secrets.token_hex(16)
            result = process.call("attach", request=request, ext="png", data=base64.b64encode(data).decode("ascii"))
            e.need(result["request"] == request)
            files.append([result["url"], result["digest"], result["size"]])
        finished = process.call("finish")["files"]
        e.need(finished == files)
        return finished


def _assets(row):
    result = json.loads(row["result"])
    e.need(result["verdict"] == row["verdict"] and row["before_sha"] != row["after_sha"])
    assets = []
    for i, (name, sha) in enumerate(zip(NAMES, (row["before_sha"], row["after_sha"])), 1):
        item = result["files"][name]
        e.need(item["sha256"] == sha and e.positive(item["size"]) and item["size"] <= 10 * 1024**2)
        assets.append(e.Asset(("runtime", result["job"], result["run"], i, name), "png", item["size"], sha))
    return assets


def _links(assets, files):
    e.need(type(files) is list and len(files) == 2)
    links = []
    for asset, (url, sha, size) in zip(assets, files):
        e.need(e.url_ok(url, asset) and url not in links and sha == asset.digest
               and e.positive(size) and size == asset.size)
        links.append(url)
    return links


def _section(plan, verdict, links):
    target, subject, control = (plan[k] for k in ("target_ref", "subject_ref", "control_ref"))
    e.need(all(_opaque(ref) for ref in (target, subject, control)))
    action = {"select_tab": "Chọn thẻ", "filter_local": "Áp dụng bộ lọc"}[plan["action"]]
    conclusion = {"OBSERVED": "vẫn hiển thị", "NOT_OBSERVED": "không còn hiển thị"}[verdict]
    before, after = links
    return (f"{START}\n## GĐ2 · Kiểm tra trên Webapp\n\n"
            f"1. Kiểm tra mục `{subject}` và mục đối chứng `{control}` trong danh sách.\n"
            f"2. {action} `{target}`.\n"
            f"3. Đối chiếu hai mục sau thao tác.\n\n"
            f"![Trước]({before})\n\n![Sau]({after})\n\n"
            f"**Kết luận** — Mục `{subject}` {conclusion} ({verdict}).\n{END}")


def _compose(body, section, evidence):
    """Replace in place, including when a human changed whitespace outside the markers."""
    _, previous, start = split_section(body)
    if previous is None:
        return insert_section(body, section, evidence), None
    checked_suffix(body, evidence)
    stop = start + len(previous)
    checked_suffix(body[stop:], evidence)
    return body[:start] + section + body[stop:], previous


def compose(body, plan, verdict, links, evidence=None):
    return _compose(body, _section(plan, verdict, links), evidence)[0]


def _managed(conn, row):
    """Bind the worker job to the completed creation, never adopt remote text as a snapshot."""
    root, = conn.execute("""SELECT f.* FROM followup_roots f JOIN rules_creation_intents i
        ON i.source_chat_id=f.chat_id AND i.anchor_message_id=f.source_message_id
        AND i.case_key=f.case_key AND i.group_key=f.group_key
        WHERE i.state='done' AND i.write_kind='create' AND i.repo=? AND i.topic_id=?
          AND f.issue_number=? LIMIT 2""", (row["repo"], row["topic_id"], row["issue_number"])).fetchall()
    snapshot = json.loads(root["context_state"])["managed_snapshot"]
    e.need(not json.loads(root["siblings"]) and not root["split_plan"] and snapshot["repo"] == row["repo"]
           and snapshot["issue_number"] == row["issue_number"] and snapshot["owned_labels"]
           and set(snapshot["owned_labels"]) <= LABELS)
    marker = f"<!-- tg:{root['chat_id']}:{root['source_message_id']} -->"
    proof = prove_snapshot(conn, root, snapshot)
    if proof is not None:
        proof.require_summary_for_write()
    return snapshot, marker, proof


class Publisher:
    def _authorize(self, check):
        e.need(check() is True and self.github.authenticated_comment_author() == self.cfg.actor
               and self.github.private_creation_destination_verified() is True and check() is True)

    def __init__(self, config, *, clock=time.time):
        self.cfg = config.gd2
        self.clock = clock
        self.github = GitHubIssues(self.cfg.repo, config.gh_token)

    def upload(self, conn, row, ticket, exchange, policy, *, check):
        _managed(conn, row)
        plan, result = json.loads(row["plan"]), json.loads(row["result"])
        e.need(row["uploads"] is None and ticket["run"] == result["run"] and ticket["job"] == result["job"]
               and ticket["action"] == {k: plan[k] for k in ("action", "target_ref", "subject_ref", "control_ref")})
        # gd2store owns the private vault. Never read a filesystem path supplied by a job.
        stored = exchange("gd2store", bug_actor.upload_read(policy, ticket, self.clock()))
        e.need(measure_list(dict(role="owner", action=plan["action"]), stored["sample"]) == row["verdict"])
        assets = _assets(row)
        frames = [base64.b64decode(stored["frames"][name], validate=True) for name in NAMES]
        for name, asset, data in zip(NAMES, assets, frames):
            meta = stored["files"][name]
            e.need(meta["sha256"] == asset.digest and meta["size"] == asset.size)
            e.verify_bytes(asset, data)
        self._authorize(check)
        files = upload_pair(self.cfg, row["issue_number"], frames, min(int(self.clock()) + 300, policy["end"]), check=check)
        _links(assets, files)
        return dict(repo_id=self.cfg.repo_id, actor=self.cfg.actor, files=files)

    def edit(self, conn, row, store, *, check):
        number = row["issue_number"]
        uploads = json.loads(row["uploads"])
        e.need(uploads["repo_id"] == self.cfg.repo_id and uploads["actor"] == self.cfg.actor)
        links = _links(_assets(row), uploads["files"])
        snapshot, marker, proof = _managed(conn, row)
        current, _ = self.github._issue_request(number)
        body = current["body"]
        expected = digest(body)
        labels = {x["name"] if isinstance(x, dict) else x for x in current["labels"]}
        owned = tuple(snapshot["owned_labels"])
        if (current.get("state") != "open" or "pull_request" in current or current["title"] != snapshot["title"]
                or labels & LABELS != set(owned) or body.partition("\n")[0] != marker or body.count(marker) != 1):
            raise GitHubConflict("GĐ1 issue identity changed")
        section = _section(json.loads(row["plan"]), row["verdict"], links)
        updated, previous = _compose(body, section, proof.evidence_block if proof else None)
        section_sha = digest(section)
        if row["edit_sha"] is not None:
            # A lost PATCH response is read-only reconciliation, never a second blind mutation.
            if expected != row["edit_sha"] or updated != body:
                raise GitHubError("GĐ2 refresh not confirmed")
            return expected, section_sha
        if row["published_sha"] is not None:
            # Older rows have only a full-body receipt. Never adopt an unverified section.
            if previous is None:
                raise GitHubConflict("GĐ2 published section missing")
            if row["section_sha"] is None:
                if expected != row["published_sha"]:
                    raise GitHubConflict("GĐ2 legacy publication changed")
            elif digest(previous) != row["section_sha"]:
                raise GitHubConflict("GĐ2 published section changed")
            if proof is not None:
                proof = replace(proof, body_sha=expected)
                proof.verify_body(body)
        elif expected != snapshot["body_sha"] or previous is not None:
            raise GitHubConflict("GĐ1 managed body changed")
        if updated == body:
            return expected, section_sha
        desired = digest(updated)
        self._authorize(check)
        store.reserve_edit(row, desired)
        e.need(check() is True)
        try:
            verified = self.github.refresh_issue(number, expected, current["title"], marker,
                Issue(current["title"], updated, owned), expected_labels=owned, expected_evidence=proof, body_only=True)
        except (GitHubConflict, GitHubNotSent):
            store.clear_edit(row, desired)  # Proven not written. Retry only with a fresh snapshot check.
            raise
        if type(verified) is not int or verified != number:
            raise GitHubError("GĐ2 refresh not verified")
        return desired, section_sha

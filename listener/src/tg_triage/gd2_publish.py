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

from . import gd2_session, editor_receipts as e
from .editor_live import NAMES, UID, _pinned, sandbox_argv
from .editor_supervisor import UserUnits
from .gd2_section import END, START, insert_section, split_section
from .gd2_toolbox import text_granted
from .github_issues import GitHubConflict, GitHubError, GitHubNotSent
from .issue_format import Issue
from .models import LABELS
from .published_evidence import checked_suffix, digest, prove_snapshot
from .scenario_drill import measure_list
from .scenario_enrichment import _opaque


def sandbox(cfg, number):
    e.need(cfg.publish and e.positive(number))
    return sandbox_argv(PurePosixPath(cfg.root), PurePosixPath(cfg.state_dir), "gd2", number, False,
                        cfg.repo, cfg.repo_id, cfg.actor, {})


@contextmanager
def session(cfg, number, deadline):
    """Use the editor supervisor's transient unit, with a single issue bound to both browsers."""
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


def _open(process, cfg, number, mode, marker, deadline, files=(), *, text_intent=None, observation_intent=None):
    extra = {}
    if observation_intent is not None:
        e.need(observation_intent in ("task", "feedback") and text_intent is None
               and ((mode == "attach" and not files) or (mode in ("save", "read") and len(files) == 2)))
        extra["observation_intent"] = observation_intent
    if text_intent is not None:
        e.need(text_granted(cfg) and text_intent in ("bug", "task", "feedback") and mode in ("read", "save") and not files)
        extra["text_intent"] = text_intent
    current = process.call("open", kind="gd2", mode=mode, repo=cfg.repo, repo_id=cfg.repo_id, actor=cfg.actor,
                           issue=number, visibility="private", rehearsal=False, marker=marker, labels=[],
                           deadline=deadline, files=list(files), **extra)["current"]
    e.need(current["number"] == number and current["state"] == "open" and "pull_request" not in current
           and current["node"].startswith("I_") and digest(current["body"]) == current["version"]
           and type(current["labels"]) is list and current["title"])
    return current


def _match(current, title, labels, marker, sha):
    body = current["body"]
    if (current["title"] != title or set(current["labels"]) & LABELS != set(labels)
            or body.partition("\n")[0] != marker or body.count(marker) != 1 or current["version"] != sha):
        raise GitHubConflict("managed issue changed")


class BrowserIssues:
    """Separate SotaThao sessions. No GĐ1 token or direct HTTP client."""
    def __init__(self, cfg):
        self.cfg = cfg

    def read(self, number, deadline, files, *, text_intent=None, observation_intent=None):
        if text_intent is not None:
            e.need(text_granted(self.cfg))
        with session(self.cfg, number, deadline) as process:
            return _open(process, self.cfg, number, "read", START, deadline, files, text_intent=text_intent,
                         observation_intent=observation_intent)

    def save(self, number, prior, marker, issue, proof, deadline, files, check, *, text_intent=None, observation_intent=None):
        if text_intent is not None:
            e.need(text_granted(self.cfg) and check() is True)
        with session(self.cfg, number, deadline) as process:
            current = _open(process, self.cfg, number, "save", marker, deadline, files, text_intent=text_intent,
                         observation_intent=observation_intent)
            _match(current, issue.title, issue.labels, marker, digest(prior["body"]))
            if current != prior:
                raise GitHubConflict("issue changed before Edit")
            if proof is not None:
                proof.verify_body(current["body"])
            sha = digest(issue.body)
            e.need(process.call("fill", title="", body=issue.body)["digest"] == sha)
            if check() is not True or time.time() >= deadline or (text_intent and not text_granted(self.cfg)):
                raise GitHubNotSent("stale before Save")
            # After press every failure is ambiguous. Only a fresh QA read may settle it.
            result = process.call("press")
            e.need(result["current"] == dict(current, body=issue.body, version=sha))
            return number


def upload_pair(cfg, number, frames, deadline, *, check, marker, preflight, checkpoint, observation_intent=None):
    with session(cfg, number, deadline) as process:
        current = _open(process, cfg, number, "attach", marker, deadline, observation_intent=observation_intent)
        preflight(current)
        files = []
        # Unchanged screens have two capture receipts but need only one physical attachment.
        e.need(len(frames) == 2)
        reuse = frames[0] == frames[1]
        for data in frames[:1] if reuse else frames:
            e.need(check() is True and time.time() < deadline)
            request = secrets.token_hex(16)
            checkpoint(files, request)
            result = process.call("attach", request=request, ext="png", data=base64.b64encode(data).decode("ascii"))
            e.need(result["request"] == request)
            files.append([result["url"], result["digest"], result["size"]])
            if reuse:
                files.append(files[0].copy())
            checkpoint(files, None)
        finished = process.call("finish", **({"reuse": True} if reuse else {}))["files"]
        e.need(finished == files)
        return finished


def _assets(row):
    result = json.loads(row["result"])
    if any("format" in f for f in result["files"].values()):
        from .bug_vault import MAX_PNG, viewport_pair
        e.need(viewport_pair(result["files"]) and all(f["size"] <= MAX_PNG for f in result["files"].values()))
    else:
        e.need(row["before_sha"] != row["after_sha"])
    if "observation" in result:
        e.need("verdict" not in result and row["verdict"] is None and result["observation"] in ("visible", "hidden"))
    else:
        e.need(result["verdict"] == row["verdict"] and row["verdict"] in ("OBSERVED", "NOT_OBSERVED"))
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
        e.need(e.url_ok(url, asset) and (url not in links or files[0] == files[1]) and sha == asset.digest
               and e.positive(size) and size == asset.size)
        links.append(url)
    return links


def _section(plan, verdict, links):
    if plan["action"] == "scenario":
        action = plan["scenario"]
        e.need(verdict in ("OBSERVED", "NOT_OBSERVED"))
        from .gd2_runbook import description
        visible = (verdict == "OBSERVED") == (action["check"]["state"] != "absent")
        rows = [START, "## GĐ2 · Kiểm tra trên Webapp", ""] + description(plan, visible)
        before, after = links
        return "\n".join(rows + ["", f"![Trước]({before})", "", f"![Sau]({after})", "",
                                  f"**Đối chiếu hiện tượng báo lỗi** — {verdict}.", END])
    target, subject, control = (plan[k] for k in ("target_ref", "subject_ref", "control_ref"))
    e.need(all(_opaque(ref) for ref in (target, subject, control)))
    action = {"select_tab": "Chọn thẻ", "filter_local": "Áp dụng bộ lọc"}[plan["action"]]
    conclusion = {"OBSERVED": "vẫn hiển thị", "NOT_OBSERVED": "không còn hiển thị"}[verdict]
    before, after = links
    source = ""
    if plan.get("method") == "ui_read":
        from .gd2_assessment import _plain
        source = (f"Nguồn — {plan['source_path']} · dòng {plan['source_line']} · Git {plan['source_sha']}\n"
                  f"Cần làm rõ — {_plain(plan['findings']['gap'])}\n\n")
    return (f"{START}\n## GĐ2 · Kiểm tra trên Webapp\n\n{source}"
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
    binding = json.loads(row["intake"] or "{}") if "intake" in row.keys() else {}
    if binding.get("toolbox"):
        from .gd2_intake import root_for
        root = root_for(conn, row["repo"], row["issue_number"], row["topic_id"], binding["ops"])
        e.need(binding["intent"] == root["type"])
    else:
        root, = conn.execute("""SELECT f.* FROM followup_roots f JOIN rules_creation_intents i
            ON i.source_chat_id=f.chat_id AND i.anchor_message_id=f.source_message_id
            AND i.case_key=f.case_key AND i.group_key=f.group_key
            WHERE i.state='done' AND i.write_kind='create' AND i.repo=? AND i.topic_id=?
              AND f.issue_number=? LIMIT 2""", (row["repo"], row["topic_id"], row["issue_number"])).fetchall()
    return managed_snapshot(conn, root, row["repo"], row["issue_number"])


def managed_snapshot(conn, root, repo, number):
    snapshot = json.loads(root["context_state"])["managed_snapshot"]
    # GĐ1 stores lowercase repository slugs. Keep canonical casing in the browser URL.
    e.need(not json.loads(root["siblings"]) and not root["split_plan"]
           and snapshot["repo"].isascii() and repo.isascii()
           and snapshot["repo"].lower() == repo.lower()
           and snapshot["issue_number"] == number and snapshot["owned_labels"]
           and set(snapshot["owned_labels"]) <= LABELS)
    marker = f"<!-- tg:{root['chat_id']}:{root['source_message_id']} -->"
    proof = prove_snapshot(conn, root, snapshot)
    if proof is not None:
        proof.require_summary_for_write()
    return snapshot, marker, proof


class UploadUncertain(Exception):
    """Do not replay an attachment when its outcome is unknown."""


class Publisher:
    def __init__(self, config, *, clock=time.time):
        self.cfg = config.gd2
        state = getattr(config, "main_project", None)
        self.ledger = state["ledger"] if state else self.cfg.repo
        self.clock = clock
        self.github = BrowserIssues(self.cfg)

    def upload(self, conn, row, ticket, exchange, policy, *, check, store):
        snapshot, marker, proof = _managed(conn, row)
        plan, result = json.loads(row["plan"]), json.loads(row["result"])
        action = plan.get("scenario") or {k: plan[k] for k in ("action", "target_ref", "subject_ref", "control_ref")}
        e.need(ticket["run"] == result["run"] and ticket["job"] == result["job"] and ticket["action"] == action)
        pending = row["uploads"]
        if pending is not None:
            receipt = json.loads(pending)
            if receipt.get("pending") or len(receipt["files"]) != 2:
                raise UploadUncertain("reconcile interrupted attachment")
            _links(_assets(row), receipt["files"])
            return receipt
        # gd2store owns the private vault. Never read a filesystem path supplied by a job.
        stored = exchange("gd2store", gd2_session.upload_read(policy, ticket, self.clock()))
        measured = (gd2_session.measure(action, stored["sample"]) if plan["action"] == "scenario"
                    else measure_list(dict(role="owner", action=plan["action"]), stored["sample"]))
        extra = {}
        intent = json.loads(row["intake"] or "{}").get("intent", "bug")
        if intent == "bug":
            e.need(gd2_session.bug_verdict(action, measured) == row["verdict"])
        else:
            e.need(intent in ("task", "feedback") and "verdict" not in result
                   and measured == {"visible": "OBSERVED", "hidden": "NOT_OBSERVED"}[result["observation"]])
            extra["observation_intent"] = intent
        assets = _assets(row)
        frames = [base64.b64decode(stored["frames"][name], validate=True) for name in NAMES]
        for name, asset, data in zip(NAMES, assets, frames):
            meta = stored["files"][name]
            e.need(meta["sha256"] == asset.digest and meta["size"] == asset.size
                   and meta.get("format") == result["files"][name].get("format"))
            e.verify_bytes(asset, data)

        def preflight(current):
            body = current["body"]
            _, old, _ = split_section(body)
            if row["published_sha"] is None:
                e.need(old is None)
                expected = snapshot["body_sha"]
            else:
                e.need(old is not None)
                expected = row["published_sha"]
                if row["section_sha"] is not None:
                    e.need(digest(old) == row["section_sha"])
                    expected = digest(body)
            _match(current, snapshot["title"], snapshot["owned_labels"], marker, expected)
            if proof is not None:
                replace(proof, body_sha=expected).verify_body(body)

        def checkpoint(files, request):
            nonlocal pending
            record = dict(repo_id=self.cfg.repo_id, actor=self.cfg.actor, files=files, pending=request)
            raw = json.dumps(record, sort_keys=True)
            store.checkpoint_upload(row, pending, raw)
            pending = raw

        e.need(check() is True)
        files = upload_pair(self.cfg, row["issue_number"], frames, min(int(self.clock()) + 300, policy["end"]),
                            check=check, marker=marker, preflight=preflight, checkpoint=checkpoint, **extra)
        _links(assets, files)
        return dict(repo_id=self.cfg.repo_id, actor=self.cfg.actor, files=files)

    def edit(self, conn, row, store, *, check, end):
        number = row["issue_number"]
        binding = json.loads(row["intake"] or "{}") if "intake" in row.keys() else {}
        extra = {}
        if binding.get("toolbox") and row["state"] == "planned":
            from .gd2_assessment import render
            from .scenario_plans import _digest
            plan = json.loads(row["plan"])
            result = json.loads(row["result"])
            e.need(text_granted(self.cfg) and self.ledger == row["repo"] and row["state"] == "planned"
                   and binding["repo_id"] == self.cfg.repo_id and binding["actor"] == self.cfg.actor
                   and binding["invocation"]["tool"] == "code_repro"
                   and binding["invocation"]["case_ref"] == binding["case_ref"]
                   and plan["binding_digest"] == binding["binding_digest"]
                   and result["state"] == "completed" and "verdict" not in result
                   and result["intent"] == binding["intent"] and result["template"] == plan["template"]
                   and result["evidence_refs"] == [plan["proof_ref"]]
                   and plan["source_sha"] == binding["invocation"]["source_pins"][plan["target"]]
                   and plan["knowledge_sha"] == binding["invocation"]["knowledge_sha"]
                   and all(row[k] is None for k in ("verdict", "uploads", "before_sha", "after_sha")))
            section = render(plan, binding["intent"])
            e.need(_digest(plan) == result["assessment_ref"] and digest(section) == result["section_sha"])
            files = []
            extra["text_intent"] = binding["intent"]
            e.need(check() is True)
        else:
            uploads = json.loads(row["uploads"])
            e.need(uploads["repo_id"] == self.cfg.repo_id and uploads["actor"] == self.cfg.actor)
            files = uploads["files"]
            links = _links(_assets(row), files)
            if binding.get("toolbox") and binding["intent"] in ("task", "feedback"):
                from .gd2_assessment import render
                e.need(row["state"] == "uploaded" and row["verdict"] is None and check() is True)
                extra["observation_intent"] = binding["intent"]
                section = render(json.loads(row["plan"]), binding["intent"],
                                 observation=json.loads(row["result"])["observation"], links=links)
            else:
                section = _section(json.loads(row["plan"]), row["verdict"], links)
        snapshot, marker, proof = _managed(conn, row)
        current = self.github.read(number, min(int(self.clock()) + 300, end), files, **extra)
        dynamic = binding.get("invocation", {}).get("view") or {}
        verify_read = extra or dynamic.get("action") == "scenario"
        if verify_read:
            e.need(current["number"] == number and current["node"].startswith("I_")
                   and digest(current["body"]) == current["version"])
        body = current["body"]
        expected = digest(body)
        labels = {x["name"] if isinstance(x, dict) else x for x in current["labels"]}
        owned = tuple(snapshot["owned_labels"])
        if (current.get("state") != "open" or "pull_request" in current or current["title"] != snapshot["title"]
                or labels & LABELS != set(owned) or body.partition("\n")[0] != marker or body.count(marker) != 1):
            raise GitHubConflict("GĐ1 issue identity changed")
        updated, previous = _compose(body, section, proof.evidence_block if proof else None)
        section_sha = digest(section)
        if row["edit_sha"] is not None:
            # A lost Save response is read-only reconciliation, never a second blind mutation.
            if expected != row["edit_sha"] or updated != body:
                raise GitHubError("GĐ2 refresh not confirmed")
            return expected, section_sha
        if "text_intent" in extra and previous and "![" in previous:
            raise GitHubConflict("GĐ2 observation requires a new verified pair")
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
        e.need(check() is True)
        store.reserve_edit(row, desired)
        e.need(check() is True)
        try:
            verified = self.github.save(number, current, marker, Issue(current["title"], updated, owned), proof,
                                        min(int(self.clock()) + 300, end), files, check, **extra)
        except (GitHubConflict, GitHubNotSent):
            store.clear_edit(row, desired)  # Proven not written. Retry only with a fresh snapshot check.
            raise
        if type(verified) is not int or verified != number:
            raise GitHubError("GĐ2 refresh not verified")
        if verify_read:
            # Independent read in a fresh browser unit after the writer and its QA page exited.
            e.need("text_intent" not in extra or text_granted(self.cfg))
            after = self.github.read(number, min(int(self.clock()) + 300, end), files, **extra)
            e.need(after == dict(current, body=updated, version=desired))
        return desired, section_sha

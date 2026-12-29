"""A single Nexora pass. Only this account owns the journal and can publish authority."""
import json
import re
import secrets
import sqlite3
import subprocess
import time

from . import delivery_files as files, delivery_gate as gate, nexora_git as git, nexora_proof as proof
from . import delivery_people
from .delivery_flow import SHA256, PLACEHOLDER, check_text, needs_description
from .delivery_github import GitHubError
from .delivery_profiles import NEXORA, TARGETS
from .delivery_worker import RETRY_CODES, _COMMAND_KEYS, _timestamp, issue_digest, narrowing, Worker as Microbig
from .nexora_flow import MERGES, cell_actions, next_step, positive, validate_command
from .nexora_intake import (P, PROFILE, WEB, ENTRY_KEYS, REPORT_KEYS, ROUTE_KEYS, checked,
                            read_profile, require, Hold)
from .nexora_store import Store

ERRORS = (GitHubError, OSError, ValueError, TypeError, KeyError, AttributeError, IndexError,
          subprocess.SubprocessError, gate.LockBusy, sqlite3.IntegrityError, RecursionError)
UNKNOWN = "Chưa rõ kết quả ghi, cần đối soát"
REVOKED = "Quyền đã hết hiệu lực"
STALE = "Thiếu dữ liệu nguồn mới"
CHANGED = "Dữ liệu đã đổi, cần duyệt lại"
UNAPPROVED = "Nhóm đã gộp khi chưa duyệt, cần bạn xác nhận"
# Repeating these cannot do harm: Git objects are addressed by content, closing a closed issue does nothing.
REPEATABLE = ("create_tree", "create_commit", "close_issue")
AGENT_WAIT = 2 * 3600  # the Agent runs one heavy job at a time, a check may stand behind a repair


class Stuck(Hold):
    """Nothing will change by waiting; the Owner can have it tried again."""


def reason(error):
    if isinstance(error, GitHubError):
        return "Chưa đọc được GitHub"
    if isinstance(error, subprocess.SubprocessError):
        return "Không áp được bản vá"
    return str(error) if isinstance(error, Hold) else "Thiếu dữ kiện bàn giao"


def run(paths, github, *, gates, clock=time.time, monotonic=time.monotonic, profile_path=PROFILE):
    require(paths.root.resolve() != files.ROOT.resolve())
    site = read_profile(profile_path)
    lock = paths.db / "worker.lock"
    lock.touch(mode=0o600, exist_ok=True)
    with gate.file_lock(lock):
        worker = Worker(paths, github, gates, clock, monotonic, profile_path, site)
        try:
            worker.tick()
        finally:
            worker.s.close()


class Worker:
    def __init__(self, paths, github, gates, clock, monotonic, profile_path, site):
        self.paths, self.github, self.gates = paths, github, gates
        self.clock, self.monotonic, self.profile_path = clock, monotonic, profile_path
        self.site = site
        self.s = Store(paths.db / "delivery.sqlite3", clock=clock)
        self.store_id = self.s.policy()["store_id"]
        self.actions, self.pending, self.outgoing, self.tips, self.steps = {}, {}, [], {}, {}
        self.frame = files.frames()["completion"]

    def now(self):
        return int(self.clock())

    def tip(self, repo, target):
        """One reading of a branch serves the whole pass; every write reads it again itself."""
        if (repo, target) not in self.tips:
            self.tips[repo, target] = git.ref(self.github[repo], target)
        return self.tips[repo, target]

    def route(self):
        route = files.read_json(self.paths.inbox / "route.json", 4096, keys=ROUTE_KEYS)
        require(route["project_id"] == NEXORA and route["live"] is True
                and route["groups"] == self.site["groups"] and route["ops_group"] == self.site["ops_group"]
                and re.fullmatch("[0-9a-f]{32}", route["generation"])
                and type(route["agent_floor"]) is int and route["agent_floor"] >= 0
                and type(route["at"]) is int and 0 <= self.clock() - route["at"] <= 180, STALE)
        return route

    def entry(self, n, *, refresh=False):
        route, policy = self.route(), self.s.policy()
        active = self.s.one("SELECT * FROM activations WHERE disabled_at IS NULL")
        require(active and active["generation"] == route["generation"] and n > max(active["floor"], route["agent_floor"])
                and policy["route"] == files.digest(self.site), STALE)
        item = files.read_json(self.paths.inbox / f"issue-{n}.json", keys=ENTRY_KEYS)
        src = item["source"]
        require(item["project_id"] == NEXORA and item["number"] == n and item["generation"] == route["generation"]
                and item["at"] == route["at"] and positive(item["issue_id"]) and SHA256.fullmatch(item["ticket_digest"])
                and set(item["report"]) == set(REPORT_KEYS) and SHA256.fullmatch(item["report"]["revision"])
                and item["followups_open"] == 0 and src["chat_id"] in route["groups"] and positive(src["message_id"])
                and all(_timestamp(active["enabled_at"]) < _timestamp(t) <= self.clock()
                        for t in (item["gd1_created_at"], src["received_at"])), STALE)
        old = self.s.ticket(n)
        if old:
            require(old["activation_id"] == active["id"] and old["issue_id"] == item["issue_id"]
                    and (refresh or old["ticket_digest"] == item["ticket_digest"] or self.s.links(n))
                    and old["chat_id"] == src["chat_id"] and old["message_id"] == src["message_id"], CHANGED)
        return item

    def issue(self, item, cancel=False):
        hub, n, src = self.github["be"], item["number"], item["source"]
        git.repository(hub, P.repository("be"))
        issue = hub.get(f"/issues/{n}")
        if self.s.links(n):
            # The approved work is on GitHub. The team may now edit, label or close the issue as it likes.
            require(issue["number"] == n and issue["id"] == item["issue_id"], CHANGED)
            return issue, None
        labels = {l["name"].casefold() for l in issue["labels"]}  # the repository has its own "Bug"
        marker = f"<!-- tg:{src['chat_id']}:{src['message_id']} -->"
        active = self.s.one("SELECT enabled_at FROM activations WHERE disabled_at IS NULL")
        require(issue["number"] == n and issue["id"] == item["issue_id"] and "pull_request" not in issue
                and issue["html_url"] == f"{WEB}/issues/{n}" and issue["user"]["id"] == self.site["actor"]
                and _timestamp(active["enabled_at"]) < _timestamp(issue["created_at"]) <= self.clock()
                and issue_digest(issue) == item["ticket_digest"] and issue["body"].count("<!-- tg:") == 1
                and marker in issue["body"] and {"source:telegram", "triage"} <= labels and "needs-human" not in labels
                and len(labels & {"bug", "task", "feedback", "feature"}) == 1
                and (issue["state"] == "open" or cancel and issue["state"] == "closed"), CHANGED)
        return issue, "bugfix" if "bug" in labels else "feature"

    def state(self):
        p = self.s.policy()
        state = {k:p[k] for k in gate._STATE_KEYS if k != "schema"}
        for k in ("enabled", *gate.SWITCHES):
            state[k] = bool(p[k])
        return dict(schema=1, **state)

    def effective(self):
        return gate.effective(self.state(), gate.read_ledger(self.paths))

    def void(self, n):
        self.s.run("UPDATE approvals SET status='void' WHERE ticket=? AND status='active'", n)
        self.s.run("UPDATE live_checks SET status='void' WHERE ticket=? AND status!='void'", n)
        self.s.run("DELETE FROM releases WHERE ticket=?", n)
        (self.paths.view / "releases" / f"{n}.json").unlink(missing_ok=True)
        (self.paths.fixes / f"execute-{n}.json").unlink(missing_ok=True)
        self.s.update_ticket(n)
        for row in self.s.links(n):
            if row["state"] in ("external_wait", "merging", "merge_wait"):
                self.s.cell(row, state="approval_void", can_merge=0)

    def sync(self):
        cfg = self.gates()
        previous = self.s.policy()["gates"]
        with gate.lock(self.paths), self.s.tx():
            files.write_json(self.paths.state, self.state())
            for ticket in self.s.tickets():
                n = ticket["number"]
                grant = self.s.approval(n, "execute")
                if grant and (gate.check(self.paths, json.loads(grant["vector"])) or n not in cfg["allowed_issues"]
                              or self.s.policy()["route"] != files.digest(self.site)):
                    self.void(n)
                if previous:
                    before = json.loads(previous)
                    for row in self.s.links(n):
                        if row["state"] == "merging" and not (cfg["github_write"] and cfg["merge_" + row["target"]]):
                            self.s.void_approvals(n, "merge", row["number"])
                            self.s.cell(row, state="approval_void")
                    if (before["github_write"] and not cfg["github_write"] and grant
                            and len(self.s.links(n)) < len(TARGETS) * len(json.loads(ticket["report"])["scope"])):
                        self.void(n)
            self.s.run("UPDATE policy SET gates=?", json.dumps(cfg))
            self.s.run("DELETE FROM deploy_slot WHERE pr NOT IN (SELECT number FROM prs WHERE state IN "
                       "('merging','merged','merge_unknown','deploy_wait','deploy_unverified'))")

    def tick(self):
        self.s.run("UPDATE operations SET status='unknown' WHERE status='reserved'")
        # A crash can separate the committed result from its receipt for Admin.
        # An interrupted PR creation is no longer in flight. Cancel checks the branch itself.
        for op in self.s.all("SELECT claim,status,finished_at FROM operations WHERE finished_at IS NOT NULL "
                             "OR (kind='create_pr' AND status='unknown')"):
            path = self.paths.claims / f"{op['claim']}.result.json"
            if not path.exists():
                files.write_json(path, dict(schema=1, status=op["status"], at=int(_timestamp(op["finished_at"]) or self.now())))
        self.sync()
        self.commands()
        self.sync()
        policy = self.effective()
        if policy["enabled"] and not policy["stopped"]:
            for n in self.gates()["allowed_issues"]:
                if not positive(n) or (self.s.ticket(n) or {}).get("state") in ("replied", "reply_unknown", "cancelled"):
                    continue
                try:
                    self.advance(n)
                except (git.Waiting, delivery_people.Pending):
                    pass
                except ERRORS as error:
                    if self.s.ticket(n):
                        self.actions[n] = ["recheck"] if isinstance(error, Stuck) else []
                        state = next((p["state"] for p in self.s.links(n) if p["state"] in
                                      ("deploy_wait", "deploy_unverified", "merge_unknown")), "hold")
                        self.s.move(n, state, reason=reason(error))
                        self.settle_reply(n, None)
                        (self.paths.view / "releases" / f"{n}.json").unlink(missing_ok=True)
        self.views()
        for permit in self.outgoing:
            files.write_json(self.paths.outbox / (permit["id"] + ".json"), permit, exclusive=True)

    def commands(self):
        for name in files.names(self.paths.commands):
            key = name[:-5]
            if not SHA256.fullmatch(key) or self.s.one("SELECT 1 FROM commands WHERE command_id=?", key):
                continue
            validated = None
            try:
                c = files.read_json(self.paths.commands / name, 16384, keys=_COMMAND_KEYS)
                a, n, payload = c["action"], c["ticket"], c["payload"]
                require(validate_command(P, a, n, payload) and c["command_id"] == key
                        and isinstance(c["actor"], str) and len(c["actor"]) <= 64 and type(c["revision"]) is int
                        and type(c["at"]) is int)
                snapshot = c["ledger"]
                require(gate.valid_vector(snapshot) and set(snapshot["tickets"]) == ({str(n)} if n else set())
                        and all(type(snapshot[k]) is int for k in gate.COUNTERS)
                        and (not n or type(snapshot["tickets"][str(n)]["reply"]) is int), REVOKED)
                validated = c
                if not narrowing(a, payload):
                    require(c["store"] == self.store_id and 0 <= self.clock()-c["at"] <= 900
                            and c["revision"] == (self.s.ticket(n) if n else self.s.policy())["revision"], CHANGED)
                    ledger = gate.read_ledger(self.paths)
                    require(ledger and not gate.markers(self.paths) and all(c["ledger"][k] == ledger[k]
                            for k in ("ledger_id", "stop", "disable", "auto_send_off")), REVOKED)
                with self.s.tx():
                    self.command(c)
                    self.record(c)
            except delivery_people.Pending:
                # Keep the unconsumed command, including its original 900 second deadline.
                continue
            except ERRORS as error:
                if validated is None:  # Never attribute malformed input to the actor it claims.
                    self.s.insert("commands", command_id=key, action="rejected", actor="worker", status="rejected",
                                  code=reason(error), at=self.s.now())
                else:
                    with self.s.tx():
                        self.record(validated, reason(error))

    def record(self, c, code=None):
        self.s.insert("commands", command_id=c["command_id"], action=c["action"], ticket=c["ticket"],
                      actor=c["actor"], status="rejected" if code else "accepted", code=code, at=self.s.now())
        self.s.audit(c["actor"], c["action"], ticket=c["ticket"], detail=dict(result=code) if code else None)

    def command(self, c):
        a, n, p, ledger = c["action"], c["ticket"], c["payload"], c["ledger"]
        if a == "set_policy":
            if p["key"] == "enabled":
                if not p["value"]:
                    self.s.run("UPDATE activations SET disabled_at=? WHERE disabled_at IS NULL", self.s.now())
                    self.s.set_policy(enabled=0, auto_send=0)
                    return
                require(not self.effective()["enabled"])
                route = self.route()
                hub = self.github["be"]
                git.repository(hub, P.repository("be"))
                latest = hub.get("/issues?state=all&sort=created&direction=desc&per_page=1")
                require(isinstance(latest, list) and len(latest) <= 1)
                floor = latest[0]["number"] if latest else 0
                require(type(floor) is int and floor >= 0)
                self.s.run("UPDATE activations SET disabled_at=? WHERE disabled_at IS NULL", self.s.now())
                self.s.insert("activations", generation=route["generation"], floor=max(floor, route["agent_floor"]),
                              enabled_at=self.s.now())
                self.s.set_policy(enabled=1, ledger_id=ledger["ledger_id"], enabled_disable=ledger["disable"],
                                  generation=route["generation"], route=files.digest(self.site), auto_send=0)
            else:
                require(self.effective()["enabled"])
                self.s.set_policy(auto_send=int(p["value"]), auto_send_off=ledger["auto_send_off"])
            return
        if a == "emergency_stop":
            self.s.set_policy(auto_send=0)
            return
        if a == "resume":
            self.s.set_policy(resumed_stop=ledger["stop"])
            return
        if a == "stop_ticket":
            self.void(n)
            self.s.update_ticket(n, paused=1)
            return
        ticket = self.s.ticket(n)
        vector = gate.vector(ledger, [n])
        require(n in self.gates()["allowed_issues"] and not gate.check(self.paths, vector)
                and str(n) in ledger["tickets"], REVOKED)
        if a == "resume_ticket":
            self.s.update_ticket(n, paused=0)
            return
        require(not ticket["paused"])
        if a == "execute":
            report = json.loads(ticket["report"])
            require(not self.s.approval(n, "execute") and p["report_revision"] == ticket["report_revision"]
                    and report["state"] in ("awaiting-approval", "executing", "review-ready")
                    and report["scope"], CHANGED)
            self.issue(self.entry(n))
            self.grant(c, "execute", p["report_revision"], vector)
            self.s.update_ticket(n)
        elif a in MERGES:
            row, = [r for r in self.s.links(n) if (r["repo"], r["target"]) == (p["repo"], p["target"])]
            require(self.s.approval(n, "execute") and row["github_number"] == p["pr"]
                    and row["head_sha"] == p["head_sha"], CHANGED)
            if a == "merge":
                require(delivery_people.can_merge(self.paths, c, row["target"]), REVOKED)
                require(row["state"] == "merge_wait" and row["can_merge"]
                        and all(row[k] == p[k] for k in ("base_sha", "tree_sha")), CHANGED)
            else:
                require(row["state"] == "merge_wait" or row["reason"] == UNAPPROVED, CHANGED)
            self.pending[n] = c
        elif a == "confirm_live":
            # The Agent cannot see everything. The Owner looked at this very release and says that it is fixed.
            check = self.s.one("SELECT * FROM live_checks WHERE ticket=? AND env=? AND release_id=? AND status IN "
                               "('still','unsure','failed') ORDER BY rowid DESC", n, p["env"], p["release_id"])
            require(check, CHANGED)
            self.s.run("UPDATE live_checks SET status='fixed',note=?,at=? WHERE request_id=?",
                       "Chủ dự án đã tự kiểm và xác nhận hết lỗi", self.now(), check["request_id"])
            self.s.update_ticket(n)
        elif a == "recheck":
            self.s.run("UPDATE live_checks SET status='void' WHERE ticket=? AND status IN ('still','unsure','failed')", n)
            # Whatever did reach GitHub is found by the reads that come before every write.
            self.s.run("UPDATE operations SET result='\"retry\"' WHERE ticket=? AND status IN ('not_sent','unknown')", n)
            (self.paths.fixes / f"check-{n}.json").unlink(missing_ok=True)
            self.s.update_ticket(n, verify_id=None)
        else:
            self.reply_command(c)

    def grant(self, c, kind, binding, vector, pr=None):
        self.s.insert("approvals", ticket=c["ticket"], kind=kind, pr=pr, binding_sha=binding, vector=json.dumps(vector),
                      command_id=c["command_id"], actor=c["actor"], status="active", at=c["at"])

    def advance(self, n):
        item = self.entry(n, refresh=True)
        report, src = item["report"], item["source"]
        cancelled = gate.cancelled(self.paths, n)
        issue, prefix = self.issue(item, cancelled)
        ticket = self.s.ticket(n)
        if not ticket:
            active = self.s.one("SELECT id FROM activations WHERE disabled_at IS NULL")
            self.s.insert("tickets", number=n, issue_id=item["issue_id"], activation_id=active["id"],
                          chat_id=src["chat_id"], message_id=src["message_id"], ticket_digest=item["ticket_digest"],
                          report=json.dumps(report), report_revision=report["decision"] or report["revision"],
                          state="tracking", created_at=self.s.now(), updated_at=self.s.now())
            ticket = self.s.ticket(n)
        elif ticket["ticket_digest"] != item["ticket_digest"] and not self.s.links(n):
            # issue() has checked the new report against GitHub. No old approval covers the follow-up.
            with self.s.tx():
                self.void(n)
                ticket = self.s.update_ticket(n, ticket_digest=item["ticket_digest"], patch_sha=None,
                                              report=json.dumps(report), report_revision=report["decision"] or report["revision"])
        if cancelled:
            return self.cancel(n, issue)
        if ticket["paused"]:
            return
        linked = bool(self.s.links(n))
        if linked:
            report = json.loads(ticket["report"])
        grant = self.s.approval(n, "execute")
        idle = not linked and report["state"] not in ("awaiting-approval", "executing", "review-ready")
        if grant and idle:
            # The Agent gave up or the ticket is analysed again. The report offers the next step, a new approval starts it.
            self.void(n)
            grant = None
        if not grant:
            if linked:
                self.actions[n] = ["execute"]
            elif not idle:
                revision = report["decision"] or report["revision"]
                if ticket["report_revision"] != revision:
                    self.s.update_ticket(n, report=json.dumps(report), report_revision=revision)
                self.actions[n] = ["execute"]
            self.s.move(n, "tracking", reason="Đã dừng, cần giao lại" if linked else
                        "Chưa sửa được, xem báo cáo để chọn bước tiếp" if report["state"] in ("stale", "execution-failed")
                        else "Chưa giao việc")
            return
        vector = json.loads(grant["vector"])
        proposal = json.loads(ticket["report"])
        require(not gate.check(self.paths, vector) and report["scope"] == proposal["scope"]
                and report["bases"] == proposal["bases"] and grant["binding_sha"] ==
                (report["decision"] or report["revision"]), CHANGED)
        request = self.paths.fixes / f"execute-{n}.json"
        if not request.exists():
            files.write_json(request, dict(schema=1, number=n, report_revision=grant["binding_sha"],
                             store_id=self.store_id, vector=vector, at=grant["at"]))
        if report["state"] != "review-ready":
            if report["state"] == "awaiting-approval" and self.clock()-grant["at"] > 900:
                # The Agent takes work for fifteen minutes after it was given out.
                self.void(n)
                raise Hold("Agent chưa nhận việc, cần giao lại")
            self.s.move(n, "tracking", reason="Đang chờ bản sửa")
            return
        require(report["decision"] == grant["binding_sha"] and set(report["patches"]) == set(report["scope"]), CHANGED)
        if not ticket["patch_sha"]:
            self.s.update_ticket(n, report=json.dumps(report), patch_sha=report["revision"])
            self.s.move(n, "pr_pending")
        require(self.s.ticket(n)["patch_sha"] == report["revision"], CHANGED)
        if not ticket["patch_sha"] or not self.s.draft(n):
            text = self.frame.replace(PLACEHOLDER, report["reply"] or "")
            if check_text(self.frame, text) or needs_description(self.frame, text):
                text = self.frame
            self.draft(n, text, "template" if text == self.frame else "agent")
        if len(self.s.links(n)) < len(report["patches"])*2:
            if not prefix:
                prefix = self.s.links(n)[0]["branch"].split("/")[0]
            self.create(n, report, vector, prefix)
        self.inspect(n, report, vector)

    def authorise(self, n, kind, target, vector):
        cfg = self.gates()
        item = self.entry(n)
        ticket = self.s.ticket(n)
        closing = kind == "close_issue"
        require(self.site == read_profile(self.profile_path) and n in cfg["allowed_issues"]
                and cfg["github_write"] is True and not gate.check(self.paths, vector)
                and gate.read_state(self.paths) == self.state()
                and (kind not in ("ready", "merge") or cfg["merge_" + target] is True)
                and (closing and gate.cancelled(self.paths, n) or not closing and not ticket["paused"]
                     and (item["report"]["revision"] == ticket["patch_sha"] or self.s.links(n))
                     and self.s.approval(n, "execute")), REVOKED)

    def reserve(self, key, n, kind, target, vector, pr, payload):
        claim = secrets.token_hex(16)
        with gate.lock(self.paths), self.s.tx():
            self.authorise(n, kind, target, vector)
            self.s.insert("operations", op_key=key, kind=kind, ticket=n, pr=pr, vector=json.dumps(vector),
                          claim=claim, payload=files.digest(payload), status="reserved", reserved_at=self.s.now())
            files.write_json(self.paths.claims / f"{claim}.json", dict(schema=1, store=self.store_id,
                             kind=kind, ticket=n, at=self.now()), exclusive=True)
        return claim

    def finish(self, key, claim, status, result=None):
        self.s.run("UPDATE operations SET status=?,finished_at=?,result=? WHERE op_key=?",
                   status, self.s.now(), json.dumps(result), key)
        files.write_json(self.paths.claims / f"{claim}.result.json", dict(schema=1, status=status, at=self.now()))

    def write(self, n, repo, kind, target, binding, vector, payload, call, *, pr=None, observed=None, precheck=None):
        key = f"{NEXORA}:{self.s.policy()['generation']}:{n}:{repo}:{kind}:{target}:{binding}"
        old = self.s.one("SELECT * FROM operations WHERE op_key=?", key)
        if old:
            require(old["payload"] == files.digest(payload), CHANGED)
            if old["status"] == "done":
                return json.loads(old["result"])
            if observed is not None:
                self.finish(key, old["claim"], "done", observed)
                return observed
            if old["result"] != '"retry"' and not (old["status"] == "unknown" and kind in REPEATABLE):
                raise Stuck(UNKNOWN if old["status"] == "unknown" else "GitHub từ chối ghi, cần kiểm tra quyền")
            self.s.run("DELETE FROM operations WHERE op_key=?", key)
            self.s.audit("worker", "retry", ticket=n, pr=pr, detail=kind)
        else:
            require(observed is None, CHANGED)
        self.issue(self.entry(n), kind == "close_issue")
        claim = self.reserve(key, n, kind, target, vector, pr, payload)
        try:
            if precheck:
                precheck()
            self.authorise(n, kind, target, vector)
        except delivery_people.Pending:
            self.finish(key, claim, "not_sent", "retry")
            raise
        except ERRORS:
            # Our own check stopped it before the call, so the next pass may simply try again.
            self.finish(key, claim, "not_sent", "retry")
            if kind == "merge":
                raise Hold("Đã bỏ nháp nhưng chưa thể gộp, cần đối soát") from None
            raise
        try:
            result = call()
        except ERRORS as exc:
            certain = isinstance(exc, GitHubError) and not exc.applied_possible
            self.finish(key, claim, "not_sent" if certain else "unknown")
            raise Stuck("GitHub từ chối ghi, cần kiểm tra quyền" if certain else UNKNOWN) from None
        self.finish(key, claim, "done", result)
        return result

    def create(self, n, report, vector, prefix):
        prepared = {}
        for repo in P.repositories:
            key = repo.key
            if key not in report["patches"]:
                continue
            item = report["patches"][key]
            patch = files.read_bytes(self.paths.inbox / f"issue-{n}-{key}-{item['patch_sha']}.patch", 65536)
            # A lost master PR response can be recovered after the team merged it.
            # Every new write still checks the base in precheck below.
            if not any(r["repo"] == key for r in self.s.links(n)):
                git.usable_base(self.github[key], item, git.ref(self.github[key], "master"))
            prepared[key] = git.prepare(self.github[key], repo, item, report, patch)
        for key, tree in prepared.items():
            hub, item = self.github[key], report["patches"][key]
            patch = item["patch_sha"]
            branch = f"{prefix}/{n}_nexora-{patch[:8]}-master"
            title = branch
            body = f"Refs {P.repository('be').name}#{n}"
            def post(kind, path, data, *, target="branch", observed=None):
                def precheck():
                    git.usable_base(hub, item, git.ref(hub, "master"))
                    if kind == "create_pr":
                        require(git.ref(hub, branch) == head, CHANGED)
                def send():
                    result = hub.post(path, data)
                    if kind in ("create_tree", "create_commit"):
                        return git.sha(result["sha"])
                    if kind == "create_pr":
                        require(positive(result["number"]))
                        return result["number"]
                    return result["ref"]
                return self.write(n, key, kind, target, patch, vector, data, send, observed=observed,
                                  precheck=precheck)
            tree_id = post("create_tree", "/git/trees", tree)
            head = post("create_commit", "/git/commits", dict(tree=tree_id, parents=[item["base_sha"]],
                                                            message=title + "\n\n" + body))
            require(git.commit(hub, head) == (tree_id, [item["base_sha"]]), CHANGED)
            ref = "refs/heads/" + branch
            try:
                require(git.ref(hub, branch) == head, CHANGED)
                observed = ref
            except GitHubError as error:
                if error.status != 404:
                    raise
                observed = None
            require(post("create_ref", "/git/refs", dict(ref=ref, sha=head), observed=observed) == ref
                    and git.ref(hub, branch) == head, CHANGED)
            pulls = hub.pages(f"/pulls?state=all&head={P.repository(key).name.split('/')[0]}:{branch}")
            for target in TARGETS:
                matches = [p for p in pulls if p["base"]["ref"] == target]
                require(len(matches) <= 1, UNKNOWN)
                if matches:
                    p = matches[0]
                    require(p["head"]["sha"] == head, CHANGED)
                number = post("create_pr", "/pulls", dict(title=title, body=body, head=branch, base=target, draft=True),
                              target=target, observed=matches[0]["number"] if matches else None)
                row = dict(github_number=number, branch=branch, target=target, head_sha=head)
                pr = git.pull(hub, P.repository(key), row)
                require(pr["state"] == "open" or pr["merged"] is True, CHANGED)
                if not any(r["repo"] == key and r["target"] == target for r in self.s.links(n)):
                    self.s.link(n, key, target, number, branch, head, git.sha(pr["base"]["sha"]), item["changed"])

    def check_tree(self, n, row, vector):
        """True when exactly this tree passed; an earlier base of the same head is enough for the team's merge."""
        path = self.paths.fixes / f"check-{n}.json"
        identity = {k:row[k] for k in ("repo", "target", "head_sha", "base_sha", "tree_sha")}
        request = files.read_json(path) if path.exists() else {}
        if (all(request.get(k) == row[k] for k in ("repo", "target", "head_sha")) and request["vector"] == vector):
            exact = all(request[k] == v for k, v in identity.items())
            result = self.paths.inbox / path.name
            value = files.read_json(result) if result.exists() else {}
            if (value.get("request_id") == request["request_id"] and value["number"] == n
                    and all(value[k] == request[k] for k in identity)):
                if value["state"] != "done" or not checked(row["repo"], value["checks"]):
                    reason = value.get("reason")
                    raise Stuck("Kiểm cây gộp thử không đạt" + (": " + reason if isinstance(reason, str) and reason else ""))
                if exact or not row["can_merge"]:
                    return exact
            elif self.now()-request["at"] <= AGENT_WAIT:
                raise Hold("Đang chờ kiểm cây gộp thử")
            else:
                raise Stuck("Agent chưa trả kết quả kiểm cây gộp thử")
        files.write_json(path, dict(schema=1, number=n, request_id=secrets.token_hex(16), **identity,
                         vector=vector, store_id=self.store_id, at=self.now()))
        raise Hold("Đang chờ kiểm cây gộp thử")

    def cancel(self, n, issue):
        hub = self.github["be"]
        if issue["state"] == "closed":
            for op in self.s.all("SELECT * FROM operations WHERE ticket=? AND kind='close_issue' AND status='unknown'", n):
                self.finish(op["op_key"], op["claim"], "done", "closed")
        require(not gate.unfinished_claims(self.paths, ticket=n)
                and not self.s.one("SELECT 1 FROM operations WHERE ticket=? AND status IN ('unknown','reserved') "
                                   "AND kind='merge'", n), UNKNOWN)
        pulls = {(r["repo"], r["github_number"]): r for r in self.s.links(n)}
        # A PR can be merged before its creation response reaches us. Look up every branch we published.
        for op in self.s.all("SELECT op_key,result FROM operations WHERE ticket=? AND kind='create_ref' AND status='done'", n):
            key = op["op_key"].split(":")[3]
            branch = json.loads(op["result"]).removeprefix("refs/heads/")
            owner = P.repository(key).name.split("/")[0]
            for pr in self.github[key].pages(f"/pulls?state=all&head={owner}:{branch}"):
                require(pr["head"]["ref"] == branch and positive(pr["number"]), UNKNOWN)
                pulls.setdefault((key, pr["number"]), None)
        merged = []
        for (key, number), row in pulls.items():
            pr = self.github[key].get(f"/pulls/{number}")
            require(pr["number"] == number and type(pr["merged"]) is bool, UNKNOWN)
            if pr["merged"]:
                version = git.sha(pr["merge_commit_sha"])
                if row:
                    self.s.cell(row, state="merged", merge_sha=version, merged_at=pr["merged_at"], can_merge=0, reason=None)
                else:
                    self.s.audit("worker", "merged_before_cancel", ticket=n, detail=[key, number, version])
                merged.append(f"{key.upper()} #{number}")
        if merged:
            self.s.move(n, "cancelled", reason=f"Đã hủy xử lý. PR {', '.join(merged)} đã gộp, nhóm cần xử lý.")
            return
        if issue["state"] != "closed":
            info = git.repository(hub, P.repository("be"))
            if info["permissions"]["push"] is not True or "repo" not in hub.scopes:
                raise Hold("Cần nhóm đóng phiếu")
            vector = gate.vector(gate.read_ledger(self.paths))
            self.write(n, "be", "close_issue", "issue", n, vector, {"state":"closed"},
                       lambda:hub.patch(f"/issues/{n}", {"state":"closed"})["state"])
        require(self.issue(self.entry(n), True)[0]["state"] == "closed", UNKNOWN)
        self.s.move(n, "cancelled", reason="Đã hủy")

    def withdraw(self, n, row, why):
        """The approval of one cell no longer fits. The cell recovers as soon as the facts do."""
        for kind in MERGES:
            self.s.void_approvals(n, kind, row["number"])
        self.pending.pop(n, None)
        self.s.cell(row, state="approval_void", can_merge=0, head_tree=None, reason=why)

    def look(self, n, row, report, vector):
        """Bring one open or merged pull request up to date. Returns it, or None when nothing more is to be read."""
        if row["merge_sha"]:
            return None
        hub, target = self.github[row["repo"]], row["target"]
        try:
            pr = git.pull(hub, P.repository(row["repo"]), row)
            if pr["merged"] is True:
                self.read_merge(n, row, pr, report, vector)
                return None
            tip = self.tip(row["repo"], target)
            if row["base_sha"] == tip and row["head_tree"] and pr["mergeable"] is not False and pr["state"] == "open":
                return pr
            tree, head_tree, carried = git.preview(hub, row, pr, report["patches"][row["repo"]], tip)
        except git.Waiting:
            return pr
        except Hold as error:
            self.withdraw(n, row, str(error))
            return None
        if row["state"] == "merging":
            self.withdraw(n, row, "Nhánh đích vừa đổi, cần duyệt lại")
        self.s.cell(row, base_sha=tip, tree_sha=tree, head_tree=head_tree, carried=carried)
        return pr

    def inspect(self, n, report, vector):
        rows = self.s.links(n)
        pulls = {(r["repo"], r["target"]):self.look(n, r, report, vector) for r in rows}
        for row in rows:
            if row["merge_sha"]:
                self.deploy(n, row, report)
        live = self.live(n)
        step = next_step(report["patches"], {(r["repo"], r["target"]):r["state"] for r in rows},
                         {k:v["verdict"] for k, v in live.items()})
        if not step:
            raise Hold("Chưa đủ PR")
        if step[0] == "reply":
            return self.reply(n, rows, vector)
        if step[0] == "live":
            if self.release(n, rows, step[1], vector):
                self.inspect(n, report, vector)
            return
        self.steps[n] = step
        row, = [r for r in rows if (r["repo"], r["target"]) == step]
        command, pr = self.pending.get(n), pulls[step]
        if row["state"] == "merge_unknown":
            if row["reason"] != UNAPPROVED:
                raise Hold(row["reason"])
            self.s.move(n, "merge_unknown", reason=UNAPPROVED)
            self.actions[n] = ["approve_external"]
            if command:
                self.accept(n, row, command, vector)
                self.look(n, row, report, vector)
            return
        if not pr:
            raise Hold(row["reason"] or CHANGED)
        if not row["head_tree"]:
            raise Hold("GitHub đang tính cây gộp thử")
        if row["state"] == "external_wait" and self.merge_approval(n, row, vector):
            self.s.move(n, "external_wait", reason="Chờ nhóm Nexora gộp trên GitHub")
            return
        hub, target, cfg = self.github[step[0]], row["target"], self.gates()
        method = (git.method(hub, P.repository(step[0]), target)
                  if cfg["github_write"] and cfg["merge_" + target] else None)
        self.s.cell(row, can_merge=int(bool(method)))
        exact = row["head_tree"] == row["tree_sha"] or self.check_tree(n, row, vector)
        if row["state"] != "merging":
            self.s.cell(row, state="merge_wait", can_merge=int(bool(method and exact)),
                        reason=None if method else "Chưa có quyền gộp bằng Listener")
            self.s.move(n, "merge_wait")
            self.actions[n] = cell_actions(row["state"], bool(row["can_merge"]))
            if not command:
                return
            self.accept(n, row, command, vector)
        if row["state"] == "merging":
            self.merge(n, row, report, vector, method)

    def accept(self, n, row, command, vector):
        payload, action = command["payload"], command["action"]
        binding = self.binding(n, row, action)
        require(action in self.actions[n] and all(payload[k] == v for k, v in binding.items())
                and gate.vector(command["ledger"], [n]) == vector, CHANGED)
        with gate.lock(self.paths), self.s.tx():
            require(not gate.check(self.paths, vector), REVOKED)
            if action == "merge":
                slot = self.s.one("SELECT * FROM deploy_slot")
                require(not slot or slot["pr"] == row["number"], "Đang chờ lượt triển khai")
                self.s.replace("deploy_slot", id=1, pr=row["number"], taken_at=self.s.now())
            for kind in MERGES:
                self.s.void_approvals(n, kind, row["number"])
            self.grant(command, action, files.digest(binding), vector, row["number"])
            if row["state"] != "merge_unknown":
                state = "external_wait" if action == "approve_external" else "merging"
                self.s.cell(row, state=state, reason=None)
                self.s.move(n, state)
            self.actions.pop(n, None)

    def binding(self, n, row, kind):
        """The team merges into a branch that others move too, so only the Listener's own merge binds base and tree."""
        value = dict(repo=row["repo"], target=row["target"], pr=row["github_number"], head_sha=row["head_sha"],
                     staging_release_id=None if row["target"] == "staging"
                     else self.live(n).get("staging", {}).get("release_id"))
        return value if kind == "approve_external" else dict(value, base_sha=row["base_sha"], tree_sha=row["tree_sha"])

    def merge_approval(self, n, row, vector):
        for kind in MERGES:
            approval = self.s.approval(n, kind, row["number"])
            if (approval and json.loads(approval["vector"]) == vector and not gate.check(self.paths, vector)
                    and approval["binding_sha"] == files.digest(self.binding(n, row, kind))):
                return approval
        return None

    def merge(self, n, row, report, vector, method):
        repo, target, number = row["repo"], row["target"], row["github_number"]
        hub, info = self.github[repo], P.repository(repo)
        binding = f"{number}:{row['head_sha']}:{row['base_sha']}"
        def settle(kind, result):
            for op in self.s.all("SELECT * FROM operations WHERE pr=? AND kind=? AND status!='done'", row["number"], kind):
                self.finish(op["op_key"], op["claim"], "done", result)
        for kind in ("ready", "merge"):
            approval = self.merge_approval(n, row, vector)
            if not (method and approval and approval["kind"] == "merge" and 0 <= self.clock()-approval["at"] <= 900
                    and delivery_people.can_merge(self.paths, approval, target)):
                self.withdraw(n, row, "Lượt duyệt gộp đã hết hiệu lực")
                raise Hold("Lượt duyệt gộp đã hết hiệu lực")
            pr = git.pull(hub, info, row)
            if pr["merged"]:
                return self.read_merge(n, row, pr, report, vector)
            tip = git.ref(hub, target)
            if tip != row["base_sha"] or git.preview(hub, row, pr, report["patches"][repo], tip)[0] != row["tree_sha"]:
                self.withdraw(n, row, "Nhánh đích vừa đổi, cần duyệt lại")
                raise Hold("Nhánh đích vừa đổi, cần duyệt lại")
            def confirm():
                require(git.method(hub, info, target) == method, REVOKED)
                current = git.pull(hub, info, row)
                require(current["draft"] is (kind == "ready") and current["merged"] is False
                        and current["merge_commit_sha"] == pr["merge_commit_sha"] and tip == git.ref(hub, target)
                        and current["mergeable"] is True
                        and (kind == "ready" or current["mergeable_state"] == "clean"), CHANGED)
                if not 0 <= self.clock()-approval["at"] <= 900 or not delivery_people.can_merge(self.paths, approval, target):
                    self.withdraw(n, row, REVOKED)
                    raise Hold(REVOKED)
            if kind == "ready":
                if pr["draft"] is False:
                    settle("ready", pr["node_id"])
                    continue
                node = pr["node_id"]
                require(isinstance(node, str) and node)
                def call():
                    result = hub.ready(node)
                    require(result["id"] == node and result["isDraft"] is False, UNKNOWN)
                    return node
                self.write(n, repo, kind, target, binding, vector, node, call, pr=row["number"], precheck=confirm)
            else:
                if pr["mergeable_state"] != "clean":
                    raise git.Waiting("GitHub đang tính cây gộp thử")
                payload = dict(sha=row["head_sha"], merge_method=method)
                self.write(n, repo, kind, target, binding, vector, payload,
                           lambda:hub.put(f"/pulls/{number}/merge", payload)["sha"], pr=row["number"], precheck=confirm)
        self.read_merge(n, row, git.pull(hub, info, row), report, vector)

    def read_merge(self, n, row, pr, report, vector):
        """Read on every pass until it fits, so a merge that looked odd for a moment heals by itself."""
        self.tips.pop((row["repo"], row["target"]), None)
        try:
            version, base, tree = git.merged(self.github[row["repo"]], row, pr, report["patches"][row["repo"]],
                                             self.tip(row["repo"], row["target"]))
        except Hold as error:
            self.s.cell(row, state="merge_unknown", reason=str(error))
            return
        approval = self.merge_approval(n, row, vector)
        if not approval:
            self.s.cell(row, state="merge_unknown", reason=UNAPPROVED, base_sha=base, tree_sha=tree)
            return
        with self.s.tx():
            for op in self.s.all("SELECT * FROM operations WHERE pr=? AND kind='merge' AND status!='done'",
                                 row["number"]):
                self.finish(op["op_key"], op["claim"], "done", version)
            self.s.cell(row, state="merged", merge_sha=version, merged_at=pr["merged_at"], reason=None, can_merge=0)
            self.s.run("UPDATE approvals SET status='used' WHERE id=?", approval["id"])
            self.s.move(n, "merged")

    def live(self, n):
        return {r["env"]:dict(release_id=r["release_id"], verdict=r["status"], note=r["note"], at=r["at"])
                for r in self.s.all("SELECT * FROM live_checks WHERE ticket=? AND status!='void' ORDER BY rowid", n)}

    def demote(self, n, row):
        """What was proved about this branch is no longer true: prove it and check the site again."""
        target, pr = row["target"], row["number"]
        self.s.run("UPDATE deployments SET status='unverified' WHERE pr=?", pr)
        self.s.run("UPDATE live_checks SET status='void' WHERE ticket=? AND (env=? OR env='master')", n, target)
        self.s.run("DELETE FROM releases WHERE ticket=?", n)
        self.s.void_approvals(n, "reply")
        (self.paths.view / "releases" / f"{n}.json").unlink(missing_ok=True)
        for other in self.s.links(n):
            if not other["merge_sha"] and other["state"] in ("merging", "external_wait", "merge_wait"):
                self.withdraw(n, other, "Bản đang chạy đã đổi, cần kiểm lại trước")

    def deploy(self, n, row, report):
        repo, target, pr = P.repository(row["repo"]), row["target"], row["number"]
        hub, tip = self.github[repo.key], self.tip(repo.key, target)
        paths = report["patches"][repo.key]["changed"]
        last = self.s.one("SELECT * FROM deployments WHERE pr=?", pr)
        need = last["need"] if last else row["merge_sha"]
        if not last or last["tip"] != tip:
            # Later work by others leaves the result standing unless it touched the same files.
            if not git.contains(hub, row["merge_sha"], tip):
                if last and last["status"] == "verified":
                    with self.s.tx():
                        self.demote(n, row)
                self.s.cell(row, state="deploy_unverified", reason="Bản sửa không còn trên nhánh đích")
                raise Hold(f"{repo.key} · {target} · Bản sửa không còn trên nhánh đích")
            if not git.contains(hub, need, tip) or not git.same_files(hub, need, tip, paths):
                need = tip
        if last and last["status"] == "verified" and last["need"] == need:
            self.s.run("UPDATE deployments SET tip=? WHERE pr=?", tip, pr)
            if row["state"] != "verified":
                self.s.cell(row, state="verified", reason=None)
            return
        if last and last["need"] != need:
            with self.s.tx():
                self.demote(n, row)
            last = None
        facts, message = {}, "Đang đợi ba lần đọc giờ trang"
        try:
            previous = json.loads(last["proofs"]) if last and last["status"] == "waiting" else {}
            facts = proof.observe(hub, repo, target, need, self.now(), previous)
        except ERRORS as error:
            message = reason(error)
        ok, run = bool(facts.get("served")), facts.get("run", {})
        first = last["first_seen"] if last else self.now()
        if ok:
            message = None
        elif self.now()-first > (300 if message == proof.NO_RUN else 2100):
            message += " · Quá giờ chờ"
        with self.s.tx():
            self.s.replace("deployments", pr=pr, merge_sha=facts.get("version", need), run_id=run.get("id"),
                           attempt=run.get("attempt"), status="verified" if ok else "waiting",
                           proofs=json.dumps(facts), first_seen=first, verified_at=self.now() if ok else None,
                           need=need, tip=tip)
            self.s.cell(row, state="verified" if ok else "deploy_wait", reason=message)
            if ok:
                self.s.run("DELETE FROM deploy_slot WHERE pr=?", pr)
        if not ok:
            raise Hold(f"{repo.key} · {target} · {message}")

    def release(self, n, rows, env, vector):
        rid, versions = proof.release(self.s, rows, env)
        self.s.move(n, "live_wait", reason=f"Đang kiểm trang {env}")
        check = self.s.one("SELECT * FROM live_checks WHERE ticket=? AND env=? AND release_id=? "
                           "AND status!='void' ORDER BY rowid DESC", n, env, rid)
        if not check:
            request = secrets.token_hex(16)
            with gate.lock(self.paths), self.s.tx():
                require(not gate.check(self.paths, vector), REVOKED)
                self.s.insert("live_checks", ticket=n, env=env, release_id=rid, request_id=request,
                              status="requested", at=self.now())
                files.write_json(self.paths.fixes / f"live-{n}.json", dict(schema=1, number=n, request_id=request,
                                 report_revision=self.s.ticket(n)["patch_sha"], env=env, release_id=rid,
                                 versions=versions, store_id=self.store_id, vector=vector, at=self.now()))
            return False
        if check["status"] != "requested" or self.now()-check["at"] > AGENT_WAIT:
            if check["status"] == "requested":
                self.s.run("UPDATE live_checks SET status='failed' WHERE request_id=?", check["request_id"])
                check["status"] = "failed"
            self.actions[n] = ["recheck", "confirm_live"]
            self.s.move(n, "live_hold", reason={"still": "Agent thấy vẫn còn lỗi", "unsure": "Agent không tự kiểm được"}
                        .get(check["status"], "Agent chưa trả kết quả kiểm trang"))
            return False
        path = self.paths.inbox / f"live-{n}.json"
        if not path.exists():
            return False
        result = files.read_json(path, 65536, keys="schema number request_id env release_id state verdict note evidence at".split())
        if result["request_id"] != check["request_id"]:
            return False
        if result["state"] != "done":
            self.s.run("UPDATE live_checks SET status='failed' WHERE request_id=?", check["request_id"])
            return self.release(n, rows, env, vector)
        require(result["number"] == n and result["release_id"] == rid and result["env"] == env
                and result["verdict"] in ("fixed", "still", "unsure") and result["evidence"]
                and isinstance(result["evidence"], (list, dict, str)) and check["at"] <= result["at"] <= self.now()
                and isinstance(result["note"], str) and not gate.check(self.paths, vector), "Thiếu bằng chứng kiểm trang")
        self.s.run("UPDATE live_checks SET status=?,note=? WHERE request_id=?", result["verdict"],
                   result["note"][:400], check["request_id"])
        self.s.update_ticket(n)
        return result["verdict"] == "fixed" or self.release(n, rows, env, vector)

    def views(self):
        policy = self.effective()
        policy["revision"] = self.s.policy()["revision"]
        cfg = self.gates()
        gates = {k:cfg[k] for k in ("github_write", "merge_staging", "merge_master", "telegram_send")}
        tickets = []
        for t in self.s.tickets():
            n = t["number"]
            actions = list(self.actions.get(n, []))
            draft = self.s.draft(n)
            if draft:
                draft.update(source_sha=t["source_sha"], draft_revision=draft["revision"])
            if policy["enabled"] and not policy["stopped"] and not gate.cancelled(self.paths, n):
                if draft and t["state"] in ("pr_pending", "merge_wait", "reply_wait", "external_wait"):
                    actions.append("edit_draft")
                if t["state"] not in ("replied", "reply_unknown"):
                    actions.append("resume_ticket" if t["paused"] else "stop_ticket")
            prs = []
            for row in self.s.links(n):
                number = row["github_number"]
                repo = P.repository(row["repo"])
                cell = {k:row[k] for k in ("repo", "target", "head_sha", "base_sha", "tree_sha", "state", "reason",
                                            "merge_sha", "carried")}
                cell.update(pr=number, url=f"https://github.com/{repo.name}/pull/{number}", can_merge=bool(row["can_merge"]),
                            actions=[a for a in actions if a in MERGES]
                            if self.steps.get(n) == (row["repo"], row["target"]) else [],
                            run_id=None, attempt=None, proofs={})
                dep = self.s.one("SELECT * FROM deployments WHERE pr=? ORDER BY rowid DESC", row["number"])
                if dep:
                    cell.update(run_id=dep["run_id"], attempt=dep["attempt"], proofs=json.loads(dep["proofs"]))
                if row["target"] == "staging" and row["carried"] and row["state"] == "merge_wait":
                    summary = f"Mang theo {row['carried']} thay đổi đã có trên master"
                    cell["reason"] = " · ".join(filter(None, (summary, cell["reason"])))
                prs.append(cell)
            blocked = any(p["merge_sha"] or p["state"] in ("merge_unknown", "merging") for p in prs)
            blocked = blocked or self.s.one("SELECT 1 FROM operations WHERE ticket=? AND status='unknown' "
                                            "AND kind='merge'", n)
            summary = dict(project_id=NEXORA, number=n, revision=t["revision"], state=t["state"], reason=t["reason"],
                           actions=actions, paused=bool(t["paused"]), title=json.loads(t["report"])["title"])
            tickets.append(summary)
            files.write_json(self.paths.tickets / f"{n}.json", dict(schema=1, store_id=self.store_id, **summary,
                             gates=gates, prs=prs, live=self.live(n), reply=draft,
                             receipt=self.s.one("SELECT status,code,message_id,origin,at FROM sends WHERE ticket=?", n),
                             permitted=bool(self.s.approval(n, "execute")),
                             cancel_reason="Cần đối soát" if blocked else None, report=json.loads(t["report"]),
                             source=dict(chat_id=t["chat_id"], message_id=t["message_id"], source_sha=t["source_sha"])))
        files.write_json(self.paths.view / "overview.json", dict(schema=1, project_id=NEXORA, store_id=self.store_id,
                         heartbeat_at=self.now(), policy=policy, gates=gates, tickets=tickets,
                         actions=["set_policy", "resume" if policy["stopped"] else "emergency_stop"]))
        history = self.s.all("SELECT at,actor,action,ticket,before,after,detail FROM audit ORDER BY id DESC LIMIT 200")
        files.write_json(self.paths.view / "history.json", dict(schema=1, rows=history))

    def draft(self, n, text, origin):
        last = self.s.draft(n)
        seq = gate.ticket_counter(gate.read_ledger(self.paths), n, "reply")
        self.s.insert("drafts", ticket=n, revision=last["revision"] + 1 if last else 1, text=text,
                      draft_sha=files.digest(text), origin=origin, reply_seq=seq, at=self.s.now())
        self.s.update_ticket(n)

    def reply_command(self, c):
        n, p = c["ticket"], c["payload"]
        draft, ticket = self.s.draft(n), self.s.ticket(n)
        require(draft and draft["revision"] == p["draft_revision"], CHANGED)
        if c["action"] == "edit_draft":
            require(ticket["state"] in ("pr_pending", "merge_wait", "reply_wait", "external_wait")
                    and not check_text(self.frame, p["text"]), CHANGED)
            self.s.void_approvals(n, "reply")
            self.draft(n, p["text"], "owner")
            return
        release = self.s.one("SELECT * FROM releases WHERE ticket=?", n)
        vector = gate.vector(c["ledger"], [n], reply=draft["reply_seq"])
        require(ticket["state"] == "reply_wait" and release and draft["draft_sha"] == p["draft_sha"]
                and ticket["source_sha"] == p["source_sha"] and not gate.check(self.paths, vector)
                and self.gates()["telegram_send"] is True, CHANGED)
        self.grant(c, "reply", release["release_id"], vector)

    def receipt(self, key):
        path = self.paths.receipts / (key + ".json")
        if not path.exists():
            return None
        value = files.read_json(path, 4096, keys="schema id status code message_id topic_id source_sha draft_sha at".split())
        require(value["id"] == key and value["at"] <= self.clock())
        return value

    def fate(self, permit, created):
        """Unclaimed and expired, for example during a restart of the Listener, means that nothing was sent."""
        return Microbig._outbox_fate(self, permit, created)

    def settle_reply(self, n, rid):
        previous = self.s.one("SELECT * FROM sends WHERE ticket=?", n)
        if previous and previous["status"] != "not_sent":
            receipt = self.receipt(previous["outbox_id"])
            fate = None if receipt else self.fate(previous["outbox_id"], previous["at"])
            if not receipt and not fate:
                return True
            if fate == "expired":
                self.s.run("UPDATE sends SET status='not_sent',code='expired' WHERE ticket=?", n)
                return False
            status = receipt["status"] if receipt else "unknown"
            if status == "sent" and (receipt["draft_sha"] != previous["draft_sha"]
                                   or receipt["source_sha"] != previous["source_sha"]
                                   or not positive(receipt["message_id"])):
                status = "unknown"
            self.s.run("UPDATE sends SET status=?,code=?,message_id=? WHERE ticket=?", status,
                       receipt["code"] if receipt else "timeout", receipt["message_id"] if receipt else None, n)
            if status == "sent":
                self.s.move(n, "replied", reason=None if receipt["code"] == "ok" and previous["release_id"] == rid
                            else "Đã gửi, cần đối soát")
                return True
            if status != "not_sent" or receipt["code"] == "duplicate":
                self.s.move(n, "reply_unknown", reason="Chưa rõ kết quả gửi, cần đối soát")
                return True
        return False

    def reply(self, n, rows, vector):
        rid, versions = proof.release(self.s, rows, "master")
        live = self.live(n)["master"]
        require(live["verdict"] == "fixed" and live["release_id"] == rid, CHANGED)
        if self.settle_reply(n, rid):
            return
        previous = self.s.one("SELECT * FROM sends WHERE ticket=?", n)
        draft = self.s.draft(n)
        missing = needs_description(self.frame, draft["text"]) or check_text(self.frame, draft["text"])
        if self.gates()["telegram_send"] is not True or missing:
            self.s.void_approvals(n, "reply")
            self.s.update_ticket(n, content_changed=1, bump=False)
        t = self.s.ticket(n)
        vector["tickets"][str(n)]["reply"] = draft["reply_seq"]
        require(not gate.check(self.paths, vector), REVOKED)
        self.s.replace("releases", ticket=n, release_id=rid, versions=json.dumps(versions), checked_at=self.now())
        directory = self.paths.view / "releases"
        directory.mkdir(mode=0o750, exist_ok=True)
        self.s.move(n, "reply_wait")
        if not t["source_sha"] and t["verify_id"]:
            receipt = self.receipt(t["verify_id"])
            permit = self.paths.outbox / (t["verify_id"] + ".json")
            if not receipt:
                if permit.exists() and not self.fate(t["verify_id"], files.read_json(permit)["created_at"]):
                    raise Hold("Đang chờ xác nhận tin gốc")
            elif receipt["status"] == "verified" and SHA256.fullmatch(receipt["source_sha"]):
                t = self.s.update_ticket(n, source_sha=receipt["source_sha"], topic_id=receipt["topic_id"])
            elif receipt["code"] not in RETRY_CODES:
                raise Stuck("Chưa xác nhận được tin gốc trên Telegram")
        kind = "send" if t["source_sha"] else "verify"
        approval = self.s.approval(n, "reply")
        if kind == "send" and not approval and self.effective()["auto_send"]:
            vector["auto_send_off"] = self.s.policy()["auto_send_off"]
        files.write_json(directory / f"{n}.json", dict(schema=1, issue_id=t["issue_id"], release_id=rid, versions=versions,
                         verdict="fixed", vector=vector, at=self.now()))
        origin = "owner" if approval else "auto"
        if kind == "send":
            if missing:
                self.s.move(n, "reply_wait", reason="Cần duyệt mô tả trước khi gửi")
                return
            if not self.gates()["telegram_send"]:
                return
            if approval:
                require(approval["binding_sha"] == rid and json.loads(approval["vector"]) == vector
                        and 0 <= self.clock()-approval["at"] <= 900, REVOKED)
            elif vector["auto_send_off"] is None or previous and previous["code"] != "expired" or t["content_changed"]:
                self.actions[n] = ["approve_send"]
                return
            if "fe" in versions:
                row, = [r for r in rows if r["repo"] == "fe" and r["target"] == "master"]
                dep = self.s.one("SELECT proofs FROM deployments WHERE pr=?", row["number"])
                start = _timestamp(json.loads(dep["proofs"])["build_job"]["started_at"])
                if proof.page_time(proof.page(P.repository("fe"), "master")) < start:
                    why = "Trang thật đang chạy bản cũ, cần kiểm lại trước khi gửi"
                    with self.s.tx():
                        self.demote(n, row)
                        self.s.cell(row, state="deploy_unverified", reason=why)
                    raise Hold(why)
        permit_id = secrets.token_hex(16)
        with gate.lock(self.paths), self.s.tx():
            item = self.entry(n)
            require(not gate.check(self.paths, vector), REVOKED)
            permit = dict(schema=1, id=permit_id, kind=kind, ticket=n, store_id=self.store_id, generation=item["generation"],
                          chat_id=t["chat_id"], message_id=t["message_id"], topic_id=t["topic_id"], text=draft["text"],
                          draft_revision=draft["revision"], draft_sha=draft["draft_sha"], source_sha=t["source_sha"],
                          issue_id=t["issue_id"], release_id=rid, versions=versions, origin=origin,
                          approval_id=approval["id"] if approval else None, inbox_at=item["at"], vector=vector,
                          created_at=self.now(), expires_at=self.now() + 60)
            if kind == "verify":
                self.s.update_ticket(n, verify_id=permit_id)
            else:
                self.s.replace("sends", ticket=n, outbox_id=permit_id, draft_revision=draft["revision"],
                               draft_sha=draft["draft_sha"], source_sha=t["source_sha"], release_id=rid,
                               origin=origin, status="permitted", at=self.now())
                self.s.void_approvals(n, "reply", status="used")
                self.s.move(n, "reply_queued")
            self.outgoing.append(permit)

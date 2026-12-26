"""A single Nexora pass. Only this account owns the journal and can publish authority."""
import json
import re
import secrets
import sqlite3
import subprocess
import time

from . import delivery_files as files, delivery_gate as gate, nexora_git as git, nexora_proof as proof
from .delivery_flow import SHA256, PLACEHOLDER, check_text, needs_description
from .delivery_github import GitHubError
from .delivery_profiles import NEXORA, TARGETS
from .delivery_worker import _COMMAND_KEYS, _timestamp, issue_digest, narrowing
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


def reason(error):
    if isinstance(error, GitHubError):
        return "Chưa đọc được GitHub"
    if isinstance(error, subprocess.SubprocessError):
        return "Không áp được bản vá"
    return str(error) if type(error) is Hold else "Thiếu dữ kiện bàn giao"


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
        self.actions, self.pending, self.outgoing = {}, {}, []
        self.frame = files.frames()["completion"]

    def now(self):
        return int(self.clock())

    def route(self):
        route = files.read_json(self.paths.inbox / "route.json", 4096, keys=ROUTE_KEYS)
        require(route["project_id"] == NEXORA and route["live"] is True
                and route["groups"] == self.site["groups"] and route["ops_group"] == self.site["ops_group"]
                and re.fullmatch("[0-9a-f]{32}", route["generation"])
                and type(route["agent_floor"]) is int and route["agent_floor"] >= 0
                and type(route["at"]) is int and 0 <= self.clock() - route["at"] <= 180, STALE)
        return route

    def entry(self, n):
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
                    and old["ticket_digest"] == item["ticket_digest"] and old["chat_id"] == src["chat_id"]
                    and old["message_id"] == src["message_id"], CHANGED)
        return item

    def issue(self, item, cancel=False):
        hub, n, src = self.github["be"], item["number"], item["source"]
        git.repository(hub, P.repository("be"))
        issue = hub.get(f"/issues/{n}")
        labels = {l["name"] for l in issue["labels"]}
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
                    if before["github_write"] and not cfg["github_write"] and grant and not self.s.links(n):
                        self.void(n)
            self.s.run("UPDATE policy SET gates=?", json.dumps(cfg))

    def tick(self):
        self.s.run("UPDATE operations SET status='unknown' WHERE status='reserved'")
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
                except ERRORS as error:
                    if self.s.ticket(n):
                        self.actions.pop(n, None)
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
                if not narrowing(a, payload):
                    require(c["store"] == self.store_id and 0 <= self.clock()-c["at"] <= 900
                            and c["revision"] == (self.s.ticket(n) if n else self.s.policy())["revision"], CHANGED)
                    ledger = gate.read_ledger(self.paths)
                    require(ledger and not gate.markers(self.paths) and all(c["ledger"][k] == ledger[k]
                            for k in ("ledger_id", "stop", "disable", "auto_send_off")), REVOKED)
                with self.s.tx():
                    self.command(c)
                    self.record(c)
            except ERRORS as error:
                self.s.insert("commands", command_id=key, action="rejected", actor="worker", status="rejected",
                              code=reason(error), at=self.s.now())

    def record(self, c):
        self.s.insert("commands", command_id=c["command_id"], action=c["action"], ticket=c["ticket"],
                      actor=c["actor"], status="accepted", at=self.s.now())
        self.s.audit(c["actor"], c["action"], ticket=c["ticket"])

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
            require(row["state"] == "merge_wait" and self.s.approval(n, "execute")
                    and row["github_number"] == p["pr"] and all(row[k] == p[k] for k in
                    ("head_sha", "base_sha", "tree_sha")) and (a != "merge" or row["can_merge"]), CHANGED)
            self.pending[n] = c
        elif a == "recheck":
            self.s.run("UPDATE live_checks SET status='void' WHERE ticket=? AND status IN ('still','unsure','failed')", n)
        else:
            self.reply_command(c)

    def grant(self, c, kind, binding, vector, pr=None):
        self.s.insert("approvals", ticket=c["ticket"], kind=kind, pr=pr, binding_sha=binding, vector=json.dumps(vector),
                      command_id=c["command_id"], actor=c["actor"], status="active", at=c["at"])

    def advance(self, n):
        item = self.entry(n)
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
        if cancelled:
            return self.cancel(n, issue)
        if ticket["paused"]:
            return
        grant = self.s.approval(n, "execute")
        if not grant:
            if not self.s.links(n) and report["state"] in ("awaiting-approval", "executing", "review-ready"):
                revision = report["decision"] or report["revision"]
                if ticket["report_revision"] != revision:
                    self.s.update_ticket(n, report=json.dumps(report), report_revision=revision)
                self.actions[n] = ["execute"]
            self.s.move(n, "tracking", reason="Chưa giao việc")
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
            self.s.move(n, "tracking", reason="Đang chờ bản sửa")
            return
        require(report["decision"] == grant["binding_sha"] and set(report["patches"]) == set(report["scope"]), CHANGED)
        if not ticket["patch_sha"]:
            self.s.update_ticket(n, report=json.dumps(report), patch_sha=report["revision"])
            self.s.move(n, "pr_pending")
        require(self.s.ticket(n)["patch_sha"] == report["revision"], CHANGED)
        if not self.s.draft(n):
            text = self.frame.replace(PLACEHOLDER, report["reply"] or "")
            if check_text(self.frame, text) or needs_description(self.frame, text):
                text = self.frame
            self.draft(n, text, "template" if text == self.frame else "agent")
        if len(self.s.links(n)) < len(report["patches"])*2:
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
                     and item["report"]["revision"] == ticket["patch_sha"]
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
            if old["status"] == "unknown" and observed is not None:
                self.finish(key, old["claim"], "done", observed)
                return observed
            raise Hold(UNKNOWN if old["status"] != "not_sent" else "Chưa ghi, cần kiểm tra quyền")
        require(observed is None, CHANGED)
        self.issue(self.entry(n), kind == "close_issue")
        claim = self.reserve(key, n, kind, target, vector, pr, payload)
        try:
            if precheck:
                precheck()
            self.authorise(n, kind, target, vector)
        except ERRORS:
            self.finish(key, claim, "not_sent")
            if kind == "merge":
                raise Hold("Đã bỏ nháp nhưng chưa thể gộp, cần đối soát") from None
            raise
        try:
            result = call()
        except ERRORS as exc:
            certain = isinstance(exc, GitHubError) and not exc.applied_possible
            self.finish(key, claim, "not_sent" if certain else "unknown")
            raise Hold("GitHub từ chối ghi" if certain else UNKNOWN) from None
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
            hub = self.github[key]
            pins = self.gates()["workflow_blob"][key]
            for target in TARGETS:
                version = git.ref(hub, target)
                require(hub.get(f"/contents/{repo.workflow_path}?ref={version}")["sha"] == git.sha(pins[target]),
                        "Quy trình dựng khác bản đã ghim")
            prepared[key] = git.prepare(self.github[key], repo, item, report, patch)
        for key, tree in prepared.items():
            hub, item = self.github[key], report["patches"][key]
            patch = item["patch_sha"]
            branch = f"{prefix}/{n}_nexora-{patch[:8]}-master"
            title = branch
            body = f"Refs {P.repository('be').name}#{n}"
            def post(kind, path, data, *, target="branch", observed=None):
                def send():
                    require(git.ref(hub, "master") == item["base_sha"], CHANGED)
                    if kind == "create_pr":
                        require(git.ref(hub, branch) == head, CHANGED)
                    self.authorise(n, kind, target, vector)
                    result = hub.post(path, data)
                    if kind in ("create_tree", "create_commit"):
                        return git.sha(result["sha"])
                    if kind == "create_pr":
                        require(positive(result["number"]))
                        return result["number"]
                    return result["ref"]
                return self.write(n, key, kind, target, patch, vector, data, send, observed=observed)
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
                    require(p["head"]["sha"] == head and p["body"] == body and p["state"] == "open"
                            and p["draft"] is True, CHANGED)
                number = post("create_pr", "/pulls", dict(title=title, body=body, head=branch, base=target, draft=True),
                              target=target, observed=matches[0]["number"] if matches else None)
                row = dict(github_number=number, branch=branch, target=target, head_sha=head)
                pr = git.pull(hub, P.repository(key), row)
                require(pr["draft"] is True and pr["state"] == "open" and pr["body"] == body, CHANGED)
                if not any(r["repo"] == key and r["target"] == target for r in self.s.links(n)):
                    self.s.link(n, key, target, number, branch, head, git.sha(pr["base"]["sha"]), item["changed"])

    def check_tree(self, n, row, vector):
        path = self.paths.fixes / f"check-{n}.json"
        identity = {k:row[k] for k in ("repo", "target", "head_sha", "base_sha", "tree_sha")}
        if path.exists():
            request = files.read_json(path)
            if all(request[k] == v for k, v in identity.items()) and request["vector"] == vector:
                result = self.paths.inbox / path.name
                if result.exists():
                    value = files.read_json(result)
                    if (value["request_id"] == request["request_id"] and value["number"] == n
                            and all(value[k] == v for k, v in identity.items()) and value["state"] == "done"
                            and checked(row["repo"], value["checks"])):
                        return
                raise Hold("Đang chờ kiểm cây gộp thử")
        files.write_json(path, dict(schema=1, number=n, request_id=secrets.token_hex(16), **identity,
                         vector=vector, store_id=self.store_id, at=self.now()))
        raise Hold("Đang chờ kiểm cây gộp thử")

    def cancel(self, n, issue):
        hub = self.github["be"]
        if issue["state"] == "closed":
            for op in self.s.all("SELECT * FROM operations WHERE ticket=? AND kind='close_issue' AND status='unknown'", n):
                self.finish(op["op_key"], op["claim"], "done", "closed")
        require(not gate.unfinished_claims(self.paths, ticket=n)
                and not self.s.one("SELECT 1 FROM operations WHERE ticket=? AND status IN ('unknown','reserved')", n),
                UNKNOWN)
        for row in self.s.links(n):
            require(git.pull(self.github[row["repo"]], P.repository(row["repo"]), row)["merged"] is False, CHANGED)
        if issue["state"] != "closed":
            info = git.repository(hub, P.repository("be"))
            if info["permissions"]["push"] is not True or "repo" not in hub.scopes:
                raise Hold("Cần nhóm đóng phiếu")
            vector = gate.vector(gate.read_ledger(self.paths))
            self.write(n, "be", "close_issue", "issue", n, vector, {"state":"closed"},
                       lambda:hub.patch(f"/issues/{n}", {"state":"closed"})["state"])
        require(self.issue(self.entry(n), True)[0]["state"] == "closed", UNKNOWN)
        self.s.move(n, "cancelled", reason="Đã hủy")

    def inspect(self, n, report, vector):
        rows = self.s.links(n)
        pulls, previews = {}, {}
        for row in rows:
            key = row["repo"], row["target"]
            hub = self.github[row["repo"]]
            try:
                pr = git.pull(hub, P.repository(row["repo"]), row)
            except ValueError:
                self.s.cell(row, state="approval_void", reason=CHANGED)
                self.void(n)
                raise
            pulls[key] = pr
            if pr["merged"] is True:
                if not row["merge_sha"]:
                    self.read_merge(n, row, pr, vector)
            else:
                require(not row["merge_sha"], CHANGED)
        for row in rows:
            key = row["repo"], row["target"]
            if row["merge_sha"]:
                continue
            pr = pulls[key]
            hub = self.github[row["repo"]]
            try:
                base, tree, checked_tree, carried = git.preview(hub, row, pr, report["patches"][row["repo"]])
            except ERRORS:
                self.s.void_approvals(n, "merge", row["number"])
                self.s.void_approvals(n, "approve_external", row["number"])
                self.s.cell(row, state="approval_void", can_merge=0)
                raise Hold("PR xung đột hoặc chưa có cây gộp hợp lệ")
            if row["base_sha"] != base or row["tree_sha"] not in (None, tree):
                self.s.void_approvals(n, "merge", row["number"])
                self.s.void_approvals(n, "approve_external", row["number"])
                self.pending.pop(n, None)
                self.s.cell(row, state="approval_void", can_merge=0)
            self.s.cell(row, base_sha=base, tree_sha=tree, carried=carried)
            previews[key] = checked_tree
        for row in rows:
            if row["merge_sha"]:
                self.deploy(n, row)
        live = self.live(n)
        step = next_step(report["patches"], {(r["repo"], r["target"]):r["state"] for r in rows},
                         {k:v["verdict"] for k, v in live.items()})
        if not step:
            raise Hold("Chưa đủ PR")
        if step[0] in ("live", "reply"):
            if step[0] == "reply":
                return self.reply(n, rows, vector)
            if not self.release(n, rows, step[1], vector):
                return
            return self.inspect(n, report, vector)
        row, = [r for r in rows if (r["repo"], r["target"]) == step]
        if row["merge_sha"]:
            raise Hold("Đang chờ triển khai")
        if previews[step] != row["tree_sha"]:
            self.check_tree(n, row, vector)
        hub, repo = self.github[step[0]], P.repository(step[0])
        target, pr = row["target"], pulls[step]
        cfg = self.gates()
        method = git.method(hub, repo, target) if cfg["github_write"] and cfg["merge_" + target] else None
        if row["state"] not in ("merging", "external_wait"):
            require(pr["draft"] is True, CHANGED)
            self.s.cell(row, state="merge_wait", can_merge=int(bool(method)),
                        reason=None if method else "Chưa có quyền gộp bằng Listener")
            self.s.move(n, "merge_wait")
            self.actions[n] = cell_actions(row["state"], bool(method))
            c = self.pending.get(n)
            if not c:
                return
            payload, action = c["payload"], c["action"]
            require(action in self.actions[n] and payload == self.binding(n, row)
                    and gate.vector(c["ledger"], [n]) == vector, CHANGED)
            with gate.lock(self.paths), self.s.tx():
                require(not gate.check(self.paths, vector), REVOKED)
                slot = self.s.one("SELECT * FROM deploy_slot")
                require(not slot or slot["pr"] == row["number"], "Đang chờ lượt triển khai")
                self.s.replace("deploy_slot", id=1, pr=row["number"], taken_at=self.s.now())
                self.grant(c, action, files.digest(payload), vector, row["number"])
                state = "external_wait" if action == "approve_external" else "merging"
                self.s.cell(row, state=state)
                self.s.move(n, state)
                self.actions.pop(n, None)
        if row["state"] == "merging":
            self.merge(n, row, report, vector, method)

    def binding(self, n, row):
        return dict(repo=row["repo"], target=row["target"], pr=row["github_number"], head_sha=row["head_sha"],
                    base_sha=row["base_sha"], tree_sha=row["tree_sha"], staging_release_id=None
                    if row["target"] == "staging" else self.live(n)["staging"]["release_id"])

    def approval(self, n, row, vector):
        kind = "approve_external" if row["state"] == "external_wait" else "merge"
        approval = self.s.approval(n, kind, row["number"])
        require(approval and json.loads(approval["vector"]) == vector and not gate.check(self.paths, vector)
                and approval["binding_sha"] == files.digest(self.binding(n, row)), REVOKED)
        return approval

    def merge(self, n, row, report, vector, method):
        repo, target, number = row["repo"], row["target"], row["github_number"]
        hub, info = self.github[repo], P.repository(repo)
        binding = f"{number}:{row['head_sha']}:{row['base_sha']}"
        for kind in ("ready", "merge"):
            approval = self.approval(n, row, vector)
            require(method and 0 <= self.clock()-approval["at"] <= 900, REVOKED)
            pr = git.pull(hub, info, row)
            if pr["merged"]:
                return self.read_merge(n, row, pr, vector)
            base, tree, _, _ = git.preview(hub, row, pr, report["patches"][repo])
            require((base, tree) == (row["base_sha"], row["tree_sha"]) and git.method(hub, info, target) == method, CHANGED)
            def confirm():
                require(git.method(hub, info, target) == method, REVOKED)
                current = git.pull(hub, info, row)
                require(current["draft"] is (kind == "ready") and current["merged"] is False
                        and current["merge_commit_sha"] == pr["merge_commit_sha"]
                        and current["base"]["sha"] == base == git.ref(hub, target)
                        and current["mergeable"] is True
                        and (kind == "ready" or current["mergeable_state"] == "clean"), CHANGED)
            if kind == "ready":
                node = pr["node_id"]
                require(isinstance(node, str) and node)
                def call():
                    result = hub.ready(node)
                    require(result["id"] == node and result["isDraft"] is False, UNKNOWN)
                    return node
                self.write(n, repo, kind, target, binding, vector, node, call, pr=row["number"],
                           observed=node if pr["draft"] is False else None, precheck=confirm)
            else:
                require(pr["draft"] is False and pr["mergeable_state"] == "clean", CHANGED)
                payload = dict(sha=row["head_sha"], merge_method=method)
                self.write(n, repo, kind, target, binding, vector, payload,
                           lambda:hub.put(f"/pulls/{number}/merge", payload)["sha"], pr=row["number"], precheck=confirm)
        self.read_merge(n, row, git.pull(hub, info, row), vector)

    def read_merge(self, n, row, pr, vector):
        try:
            approval = self.approval(n, row, vector)
            require(_timestamp(pr["merged_at"]) >= approval["at"], CHANGED)
            version = git.merged(self.github[row["repo"]], row, pr)
        except ERRORS:
            self.s.cell(row, state="merge_unknown", reason="Đã gộp nhưng chưa khớp bản duyệt")
            raise Hold("Đã gộp nhưng chưa khớp bản duyệt")
        with self.s.tx():
            for op in self.s.all("SELECT * FROM operations WHERE pr=? AND kind='merge' AND status='unknown'",
                                 row["number"]):
                self.finish(op["op_key"], op["claim"], "done", version)
            self.s.cell(row, state="merged", merge_sha=version, merged_at=pr["merged_at"], reason=None)
            self.s.run("UPDATE approvals SET status='used' WHERE id=?", approval["id"])
            self.s.move(n, "merged")

    def live(self, n):
        return {r["env"]:dict(release_id=r["release_id"], verdict=r["status"], note=r["note"], at=r["at"])
                for r in self.s.all("SELECT * FROM live_checks WHERE ticket=? AND status!='void' ORDER BY rowid", n)}

    def deploy(self, n, row):
        repo, target, pr = P.repository(row["repo"]), row["target"], row["number"]
        hub = self.github[repo.key]
        last = self.s.one("SELECT * FROM deployments WHERE pr=? ORDER BY rowid DESC", pr)
        version, facts, error = row["merge_sha"], {}, None
        try:
            version = git.ref(hub, target)
            if version != row["merge_sha"]:
                comparison = hub.get(f"/compare/{row['merge_sha']}...{version}")
                require(comparison["status"] == "ahead" and comparison["base_commit"]["sha"] == row["merge_sha"],
                        "Đã đổi lịch sử nhánh")
                paths = json.loads(row["scope"])
                require(git.entries(hub, git.commit(hub, version)[0], paths) == git.entries(hub, row["tree_sha"], paths),
                        "Bản mới không còn nguyên bản sửa")
            pin = self.gates()["workflow_blob"][repo.key][target]
            facts = proof.observe(hub, repo, target, version, pin, self.now(), json.loads(last["proofs"]) if last else {})
            require(git.ref(hub, target) == version, CHANGED)
        except ERRORS as exc:
            error = reason(exc)
        ok = bool(facts.get("served")) and not error
        run = facts.get("run", {})
        with self.s.tx():
            if last and last["status"] == "verified" and (not ok or (version, run.get("id"), run.get("attempt")) !=
                    (last["merge_sha"], last["run_id"], last["attempt"])):
                self.s.run("UPDATE deployments SET status='unverified' WHERE pr=?", pr)
                self.s.run("UPDATE live_checks SET status='void' WHERE ticket=? AND (env=? OR env='master')", n, target)
                self.s.run("DELETE FROM releases WHERE ticket=?", n)
                self.s.void_approvals(n, "reply")
                (self.paths.view / "releases" / f"{n}.json").unlink(missing_ok=True)
                for other in self.s.links(n):
                    if not other["merge_sha"] and other["state"] in ("merging", "external_wait", "merge_wait"):
                        for kind in MERGES:
                            self.s.void_approvals(n, kind, other["number"])
                        self.s.cell(other, state="approval_void")
                        self.s.run("DELETE FROM deploy_slot WHERE pr=?", other["number"])
                self.pending.pop(n, None)
            first = last["first_seen"] if last and last["merge_sha"] == version else self.now()
            message = None if ok else error or "Đang đợi ba lần đọc giờ trang"
            if message and self.now()-first > (300 if error == proof.NO_RUN else 2100):
                message += " · Quá giờ chờ"
            self.s.replace("deployments", pr=pr, merge_sha=version, run_id=run.get("id"), attempt=run.get("attempt"),
                           status="verified" if ok else "waiting", proofs=json.dumps(facts),
                           first_seen=first, verified_at=self.now() if ok else None)
            self.s.cell(row, state="verified" if ok else "deploy_wait" if not error or error == proof.NO_RUN
                        else "deploy_unverified", reason=message)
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
                                 report_revision=self.s.ticket(n)["report_revision"], env=env, release_id=rid,
                                 versions=versions, store_id=self.store_id, vector=vector, at=self.now()))
            return False
        if check["status"] != "requested" or self.now()-check["at"] > 600:
            if check["status"] == "requested":
                self.s.run("UPDATE live_checks SET status='failed' WHERE request_id=?", check["request_id"])
            self.actions[n] = ["recheck"]
            self.s.move(n, "live_hold", reason="Chưa xác nhận hết lỗi")
            return False
        path = self.paths.inbox / f"live-{n}.json"
        if not path.exists():
            return False
        result = files.read_json(path, 65536, keys="schema number request_id env release_id state verdict note evidence at".split())
        if result["request_id"] != check["request_id"] or result["state"] != "done":
            return False
        require(result["number"] == n and result["release_id"] == rid and result["env"] == env
                and result["verdict"] in ("fixed", "still", "unsure") and result["evidence"]
                and isinstance(result["evidence"], (list, dict, str)) and check["at"] <= result["at"] <= self.now()
                and isinstance(result["note"], str) and not gate.check(self.paths, vector), "Thiếu bằng chứng kiểm trang")
        self.s.run("UPDATE live_checks SET status=?,note=? WHERE request_id=?", result["verdict"],
                   result["note"][:400], check["request_id"])
        self.s.update_ticket(n)
        return result["verdict"] == "fixed"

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
                            actions=[a for a in actions if a in MERGES] if row["state"] == "merge_wait" else [],
                            run_id=None, attempt=None, proofs={})
                dep = self.s.one("SELECT * FROM deployments WHERE pr=? ORDER BY rowid DESC", row["number"])
                if dep:
                    cell.update(run_id=dep["run_id"], attempt=dep["attempt"], proofs=json.loads(dep["proofs"]))
                if row["target"] == "staging" and row["carried"] and row["state"] == "merge_wait":
                    summary = f"Mang theo {row['carried']} thay đổi đã có trên master"
                    cell["reason"] = " · ".join(filter(None, (summary, cell["reason"])))
                prs.append(cell)
            blocked = any(p["merge_sha"] or p["state"] in ("merge_unknown", "merging", "approval_void") for p in prs)
            blocked = blocked or self.s.one("SELECT 1 FROM operations WHERE ticket=? AND status='unknown'", n)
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

    def settle_reply(self, n, rid):
        previous = self.s.one("SELECT * FROM sends WHERE ticket=?", n)
        if previous and previous["status"] != "not_sent":
            receipt = self.receipt(previous["outbox_id"])
            if not receipt and self.clock()-previous["at"] <= 90:
                return True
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
        if self.gates()["telegram_send"] is not True:
            self.s.void_approvals(n, "reply")
            self.s.update_ticket(n, content_changed=1, bump=False)
        t, draft = self.s.ticket(n), self.s.draft(n)
        vector["tickets"][str(n)]["reply"] = draft["reply_seq"]
        require(not gate.check(self.paths, vector), REVOKED)
        self.s.replace("releases", ticket=n, release_id=rid, versions=json.dumps(versions), checked_at=self.now())
        directory = self.paths.view / "releases"
        directory.mkdir(mode=0o750, exist_ok=True)
        files.write_json(directory / f"{n}.json", dict(schema=1, issue_id=t["issue_id"], release_id=rid, versions=versions,
                         verdict="fixed", vector=vector, at=self.now()))
        self.s.move(n, "reply_wait")
        if not t["source_sha"] and t["verify_id"]:
            receipt = self.receipt(t["verify_id"])
            if not receipt:
                raise Hold("Đang chờ xác nhận tin gốc")
            require(receipt["status"] == "verified" and SHA256.fullmatch(receipt["source_sha"]), "Chưa xác nhận tin gốc")
            t = self.s.update_ticket(n, source_sha=receipt["source_sha"], topic_id=receipt["topic_id"])
        kind = "send" if t["source_sha"] else "verify"
        approval = self.s.approval(n, "reply")
        origin = "owner" if approval else "auto"
        if kind == "send":
            if needs_description(self.frame, draft["text"]) or check_text(self.frame, draft["text"]):
                self.s.move(n, "reply_wait", reason="Cần duyệt mô tả trước khi gửi")
                return
            if not self.gates()["telegram_send"]:
                return
            if approval:
                require(approval["binding_sha"] == rid and json.loads(approval["vector"]) == vector
                        and 0 <= self.clock()-approval["at"] <= 900, REVOKED)
            elif previous or t["content_changed"]:
                self.actions[n] = ["approve_send"]
                return
        permit_id = secrets.token_hex(16)
        with gate.lock(self.paths), self.s.tx():
            item = self.entry(n)
            require(not gate.check(self.paths, vector) and item["report"]["revision"] == t["patch_sha"], REVOKED)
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

"""GĐ2 enrichment. Host capabilities are separate from the assistant's data-only requests.

Only validated previews are durable. No creation, publish, credentials or browser tools.
"""

from copy import deepcopy
from dataclasses import asdict
import json
import re
from uuid import uuid4

from . import codegraph_indexer as graph
from .code_catalog import normalize_vi
from .code_redact import is_denied
from .code_repro_worker_context import copy_case, CaseInputError
from .code_tools import ALLOWED_REFS, GITHUB_REPOS, CaseTools, ToolError, pin_targets
from .issue_format import redact, redact_public_ticket_text, sanitize
from .scenario_plans import _digest, _ref, latest_plan
from .ticket_templates import active


_CONTRACT = "triage-workflow/2"
_METHODS = ("context", "docs_lookup", "source_lookup", "ui_read")
_READS = ("find_modules", "get_module", "search_code", "list_dir", "read_file")
_ACTIONS = ("open_view", "select_tab", "filter_local", "read_value", "wait_for_signal", "capture_masked")
_PREDICATES = ("contains_item", "excludes_item", "value_equals", "visibility_equals", "count_equals")


def _require(ok, reason="invalid_request"):
    if not ok:
        raise ValueError(reason)


def _opaque(value):
    return type(value) is str and 0 < len(value) <= 192 and bool(
        re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*(?::[A-Za-z0-9_-]+)*", value))


def _fields(obj, required, optional=""):
    names = set(required.split())
    _require(type(obj) is dict and names <= obj.keys() <= names | set(optional.split()))


def _clean(value, limit=400):
    _require(type(value) is str and len(value) <= 4096)
    return " ".join(redact(redact_public_ticket_text(value)).split())[:limit]


def validate_case(case, *, grant, plan, objective, source_refs):
    """Compare a proposed read-only rehearsal with a separately compiled host grant."""
    def refs(values):
        return (type(values) is list and bool(values) and all(map(_opaque, values))
                and len(values) == len(set(values)))

    _require(type(grant) is dict and plan["intent"] == "bug" and grant.get("platform") == "Webapp"
             and grant.get("read_only") is True and grant.get("plan_digest") == plan["binding_digest"]
             and grant.get("objective_ref") == objective["id"] and objective in plan["objectives"], "ui_denied")
    case = deepcopy(case)
    _fields(case, "claim subject_ref role environment source_refs test_data_ref steps comparison "
            "mask_policy_ref expected_basis", "module_hint docs_refs")
    _require(case == grant.get("case_contract") and case["environment"] == "rehearsal"
             and case["expected_basis"] in ("approved_rule", "owner_confirmation", "reported_only"))
    _require(all(_opaque(case[k]) for k in ("claim", "subject_ref", "role", "test_data_ref",
                                             "mask_policy_ref", "module_hint") if k in case))
    _require(refs(case["source_refs"]) and case["source_refs"] == grant.get("source_refs")
             and set(case["source_refs"]) <= set(source_refs))
    if "docs_refs" in case:
        _require(refs(case["docs_refs"]) and set(case["docs_refs"]) <= set(source_refs))
    _require(type(case["steps"]) is list and 2 <= len(case["steps"]) <= 32)
    captures = []
    for step in case["steps"]:
        _fields(step, "action target_ref ready_ref observation_ref")
        _require(step["action"] in _ACTIONS and all(map(_opaque, step.values())))
        if step["action"] == "capture_masked":
            captures.append(step["observation_ref"])
    cmp = case["comparison"]
    _fields(cmp, "predicate positive_control_ref subject_ref before_ref after_ref inconclusive_if")
    _require(cmp["predicate"] in _PREDICATES and cmp["subject_ref"] == case["subject_ref"])
    _require(all(_opaque(v) for k, v in cmp.items() if k.endswith("_ref")))
    _require(_opaque(cmp["inconclusive_if"]) or refs(cmp["inconclusive_if"]))
    _require(cmp["positive_control_ref"] != cmp["subject_ref"] and cmp["before_ref"] != cmp["after_ref"]
             and captures == [cmp["before_ref"], cmp["after_ref"]])
    return case


def render_preview(plan, items, supplements):
    intent = plan["intent"]
    _require(intent in ("bug", "task", "feedback") and plan["output_template"] == intent + ".md")

    def unique(lines):
        return list(dict.fromkeys(line for line in lines if line))

    def safe(value):
        return sanitize(value, inline=True)

    facts = [f for f in plan["facts"] if f["name"] != "append"]
    facts.extend(f for delta in reversed(supplements) for f in delta["facts"])

    def fact(*names):
        return " · ".join(unique(safe(f["text"]) for f in facts if f["name"] in names))

    labels = {"expected": "kết quả mong đợi", "problem": "vấn đề gặp phải", "proposal": "đề xuất"}
    questions = ["Cần làm rõ " + labels.get(g["field"], "thông tin còn thiếu") + "." for g in plan["gaps"]]
    sources, hypotheses, criteria = [], [], []
    for goal, item in zip(plan["objectives"], items, strict=True):
        _require(goal["id"] == item["objective_ref"])
        sources.extend(safe(c) for c in item["citations"])
        if item["gaps"]:
            questions.append(item["question"])
        if item.get("acceptance"):
            criteria.append("Tiêu chí đề xuất — " + safe(item["acceptance"]))
        if item.get("assessment"):
            hypotheses.append("Nhận định cần kiểm tra — " + safe(item["assessment"]))

    evidence = " · ".join(unique(sources)) or "Chưa có nguồn đối chiếu độc lập."
    if any("limited_search" in i["gaps"] for i in items):
        evidence += " Chưa tìm thấy trong phạm vi đã tra. Cần kiểm tra thêm."
    if any("not_searched" in i["gaps"] or "source_unavailable" in i["gaps"] for i in items):
        evidence += " Chưa có kết quả tra cứu cho một số mục tiêu."
    if any("unapproved_document" in i["gaps"] for i in items):
        evidence += " Tài liệu còn chờ duyệt, chỉ dùng tham khảo."
    primary = {"bug": "observed", "task": "work", "feedback": "problem"}[intent]
    values = dict(summary=fact("object", primary) or fact("capability", "proposal") or "Cần bổ sung mô tả",
                  questions=unique(questions), original="", footer="Bản xem trước nội bộ · Chưa xuất bản")
    if intent == "bug":
        values.update(environment="Chưa xác định môi trường xảy ra lỗi.",
                      steps=["Chưa có bước tái hiện đã xác minh."],
                      expected=fact("expected") or "Chưa rõ kết quả mong đợi.",
                      actual="Theo người báo — " + fact("observed"), evidence=evidence,
                      notes=unique(["Chưa có kết luận tái hiện.", fact("append"), *hypotheses, *criteria]))
    elif intent == "task":
        values.update(work=fact("work", "append"), scope_in=fact("object"),
                      task_evidence=" · ".join(unique([evidence, *hypotheses])),
                      done=unique([fact("expected"), *criteria]))
    else:
        values.update(problem=fact("problem"), proposal=fact("proposal", "capability"), acceptance=unique(criteria),
                      context=" · ".join(unique([fact("append"), evidence, *hypotheses])))
    return active().render(plan["output_template"], "body", values)


def _ensure(db):
    db.execute("""CREATE TABLE IF NOT EXISTS rules_scenario_rounds (
        job_id TEXT NOT NULL, version INTEGER NOT NULL, topic_id TEXT NOT NULL,
        revision INTEGER NOT NULL, binding TEXT NOT NULL, authority TEXT NOT NULL,
        input_digest TEXT NOT NULL, operation_id TEXT NOT NULL UNIQUE, deadline REAL NOT NULL,
        calls INTEGER NOT NULL DEFAULT 0, result_ref TEXT, preview TEXT,
        PRIMARY KEY(job_id,version), FOREIGN KEY(topic_id,revision)
            REFERENCES rules_scenario_plans(topic_id,revision) ON DELETE CASCADE)""")


def _head(db, job):
    return db.execute("""SELECT * FROM rules_scenario_rounds WHERE job_id=?
        ORDER BY version DESC LIMIT 1""", (job,)).fetchone()


def _result(row):
    if row is None or row["preview"] is None:
        return None
    result = json.loads(row["preview"])
    _require(row["input_digest"] == _digest([row["job_id"], row["binding"], row["version"], row["operation_id"]])
             and all(result[k] == row[k] for k in ("job_id", "version", "revision")), "invalid_receipt")
    _require(row["result_ref"] == _ref("result", row["input_digest"], result), "invalid_receipt")
    return result


def _v1(db, topic, config, plan, pins, knowledge):
    """Reuse the GĐ1 job validator. A run suggests where to look but cannot supply a verdict."""
    if not pins or plan["intent"] == "feedback" or not knowledge:
        return None
    rows = db.execute("""SELECT j.*, r.run_id, r.pins, r.result, r.catalog_sha
        FROM code_repro_jobs j JOIN code_repro_runs r ON r.job_id=j.job_id AND j.worker_epoch=r.worker_epoch
        LEFT JOIN rules_creation_intents i ON i.intent_id=j.intent_id
        JOIN rules_scenario_plans p ON p.topic_id=? AND p.revision=?
        WHERE j.repo=? AND j.repo=r.repo AND j.issue_number IS r.issue_number AND j.status='done'
          AND r.outcome='ok' AND ((j.kind='create' AND i.topic_id=? AND p.revision=1)
          OR (j.kind='followup' AND p.revision>1 AND j.append_chat_id=json_extract(p.proof,'$[0]')
          AND j.append_message_id=json_extract(p.proof,'$[1]'))) LIMIT 2""",
        (topic, plan["revision"], config.gh_repo, topic)).fetchall()
    if len(rows) != 1:
        return None
    row = rows[0]
    try:
        if copy_case(db, config, row).kind != plan["intent"]:
            return None
        source_refs = {_ref("source", *key) for key in json.loads(row["source_refs"])}
        expected = {s for f in plan["facts"] if row["kind"] == "create" or f["name"] == "append"
                    for s in f["basis_refs"]}
        raw, result = json.loads(row["pins"]), json.loads(row["result"])
        if not expected <= source_refs or not isinstance(result, dict) or not isinstance(raw, dict):
            return None
        if row["kind"] == "followup" and source_refs != expected:
            return None
        if (raw.pop("_knowledge", None) != dict(sha=knowledge.sha, mode=knowledge.mode,
                                               catalog_repo_sha=knowledge.catalog_repo_sha)
                or row["catalog_sha"] != knowledge.catalog.sha256 or not raw
                or any(k not in pins or pin != asdict(pins[k]) for k, pin in raw.items())):
            return None
        modules = [m["id"] for m in result.get("modules", []) if m.get("target") in raw and _opaque(m["id"])]
        return dict(v1_job_id=row["job_id"], v1_run_id=row["run_id"], module_hints=modules[:3], digest=_digest(list(row)))
    except (CaseInputError, KeyError, ValueError, TypeError, AttributeError):
        return None


class ScenarioSession:
    """The Listener creates this object. Expose only the five data methods to the assistant."""

    def __init__(self, pipeline, topic_id, *, authorize, readers=None, status_path=None,
                 projection_path=None, documents=(), affected=(), expected_version=None, cancel=None):
        self._store, self._topic, self._authorize = pipeline.store, topic_id, authorize
        self._config = pipeline.config
        self._repo = pipeline.config.gh_repo
        self._cancel = cancel
        self._readers = dict(readers or {})
        self._status, self._projection = status_path, projection_path
        self._documents = deepcopy(list(documents))
        self._policy = deepcopy(authorize())
        _fields(self._policy, "actor role policy_ref methods", "grants qa_scope")
        _require(self._policy["role"] == "assistant" and _opaque(self._policy["actor"])
                 and _opaque(self._policy["policy_ref"]), "unauthorized")
        intake = pipeline.scenario_context(topic_id)
        _require(intake is not None, "no_handoff")
        self._plan = intake.inspect_case()["plan"]
        self._objectives = {o["id"]: o for o in self._plan["objectives"]}
        methods = self._policy["methods"]
        _require(type(methods) is dict and set(methods) == self._objectives.keys()
                 and all(type(v) is list and "context" in v and set(v) <= set(_METHODS)
                         for v in methods.values()), "topic_access_incomplete")
        can_read = any(set(v) & {"docs_lookup", "source_lookup"} for v in methods.values())
        if not can_read:
            self._readers, self._documents, self._projection, readers = {}, [], None, None
        self._pins = pin_targets(self._readers, self._commits()) if self._readers else {}
        self._hints = self._graph()
        self._tools = {}
        self._proofs = {}
        self._attempts = {}
        self._proposals = {}
        self._affected = sorted(set(affected))
        if readers is not None and any("source_lookup" in v for v in methods.values()):
            intake.load_tools(settings=pipeline.config.code_repro, repo=self._repo,
                              readers=self._readers, pins=self._pins, cancel=cancel)
        self._case = intake.inspect_case()
        self._case["supplements"] = intake.supplements()
        self._knowledge = intake._knowledge
        self._catalog = self._knowledge.catalog if self._knowledge is not None else None
        self._template_sha = active().fingerprint
        _require(not self._affected or (self._plan["state"] == "APPEND"
                                      and set(self._affected) <= self._objectives.keys()))
        self.job_id = _ref("job", self._repo, self._plan["topic_ref"], self._plan["decision_ref"])
        self._authority = _digest([_CONTRACT, self._repo, self._policy, self._documents,
                                   {k: asdict(v) for k, v in self._pins.items()}, self._hints,
                                   self._case["knowledge_sha"], self._case["guidance"], self._template_sha])
        self._check_external()
        with self._store.transaction() as db:
            _ensure(db)
            self._v1 = self._check_plan(db)
            self._binding = _digest([self._plan["binding_digest"], self._authority, self._v1, self._affected])
            previous = _head(db, self.job_id)
            version = previous["version"] if previous else 0
            now = self._store.clock().timestamp()
            if expected_version is not None:
                _require(type(expected_version) is int and version == expected_version, "stale_version")
            changed = previous is None or previous["binding"] != self._binding
            if changed or (previous["preview"] is None and now >= previous["deadline"]):
                if not changed:
                    attempts = db.execute("""SELECT count(*) FROM rules_scenario_rounds
                        WHERE job_id=? AND binding=?""", (self.job_id, self._binding)).fetchone()[0]
                    _require(attempts < 3, "retry_budget")
                # Superseding a scope on one intake revision requires an explicit CAS by the host.
                if previous and previous["revision"] == self._plan["revision"] and changed:
                    _require(expected_version == version, "replace_requires_version")
                version += 1
                op = uuid4().hex
                digest = _digest([self.job_id, self._binding, version, op])
                db.execute("""INSERT INTO rules_scenario_rounds(job_id,version,topic_id,revision,binding,
                    authority,input_digest,operation_id,deadline,calls) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                    (self.job_id, version, topic_id, self._plan["revision"], self._binding,
                     self._authority, digest, op, now + 300, 0 if changed else previous["calls"]))
            self.version = version
            self._reuse = self._prior_items(db)

    def _commits(self):
        if not self._readers:
            return {}
        _require(self._status is not None, "missing_sync")
        sync = graph.read_ready_sync_status(self._status)
        return {k: sync.repos[GITHUB_REPOS[k]].refs[ALLOWED_REFS[k]] for k in self._readers}

    def _graph(self):
        if not self._projection:
            return {}
        projection = graph.read_projection(self._projection, {k: p.sha40 for k, p in self._pins.items()})
        if not projection:
            return {}
        return {k: [a for a in v["anchors"] if a.get("status") == "observed"]
                for k, v in projection["targets"].items()}

    def _check_external(self):
        _require(self._authorize() == self._policy and active().fingerprint == self._template_sha, "authority_changed")
        _require(not self._cancel or not self._cancel.is_set(), "cancelled")
        _require(self._commits() == {k: p.sha40 for k, p in self._pins.items()}
                 and self._hints == self._graph(), "source_changed")

    def _check_plan(self, db):
        plan = latest_plan(db, self._topic)
        _require(plan == self._plan, "stale_plan")
        return _v1(db, self._topic, self._config, plan, self._pins, self._knowledge)

    def _prior_items(self, db):
        if self._plan["state"] != "APPEND":
            return {}
        old = db.execute("""SELECT * FROM rules_scenario_rounds WHERE job_id=? AND revision=?
            ORDER BY version DESC LIMIT 1""", (self.job_id, self._plan["revision"] - 1)).fetchone()
        result = _result(old)
        if (not result or result["binding_digest"] != self._plan["previous_digest"]
                or result["intent"] != self._plan["intent"] or result["topic_ref"] != self._plan["topic_ref"]):
            return {}
        carry = {}
        for item in result["items"]:
            key = item["objective_ref"]
            if (key in self._objectives and key not in self._affected and item["scope"] == self._item_scope(item)
                    and self._methods(key) == item["allowed"] and item["method"] != "ui_read"
                    and item["basis_refs"] == self._objectives[key]["basis_refs"]
                    and item["status"] in ("documented", "located", "context_only", "unverified")):
                carry[key] = dict(item, reused_from=result["revision"])
        return carry

    def _item_scope(self, item):
        # A change outside this goal cannot authorize new capabilities or discard its existing gap.
        identity = [self._policy[k] for k in ("actor", "role", "policy_ref")]
        if item["method"] == "context":
            return _digest(identity)
        if not item["proofs"]:
            return self._scope()
        targets = {p["target"] for p in item["proofs"].values()}
        return _digest([identity, {k: asdict(v) for k, v in self._pins.items() if k in targets},
                        self._documents if item["method"] == "docs_lookup" else self._case["knowledge_sha"],
                        self._case["guidance"], self._v1])

    def _scope(self):
        return _digest([self._policy["actor"], self._policy["role"], self._policy["policy_ref"],
                        {k: asdict(v) for k, v in self._pins.items()}, self._documents,
                        self._case["knowledge_sha"], self._case["guidance"], self._hints, self._v1])

    def _methods(self, key):
        return sorted(self._policy["methods"].get(key, ()))

    def _current(self, db, *, allow_done=False):
        _require(self._check_plan(db) == self._v1, "v1_changed")
        _require(self._prior_items(db) == self._reuse, "previous_result_changed")
        row = _head(db, self.job_id)
        _require(row and row["version"] == self.version and row["binding"] == self._binding
                 and row["input_digest"] == _digest([self.job_id, self._binding, self.version, row["operation_id"]]),
                 "stale_version")
        if row["preview"] is not None:
            _require(allow_done, "already_sealed")
        else:
            _require(self._store.clock().timestamp() < row["deadline"], "expired")
        return row

    def _live(self, *, spend=False, allow_done=False):
        self._check_external()
        with self._store.transaction() as db:
            row = self._current(db, allow_done=allow_done)
            if spend:
                _require(row["calls"] < 12, "read_budget")
                db.execute("UPDATE rules_scenario_rounds SET calls=calls+1 WHERE operation_id=?",
                           (row["operation_id"],))
            return row

    def _identity(self, job_id, expected_version):
        _require(job_id == self.job_id and type(expected_version) is int and expected_version == self.version,
                 "stale_version")

    def next(self, job_id, expected_version):
        self._identity(job_id, expected_version)
        row = self._live(allow_done=True)
        return dict(job_id=job_id, version=self.version, revision=self._plan["revision"],
                    operation_id=row["operation_id"], deadline=row["deadline"], input_digest=row["input_digest"],
                    contract_version=_CONTRACT, decision_ref=self._plan["decision_ref"], topic_ref=self._plan["topic_ref"],
                    binding_digest=self._plan["binding_digest"], reads_left=12-row["calls"],
                    tools=[] if row["preview"] else ["inspect_case", "search_source", "propose_case"],
                    objectives=[k for k in self._objectives if k not in self._reuse],
                    carried=list(self._reuse), preview=_result(row), publication=False)

    def _qa_draft(self):
        scope = self._policy.get("qa_scope")
        if not self._v1 or not scope or self._plan["intent"] != "bug":
            return None
        from .runtime_scope import preview_qa_draft

        _fields(scope, "actor route", "action_ids")
        draft = preview_qa_draft(self._store, self._config, self._catalog,
                                 job_id=self._v1["v1_job_id"], run_id=self._v1["v1_run_id"],
                                 status_path=self._status, **scope)
        self._live()
        return asdict(draft)

    def inspect_case(self):
        self._live()
        case = deepcopy(self._case)
        if not any("source_lookup" in self._methods(k) for k in self._objectives):
            case.update(guidance=None, reads=())
            return dict(case, v1=None, methods=deepcopy(self._policy["methods"]),
                        source_pins={}, graph_hints={}, graph_is_evidence=False)
        return dict(case, v1=deepcopy(self._v1), qa_draft=self._qa_draft(), methods=deepcopy(self._policy["methods"]),
                    source_pins={k: p.sha40 for k, p in self._pins.items()},
                    graph_hints=deepcopy(self._hints), graph_is_evidence=False)

    def _document(self, doc, query):
        _fields(doc, "target path terms approved")
        target, path = doc["target"], doc["path"]
        _require(target in self._pins and path.startswith("docs/") and path.endswith(".md")
                 and not is_denied(path) and ".." not in path.split("/"), "invalid_document")
        lines = self._readers[target].read_file(self._pins[target].sha40, path, cancel=self._cancel)
        terms = [normalize_vi(t) for t in (query, *doc["terms"]) if t.strip()]
        # An alias is a selection hint only, not proof of the requested capability.
        terms = [terms[0]] + (terms[1:] if terms[0] in terms[1:] else [])
        match = next((i for i, s in enumerate(lines) if any(t in normalize_vi(s) for t in terms)), None)
        if match is None:
            return None
        return dict(target=target, path=path, lines=lines[match:match+5],
                    approved=doc["approved"] is True, **{"from": match+1, "to": min(match+5, len(lines))})


    def _proof(self, key, method, data):
        target = data["target"]
        sha = self._pins[target].sha40
        _require(data["lines"] and data.get("sha", sha) == sha)
        lines = [_clean(line[:4096], 500) for line in data["lines"]]
        loc = {k: data[k] for k in ("target", "path", "from", "to")}
        loc.update(sha=sha, method=method, excerpt_digest=_digest(lines), approved=data.get("approved", False))
        evidence = _ref("evidence", self.job_id, self._plan["binding_digest"], key, self._scope(), loc)
        self._proofs[evidence] = (key, loc)
        return dict(ref=evidence, location=deepcopy(loc), untrusted_lines=lines)

    def search_source(self, objective_ref, name, args):
        """Suggestions never mint evidence. Only an authorized Git read produces a citation."""
        _require(_opaque(objective_ref) and objective_ref in self._objectives and objective_ref not in self._reuse)
        _require(type(args) is dict and type(name) is str and name in (*_READS, "docs_lookup"), "unsupported_tool")
        method = "docs_lookup" if name == "docs_lookup" else "source_lookup"
        _require(method in self._methods(objective_ref), "read_denied")
        args = deepcopy(args)
        self._live(spend=True)
        data = None
        searched = False
        result = {"gap": "source_unavailable"}
        if name == "docs_lookup":
            _fields(args, "query")
            query = _clean(args["query"], 160)
            _require(query and args["query"] == query)
            for index, doc in enumerate(sorted(self._documents, key=lambda d: d["approved"] is not True)):
                if index:
                    self._live(spend=True)
                try:
                    data = self._document(doc, query)
                    searched = True
                except ToolError:
                    continue
                if data is not None:
                    break
        elif self._catalog is not None:
            if objective_ref not in self._tools:
                self._tools[objective_ref] = CaseTools(self._readers, self._pins, self._catalog, cancel=self._cancel)
            tools = self._tools[objective_ref]
            result = tools.call(name, args)
            searched = name == "search_code" and result.get("ok") and not result["untrusted_data"].get("hits")
            if name == "read_file" and result.get("ok") and result["tool"] == "read_file":
                page = result["untrusted_data"]
                if page["lines"] and all(tools.ledger.proven(page["target"], page["path"], page[k])
                                         for k in ("from", "to")):
                    data = page
        self._live()
        if data:
            self._attempts[objective_ref, method] = "no_citation"
            return self._proof(objective_ref, method, data)
        if searched:
            self._attempts[objective_ref, method] = "limited_search"
            if name == "docs_lookup":
                return {"gap": "limited_search"}
        else:
            self._attempts.setdefault((objective_ref, method), "source_unavailable" if not result.get("ok") else "not_searched")
        return result

    def _item(self, request):
        _fields(request, "objective_ref method", "refs assessment acceptance case_contract optional")
        key, method = request["objective_ref"], request["method"]
        _require(_opaque(key) and key in self._objectives and method in _METHODS)
        goal = self._objectives[key]
        refs = request.get("refs", [])
        _require(type(refs) is list and all(_opaque(r) for r in refs) and len(refs) == len(set(refs)))
        _require(method != "context" or not refs)
        _require("case_contract" not in request or method == "ui_read")
        _require(type(request.get("optional", False)) is bool)
        proofs = {}
        for ref in refs:
            _require(ref in self._proofs and self._proofs[ref][0] == key, "unbound_evidence")
            proofs[ref] = self._proofs[ref][1]
        allowed = self._methods(key)
        base = [s for s in self._plan["scenarios"] if s["objective_ref"] == key]
        scenario = next((s for s in base if s["method"] == method), base[0])
        sid = scenario["scenario_id"] if scenario["method"] == method else key + "." + method
        item = dict(objective_ref=key, scenario_id=sid, question=scenario["question"],
                    completion_criteria=scenario["completion_criteria"],
                    method=method, basis_refs=goal["basis_refs"], allowed=allowed,
                    proofs=proofs, status="context_only", gaps=[], citations=[], runtime="not_applicable")
        if method not in allowed:
            _require(not refs and not ({"assessment", "acceptance", "case_contract"} & request.keys()),
                     "forbidden_payload")
            item.update(status="unverified", gaps=["permission_denied"])
        elif method == "ui_read":
            if not proofs or not any(p["target"] == "fe_webapp" and p["method"] == "source_lookup"
                                     for p in proofs.values()):
                item.update(status="unverified", gaps=["source_required"])
            elif not self._policy.get("grants", {}).get(key):
                item.update(status="unverified", gaps=["ui_grant_missing"])
            else:
                contract = validate_case(request.get("case_contract"), grant=self._policy["grants"][key],
                                         plan=self._plan, objective=goal, source_refs=refs)
                _require(set(contract["source_refs"]) == set(refs))
                docs = {r for r, p in proofs.items() if p["method"] == "docs_lookup"}
                _require(set(contract.get("docs_refs", [])) <= docs)
                if contract["expected_basis"] == "approved_rule":
                    _require(any(proofs[r]["approved"] for r in contract.get("docs_refs", [])))
                draft = self._qa_draft()
                scope = self._policy.get("qa_scope")
                wrong_role = scope is not None and (type(scope) is not dict or scope.get("actor") != contract["role"])
                if wrong_role or (self._v1 and (not draft or draft["reason"] != "template_review"
                        or (contract.get("module_hint") and contract["module_hint"] not in draft["candidates"]))):
                    item.update(status="unverified", gaps=["qa_scope_unverified"])
                else:
                    item.update(status="awaiting_ui", runtime="rehearsal_preview", case_contract=contract,
                                gaps=["observation_required"])
        elif method != "context":
            _require(all(p["method"] == method for p in proofs.values()), "wrong_evidence_method")
            if not proofs:
                item.update(status="unverified", gaps=[self._attempts.get((key, method), "not_searched")])
            else:
                item["status"] = "documented" if method == "docs_lookup" else "located"
                if method == "docs_lookup" and not all(p["approved"] for p in proofs.values()):
                    item["gaps"].append("unapproved_document")
        if method == "ui_read" and item["status"] == "unverified":
            item["runtime"] = "skipped" if request.get("optional") else "blocked"
        for p in proofs.values():
            item["citations"].append(f'{p["target"]} / {p["path"]} L{p["from"]}–{p["to"]} ({p["sha"][:12]})')
        for field in ("assessment", "acceptance"):
            if field in request:
                item[field] = _clean(request[field])
        item["scope"] = self._item_scope(item)
        return item

    def propose_case(self, steps):
        """The assistant proposes methods, never a verdict, event, target or publication."""
        row = self._live()
        _require(type(steps) is list and len(steps) + len(self._reuse) == len(self._objectives))
        by_id = dict(self._reuse)
        for step in steps:
            item = self._item(step)
            _require(item["objective_ref"] not in by_id, "duplicate_objective")
            by_id[item["objective_ref"]] = item
        _require(by_id.keys() == self._objectives.keys(), "incomplete_plan")
        items = [by_id[k] for k in self._objectives]
        result = dict(job_id=self.job_id, version=self.version, intent=self._plan["intent"],
                      topic_ref=self._plan["topic_ref"], decision_ref=self._plan["decision_ref"],
                      revision=self._plan["revision"], binding_digest=self._plan["binding_digest"],
                      source_scope=self._scope(), source_pins={k: asdict(v) for k, v in self._pins.items()},
                      knowledge_sha=self._case["knowledge_sha"], policy_ref=self._policy["policy_ref"],
                      actor_ref=_ref("actor", self._policy["actor"]), output_template=self._plan["output_template"],
                      v1=self._v1, target_ref=self._plan.get("target_ref"), items=items,
                      carried=list(self._reuse), changed=[k for k in by_id if k not in self._reuse],
                      publication=False, write_owner="Listener", body=render_preview(self._plan, items, self._case["supplements"]))
        result["route"] = ("hold" if any(i["runtime"] == "blocked" for i in items)
                           else "ui_review" if any(i["status"] == "awaiting_ui" for i in items)
                           else "analysis")
        result_ref = _ref("result", row["input_digest"], result)
        self._proposals = {result_ref: deepcopy(result)}
        return dict(result_ref=result_ref, preview=deepcopy(result))

    def submit(self, job_id, expected_version, operation_id, input_digest, result_ref):
        self._identity(job_id, expected_version)
        self._check_external()
        with self._store.transaction() as db:
            row = self._current(db, allow_done=True)
            _require(row["operation_id"] == operation_id and row["input_digest"] == input_digest
                     and _opaque(result_ref), "wrong_operation")
            if row["preview"] is not None:
                _require(row["result_ref"] == result_ref, "already_sealed")
                return _result(row)
            proposal = self._proposals.get(result_ref)
            _require(proposal and result_ref == _ref("result", input_digest, proposal), "unbound_result")
            changed = db.execute("""UPDATE rules_scenario_rounds SET result_ref=?,preview=?
                WHERE operation_id=? AND input_digest=? AND preview IS NULL""",
                (result_ref, json.dumps(proposal, ensure_ascii=False), operation_id, input_digest)).rowcount
            _require(changed == 1, "already_sealed")
            return deepcopy(proposal)

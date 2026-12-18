"""One active GĐ2 version per issue. The database owns state. Ticket folders hold private working notes."""
import json
import logging
import re
import secrets

from . import bug_actor, gd2_scenario, gd2_assessment, gd2_intake, gd2_toolbox
from .published_evidence import digest
from .scenario_enrichment import _require
from .scenario_plans import _digest

LOG = logging.getLogger(__name__)


def capabilities(worker, conn, row):
    """Missing, expired or unusable browser capabilities cannot disable source analysis."""
    if not worker.toolbox.may_observe(json.loads(row["intake"])["intent"]):
        return None, ()
    try:
        policy = worker._policy()
        if not policy["start"] <= worker.clock() < policy["end"] or worker._budget_used(policy):
            return None, ()
        root = gd2_intake.root_for(conn, row["repo"], row["issue_number"], row["topic_id"],
                                   worker.config.telegram.ops_chat_id)
        gd2_intake.verify(conn, root, worker.config, worker.toolbox, policy)
        if "dynamic" in policy:
            return policy, policy["dynamic"]
        return policy, worker._options(policy)
    except (OSError, TypeError, ValueError, KeyError):
        return None, ()


def _replace(store, repo, root, old, binding, now):
    number, topic = root["issue_number"], root["topic_id"]
    binding["case_ref"] = "case_" + secrets.token_hex(16)
    if old is None:
        store.enqueue(repo, number, topic, now, intake=binding)
        return
    previous = json.loads(old["intake"] or "{}")
    # Do not recycle ambiguous or legacy work, even when a later revision appears.
    if previous.get("toolbox") != binding["toolbox"] and (
            old["state"] not in ("published", "skipped") or previous.get("delta") == binding["delta"]
            or any(previous.get(k) != binding[k] for k in ("actor", "repo_id", "ops"))):
        return
    if (not previous.get("toolbox") or topic != old["topic_id"]
            or any(previous[key] != binding[key] for key in ("origin", "intent", "target", "since"))
            or binding["revision"] <= previous["revision"]
            or (previous["delta"] == binding["delta"] and
                (old["state"] == "published"
                 or old["state"] not in ("queued", "planned") and old["reason"] != "stale_binding"))
            or store.unfinished_capture(repo, number)[1] is not None
            or (old["state"] != "published" and (old["edit_sha"] is not None or old["uploads"] is not None))
            or (old["state"] == "published" and (not old["published_sha"] or not old["section_sha"]
                or old["edit_sha"] not in (None, old["published_sha"])))):
        return
    with store.db:
        store.db.execute("BEGIN IMMEDIATE")
        store.db.execute("""CREATE TABLE IF NOT EXISTS gd2_case_history(
            repo TEXT NOT NULL, issue_number INTEGER NOT NULL, revision INTEGER NOT NULL, receipt TEXT NOT NULL,
            PRIMARY KEY(repo, issue_number, revision))""")
        store.db.execute("INSERT INTO gd2_case_history VALUES(?,?,?,?)",
                         (repo, number, previous["revision"], json.dumps(dict(old), sort_keys=True)))
        changed = store.db.execute("""UPDATE gd2_jobs SET state='queued',reason=NULL,attempts=0,plan=NULL,
            result=NULL,verdict=NULL,uploads=NULL,edit_sha=NULL,before_sha=NULL,after_sha=NULL,
            intake=?,created_at=?,updated_at=? WHERE repo=? AND issue_number=? AND intake=? AND state=?""",
            (json.dumps(binding), now, now, repo, number, old["intake"], old["state"])).rowcount
        _require(changed == 1)


def discover(worker, conn, now):
    box, repo, store = worker.toolbox, worker.config.gh_repo, worker.store
    _require(gd2_toolbox.load() == box)
    for root in gd2_intake.heads(conn, worker.config, box.since):
        number = root["issue_number"]
        try:
            old = store.get(repo, number)
            if old:
                version, = conn.execute("SELECT max(revision) FROM rules_scenario_plans WHERE topic_id=?",
                                        (root["topic_id"],)).fetchone()
                if version <= json.loads(old["intake"] or "{}").get("revision", version):
                    continue
            binding = gd2_intake.verify(conn, root, worker.config, box, None)
            _replace(store, repo, root, old, binding, now)
        except Exception as exc:
            LOG.warning("gd2 intake issue=%s held (%s)", number, type(exc).__name__)


def _source_digest(binding, receipt):
    return _digest([binding["case_ref"], binding["binding_digest"], receipt["started_at"],
                    receipt["module"], receipt["query"], receipt["source_pins"], receipt["knowledge_sha"],
                    receipt["assessment"]])


_RECOVERABLE = ("source_no_match", "source_unavailable", "unproven_source")


def _failure(binding, step, reason):
    item = dict(module=step["module"], query=step["query"], reason=reason)
    item["digest"] = _digest(["failed-read/v1", binding["case_ref"], binding["binding_digest"],
                              step["started_at"], step["source_pins"], step["knowledge_sha"], item])
    return item


def _valid_failure(binding, step, item):
    if (type(item) is not dict or item.get("reason") not in _RECOVERABLE
            or type(item.get("module")) is not dict or type(item.get("query")) is not str
            or item["module"].get("target") not in step["source_pins"]
            or not item["module"].get("id") or not item["query"].strip()):
        return False
    failed = dict(step, module=item["module"], query=item["query"])
    return item == _failure(binding, failed, item["reason"])


def _finish(receipt, case):
    if "read_failure" in receipt:
        return dict(blocked=receipt["read_failure"]["reason"])
    return dict(receipt["assessment"], facts=gd2_assessment.reports(case))


def _valid_source(binding, step):
    result = step.get("assessment")
    target = step["module"]["target"]
    return (type(result) is dict and result.get("method") == "source_lookup"
            and result.get("binding_digest") == binding["binding_digest"]
            and result.get("target") == target and result.get("module") == step["module"]["id"]
            and target in step["source_pins"] and result.get("source_sha") == step["source_pins"][target]
            and result.get("knowledge_sha") == step["knowledge_sha"]
            and _source_digest(binding, step) == step.get("source_digest"))


def _progress_hash(binding):
    return _digest(["gd2-progress/v1", binding["case_ref"], binding["binding_digest"],
                    binding.get("invocation"), binding.get("reading")])


def fresh(worker, conn, row, policy):
    bound = json.loads(row["intake"])
    if ("invocation" in bound or "reading" in bound) and bound.get("progress_hash") != _progress_hash(bound):
        return False
    bound.pop("progress_hash", None)
    pending = bound.pop("reading", None)
    if pending and (row["state"] != "queued" or worker.clock() >=
                    pending["started_at"] + gd2_toolbox.LIMITS.run_seconds):
        return False
    ref = bound.pop("case_ref")
    invocation = bound.pop("invocation", None)
    if not re.fullmatch(gd2_assessment.CASE_PATTERN, ref) or gd2_toolbox.load() != worker.toolbox:
        return False
    root = gd2_intake.root_for(conn, row["repo"], row["issue_number"], row["topic_id"],
                               worker.config.telegram.ops_chat_id)
    current = gd2_intake.verify(conn, root, worker.config, worker.toolbox, policy)
    if invocation:
        for key in ("read_failure", "previous_failure"):
            if key in invocation and not _valid_failure(dict(bound, case_ref=ref), invocation, invocation[key]):
                return False
        if "read_failure" in invocation:
            failure = invocation["read_failure"]
            if (invocation["view"] or "assessment" in invocation or "source_digest" in invocation
                    or invocation["module"] != failure["module"] or invocation["query"] != failure["query"]):
                return False
        if "previous_failure" in invocation:
            prev = invocation["previous_failure"]
            if "previous_source" in invocation or (not invocation["view"] and gd2_assessment.same_read(
                    prev, invocation["module"], invocation["query"])):
                return False
        if "finished" in invocation and (invocation["finished"] is not True or invocation.get("view")
                                          or not ("assessment" in invocation or "read_failure" in invocation)):
            return False
        if "previous_source" in invocation:
            previous = invocation["previous_source"]
            if (type(previous) is not dict or set(previous) != {"module", "query", "assessment", "source_digest"}
                    or not _valid_source(dict(bound, case_ref=ref), dict(invocation, **previous))):
                return False
        if "assessment" in invocation or "source_digest" in invocation:
            if not _valid_source(dict(bound, case_ref=ref), invocation):
                return False
        if invocation.get("view"):
            if (not worker.toolbox.may_observe(bound["intent"]) or policy is None
                    or invocation.get("policy") != bug_actor.digest(policy)):
                return False
            view = {k: v for k, v in invocation["view"].items() if k != "module"}
            if view["action"] == "scenario":
                view = invocation["view"]
                if (invocation["action"] != 1 or invocation["module"]["target"] != "fe_webapp"
                        or view["module"] != invocation["module"]["id"]):
                    return False
                try:
                    gd2_scenario.validate(view, policy["dynamic"])
                    if view["write"] != "none":
                        gd2_scenario.original_request(conn, row["topic_id"], bound["revision"], view, ref)
                except (KeyError, TypeError, ValueError):
                    return False
            elif view not in worker._options(policy):
                return False
        elif policy is not None or invocation.get("action") != 0:
            return False
        if row["plan"]:
            plan = json.loads(row["plan"])
            if (plan.get("binding_digest") != bound["binding_digest"]
                    or plan.get("template") != invocation["template"]
                    or invocation["intent"] != bound["intent"]
                    or plan.get("source_sha") != invocation["source_pins"].get(plan.get("target"))
                    or plan.get("knowledge_sha") != invocation["knowledge_sha"]
                    or plan.get("module") != invocation["module"]["id"]
                    or plan.get("method") != ("ui_read" if invocation["action"] else "source_lookup")):
                return False
            if "assessment" in invocation:
                evidence = invocation["assessment"]
                if (plan.get("target") != evidence["target"]
                        or any(plan.get(k) != evidence[k] for k in
                               ("source_path", "source_line", "proof_ref", "excerpt_digest"))
                        or (not invocation["view"] and
                            (not invocation.get("finished") or plan.get("findings") != evidence["findings"]))):
                    return False
            if invocation["action"] and view["action"] == "scenario":
                if plan.get("action") != "scenario" or plan.get("scenario") != view or plan["target"] != "fe_webapp":
                    return False
            elif invocation["action"] and (view["path"] != plan["source_path"]
                    or any(plan.get(k) != v for k, v in view.items() if k != "path")):
                return False
    if current != bound:
        # A completed APPEND can overtake the first QA read after a lost Save response.
        # Only the existing reservation may be read back. The old version never gains a
        # write through this exception. verify() above validated the entire chain.
        if (row["state"] not in ("planned", "uploaded") or row["edit_sha"] is None or not invocation
                or current["revision"] <= bound["revision"]):
            return False
        ancestor, = conn.execute("""SELECT payload FROM rules_scenario_plans
            WHERE topic_id=? AND revision=?""", (row["topic_id"], bound["revision"])).fetchone()
        if (json.loads(ancestor)["binding_digest"] != bound["binding_digest"]
                or any(current.get(k) != v for k, v in bound.items()
                       if k not in ("revision", "delta", "binding_digest"))):
            return False
    if not invocation:
        return row["state"] == "queued" and worker.clock() < row["created_at"] + 60 * gd2_toolbox.LIMITS.queue_minutes
    expected_tool = gd2_assessment.tool_name(invocation.get("view"))
    if invocation["case_ref"] != ref or invocation["tool"] != expected_tool:
        return False
    if row["edit_sha"] is None and worker.clock() >= invocation["started_at"] + gd2_toolbox.LIMITS.run_seconds:
        return False
    if worker.live_sources:
        from .code_tools import ALLOWED_REFS, GITHUB_REPOS
        from .codegraph_indexer import read_ready_sync_status
        status = read_ready_sync_status(worker.config.code_repro.sync_status)
        if any(status.repos[GITHUB_REPOS[t]].refs[ALLOWED_REFS[t]] != sha
               for t, sha in invocation["source_pins"].items()):
            return False
    return True


def plan(worker, conn, row, policy):
    """Persist each typed call before dispatch. A UI call always ends tool selection."""
    repo, number = row["repo"], row["issue_number"]
    box = worker.toolbox
    binding = json.loads(row["intake"])
    with worker.session_factory(conn, row) as session:
        case = session.inspect_case()
        _require(case["plan"]["binding_digest"] == binding["binding_digest"]
                 and case["guidance"] and re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?", case["knowledge_sha"])
                 and case["source_pins"] and all(re.fullmatch(r"[a-f0-9]{40}", pin)
                                                 for pin in case["source_pins"].values()))

        def check():
            _require(worker.clock() < started + gd2_toolbox.LIMITS.run_seconds
                     and worker._fresh(conn, row, policy) and session.inspect_case() == case, "stale_case")

        def checkpoint(receipt=None, *, reading=None):
            nonlocal row
            check()
            if reading is not None:
                binding["reading"] = dict(reading, started_at=started, source_pins=case["source_pins"],
                                          knowledge_sha=case["knowledge_sha"])
            else:
                binding["invocation"] = receipt
                binding.pop("reading", None)
            binding["progress_hash"] = _progress_hash(binding)
            changed = worker.store.db.execute("""UPDATE gd2_jobs SET intake=? WHERE repo=? AND issue_number=?
                AND intake=? AND state='queued'""",
                (json.dumps(binding), repo, number, row["intake"])).rowcount
            _require(changed == 1, "stale_case")
            row = worker.store.get(repo, number)
            _require(json.loads(row["intake"]) == binding, "stale_case")

        progress = binding.get("reading") or binding.get("invocation")
        if progress:
            _require(progress["source_pins"] == case["source_pins"]
                     and progress["knowledge_sha"] == case["knowledge_sha"], "stale_case")
        started = progress["started_at"] if progress else worker.clock()
        check()
        # The saved receipt, including after a restart, determines the remaining budget.
        while True:
            receipt = binding.get("invocation")
            if receipt:
                _require(case["source_pins"] == receipt["source_pins"]
                         and case["knowledge_sha"] == receipt["knowledge_sha"], "stale_case")
                check()
                if receipt.get("finished"):
                    return _finish(receipt, case)
                if receipt["view"] or not ("assessment" in receipt or "read_failure" in receipt):
                    try:
                        result = gd2_assessment.assess(session, worker.classifier, box, binding, case, check)
                    except gd2_assessment.SourceReadError as exc:
                        result = dict(blocked=str(exc))
                    check()
                    if receipt["view"]:
                        return result
                    if "blocked" in result:
                        if result["blocked"] not in _RECOVERABLE:
                            return result
                        receipt = dict(receipt, read_failure=_failure(binding, receipt, result["blocked"]))
                    else:
                        receipt = dict(receipt, assessment={k: v for k, v in result.items() if k != "facts"})
                        receipt["source_digest"] = _source_digest(binding, receipt)
                    checkpoint(receipt)
                    check()
                if "previous_source" in receipt or "previous_failure" in receipt:
                    checkpoint(dict(receipt, finished=True))
                    return _finish(receipt, case)
            available, options = capabilities(worker, conn, row)
            events, path = [], None
            try:
                path = gd2_intake.folder(conn, row["topic_id"], number, binding["intent"])
                selected = gd2_assessment.select_tool(worker.classifier, box, binding, case, check, session, options,
                                                      folder=path, repo=repo, events=events, save=checkpoint)
                if events and selected:
                    events.append(selected.get("blocked") or f"{selected['tool']} · {selected['module']['id']}")
            except ValueError as exc:
                if str(exc) == "stale_case":
                    raise
                reason = str(exc) if str(exc) in {
                    "assistant_stopped", "folder_mismatch", "request_mismatch", "vision_unavailable",
                    "invalid_vision", "invalid_discovery", "tool_unavailable", "case_mismatch",
                    "module_unresolved", "module_mismatch", "view_not_granted", "invalid_query",
                    "invalid_scenario", "invalid_response", "request_budget", "source_unavailable",
                    "unproven_case", "qa_write_not_authorized", "source_read_rejected", "invalid_guidance",
                } else "selection_error"
                events.append(reason)
                return dict(blocked=reason)
            finally:
                if events and path:
                    gd2_intake.note_reads(path, repo, number, case["plan"], events, followup=bool(receipt))
            if selected is None:
                checkpoint(dict(receipt, finished=True))
                check()
                return _finish(receipt, case)
            if "blocked" in selected:
                return selected
            if receipt:
                _require(("assessment" in receipt or "read_failure" in receipt)
                         and selected["case_ref"] == receipt["case_ref"]
                         and selected["source_pins"] == receipt["source_pins"]
                         and selected["knowledge_sha"] == receipt["knowledge_sha"], "stale_case")
                if "read_failure" in receipt:
                    selected["previous_failure"] = receipt["read_failure"]
            if receipt and "assessment" in receipt:
                view = selected["view"]
                previous = receipt["assessment"]
                if (view and selected["module"] == receipt["module"]
                        and (view["action"] == "scenario" or view["path"] == previous["source_path"])):
                    selected.update(query=receipt["query"], assessment=previous, source_digest=receipt["source_digest"])
                else:
                    # Keep the first receipt for recovery. Its citations never describe a different module.
                    selected["previous_source"] = {k: receipt[k] for k in
                                                   ("module", "query", "assessment", "source_digest")}
            if selected["view"]:
                if selected["view"].get("write", "none") != "none":
                    try:
                        gd2_scenario.original_request(conn, row["topic_id"], binding["revision"],
                                                      selected["view"], binding["case_ref"])
                    except (KeyError, TypeError, ValueError):
                        return dict(blocked="qa_write_not_authorized")
                selected["policy"] = bug_actor.digest(available)
            checkpoint(dict(selected, started_at=started))
            policy = available if selected["view"] else None


def result(row, plan):
    binding = json.loads(row["intake"])
    section = gd2_assessment.render(plan, binding["intent"])
    return json.dumps(dict(state="completed", intent=binding["intent"], context=binding["context"],
                           template=plan["template"], evidence_refs=[plan["proof_ref"]],
                           assessment_ref=_digest(plan), section_sha=digest(section)), sort_keys=True)


def publish(worker, conn, row, limit):
    if not worker.publisher or not gd2_toolbox.text_granted(worker.cfg):
        return
    repo, number = row["repo"], row["issue_number"]

    def check():
        return (gd2_toolbox.text_granted(worker.cfg) and repo == worker.cfg.repo == worker.config.gh_repo
                and worker._fresh(conn, row, None))

    if not check():
        worker.store.skip(repo, number, "stale_binding", worker.clock())
        return
    if not worker.store.begin(repo, number, limit, worker.clock()):
        return
    try:
        receipt = json.loads(row["intake"])["invocation"]
        # A pending Save can be reconciled by reading only, even after the action deadline.
        start = worker.clock() if row["edit_sha"] else receipt["started_at"]
        end = int(start + gd2_toolbox.LIMITS.run_seconds)
        verified, section = worker.publisher.edit(conn, row, worker.store, check=check, end=end)
        worker.store.advance(repo, number, "planned", "published", worker.clock(),
                             published_sha=verified, section_sha=section)
    except Exception as exc:
        worker.store.fail_attempt(repo, number, limit, type(exc).__name__, worker.clock())
        raise

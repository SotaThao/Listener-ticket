"""One active GĐ2 version per issue. The database owns state. Ticket folders hold private working notes."""
import json
import logging
import os
import re
import secrets

from . import gd2_session, gd2_assessment, gd2_intake, gd2_toolbox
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
    project = getattr(worker, "project", None) is not None
    held = False
    for root in gd2_intake.heads(conn, worker.config, box.since):
        number = root["issue_number"]
        try:
            old = store.get(repo, number)
            if old:
                version, = conn.execute("SELECT max(revision) FROM rules_scenario_plans WHERE topic_id=?",
                                        (root["topic_id"],)).fetchone()
                if version <= json.loads(old["intake"] or "{}").get("revision", version):
                    continue
            binding = gd2_intake.verify(conn, root, worker.config, box, None, project=project)
            if (project and old and old["state"] == "planned"
                    and old["result"] and json.loads(old["intake"])["delta"] == binding["delta"]):
                continue  # A duplicate APPEND adds no facts to the completed assessment.
            _replace(store, repo, root, old, binding, now)
        except Exception as exc:
            held = True
            LOG.warning("gd2 intake issue=%s held (%s)", number, type(exc).__name__)
    return held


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
    current = gd2_intake.verify(conn, root, worker.config, worker.toolbox, policy,
                                project=getattr(worker, "project", None) is not None)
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
        if invocation.get("loop"):
            if not invocation.get("view") or not worker.codex_loop:
                return False
            if "reviewed" in invocation:
                if row["state"] not in ("captured", "uploaded", "published") or (
                        invocation["reviewed"] != _digest([row["plan"], row["result"]])):
                    return False
            elif row["state"] in ("uploaded", "published"):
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
                    or invocation.get("policy") != gd2_session.digest(policy)):
                return False
            view = {k: v for k, v in invocation["view"].items() if k != "module"}
            if view["action"] == "scenario":
                view = invocation["view"]
                if (invocation["action"] != 1 or invocation["module"]["target"] != "fe_webapp"
                        or view["module"] != invocation["module"]["id"]):
                    return False
                try:
                    gd2_session.validate(view, policy["dynamic"])
                    if view["write"] != "none":
                        gd2_session.original_request(conn, row["topic_id"], bound["revision"], view, ref)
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


def _flash_browser(worker):
    """Screen data has separate consent from the ticket and its attachments."""
    from . import workflow_models
    from .secrets_store import SecretsStore
    if (os.getenv("TG_GD2_FLASH_BROWSER") != "1"
            or not gd2_assessment._references_enabled(worker.classifier)
            or not worker.config.model.cloud_image_consent or not worker.classifier.cloud_images):
        return False
    routes = workflow_models.active_limits(worker.config, SecretsStore(worker.config.secrets))
    return bool(routes["primary"] and routes["fallback"])


def _flash_loop(worker, prompt, images, callback, done, check):
    """Only for an approved quota fallback before the first Codex callback."""
    from . import workflow_models
    from .secrets_store import SecretsStore
    from .codex_app_relay import GD2_TOOLS
    import base64
    cfg = worker.config
    permissions = workflow_models.active_limits(cfg, SecretsStore(cfg.secrets))
    _require(permissions["primary"] and gd2_assessment._references_enabled(worker.classifier)
             and (not images or (permissions["fallback"] and worker.classifier.cloud_images)),
             "invalid_guidance")
    fields = dict(name=dict(type="string", enum=[tool["name"] for tool in GD2_TOOLS]),
                  request=dict(type="object"), memory=dict(type="string"))
    system = prompt + """
Use a single JSON object in every response. Fields: name (exact tool name), request (object,
not encoded here), memory (up to 1200 chars of working notes for the next turn, no sensitive data).
Use the case, previous result, completed references (next=null), module indices and memory below.
When images arrive, keep screen hints and any conflict in memory. Stop with finish."""
    packet = {}
    pending_images = ()
    screen_data = False
    while not done():
        check()
        # Keep the latest tool result intact. Older context is available by handle.
        for key in ("references_next", "memory", "case", "catalog"):
            body, cap = gd2_assessment._request(worker.classifier, system, packet, fields, ())
            if len(json.dumps(body, ensure_ascii=False).encode()) <= cap:
                break
            if key != "catalog" or packet.get("previous") != "find_modules":
                packet.pop(key, None)
        if screen_data:
            _require(_flash_browser(worker), "vision_unavailable")
        answer = gd2_assessment._ask(worker.classifier, system, packet, fields, check, images=pending_images)
        pending_images = ()
        _require(type(answer["request"]) is dict and type(answer["name"]) is str
                 and answer["name"] in fields["name"]["enum"] and type(answer["memory"]) is str,
                 "invalid_response")
        name, args = answer["name"], answer["request"]
        reply = callback(name, json.dumps(args, ensure_ascii=False))
        if isinstance(reply, tuple):
            # Keep a single original PNG out of the text context and durable trace.
            _require(name == "playwright" and len(reply) == 2 and _flash_browser(worker),
                     "vision_unavailable")
            reply, frame = reply
            prefix = "data:image/png;base64,"
            _require(type(frame) is str and frame.startswith(prefix), "invalid_response")
            pending_images = (base64.b64decode(frame[len(prefix):], validate=True),)
        value = json.loads(reply)
        screen_data = name == "playwright" and "snapshot" in value
        _require(not pending_images or screen_data, "invalid_response")
        if name == "read_ticket" and "reports" in value:
            packet["case"] = value.pop("reports")
            pending_images, images = images, ()
        if name == "read_guidance" and "next" in value:
            packet.setdefault("references_next", {})[value["ref"]] = value["next"]
        if name == "find_modules" and "modules" in value:
            packet["catalog"] = dict(modules=value.pop("modules"), options=value.pop("options"))
        packet.update(previous=answer["name"], result=value,
                      memory=gd2_assessment._clean(answer["memory"], 1200))


def _loop(worker, session, binding, case, options, check, checkpoint, capture, folder, events, started,
          *, observation=None, interact=None, close_browser=None):
    """One job, one toolbox. Only the worker can turn a proposal into a durable effect."""
    import base64
    import time
    from . import codex_app_server, codex_model
    from .code_repro_turn import _object, flagged
    from .router_transport import RouterError
    from .app_server_quota import QUOTA
    from .secrets_store import SecretsStore
    cfg, box = worker.config, worker.toolbox
    app = cfg.code_repro.app_server
    _require(os.getenv("TG_GD2_CODEX_CONSENT") == "1" and os.getenv("TG_GD2_REFERENCE_READS") == "1"
             and cfg.code_repro.transport == "app_server" and cfg.model.cloud_consent, "invalid_guidance")
    choice = codex_model.effective_model(app, SecretsStore(cfg.secrets))
    _require(choice.state in ("ok", "none") and choice.model, "invalid_model")
    check()
    _require(folder is not None, "folder_mismatch")
    docs, images = gd2_intake.read_ticket(folder, cfg.gh_repo, case)
    if observation:
        images = []
    _require(len(images) <= min(4, cfg.assistant.app_server.max_images) and (not images or cfg.model.cloud_image_consent),
             "vision_unavailable")
    def data_url(raw):
        mime = "png" if raw.startswith(b"\x89PNG") else "jpeg" if raw.startswith(b"\xff\xd8") else "webp"
        return "data:image/" + mime + ";base64," + base64.b64encode(raw).decode("ascii")

    tools = gd2_assessment.LoopTools(session, box, binding, case, options, check, events)
    saved = binding.get("reading", {})
    # Persist metadata only. Reopen source proofs against the original pins after a disconnect.
    progress = dict(calls=saved.get("calls", 0), reads=saved.get("reads", []),
                    trace=saved.get("trace", []))
    if saved:
        events.extend([*progress["trace"], "resume"])
    outcome = None
    review_pending = observation is not None
    calls = 0
    prompt = box.prompt("loop", "assessment")
    # Both transports expose the same case tool. No second agent gets a partially run session.
    can_interact = bool(interact and choice.model == "gpt-6.3-astra" and cfg.model.cloud_image_consent)
    flash = False
    screen = source = None
    used_browser = bool(saved.get("used_browser"))
    progress["used_browser"] = used_browser
    prompt += "\nAssigned handle: " + str(folder) + "\nIntent: " + binding["intent"]
    if observation:
        prompt += "\nResume review only. Call read_ticket, then finish after checking the observation."
    events.append("codex")
    deadline = time.monotonic() + started + gd2_toolbox.LIMITS.run_seconds - worker.clock()
    if observation is None:
        checkpoint(reading=progress)

    def dispatch(name, args):
        nonlocal review_pending, outcome, observation, screen, source, used_browser
        if name == "read_ticket":
            _require(not args, "folder_mismatch")
            review_pending = False
            events.append(name)
            return dict(task=docs["TASK.md"], reports=tools.records, images=len(images),
                        references=list(gd2_assessment._references(box, case)),
                        previous_reads=progress["reads"], observation=observation)
        if name == "finish":
            if args == {"blocked": True}:
                outcome = dict(blocked="assistant_stopped")
            elif observation:
                _require(not review_pending, "review_required")
                _require(not args, "invalid_observation")
                outcome = dict(reviewed=True)
            else:
                receipt, result = tools.source(args)
                receipt.update(started_at=started, finished=True)
                receipt["source_digest"] = _source_digest(binding, receipt)
                checkpoint(receipt)
                outcome = result
            events.append("finish")
            return {"finished": True}
        _require(observation is None, "review_only")
        if name == "playwright":
            op = args.pop("op", None)
            # Record only host event names. Arbitrary MCP parameters stay in the session.
            events.append("playwright · " + (op if op in ("open", "prepare", "tools", "mark", "conclude")
                                              else "mcp"))
            _require(not flash or (can_interact and _flash_browser(worker)), "interactive_unavailable")
            if op == "prepare":
                # The separate write capability still needs the exact original
                # authorization and an idempotency receipt. Never replay live UI.
                _require(not used_browser and args.get("write") in ("create", "edit"), "qa_write_not_authorized")
                _require(set(args) == {"module", "route", "params", "write", "name", "previous"},
                         "qa_write_not_authorized")
                label = args.pop("name")
                args.update(steps=[dict(op="prepare", label="QA", value=label),
                                   dict(op="read", label=label, value="")],
                            check=dict(label=label, state="visible"))
                receipt, plan = tools.ui(args)
            else:
                _require(can_interact and type(op) is str, "interactive_unavailable")
                if op == "open":
                    citation = args.pop("source", None)
                    action = tools.screen(args)
                    proof = tools.source(citation)[0] if citation is not None else None
                    reply = interact("open", action)
                    used_browser = progress["used_browser"] = True
                    if "error" not in reply:
                        screen, source = args["module"], proof
                else:
                    _require(screen and op not in ("commit", "abort"), "open_required")
                    if op == "conclude" and "source" in args:
                        source = tools.source(args.pop("source"))[0]
                    reply = interact(op, args)
                if reply.get("error") == "browser_unavailable":
                    screen = source = None
                    events.append("browser_unavailable")
                if "proposal" not in reply:
                    return reply
                _require(op == "conclude" and args.get("outcome") == reply["proposal"]["check"]["state"],
                         "invalid_response")
                receipt, plan = tools.observed(screen, reply["proposal"], source)
            receipt.update(started_at=started, loop=True)
            if "assessment" in receipt:
                receipt["source_digest"] = _source_digest(binding, receipt)
            events.append(name)
            observation = capture(receipt, plan)
            return dict(observation=observation)
        if name == "code_repro":
            _require(set(args) == {"module", "query"}, "invalid_query")
            signature = _digest([gd2_assessment._literal(args["query"]), tools._module(args["module"])])
            if signature not in progress["reads"]:
                progress["reads"].append(signature)
        return tools.read(name, args)

    def callback(name, request):
        nonlocal calls, screen, source
        check()
        _require(outcome is None, "already_finished")
        _require(time.monotonic() < deadline, "stale_case")
        calls += 1
        progress["calls"] += 1
        try:
            args = _object(request, 16384)
            if name == "playwright" and args.get("op") == "open" and observation is None:
                # Even a rejected replacement must invalidate the previous view and citation.
                screen = source = None
                if close_browser is not None:
                    close_browser()
            _require(not flagged(args), "invalid_request")
            value = dispatch(name, args)
        except (KeyError, TypeError, ValueError, IndexError) as exc:
            if str(exc) == "stale_case" or (observation is None and binding.get("invocation")):
                raise
            safe = {"invalid_scenario", "module_unresolved", "view_not_granted", "invalid_query",
                    "invalid_guidance", "source_unavailable", "unproven_source", "review_required",
                    "capture_unavailable", "review_only", "unsafe_text", "qa_write_not_authorized",
                    "interactive_unavailable", "open_required", "browser_unavailable"}
            reason = str(exc) if str(exc) in safe else "invalid_arguments"
            events.append(reason)
            value = dict(error=reason)
            if reason == "invalid_scenario":
                value.update(check_states=["visible", "absent"], required_step_keys=["op", "label", "value"])
        check()
        if not observation and not outcome:
            progress["trace"] = events[-100:]
            checkpoint(reading=progress)
        # The image belongs only to this live tool result, outside the text, trace and checkpoint.
        frame = None
        if name == "playwright" and can_interact and isinstance(value, dict) and "snapshot" in value:
            frame = value.pop("screenshot", None)
        _require(not flagged(value), "invalid_response")
        text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        return (text, "data:image/png;base64," + frame) if frame else text

    try:
        if not QUOTA.repro_may_start(time.monotonic()):
            raise RouterError("rate_limited", host_deadline=True)
        codex_app_server.run_gd2_loop(app, choice.model, choice.effort, prompt, [data_url(x) for x in images],
                                     callback, deadline)
    except RouterError as exc:
        if exc.kind == "rate_limited" and not exc.host_deadline:
            QUOTA.note_limited(time.monotonic())
        if exc.kind != "rate_limited" or calls:
            raise
        events.append("rate_limited · deepseek-flash")
        flash = True
        can_interact = bool(interact and _flash_browser(worker))
        if not can_interact:
            prompt += "\nBrowser access unavailable. Use authorized source tools or report blocked."
        tools.page_chars = 4096  # Flash includes the page in its smaller request budget.
        _flash_loop(worker, prompt, images, callback, lambda: outcome is not None, check)
    check()
    _require(outcome, "incomplete_loop")
    return outcome



def _observation(worker, row):
    _require(row["state"] == "captured", "stale_case")
    result = json.loads(row["result"])
    from .gd2_publish import NAMES, _assets
    _assets(row)
    _require(set(result["files"]) == set(NAMES)
             and ("verdict" in result) == (json.loads(row["intake"])["intent"] == "bug"), "stale_case")
    ticket = worker.store.stored_ticket(row)
    _require(ticket["action"] == json.loads(row["plan"])["scenario"], "stale_case")
    return dict(action=ticket["action"], evidence_count=len(result["files"]),
                **{k: result[k] for k in ("verdict", "observation") if k in result})


def _review(worker, row, answer):
    if not answer.get("reviewed"):
        worker.store.skip(row["repo"], row["issue_number"], "assistant_stopped", worker.clock())
        return
    binding = json.loads(row["intake"])
    binding["invocation"]["reviewed"] = _digest([row["plan"], row["result"]])
    binding["progress_hash"] = _progress_hash(binding)
    changed = worker.store.db.execute("""UPDATE gd2_jobs SET intake=?, attempts=0, reason=NULL
        WHERE repo=? AND issue_number=? AND state='captured' AND intake=? AND result=?""",
        (json.dumps(binding), row["repo"], row["issue_number"], row["intake"], row["result"])).rowcount
    _require(changed == 1, "stale_case")


def review_capture(worker, conn, row, policy):
    """After an interrupted call only offer the verified observation, never another actor."""
    binding = json.loads(row["intake"])
    receipt = binding["invocation"]
    _require(worker.codex_loop and receipt["loop"], "stale_case")
    path = gd2_intake.folder(conn, row["topic_id"], row["issue_number"], binding["intent"])
    events = ["resume_observation"]
    with worker.session_factory(conn, row) as session:
        case = session.inspect_case()

        def check():
            _require(worker._fresh(conn, row, policy) and case == session.inspect_case()
                     and case["source_pins"] == receipt["source_pins"]
                     and case["knowledge_sha"] == receipt["knowledge_sha"]
                     and case["plan"]["binding_digest"] == binding["binding_digest"], "stale_case")

        try:
            answer = _loop(worker, session, binding, case, (), check, None, None, path, events,
                           receipt["started_at"], observation=_observation(worker, row))
            _review(worker, row, answer)
        finally:
            if path:
                gd2_intake.note_reads(path, row["repo"], row["issue_number"], case["plan"], events, followup=True)


def plan(worker, conn, row, policy):
    """Checkpoint the Agent’s investigation. Only sealing evidence ends live interaction."""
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
        if worker.codex_loop and not binding.get("invocation"):
            available, options = capabilities(worker, conn, row)
            path = gd2_intake.folder(conn, row["topic_id"], number, binding["intent"], scope=case.get("project_scope"))
            events = []

            browser = base = ident = None

            def close_browser():
                nonlocal browser, base, ident
                if browser is not None:
                    browser.close()
                if base is not None:
                    # A sealed ticket differs from base. Leave its receipt for readback.
                    worker.store.db.execute("""UPDATE gd2_captures SET outcome='abandoned'
                        WHERE id=? AND outcome IS NULL AND ticket=?""", (ident, json.dumps(base, sort_keys=True)))
                browser = base = ident = None

            def interact(op, args):
                nonlocal browser, base, ident
                _require(available and worker._policy() == available
                         and available["start"] <= worker.clock() < available["end"], "view_not_granted")
                if op == "open":
                    gd2_session.validate(args, available["dynamic"])
                    reservation = worker._reserve(row, available, args)
                    _require(reservation, "capture_unavailable")
                    ident, base = reservation[:2]
                try:
                    if op == "open":
                        browser = gd2_session.LiveBrowser(base)
                        return browser.start()
                    _require(browser is not None, "open_required")
                    return browser.step(dict(args, op=op))
                except (OSError, ValueError, KeyError):
                    close_browser()
                    return dict(error="browser_unavailable")

            def capture(receipt, proposed):
                nonlocal row, policy
                _require(available and proposed.get("action") == "scenario", "view_not_granted")
                live = receipt["view"].get("live") is True
                if live:
                    _require(browser is not None and worker._policy() == available, "stale_case")
                    _require(all(receipt["view"].get(k) == v for k, v in base["action"].items()),
                             "invalid_scenario")
                else:
                    _require(browser is None and not worker._hourly_full() and
                             not worker._budget_used(available), "capture_unavailable")
                if receipt["view"]["write"] != "none":
                    gd2_session.original_request(conn, row["topic_id"], binding["revision"],
                                                 receipt["view"], binding["case_ref"])
                receipt["policy"] = gd2_session.digest(available)
                # Bind the exact actor log to its original reservation atomically.
                # A crash can leave either a read-only session or a recoverable pair,
                # never a plan that can be executed as a new browser script.
                with worker.store.db:
                    worker.store.db.execute("BEGIN IMMEDIATE")
                    checkpoint(receipt)
                    policy = available
                    check()
                    if live:
                        sealed = dict(base, action=receipt["view"])
                        changed = worker.store.db.execute("""UPDATE gd2_captures SET ticket=?
                            WHERE id=? AND outcome IS NULL AND ticket=?""",
                            (json.dumps(sealed, sort_keys=True), ident, json.dumps(base, sort_keys=True))).rowcount
                        _require(changed == 1, "stale_case")
                    worker.store.advance(repo, number, "queued", "planned", worker.clock(),
                                         plan=json.dumps(proposed, sort_keys=True))
                row = worker.store.get(repo, number)
                check()
                _require(row["state"] == "planned" and worker.store.begin(
                    repo, number, min(worker.cfg.max_attempts, 1 + gd2_toolbox.LIMITS.max_retries),
                    worker.clock()), "stale_case")
                worker._capture(row, policy, browser=browser)
                row = worker.store.get(repo, number)
                check()
                return _observation(worker, row)

            try:
                answer = _loop(worker, session, binding, case, options, check, checkpoint, capture,
                               path, events, started, interact=interact, close_browser=close_browser)
                if row["state"] == "captured":
                    _review(worker, row, answer)
                    return None
                return answer
            finally:
                close_browser()
                if events and path:
                    gd2_intake.note_reads(path, repo, number, case["plan"], events, followup=bool(progress))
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
                if getattr(worker, "project", None) is None or gd2_intake.project_folders(worker.project.repo_id):
                    path = gd2_intake.folder(conn, row["topic_id"], number, binding["intent"],
                                             scope=case.get("project_scope"))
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
                        gd2_session.original_request(conn, row["topic_id"], binding["revision"],
                                                      selected["view"], binding["case_ref"])
                    except (KeyError, TypeError, ValueError):
                        return dict(blocked="qa_write_not_authorized")
                selected["policy"] = gd2_session.digest(available)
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

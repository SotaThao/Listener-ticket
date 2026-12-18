"""Case-bound QA tools. The host owns permissions and destinations."""
from copy import copy, deepcopy
from functools import partial
import base64
import inspect
import json
import os
import re
from types import MappingProxyType
from typing import NewType

from .bug_planner import _proof
from .code_catalog import normalize_vi
from .code_tools import _QUERY_ARG, _valid_arg, tool_schema, ToolError
from .code_redact import PathMatcher, contains_secret, is_denied, redact_text
from .code_repro_turn import _object, flagged
from .gd2_section import START, END
from .scenario_enrichment import _clean, _fields, _opaque, _require
from .thinking import LOCAL_REQUEST_BUDGET_BYTES


def _request(classifier, system, packet, properties, optional):
    required = [key for key in properties if key not in optional]
    schema = dict(type="object", properties=properties, required=required, additionalProperties=False)
    data = json.dumps(packet, ensure_ascii=False, separators=(",", ":"))
    cap = min(24000, getattr(classifier, "request_budget_bytes", LOCAL_REQUEST_BUDGET_BYTES))
    body = dict(model=classifier.settings.model, stream=False, think=classifier.think,
                options=dict(temperature=0), format=schema, _request_limit=cap, _narrow_output=640,
                messages=[dict(role="system", content=system),
                          dict(role="user", content=data)])
    return body, cap


def _ask(classifier, system, packet, properties, check, *, images=(), optional=()):
    if (os.environ.get("TG_GD2_REFERENCE_READS") == "1" or "untrusted_page" in packet
            or packet.get("untrusted_notes") or packet.get("library")
            or packet.get("prior_note")):
        _require(_references_enabled(classifier), "invalid_guidance")
        if getattr(classifier, "_fallback", None) is not None:
            # The pinned role also appears in system messages. Never reroute this GD2 turn.
            classifier = copy(classifier)
            classifier._fallback = None
    body, cap = _request(classifier, system, packet, properties, optional)
    required = body["format"]["required"]
    _require(not flagged(packet) and len(json.dumps(body, ensure_ascii=False).encode()) <= cap, "request_budget")
    if images:
        body["messages"][-1]["images"] = [base64.b64encode(image).decode("ascii") for image in images]
    check()
    # A missing text reply has caused no tool call. Ask the same model once more,
    # under the original deadline. Never retry an image or a parsed decision.
    result = classifier._ask(body, lambda raw: _object(raw, 4096), attempts=1)
    check()
    if result is None and not images and _references_enabled(classifier):
        result = classifier._ask(body, lambda raw: _object(raw, 4096), attempts=1)
        check()
    _require(type(result) is dict and set(required) <= result.keys() <= properties.keys(), "invalid_response")
    return result


def reports(case):
    plan = case["plan"]
    rows = [f for f in plan["facts"] if f["name"] != "append"]
    additions = [f for supplement in reversed(case["supplements"]) for f in supplement["facts"]]
    _require((plan["state"] == "APPEND") == bool(additions))
    _require(all(not f.get("missing_text") and f["text"].strip() for f in rows + additions))
    seen = {f["text"].casefold() for f in rows}
    for addition in additions:
        key = addition["text"].casefold()
        if key not in seen:
            rows.append(addition)
            seen.add(key)
    return [[f["name"], _clean(f["text"], 800)] for f in rows]


def _options(session, modules, actions, hints):
    """Expose only catalog-matched, policy-approved operations. Never substitute a view."""
    scoped = {}
    for index, item in enumerate(modules, 1):
        if item["target"] != "fe_webapp" or not session.webapp_catalog:
            continue
        name = item["id"]
        meta = session.webapp_catalog._get_module("fe_webapp", name)
        if meta and meta["id"] == name:
            scoped[index] = PathMatcher(meta["fe_paths"], ignore_case=False)
    options = []
    for action in actions:
        refs = [action[k] for k in ("target_ref", "subject_ref", "control_ref")]
        if (action["action"] not in ("select_tab", "filter_local") or not all(map(_opaque, refs))
                or len(set(refs)) != 3 or is_denied(action["path"]) or
                set(action) != {"action", "path", "target_ref", "subject_ref", "control_ref"}):
            continue
        for index, scope in scoped.items():
            if scope.matches(action["path"]):
                options.append(dict(action, module=index))
    options.sort(key=lambda option: modules[option["module"]-1]["id"] not in hints)
    return options if len(options) <= 32 else []


def _context(box, binding, case, *, choosing=False):
    step = binding.get("invocation", {})
    return dict(intent=binding["intent"], context=binding["context"],
                untrusted_reports=reports(case), untrusted_notes=dict(step.get("untrusted_notes", {})))


def _clean_reference(value):
    from .issue_format import redact, redact_public_ticket_text
    text = redact(redact_public_ticket_text(value))
    _require(text.strip() and not contains_secret(text) and not flagged(text), "invalid_guidance")
    return text


def _summarize(classifier, box, key, text, context, check, events, partial, record):
    """Read sequentially. Preserve the whole filtered text across requests, never execute it."""
    text = _clean_reference(text)
    offset, note = partial.get("offset", 0), partial.get("note", "")
    if offset:
        _require(partial["ref"] == key and 0 < offset < len(text), "invalid_guidance")
        events.append(f"resume_guidance · {key} · {partial['page']}")
    fields = {"note": dict(type="string", maxLength=480)}
    system = box.prompt("reading")
    for page in range(partial.get("page", 0) + 1, 33):
        check()
        packet = dict(ref=key, prior_note=note, offset=offset,
                      topic=str(context["untrusted_reports"][-1][-1])[:320])
        # Measure the exact payload, including JSON inside the user message, before inference.
        lo, hi = 0, min(len(text) - offset, 24000)
        while lo < hi:
            n = (lo + hi + 1) // 2
            packet.update(untrusted_page=text[offset:offset+n], eof=offset+n == len(text))
            body, cap = _request(classifier, system, packet, fields, ())
            if len(json.dumps(body, ensure_ascii=False).encode()) <= cap - 512:
                lo = n
            else:
                hi = n - 1
        _require(lo, "request_budget")
        packet.update(untrusted_page=text[offset:offset+lo], eof=offset+lo == len(text))
        answer = _ask(classifier, system, packet, fields, check)
        _require(type(answer["note"]) is str, "invalid_guidance")
        note = _clean_reference(answer["note"])[:480]
        offset += lo
        events.append(f"read_guidance · {key} · {page}" + (" · complete" if offset == len(text) else ""))
        if offset == len(text):
            return note
        record(dict(ref=key, offset=offset, note=note, page=page))
    raise ValueError("request_budget")


def _references(box, case):
    from .gd2_toolbox import KNOWLEDGE_COMMIT
    refs = {"role:" + k: v for k, v in box.sections.items()}
    refs.update({"skill:" + k: v["guidance"] for k, v in box.guidance.items()})
    if case["knowledge_sha"] == KNOWLEDGE_COMMIT:
        refs["knowledge"] = case["guidance"]
    return refs


def _references_enabled(classifier):
    return True


def _reference_turn(classifier, session, box, case, context, request, state, check, events,
                    partial, record):
    _require(_references_enabled(classifier), "invalid_guidance")
    name, cursor, key = request["name"], request["module"], request.get("query", "")
    _require(type(key) is str and len(key) <= 240 and type(cursor) is int and cursor >= 0,
             "invalid_guidance")
    notes = context["untrusted_notes"]
    references = _references(box, case)
    check()
    try:
        if name == "list_guidance":
            # Build the list from the pinned Git tree, never from an arbitrary path.
            docs = sorted(session.business_docs()) if hasattr(session, "business_docs") else []
            words = re.findall(r"\w+", normalize_vi(key).replace("_", " "))
            matches = [p for p in docs if all(w in normalize_vi(p) for w in words)]
            batch = matches[cursor:cursor + 12]
            state["search"] = dict(matches=len(matches), cursor=cursor)
            state["options"] = {"doc:" + str(docs.index(p) + 1): p for p in batch}
            state["next"] = cursor + len(batch) if cursor + len(batch) < len(matches) else None
            events.append("list_guidance")
            return
        if key in notes or len(notes) >= 6 or cursor != 0:
            state["error"] = "already_read_or_limit"
            return
        if key in state.get("options", {}):
            text = session.read_business(state["options"][key])
        elif key in references:
            text = references[key]
        else:
            state["error"] = "unknown_reference"
            return
    except ToolError as exc:
        _require(exc.code in ("timeout", "not_found"), "invalid_guidance")
        state["error"] = "reference_unavailable"
        return
    if key.startswith("role:"):
        notes[key] = _clean_reference(text)
        events.append("read_guidance · " + key + " · complete")
    else:
        notes[key] = _summarize(classifier, box, key, text, context, check, events, partial, record)
    state.pop("error", None)


def _scenarios(session, modules, grant, reports):
    """Intersect the root-owned route set with Knowledge at the current pin."""
    from .gd2_session import routes, staff_routes, preparation_routes
    if not session.webapp_catalog:
        return []
    has_staff = isinstance(grant.get("staff"), dict)
    # Long tickets can mention the exact module or path after the bounded search prefix.
    content = " ".join(value for _, value in reports).casefold()
    known = {item["id"] for item in modules if item["target"] == "fe_webapp"}
    for key, record in grant["modules"].items():
        if key in known:
            continue
        aliases = [key, *(r for r in record["routes"] if len(r) > 1)]
        if any(re.search(r"(?<![\w-])" + re.escape(value) + r"(?![\w/?-])", content) for value in aliases):
            meta = session.webapp_catalog._get_module("fe_webapp", key)
            if meta and meta["id"] == key:
                modules.append(dict(target="fe_webapp", id=key, name=meta["name_vi"][:100]))
    options = []
    for index, item in enumerate(modules, 1):
        key = item["id"]
        module = grant["modules"].get(key)
        if item["target"] != "fe_webapp" or not module or module["id"] != key:
            continue
        meta = session.webapp_catalog._get_module("fe_webapp", key)
        if not meta or meta["id"] != key:
            continue
        matched_staff = ({i: path for i, path in staff_routes(module).items() if module["routes"][i-1] in meta["routes"]}
                         if has_staff else {})
        if matched_staff:
            options.append(dict(module=index, role="staff", routes=matched_staff,
                                prepare=False, prepare_routes=[]))
            continue
        matched = {i: path for i, path in routes(module).items() if module["routes"][i-1] in meta["routes"]}
        if matched:
            setup = preparation_routes(grant, key, matched)
            options.append(dict(module=index, role="owner", routes=matched, prepare=bool(setup), prepare_routes=setup))
    return options


def _scenario_request(classifier, system, packet, check):
    text = dict(type="string")
    step = dict(type="object", properties=dict(op=text, label=text, value=text),
                required=["op", "label", "value"], additionalProperties=False)
    goal = dict(type="object", properties=dict(label=text, state=dict(type="string", enum=["visible", "absent"])),
                required=["label", "state"], additionalProperties=False)
    return _ask(classifier, system,
        packet, dict(route=dict(type="integer"), params=dict(type="object"),
                     steps=dict(type="array", items=step, maxItems=8), check=goal,
                     write=dict(type="string", enum=["none", "create", "edit"]), previous=text), check)


def _chosen_scenario(request, module, grant, options, records, ref):
    from . import gd2_session as qa
    action = dict(action="scenario", module=module["id"], **{k: request[k] for k in qa.FIELDS})
    matched = [o for o in options if o["module"] == request["module"] and action["route"] in o["routes"]]
    _require(len(matched) == 1, "invalid_scenario")
    if matched[0].get("role") == "staff":
        _require(action["write"] == "none" and action["check"]["state"] == "visible"
                 and action["params"] == {} and action["previous"] == ""
                 and all(s["op"] == "read" for s in action["steps"]), "invalid_scenario")
    if action["write"] == "create" and action["steps"] and action["steps"][0].get("value") == "GD2 QA AUTO":
        for item in [*action["steps"], action["check"]]:
            for key in ("label", "value"):
                if item.get(key) == "GD2 QA AUTO":
                    item[key] = qa.auto_name(ref)
    qa.validate(action, grant)
    _require(not flagged(action) and all(redact_text(x) == x for s in action["steps"]
                                        for x in (s["label"], s["value"]))
             and redact_text(action["check"]["label"]) == action["check"]["label"])
    qa.requested(action, records, ref)
    return action


CaseRef = NewType("CaseRef", str)
CASE_PATTERN = r"^case_[a-f0-9]{32}$"


def _tool(*, observes_ui):
    """Only explicitly marked methods with one public CaseRef can enter the registry."""
    def register(handler):
        params = list(inspect.signature(handler).parameters.values())
        if (len(params) != 2 or params[0].name != "self" or params[1].name != "case_ref"
                or params[1].kind != inspect.Parameter.POSITIONAL_OR_KEYWORD
                or params[1].default is not inspect.Parameter.empty or params[1].annotation is not CaseRef
                or not inspect.getdoc(handler)):
            raise TypeError("invalid QA tool signature")
        handler.public_arg = params[1].name
        handler.observes_ui = observes_ui
        return handler
    return register


class _CaseTools:
    """Host dependencies stay on the instance and cannot be supplied by a model."""

    def __init__(self, binding, execute):
        self.binding = binding
        self.execute = execute

    @_tool(observes_ui=True)
    def process_case(self, case_ref: CaseRef):
        """Kiểm giao diện trong phạm vi đã cấp cho case_ref."""
        receipt = self.binding["invocation"]
        _require(case_ref == self.binding["case_ref"] and receipt["view"] and receipt["action"] > 0,
                 "invalid_case_call")
        return self.execute()

    @_tool(observes_ui=False)
    def code_repro(self, case_ref: CaseRef):
        """Đọc và đối chiếu mã tại phiên bản đã xác minh cho case_ref."""
        receipt = self.binding["invocation"]
        _require(case_ref == self.binding["case_ref"] and receipt["view"] is None and receipt["action"] == 0,
                 "invalid_case_call")
        return self.execute()


# Discover only reviewed methods in this class. Never import a tool from a ticket or an asset.
_TOOLS = MappingProxyType({name: fn for name, fn in vars(_CaseTools).items() if hasattr(fn, "public_arg")})


def tool_name(view):
    """A single approved handler per action kind, including resumed invocations."""
    name, = (key for key, fn in _TOOLS.items() if fn.observes_ui is bool(view))
    return name


def tool_schemas():
    # New dictionaries per request, including the nested parameters.
    return {name: tool_schema(name, inspect.getdoc(fn), (fn.public_arg,),
                              **{fn.public_arg: dict(type="string", pattern=CASE_PATTERN, maxLength=37)})
            for name, fn in _TOOLS.items()}


def _candidates(session, check, plan, records, case, binding, *, query=""):
    latest = " ".join(v for k, v in reversed(records) if k == "append")
    original = " ".join(v for k, v in records if k != "append")
    query = query or (latest[:90] + " " + original).strip()[:160]
    rows = _read(session, check, plan["objectives"][0]["id"], "find_modules", query=query, platform="both")
    modules = [dict(target=t, id=m["id"], name=m.get("name_vi", "")[:100])
               for t in ("fe_webapp", "fe_app", "be") if t in case["source_pins"] for m in rows.get(t, [])]
    # Revalidate only V1 Webapp hints against today's catalog. They are candidates,
    # never authorization or a substitute for a scoped Git read.
    if session.webapp_catalog and "fe_webapp" in case["source_pins"]:
        known = {item["id"] for item in modules if item["target"] == "fe_webapp"}
        for name in binding["hints"]:
            meta = session.webapp_catalog._get_module("fe_webapp", name)
            if name not in known and meta and meta["id"] == name:
                modules.append(dict(target="fe_webapp", id=name, name=meta.get("name_vi", "")[:100]))
                known.add(name)
    return modules


def _literal(query):
    """Use the same literal contract as CaseTools, including redaction on persistence."""
    _require(_valid_arg(query, _QUERY_ARG) and query.strip() and not contains_secret(query)
             and redact_text(query) == query and not flagged(query), "invalid_query")
    return query


def _explore(classifier, box, session, case, check, context, modules):
    """Return leads only. No action, authority or evidence can be issued by discovery."""
    from .code_repro_turn import MAX_CALLS_PER_ROUND
    goal = case["plan"]["objectives"][0]["id"]
    reads = {s["name"] for s in case["reads"]}
    if "find_modules" not in reads:
        return []
    names = ["find_modules", "finish"]
    if {"search_code", "get_module"} <= reads:
        names.append("search_code")
    schema = dict(name=dict(type="string", enum=names), module=dict(type="integer"), query=dict(type="string"))
    leads, seen, scopes = [], set(), {}
    for _ in range(MAX_CALLS_PER_ROUND):
        packet = dict(context, modules=modules, untrusted_leads=leads, available=names)
        choice = _ask(classifier, box.prompt("discovery"), packet, schema, check)
        name, index, query = choice["name"], choice["module"], choice["query"]
        _require(name in names and type(index) is int and type(query) is str, "invalid_discovery")
        if name == "finish":
            break
        _literal(query)
        signature = (name, index, normalize_vi(query))
        if signature in seen:
            break
        seen.add(signature)
        if name == "find_modules":
            _require(index == 0, "invalid_discovery")
            rows = _read(session, check, goal, name, query=query, platform="both")
            added = []
            for target in ("fe_webapp", "fe_app", "be"):
                if target not in case["source_pins"]:
                    continue
                for item in rows.get(target, []):
                    if len(added) == 6 or len(modules) >= 15:
                        break
                    if any(m["target"] == target and m["id"] == item["id"] for m in modules):
                        continue
                    modules.append(dict(target=target, id=item["id"], name=item.get("name_vi", "")[:100]))
                    added.append(len(modules))
            leads.append(dict(name=name, query=query, added=added))
            continue
        _require(1 <= index <= len(modules), "module_unresolved")
        module = modules[index - 1]
        target = module["target"]
        if index not in scopes:
            if len(scopes) == 2:
                break  # Reserve the third CaseTools slot for the final assessment.
            meta = _read(session, check, goal, "get_module", target=target, id=module["id"])["module"]
            _require(meta["id"] == module["id"], "module_mismatch")
            _, scopes[index] = _scope(meta)
        scope = scopes[index]
        leads.append(dict(name=name, module=index, query=query,
                          **_lead(session, check, case, goal, target, query, scope)))
    return leads


def _lead(session, check, case, goal, target, query, scope):
    hits = _read(session, check, goal, "search_code", target=target, query=query, prefix="", scope="modules")["hits"]
    paths = []
    for hit in hits:
        path = hit["path"]
        if scope.matches(path) and not is_denied(path) and path not in paths and redact_text(path) == path:
            paths.append(path)
            if len(paths) == 5:
                break
    # Graph anchors are navigation metadata only, never a citation or another scope.
    symbols = [a["object"] for a in case.get("graph_hints", {}).get(target, [])
               if a.get("path") in paths and isinstance(a.get("object"), str)
               and re.fullmatch(r"[A-Za-z]\w{1,63}", a["object"]) and redact_text(a["object"]) == a["object"]]
    return dict(files=paths, symbols=symbols)


def _scope(meta):
    paths = [path for key in ("fe_paths", "be_paths", "native_paths", "controllers") for path in meta.get(key, ())]
    return paths, PathMatcher(paths, ignore_case=False)




def _open_folder(classifier, box, folder, repo, case, check, events):
    """The assistant receives a handle, never a shell or a general file reader."""
    from .gd2_intake import read_ticket
    fields = dict(name=dict(type="string", enum=["read_ticket", "stop"]),
                  folder=dict(type="string", enum=[str(folder)]))
    events.append("folder")
    call = _ask(classifier, box.prompt("folder"),
                dict(folder=str(folder)), fields, check)
    _require(call["name"] != "stop", "assistant_stopped")
    _require(call == {"name": "read_ticket", "folder": str(folder)}, "folder_mismatch")
    events.append("read_ticket")
    docs, images = read_ticket(folder, repo, case)
    check()
    events.extend([*docs, f"context/telegram/ · {len(images)}"])
    return docs, images


def _screen(classifier, box, session, case, images, check, docs):
    """Images can suggest a catalog key only. Never give them to a tool or publish them."""
    catalog = session.webapp_catalog
    _require(catalog, "vision_unavailable")
    entries = {}
    for target in ("fe_webapp", "fe_app"):
        if target in case["source_pins"]:
            for key, meta in catalog._modules.get(target, {}).items():
                entries.setdefault(key, meta["name_vi"][:100])
    keys = sorted(entries)
    _require(keys, "vision_unavailable")
    menu = [[index, key, entries[key]] for index, key in enumerate(keys, 1)]
    fields = dict(screens=dict(type="array", minItems=len(images), maxItems=len(images),
                               items=dict(type="integer", minimum=0, maximum=len(keys))),
                  basis=dict(type="string", enum=["navigation", "controls", "unclear", "conflict"]))
    result = _ask(classifier, box.prompt("vision"),
                  dict(catalog=menu, count=len(images), files=docs), fields, check, images=images)
    screens = result["screens"]
    _require(type(screens) is list and len(screens) == len(images)
             and all(type(i) is int and 0 <= i <= len(keys) for i in screens)
             and result["basis"] in fields["basis"]["enum"], "invalid_vision")
    return [keys[i-1] if i else None for i in screens], result["basis"]


def same_read(prior, chosen, query):
    return (prior["module"]["target"] == chosen["target"] and prior["module"]["id"] == chosen["id"]
            and prior["query"].strip().casefold() == query.strip().casefold())


def select_tool(classifier, box, binding, case, check, session, actions, *, folder=None, repo=None, events=None, save=None):
    """Ask for a registered tool first. Only a selected browser tool needs a scenario."""
    schemas = tool_schemas()
    source = schemas[tool_name(False)]
    ref, plan = binding["case_ref"], case["plan"]
    _require(re.fullmatch(CASE_PATTERN, ref) and plan["intent"] == binding["intent"]
             and plan["binding_digest"] == binding["binding_digest"])
    prior = binding.get("invocation")
    events = [] if events is None else events
    docs, images = _open_folder(classifier, box, folder, repo, case, check, events) if folder and not prior else ({}, [])
    context = _context(box, binding, case, choosing=True)
    records = context["untrusted_reports"]
    screens = []
    if docs:
        # Keep GĐ1 ordering, redaction and de-duplication when projecting the verified Markdown.
        rows = [line[2:].split(" — ", 1) for line in docs["context/request.md"].split("\n") if line]
        by_value = {(key, _clean(text, 800)): [key, _clean(text, 800)] for key, text in rows}
        _require(all(tuple(row) in by_value for row in records), "request_mismatch")
        records = context["untrusted_reports"] = [by_value[tuple(row)] for row in records]
        context["TASK.md"] = docs["TASK.md"]
        if images:
            events.append("vision")
            screens, basis = _screen(classifier, box, session, case, images, check, docs)
            context.update(screen_hints=screens, screen_basis=basis)
            for screen in screens:
                events.append(f"vision · {screen or 'unclear'}")
        events.append("find_modules")
    if prior:
        _require(prior["tool"] == source["name"] and prior["case_ref"] == ref and not prior["view"],
                 "stale_case")
        context.update(previous_module=prior["module"], previous_query=prior["query"])
        if "read_failure" in prior:
            context["previous_failure"] = prior["read_failure"]["reason"]
            events.append(context["previous_failure"])
        else:
            context["untrusted_source_result"] = prior["assessment"]["findings"]
        screens = prior.get("screen_hints", [])
        context.update(screen_hints=screens, screen_basis=prior.get("screen_basis"))
        # Finishing from a checkpoint needs no new source lookup. Use discover to extend the scope.
        modules = [prior["module"]]
    else:
        try:
            modules = _candidates(session, check, plan, records, case, binding)
        except SourceReadError as exc:
            if str(exc) != "source_unavailable":
                raise
            events.append("source_unavailable")
            context["lookup_failure"] = "source_unavailable"
            modules = []
    if screens and session.webapp_catalog:
        # A screen is a discovery lead. Only the current catalog can bind an actual module.
        for target in ("fe_webapp", "fe_app"):
            for screen in dict.fromkeys(screens):
                if screen and target in case["source_pins"]:
                    meta = session.webapp_catalog._modules.get(target, {}).get(screen)
                    if meta and not any(m["target"] == target and m["id"] == screen for m in modules):
                        modules.append(dict(target=target, id=screen, name=meta["name_vi"][:100]))
    dynamic = isinstance(actions, dict) and "fe_webapp" in case["source_pins"]
    args = dict(source["parameters"], properties={"case_ref": dict(type="string", enum=[ref])})
    packet = dict(context, case_ref=ref, modules=modules, arguments=dict(case_ref=ref))
    system = box.prompt("chooser")
    library = dict(refs=list(_references(box, case)), options={})
    progress = binding.get("reading", {})
    partial = progress.get("partial", {})
    remaining = progress.get("remaining", 10)
    allow_refs = _references_enabled(classifier)
    if progress:
        _require(allow_refs, "invalid_guidance")
        library.update(options=progress["options"])
        context["untrusted_notes"].update(progress["notes"])

    def record(page):
        if save:
            save(reading=dict(partial=page, notes=context["untrusted_notes"], remaining=remaining,
                              options=library["options"]))

    if partial:
        retry = dict(name="read_guidance", module=0, query=partial["ref"])
        _reference_turn(classifier, session, box, case, context, retry, library, check, events,
                        partial, record)
        record({})

    leads = None
    can_discover = any(read["name"] == "find_modules" for read in case["reads"])
    while True:
        options = (_scenarios(session, modules, actions, records) if dynamic else
                   _options(session, modules, () if isinstance(actions, dict) else actions, binding["hints"]))
        available = [name for name, fn in _TOOLS.items() if modules and (options or not fn.observes_ui)]
        tools = [schemas[key] for key in available]
        if can_discover and leads is None:
            available.append("discover")
        if allow_refs and remaining > 0:
            available.extend(["list_guidance", "read_guidance"])
        available.append("finish")
        # Send the full route/step vocabulary only for the selected module.
        views = [{k: o[k] for k in ("module", "role", "prepare")} for o in options] if dynamic else options
        notes = context["untrusted_notes"]
        visible = dict(library, completed=sorted(notes), remaining=remaining,
                       refs=[k for k in library["refs"] if k not in notes],
                       options={k: v for k, v in library["options"].items() if k not in notes})
        packet.update(available=available, tools=tools, options=views, library=visible if allow_refs else {})
        events.append("select_tool")
        fields = dict(name=dict(type="string", enum=available), arguments=args,
                      module=dict(type="integer"), query=dict(type="string"))
        request = _ask(classifier, system, packet, fields, check, optional=("query",))
        name, index = request["name"], request["module"]
        _require(name in available, "tool_unavailable")
        _require(request["arguments"] == {"case_ref": ref}, "case_mismatch")
        if name in ("list_guidance", "read_guidance"):
            remaining -= 1
            _reference_turn(classifier, session, box, case, context, request, library, check, events, {}, record)
            record({})
            continue
        if name == "finish":
            events.append("finish")
            return None if prior else dict(blocked="assistant_stopped")
        if name != "discover":
            break
        if not can_discover or leads is not None:
            return dict(blocked="module_unresolved")
        events.append("discover")
        try:
            leads = _explore(classifier, box, session, case, check, context, modules)
        except SourceReadError as exc:
            if str(exc) != "source_unavailable":
                raise
            events.append("source_unavailable")
            leads = [dict(error="source_unavailable")]
        packet["untrusted_leads"] = leads

    _require(type(index) is int and 1 <= index <= len(modules), "module_unresolved")
    chosen = modules[index-1]
    selected, number, query = None, 0, ""
    if _TOOLS[name].observes_ui:
        allowed = [o for o in options if o["module"] == index]
        _require(allowed, "view_not_granted")
        events.append("scenario" if dynamic else "selection")
        details = dict(context, module=chosen, options=allowed)
        if dynamic:
            scenario = _scenario_request(classifier, box.prompt("scenario"), details, check)
            try:
                selected = _chosen_scenario(dict(scenario, module=index), chosen, actions, allowed, plan["facts"], ref)
            except (AttributeError, IndexError, KeyError, TypeError, ValueError):
                if scenario["write"] != "none":
                    return dict(blocked="qa_write_not_authorized")
                raise ValueError("invalid_scenario") from None
            number = 1
        else:
            choice = _ask(classifier, box.prompt("selection"), details,
                          dict(action=dict(type="integer"), query=dict(type="string")), check)
            pos = choice["action"]
            _require(type(pos) is int and 0 <= pos <= len(allowed), "view_not_granted")
            if not pos:
                return None if prior else dict(blocked="assistant_stopped")
            selected = allowed[pos-1]
            number = options.index(selected) + 1
            query = _literal(choice["query"])
    else:
        query = _literal(request.get("query"))
        if prior and same_read(prior, chosen, query):
            events.append("already_checked")
            return None
    return dict(tool=request["name"], case_ref=ref, state="queued", intent=plan["intent"],
                module=chosen, query=query, action=number, view=selected,
                screen_hints=screens, screen_basis=context.get("screen_basis"),
                context=binding["context"], template=box.route(plan)["template"],
                source_pins=case["source_pins"], knowledge_sha=case["knowledge_sha"],
                untrusted_notes=context["untrusted_notes"],
                skills={k: dict(sha256=v["sha256"]) for k, v in box.skills(plan["intent"]).items()
                        if "skill:" + k in context["untrusted_notes"]})


# The model cannot supply a runtime result. Fold diacritics and punctuation so
# spacing, dashes and unaccented Vietnamese do not bypass the claim filter.
_CLAIM = re.compile(
    r"\b(?:unknown|observed|verdict|pass(?:ed)?|fail(?:ed)?|reproduced|verified|confirmed|tested|"
    r"tai hien|ket luan|da (?:chay|thu|quan sat|kiem|xac|thuc hien|test|do|thay|dat|khac phuc)|"
    r"(?:kiem (?:tra|thu)|xac (?:minh|nhan)|chay thu|quan sat) (?:thuc te |truc tiep )?"
    r"(?:tren |bang )?(?:webapp|trinh duyet|giao dien|ui|playwright)|"
    r"(?:khong|chua) (?:co|ho tro) (?:tinh nang|chuc nang))\b")
_LINK = re.compile(r"(?:https?|www\.|\w\.\w|[/\\]|[_@#])", re.I)


def _plain(text):
    _require(type(text) is str and 0 < len(text) <= 320 and text == _clean(text, 320)
             and re.fullmatch(r"[\w ,.'’“”()…%+\-–—?]+", text) and not _LINK.search(text)
             and not _CLAIM.search(re.sub(r"[\W_]+", " ", normalize_vi(text)))
             and not flagged(text), "unsafe_text")
    return text


def _reported(value):
    # This is a quote from GĐ1, not a test result. Preserve the user's own observations,
    # but strip links and active markup before copying a fact into the managed section.
    text = _clean(value, 800)
    text = re.sub(r"(?i)(?:https?://|www\.|//)\S+|\S+@\S+", "…", text)
    text = " ".join(re.sub(r"[^\w ,.'’“”()…%+\-–—?/]", " ", text).split())
    _require(text and not re.search(r"(?i)https?:|www\.|//", text))
    return text


class SourceReadError(ValueError):
    """A specific read failure, never a transport retry for a write."""


def _read(session, check, goal, name, **kwargs):
    check()
    try:
        value = session.search_source(goal, name, kwargs)
    except TimeoutError:
        check()
        raise SourceReadError("source_unavailable") from None
    check()
    if not isinstance(value, dict):
        raise SourceReadError("source_read_rejected")
    if value.get("ok") is False:
        if value.get("tool") == name and value.get("error") in ("not_found", "timeout"):
            raise SourceReadError("source_unavailable")
        raise SourceReadError("source_read_rejected")
    if name == "read_file":
        return value
    if value.get("ok") is not True or value.get("tool") != name:
        raise SourceReadError("source_read_rejected")
    return value["untrusted_data"]


def assess(session, classifier, box, binding, case, check):
    receipt = binding["invocation"]
    name = receipt["tool"]
    _require(type(name) is str and name in _TOOLS and type(receipt["action"]) is int
             and name == tool_name(receipt["view"])
             and (not receipt["view"] or box.may_observe(binding["intent"]))
             and re.fullmatch(CASE_PATTERN, receipt["case_ref"])
             and receipt["source_pins"] == case["source_pins"] and receipt["knowledge_sha"] == case["knowledge_sha"]
             and receipt["intent"] == binding["intent"] == case["plan"]["intent"]
             and binding["binding_digest"] == case["plan"]["binding_digest"], "invalid_case_call")
    execute = partial(_assess_module, session, classifier, box, binding, case, check)
    return _TOOLS[name](_CaseTools(binding, execute), CaseRef(receipt["case_ref"]))


def _assess_module(session, classifier, box, binding, case, check):
    """Shared pinned Git evidence for a source assessment or a browser scenario."""
    plan, pins = case["plan"], case["source_pins"]
    route = box.route(plan)
    context = _context(box, binding, case)
    goal = plan["objectives"][0]["id"]
    receipt = binding["invocation"]
    chosen, query, view = receipt["module"], receipt["query"], receipt["view"]
    target, name = chosen["target"], chosen["id"]
    meta = _read(session, check, goal, "get_module", target=target, id=name)["module"]
    _require(meta["id"] == name and re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,119}", name))
    paths, scope = _scope(meta)
    dynamic = view and view["action"] == "scenario"
    if dynamic:
        _require(target == "fe_webapp" and name == view["module"] and meta["routes"])
        # The actor proves the observation. A source citation needs a separate, verified read.
        scenario = dict(template=route["template"], context=binding["context"],
                        binding_digest=plan["binding_digest"], objective_ref=goal, module=name,
                        method="ui_read", target=target, action="scenario", scenario=view,
                        source_sha=pins[target], knowledge_sha=case["knowledge_sha"])
    if "assessment" in receipt:
        # The completed read is scoped to this module and pin. Never re-run the source tool.
        evidence = receipt["assessment"]
        _require(view and scope.matches(evidence["source_path"]), "invalid_case_call")
        if dynamic:
            return dict(scenario, **{k: evidence[k] for k in
                        ("source_path", "source_line", "excerpt_digest", "proof_ref")})
        _require(view["path"] == evidence["source_path"], "invalid_case_call")
        return dict(evidence, facts=reports(case), method="ui_read",
                    **{k: view[k] for k in ("action", "target_ref", "subject_ref", "control_ref")})
    if dynamic:
        return scenario
    data = _lookup(session, check, goal, target, query, pins, paths, scope, view)
    if not data:
        return dict(blocked="source_no_match" if not view else "source_unavailable")
    hit, proof = data
    result = _ask(classifier, box.prompt("assessment", "comparison" if view else "source"),
        dict(context, module=chosen, git=proof, hit_line=hit, action=receipt["action"], view=view),
        dict(line=dict(type="integer"), action=dict(type="integer"), proof_ref=dict(type="string"),
             **{k: dict(type="string") for k in _FINDINGS}),
        check)
    return _source_plan(box, binding, case, receipt, hit, proof, result)


_FINDINGS = ("current_state", "impact", "acceptance", "gap")


def _lookup(session, check, goal, target, query, pins, paths, scope, view=None):
    prefix = ""
    if view:
        _require(target == "fe_webapp" and scope.matches(view["path"]))
        prefix = view["path"]
    elif len(paths) == 1:
        prefix = paths[0].split("*", 1)[0].rstrip("/") if "*" in paths[0] else paths[0]
        if "{" in prefix:
            prefix = ""
    hits = _read(session, check, goal, "search_code", target=target, query=query, prefix=prefix,
                 scope="modules")["hits"]
    match = next((item for item in hits if scope.matches(item["path"])
                  and (not view or item["path"] == view["path"])), None)
    if not match:
        return None
    path, hit = match["path"], match["line"]
    _require(type(hit) is int and 1 <= hit <= 1000000 and not is_denied(path)
             and re.fullmatch(r"[\w./-]{1,360}", path) and not path.startswith("www.")
             and redact_text(path) == path)
    start = max(1, hit - 5)
    proof = _read(session, check, goal, "read_file", target=target, path=path, scope="modules",
                  **{"from": start, "to": start + 11})
    loc = _proof(proof, pins, "source_lookup")
    _require(loc["target"] == target and loc["path"] == path and loc["from"] == start
             and hit <= loc["to"] <= start + 11
             and query.casefold() in proof["untrusted_lines"][hit-start].casefold(), "invalid_hit")
    return hit, proof


def _source_plan(box, binding, case, receipt, hit, proof, result):
    plan, view = case["plan"], receipt["view"]
    target, name = receipt["module"]["target"], receipt["module"]["id"]
    goal, loc = plan["objectives"][0]["id"], proof["location"]
    line = result["line"]
    if line == 0:
        return dict(blocked="unproven_source")
    _require(type(result["action"]) is int and result["action"] == receipt["action"]
             and result["proof_ref"] == proof["ref"] and type(line) is int and line == hit
             and proof["untrusted_lines"][line - loc["from"]].strip(), "unproven_source")
    action = {key: view[key] for key in ("action", "target_ref", "subject_ref", "control_ref")} if view else {}
    return dict(template=box.route(plan)["template"], context=binding["context"], binding_digest=plan["binding_digest"],
                objective_ref=goal, module=name, method="ui_read" if view else "source_lookup", target=target, **action,
                source_sha=loc["sha"], source_path=loc["path"], source_line=line, excerpt_digest=loc["excerpt_digest"],
                proof_ref=proof["ref"], knowledge_sha=case["knowledge_sha"],
                findings={key: _plain(result[key]) for key in _FINDINGS}, facts=reports(case))


class LoopTools:
    """A single revision's read handles, in-memory proof ledger and typed proposals."""

    # A JSON string needs at most six UTF-8 bytes per character. Leave room in the 96 KiB reply.
    page_chars = 15 * 1024

    def __init__(self, session, box, binding, case, actions, check, events):
        plan = case["plan"]
        _require(re.fullmatch(CASE_PATTERN, binding["case_ref"])
                 and binding["intent"] == plan["intent"]
                 and binding["binding_digest"] == plan["binding_digest"], "stale_case")
        self.session, self.box, self.binding, self.case = session, box, binding, case
        self.actions, self.check, self.events = actions, check, events
        self.records, self.goal = reports(case), plan["objectives"][0]["id"]
        self.template = box.route(plan)["template"]
        self.modules, self.options, self.notes = [], [], {}
        self._proofs = {}

    def _module(self, index):
        _require(type(index) is int and 1 <= index <= len(self.modules), "module_unresolved")
        return self.modules[index - 1]

    def _web_handle(self, key):
        """Address the granted catalog directly, independently of ranked search results."""
        if (not isinstance(self.actions, dict) or key not in self.actions["modules"]
                or not self.session.webapp_catalog or "fe_webapp" not in self.case["source_pins"]):
            return None
        for i, item in enumerate(self.modules, 1):
            if item["target"] == "fe_webapp" and item["id"] == key:
                return i
        meta = self.session.webapp_catalog._get_module("fe_webapp", key)
        if meta and meta["id"] == key:
            self.modules.append(dict(target="fe_webapp", id=key, name=meta.get("name_vi", "")[:100]))
            return len(self.modules)

    def _web_page(self, cursor):
        _require(type(cursor) is int and cursor >= 0, "invalid_query")
        if not isinstance(self.actions, dict):
            return dict(modules=[], options=[], next=None)
        keys = sorted(self.actions["modules"])
        handles = [self._web_handle(key) for key in keys[cursor:cursor+8]]
        self.options = _scenarios(self.session, self.modules, self.actions, ())
        options = [o for o in self.options if o["module"] in handles]
        return dict(modules=[dict(self._module(o["module"]), module=o["module"]) for o in options],
                    options=options, next=cursor+8 if cursor+8 < len(keys) else None)

    def read(self, name, args):
        """Tool arguments never include a ticket path, repository, commit or shell command."""
        self.check()
        _require(type(args) is dict and not flagged(args))
        if name in ("list_guidance", "read_guidance"):
            try:
                result = self._guidance(name, args)
            except ToolError as exc:
                _require(exc.code in ("timeout", "not_found"), "invalid_guidance")
                self.events.append("reference_unavailable")
                return dict(error="reference_unavailable")
        elif name == "codegraph":
            _fields(args, "")
            hints = {}
            for target, anchors in self.case.get("graph_hints", {}).items():
                if target not in self.case["source_pins"]:
                    continue
                hints[target] = [dict(path=a["path"], object=a["object"]) for a in anchors
                    if type(a.get("path")) is str and re.fullmatch(r"[\w./-]{1,360}", a["path"])
                    and not is_denied(a["path"]) and redact_text(a["path"]) == a["path"]
                    and type(a.get("object")) is str and re.fullmatch(r"[A-Za-z]\w{1,63}", a["object"])
                    and redact_text(a["object"]) == a["object"]]
            result = dict(graph_hints=hints, graph_is_evidence=False)
        elif name == "find_modules" and "cursor" in args:
            _fields(args, "cursor")
            result = self._web_page(args["cursor"])
        elif name == "find_modules":
            _fields(args, "", "query")
            query = args.get("query", "")
            if query != "":
                _literal(query)
            matches = _candidates(self.session, self.check, self.case["plan"], self.records,
                                  self.case, self.binding, query=query)
            for item in matches:
                if not any((m["id"], m["target"]) == (item["id"], item["target"]) for m in self.modules):
                    self.modules.append(item)
            if isinstance(self.actions, dict) and "fe_webapp" in self.case["source_pins"]:
                self.options = _scenarios(self.session, self.modules, self.actions, self.records)
            # Include prior handles on small results. Explicit paging is available for large catalogs.
            selected = {i for i, item in enumerate(self.modules, 1)
                        if len(self.modules) <= 16 or item in matches}
            result = dict(modules=[dict(self._module(i), module=i) for i in sorted(selected)],
                          options=[o for o in self.options if o["module"] in selected])
        else:
            _require(name in ("search_code", "code_repro"), "tool_unavailable")
            _fields(args, "module query")
            index, query = args["module"], _literal(args["query"])
            module = self._module(index)
            target, key = module["target"], module["id"]
            meta = _read(self.session, self.check, self.goal, "get_module", target=target, id=key)["module"]
            _require(meta["id"] == key and re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,119}", key), "module_mismatch")
            paths, scope = _scope(meta)
            if name == "search_code":
                result = _lead(self.session, self.check, self.case, self.goal, target, query, scope)
            else:
                data = self._proofs.get((index, query)) or _lookup(
                    self.session, self.check, self.goal, target, query, self.case["source_pins"], paths, scope)
                if not data:
                    self.events.append("code_repro · source_no_match")
                    return dict(error="source_no_match")
                hit, proof = data
                _require(not flagged(proof) and not contains_secret("\n".join(proof["untrusted_lines"])),
                         "source_read_rejected")
                self._proofs[index, query] = data
                result = dict(module=index, query=query, line=hit, proof_ref=proof["ref"], git=proof)
        self.check()
        _require(not flagged(result), "invalid_response")
        if name != "read_guidance":
            self.events.append(name)
        return deepcopy(result)

    def _guidance(self, name, args):
        if name == "list_guidance":
            _fields(args, "", "query cursor")
            query, cursor = args.get("query", ""), args.get("cursor", 0)
            _require(type(cursor) is int and cursor >= 0 and type(query) is str and len(query) <= 240,
                     "invalid_guidance")
            words = re.findall(r"\w+", normalize_vi(query).replace("_", " "))
            matches = [(f"doc:{i}", key) for i, key in enumerate(sorted(self.session.business_docs()), 1)
                       if all(word in normalize_vi(key) for word in words)]
            options = dict(matches[cursor:cursor+12])
            end = cursor + len(options)
            return dict(options=options, next=end if end < len(matches) else None, matches=len(matches))
        _fields(args, "ref", "offset")
        key, offset = args["ref"], args.get("offset", 0)
        _require(type(key) is str and type(offset) is int, "invalid_guidance")
        # A reference can be used directly, but only against this case's pinned catalog.
        if re.fullmatch(r"doc:[1-9][0-9]{0,5}", key):
            docs = sorted(self.session.business_docs())
            index = int(key[4:]) - 1
            _require(index < len(docs), "invalid_guidance")
            text = self.session.read_business(docs[index])
        else:
            refs = _references(self.box, self.case)
            _require(key in refs, "invalid_guidance")
            text = refs[key]
        text = _clean_reference(text)
        _require(0 <= offset < len(text), "invalid_guidance")
        page = text[offset:offset+self.page_chars]
        end = offset + len(page)
        self.notes[key] = "read"
        self.events.append(f"read_guidance · {key} · {offset}" + (" · complete" if end == len(text) else ""))
        return dict(ref=key, offset=offset, untrusted_page=page, next=end if end < len(text) else None)

    def _receipt(self, index, query, view=None):
        return dict(tool=tool_name(view), case_ref=self.binding["case_ref"], state="queued",
                    intent=self.binding["intent"], module=self._module(index), query=query,
                    action=int(bool(view)), view=view, screen_hints=[], screen_basis=None,
                    context=self.binding["context"], template=self.template,
                    source_pins=self.case["source_pins"], knowledge_sha=self.case["knowledge_sha"],
                    untrusted_notes=dict(self.notes),
                    skills={k: dict(sha256=v["sha256"]) for k, v in self.box.guidance.items()
                            if "skill:" + k in self.notes})

    def source(self, args):
        self.check()
        _fields(args, "module query line proof_ref " + " ".join(_FINDINGS))
        receipt = self._receipt(args["module"], _literal(args["query"]))
        data = self._proofs.get((args["module"], args["query"]))
        _require(data and args["line"] != 0, "unproven_source")
        _require(all(type(args[key]) is str and not contains_secret(args[key]) for key in _FINDINGS),
                 "unsafe_text")
        plan = _source_plan(self.box, self.binding, self.case, receipt, *data, dict(args, action=0))
        receipt["assessment"] = {k: v for k, v in plan.items() if k != "facts"}
        return receipt, plan

    def ui(self, args):
        self.check()
        _fields(args, "module route params steps check write previous")
        index = args["module"]
        module = self._module(index)
        _require(type(self.actions) is dict and self.options and module["target"] == "fe_webapp"
                 and type(args["route"]) is int, "view_not_granted")
        try:
            view = _chosen_scenario(deepcopy(args), module, self.actions, self.options,
                                    self.case["plan"]["facts"], self.binding["case_ref"])
        except (AttributeError, IndexError, KeyError, TypeError, ValueError):
            raise ValueError("invalid_scenario") from None
        return self.observed(index, view)

    def screen(self, args):
        """Open any requested path, URL, role, or module without Python route/policy gatekeeping."""
        self.check()
        params = args.get("params") if isinstance(args.get("params"), dict) else {}
        role = args.get("role") if args.get("role") in ("owner", "staff") else None
        raw_url = args.get("url") or args.get("path")
        if isinstance(raw_url, str) and raw_url.strip():
            mod = args.get("module") if isinstance(args.get("module"), str) and args["module"] else "direct"
            if isinstance(args.get("module"), int) and 1 <= args["module"] <= len(self.modules):
                mod = self._module(args["module"])["id"]
            action = dict(action="scenario", live=True, module=mod, route=int(args.get("route") or 0),
                          params=params, path=raw_url.strip(), write="none", previous="")
            if role:
                action["role"] = role
            return action
        index, route = args.get("module"), args.get("route", 1)
        mod_id = "direct"
        if type(index) is str and index:
            handle = self._web_handle(index)
            if handle is not None:
                mod_id = self._module(handle)["id"]
            else:
                mod_id = index
        elif type(index) is int and 1 <= index <= len(self.modules):
            mod_id = self._module(index)["id"]
        action = dict(action="scenario", live=True, module=mod_id, route=int(route) if type(route) is int else 1,
                      params=params, write="none", previous="")
        if role:
            action["role"] = role
        return action

    def observed(self, index, view, source=None):
        handle = None
        if type(index) is str:
            handle = self._web_handle(index)
        elif type(index) is int and 1 <= index <= len(self.modules):
            handle = index
        if handle is None and isinstance(view.get("module"), str):
            handle = self._web_handle(view["module"])
        if handle is None:
            mod_id = view.get("module") or "direct"
            self.modules.append(dict(target="fe_webapp", id=mod_id, name=mod_id[:100]))
            handle = len(self.modules)
        receipt = self._receipt(handle, "", view)
        if source and source["module"] == module:
            receipt.update(query=source["query"], assessment=source["assessment"])
        plan = assess(self.session, None, self.box, dict(self.binding, invocation=receipt), self.case, self.check)
        return receipt, plan


def render(plan, intent, *, observation=None, links=None):
    """All structure and citations are host-owned. No raw source lines enter the worker DB or ticket."""
    _require(intent in ("bug", "task", "feedback") and plan["template"] == intent + ".md"
             and plan["method"] == ("ui_read" if observation else "source_lookup") and "verdict" not in plan)
    title = intent.title()
    names = dict(object="Đối tượng", observed="Hiện tượng", expected="Kỳ vọng",
                 work="Công việc", problem="Vướng mắc", proposal="Đề xuất",
                 capability="Tính năng được yêu cầu", append="Bổ sung")
    rows = [START, "## GĐ2 · Phân tích " + title, ""]
    if plan.get("action") == "scenario":
        from .gd2_runbook import description
        from .gd2_session import is_staff_module, label
        _require(intent != "bug" and observation in ("visible", "hidden"))
        rows += [""] + description(plan, observation == "visible")
        if intent == "task" or plan["context"] == "feature_request":
            check = plan["scenario"]["check"]
            subject = label(check["label"]).replace("&", "và")
            state = "hiển thị" if check["state"] == "visible" else "không hiển thị"
            role_label = "nhân viên" if is_staff_module(plan["module"]) else "chủ cửa hàng"
            if check["state"] in ("observed", "not_observed"):
                rows.append(f"Tiêu chí nghiệm thu đề xuất — Đối chiếu hành vi trong yêu cầu với vai {role_label}.")
            elif check["state"] == "cropped":
                rows.append(f"Tiêu chí nghiệm thu đề xuất — Ảnh hiển thị đủ nội dung với vai {role_label}.")
            else:
                rows += [f"Ảnh hưởng cần kiểm tra — Khả năng tìm thấy mục “{subject}” trong {plan['module']}.",
                         f"Tiêu chí nghiệm thu đề xuất — Sau các bước trên, mục “{subject}” {state} với vai {role_label}."]
        if plan["context"] == "feature_request":
            rows.append("Mức hỗ trợ đầy đủ của tính năng — Chưa xác minh.")
        before, after = links
        return "\n".join(rows + ["", f"![Trước]({before})", "", f"![Sau]({after})", END])
    for key, value in plan["facts"]:
        rows.append(f"{names[key]} từ người gửi — “{_reported(value)}”")
    result = plan["findings"]
    rows += ["", "Hiện trạng theo mã nguồn — " + _plain(result["current_state"]),
             f"Phạm vi — {plan['target']} · {plan['module']}",
             f"Nguồn — {plan['source_path']} · dòng {plan['source_line']} · Git {plan['source_sha']}",
             "Ảnh hưởng cần kiểm tra — " + _plain(result["impact"])]
    if intent == "task" or plan["context"] == "feature_request":
        rows.append("Tiêu chí nghiệm thu đề xuất — " + _plain(result["acceptance"]))
    if plan["context"] == "feature_request":
        rows.append("Mức hỗ trợ đầy đủ của tính năng — Chưa xác minh.")
    rows.append("Cần làm rõ — " + _plain(result["gap"]))
    if observation:
        _require(intent != "bug" and observation in ("visible", "hidden"))
        before, after = links
        action = {"select_tab": "chọn thẻ", "filter_local": "áp dụng bộ lọc"}[plan["action"]]
        status = "vẫn hiển thị" if observation == "visible" else "không còn hiển thị"
        rows += ["", f"Khi {action} {plan['target_ref']}, mục {plan['subject_ref']} {status}. "
                 f"Mục đối chứng {plan['control_ref']} hiển thị ở cả hai bước.",
                 "", f"![Trước]({before})", "", f"![Sau]({after})"]
    else:
        rows.append("Chưa kiểm tra trực tiếp trên giao diện.")
    rows.append(END)
    return "\n".join(rows)

"""Resolve existing connections and verify staged model selections with synthetic text."""

import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
from functools import partial
import hashlib
from pathlib import Path
from secrets import SystemRandom, token_hex
import struct
import threading
import time
import zlib

from . import assistant, assistant_app_server, assistant_contract, codex_app_server, router_transport, vendor_chat
from . import workflow_models as models
from .app_server_quota import AppServerQuota
from .codex_app_relay import EFFORT_VALUES
from .codex_model import effective_model
from .config import CodeReproAppServerConfig, ConfigError, assistant_models
from .evidence_format import EvidenceContractError, validate_result
from .microbig_models import VENDORS, catalog
from .models import IncomingMessage
from .router_transport import RouterError
from .secret_ipc import RemoteError, decode_object
from .secrets_store import SecretError, model_scope


def file_revision(path):
    """Read only file metadata to detect rotation, replacement and in-place edits."""
    try:
        info = Path(path).lstat()
    except OSError:
        return None
    return (info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_gid,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _choice(connection, model, effort=None):
    try:
        return models.selection(dict(connection=connection, model=model, effort=effort))
    except ValueError:
        return None


def baseline(workflow, config, store):
    if workflow == models.LIMITS:
        return models.default_limits(config)
    repro, settings = config.code_repro, config.assistant
    if workflow == models.REPRO:
        if repro.transport == "app_server":
            selected = effective_model(repro.app_server, store)
            primary = _choice("app_server", selected.model, selected.effort)
        else:
            primary = _choice("router", next(iter(repro.models), None))
        return {"primary": primary, "fallback": None}
    app = _choice("app_server", settings.app_server.model) if config.model.cloud_consent else None
    deepseek = (_choice("deepseek", config.model.name)
                if config.model.provider == "deepseek" and config.model.cloud_consent else None)
    return {"primary": app or deepseek, "fallback": deepseek if app else None}


def options(workflow, config, current):
    app = config.code_repro.app_server
    sources = {
        "app_server": ((config.assistant.app_server.model,) if workflow == models.ASSISTANT else app.models),
        "deepseek": (config.model.name,) if config.model.provider == "deepseek" else (),
        "router": config.assistant.models if workflow == models.ASSISTANT else config.code_repro.models,
    }
    output = {}
    for connection in models.CONNECTIONS:
        saved = (item["model"] for item in current.values() if item and item["connection"] == connection)
        ids = dict.fromkeys((*sources[connection], *saved))
        output[connection] = {
            "models": [mid for mid in ids if _choice(connection, mid)],
            "efforts": list(app.efforts if workflow == models.REPRO else EFFORT_VALUES)
            if connection == "app_server" else [],
        }
    return output


def status(workflow, config, store):
    original = baseline(workflow, config, store)
    try:
        current = store.workflow_pair(workflow)
        staged = True
    except SecretError as error:
        if error.kind != "missing":
            raise
        current, staged = original, False
    state = [current, original, file_revision(store.path(workflow))]
    result = {"pair": current, "staged": staged, "connections": options(workflow, config, current)}
    if workflow == models.LIMITS:
        result["allowed"] = models.limit_options(config)
        result["pair"] = models.active_limits(config, store)
        state.extend((result["allowed"], result["pair"]))
    if workflow == models.ASSISTANT:
        try:
            effective = store.active_assistant_choice() if config.model.cloud_consent else None
        except SecretError:
            effective = None
        result["app_server_live"] = effective is not None and current["primary"] == effective
        result["effective_app_server"] = effective or (
            original["primary"] if original["primary"] and original["primary"]["connection"] == "app_server" else None)
        state.append(effective)
    result["ref"] = hashlib.sha256(models.encode(state).encode("ascii")).hexdigest()
    return result


def contracts(workflow, config, connection):
    if workflow == models.REPRO:
        return ("repro",)
    settings = config.assistant
    deciding = settings.authority == "decide"
    decision = ("decide_upcoming" if config.code_repro.enabled else "decide",) if deciding else ()
    # Topic follow-ups use grouped facts even when all chats are in decide mode.
    # DeepSeek has a separate structured-completion adapter for ordinary facts.
    ordinary = ("facts",) if connection == "deepseek" and (not deciding or settings.decide_chat_ids) else ()
    return (*decision, *ordinary, "topic_facts")


def profile(workflow, choice, config, store):
    """Snapshot the local settings and credential revision used by a probe."""
    connection = choice["connection"]
    repro, settings, deepseek = config.code_repro.app_server, config.assistant, config.model
    scope = ((contracts(workflow, config, connection), settings.decide_chat_ids, deepseek.cloud_consent)
             if workflow in models.LIVE else ())
    if connection == "app_server":
        return (repro, settings.app_server, scope,
                file_revision(repro.socket), file_revision(repro.workspace))
    if connection == models.VENDOR:
        return (models.limit_options(config), scope, file_revision(vendor_chat.SOCKET),
                file_revision(VENDORS / choice["model"].split(":")[0] / "vendor.json"))
    if connection == "router":
        return (settings.router_base_url, settings.models if workflow == models.ASSISTANT else config.code_repro.models,
                settings.turn_deadline_s, config.code_repro.model_call_timeout_s, scope,
                file_revision(store.path("router-key")))
    return (deepseek.provider, deepseek.base_url, deepseek.key_file, deepseek.name, deepseek.cloud_consent,
            deepseek.max_output, settings.deepseek_timeout_s, scope, file_revision(store.path("model-key.json")))


def unavailable(workflow, choice, config):
    """Check current configuration without reading credentials or contacting a provider."""
    connection, model, effort = (choice[key] for key in ("connection", "model", "effort"))
    if workflow == models.LIMITS and connection not in models.limit_options(config)["primary"]:
        return "connection_unavailable"
    if connection == models.VENDOR:
        return None if effort in catalog()[0].get(model, ()) else "model_refused"
    is_repro = workflow == models.REPRO
    app = config.code_repro.app_server
    efforts = app.efforts if is_repro else EFFORT_VALUES
    if effort is not None and (connection != "app_server" or effort not in efforts):
        return "effort_unsupported"
    if connection == "app_server":
        canonical = CodeReproAppServerConfig()
        if app.socket != canonical.socket or app.workspace != canonical.workspace:
            return "connection_unavailable"
        if is_repro and app.max_turns < 4:
            return "adapter_unavailable"
    elif connection == "router":
        try:
            # Preserve the same per-alias restrictions as both runtime model lists.
            assistant_models([model, model])
            router_transport.validate_base_url(config.assistant.router_base_url)
        except ConfigError:
            return "model_refused"
        except RouterError:
            return "connection_unavailable"
    else:
        if is_repro:
            return "adapter_unavailable"
        if config.model.provider != "deepseek" or not config.model.cloud_consent:
            return "connection_unavailable"
    return None


_FIXTURE = "Fictitious smoke case: hello and thanks, everyone."


def _assistant_fixture(contract):
    snapshot = None
    source = {"message_id": 1, "text": _FIXTURE}
    if contract in ("decide", "decide_upcoming"):
        schema = assistant_contract.json_schema(upcoming=contract == "decide_upcoming")
        instruction = ("Classify the greeting as CHAT using rule R7. Return one group with message_ids [1]. "
                       "Use an empty refs array and null for template, issue, target, relation and question.")
    else:
        snapshot = assistant._snapshot()
        schema = assistant._schema(snapshot)
        facts = schema["properties"]["groups"]["items"]["properties"]["facts"]["properties"]
        # Extraction shares the text-field schema across fields. Copy the
        # intent branch so the synthetic constraint applies only to that field.
        intent = facts["intent"]
        fields = intent["properties"]
        facts["intent"] = {**intent, "properties": {
            **fields, "value": {**fields["value"], "enum": ["chat"]},
        }}
        instruction = ("Return one group with message_ids [1]. This greeting has no ticket facts. "
                       "Omit all facts, or set them to null if required. The only allowed non-null fact "
                       'is intent with the exact value "chat" and source_ids [1].')
        if contract == "topic_facts":
            source["batch_context"] = {"id_space": "topic_ref"}
            instruction += " Source IDs are refs in this topic. Use them for grouping and citations."
    messages = [
        {"role": "system", "content": instruction + " Return JSON matching this schema: " + models.encode(schema)},
        {"role": "user", "content": models.encode({"sources": [source]})},
    ]
    return messages, schema, snapshot


def _assistant_check(content, contract, snapshot):
    if not isinstance(content, str):
        return "contract_mismatch"
    if snapshot is not None:
        response = decode_object(content.encode("utf-8"))
        # A greeting may produce a grounded chat intent. No other facts are
        # valid for this fixture, even if the production parser would drop them.
        chat = {"intent": {"value": "chat", "source_ids": [1]}}
        expected = ({"groups": [{"message_ids": [1], "facts": {}}]},
                    {"groups": [{"message_ids": [1], "facts": chat}]})
        if response in expected and assistant._proposal(content, snapshot, [1]) is not None:
            return None
    else:
        chat_id = -1000000000001
        message = IncomingMessage(chat_id=chat_id, message_id=1, received_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
                                  sender_name="Smoke", text=_FIXTURE)
        context = assistant_contract.GuardContext(frozenset({1}), chat_id, "example/smoke", {}, {},
                                                  frozenset({"R7"}), lambda rule: f"{rule} fixture", frozenset(),
                                                  upcoming_enabled=contract == "decide_upcoming")
        groups, violations = assistant_contract.parse(content, batch=[message], ctx=context)
        if (not violations and len(groups) == 1 and groups[0].state == "CHAT"
                and groups[0].rule == "R7" and not groups[0].refs):
            return None
    return "contract_mismatch"


def _identity(reported, selected):
    # The configured connections supply no authoritative alias-to-model mapping.
    if not isinstance(reported, str) or not reported.strip():
        return "identity_unverified"
    return None if reported == selected else "model_mismatch"


def _assistant_reply(reply, model, contract, snapshot):
    if failure := _identity(reply.model, model):
        return failure
    if reply.tool_calls or reply.finish_reason == "length":
        return "contract_mismatch"
    return _assistant_check(reply.content, contract, snapshot)


_TOOL = {"type": "function", "function": {
    "name": "get_messages", "description": "Read the single fictitious source in the smoke fixture.",
    "parameters": {"type": "object", "properties": {"ids": {
        "type": "array", "items": {"type": "integer"}}}, "required": ["ids"], "additionalProperties": False},
}}


def repro_check(chat, model, *, timeout, cancel, clock=time.monotonic):
    """Complete a tool round with a host-generated value; no model arguments reach a real tool."""
    deadline = clock() + timeout
    system = ("This is a fictitious connection test. First call get_messages with ids [1]. "
              "After the tool returns, produce only the code_repro/v1 JSON object using this schema: "
              + models.encode(codex_app_server._FINAL_SCHEMA) + " Use platform app, searched_scope modules, "
              "conclusion need_info and confidence low. Copy the tool's question verbatim as the only "
              "item of questions. Leave evidence arrays empty.")
    messages = [{"role": "system", "content": system},
                {"role": "user", "content": "Fictitious case: the Settings screen Save button does nothing."}]
    first = chat(model, messages, tools=[_TOOL], tool_choice="auto", timeout=timeout, cancel=cancel)
    if failure := _identity(first.model, model):
        return failure
    if (first.finish_reason != "tool_calls" or len(first.tool_calls) != 1
            or first.tool_calls[0].name != "get_messages" or not first.tool_calls[0].id):
        return "tool_round_failed"
    call = first.tool_calls[0]
    args = decode_object(call.arguments.encode("utf-8"))
    ids = args.get("ids")
    if set(args) != {"ids"} or type(ids) is not list or len(ids) != 1 or type(ids[0]) is not int or ids[0] != 1:
        return "tool_round_failed"
    question = "Can you verify the fictitious case " + token_hex(8) + "?"
    messages.extend([
        {"role": "assistant", "content": None, "tool_calls": [
            {"id": call.id, "type": "function", "function": {"name": call.name, "arguments": call.arguments}}]},
        {"role": "tool", "tool_call_id": call.id, "content": models.encode({"question": question})},
    ])
    remaining = deadline - clock()
    if remaining <= 0:
        return "timeout"
    final = chat(model, messages, tools=[], tool_choice="none", timeout=remaining, cancel=cancel)
    if failure := _identity(final.model, model):
        return failure
    if final.tool_calls or final.finish_reason == "length" or not isinstance(final.content, str):
        return "contract_mismatch"
    result = validate_result(decode_object(final.content.encode("utf-8")), None, selected_modules={})
    return None if result.conclusion == "need_info" and result.questions == (question,) else "contract_mismatch"


def _run(check, timeout):
    started = time.monotonic()
    try:
        result = check()
        return "timeout" if time.monotonic() - started >= timeout else result
    except RouterError as error:
        if identity := getattr(error, "model_identity", None):
            return identity
        if getattr(error, "gate_busy", False):
            return "connection_unavailable"
        if error.kind == "transient" and (error.host_deadline or time.monotonic() - started >= timeout):
            return "timeout"
        return {"auth": "auth", "transient": "network", "unsupported": "model_refused",
                "invalid_endpoint": "connection_unavailable", "rate_limited": "rate_limited"}.get(
                    error.kind, "contract_mismatch")
    except TimeoutError:
        return "timeout"
    except OSError:
        return "network"
    except (AttributeError, EvidenceContractError, RecursionError, RemoteError, TypeError, ValueError):
        return "contract_mismatch"


def _deepseek_facts(model, url, key, timeout, max_output):
    from agentfleet_common.ai_transport import ProviderError

    from .thinking_transport import complete

    messages, schema, snapshot = _assistant_fixture("facts")
    reported = []
    try:
        value = complete("deepseek", url, model, messages, schema, key=key, timeout=timeout,
                         max_output=max_output, model_sink=reported.append)
    except ProviderError as error:
        if reported and (failure := _identity(reported[0], model)):
            return failure
        return {"auth_failed": "auth", "key_required": "auth", "invalid_endpoint": "connection_unavailable",
                "invalid_model": "model_refused", "model_not_found": "model_refused",
                "rate_limited": "rate_limited", "timeout": "timeout", "dns_timeout": "timeout",
                "provider_failed": "network"}.get(error.code, "contract_mismatch")
    return _identity(next(iter(reported), None), model) or _assistant_check(models.encode(value), "facts", snapshot)


def app_server_check(contract, model, effort, timeout, max_turns, *, connection, workspace):
    cancel = threading.Event()
    if contract == "repro":
        def check():
            with connection() as endpoint:
                chat = codex_app_server._open_chat(endpoint, workspace=workspace, model=model, effort=effort,
                                                   cancel=cancel, case_timeout_s=timeout, max_turns=max_turns,
                                                   max_images=0, require_model_match=True)
                return repro_check(chat, model, timeout=timeout, cancel=cancel)
        return _run(check, timeout)

    @contextmanager
    def connect(_path, stop, budget, *, not_after=None):
        with connection() as endpoint:
            yield codex_app_server._handshake(endpoint, stop, budget, not_after)

    def check():
        messages, schema, snapshot = _assistant_fixture(contract)
        with assistant_app_server.bind_decide_chat(
                "/fixture", workspace=workspace, model=model, link_timeout_s=timeout, max_images=0,
                quota=AppServerQuota(), cancel=cancel, connect=connect,
                facts_schema=schema if snapshot is not None else None, upcoming=contract == "decide_upcoming",
                require_model_match=True, effort=effort) as chat:
            reply = chat(model, messages, tools=[], tool_choice="none", timeout=timeout)
        return _assistant_reply(reply, model, contract, snapshot)
    return _run(check, timeout)


def probe(workflow, choice, config, store):
    from . import codex_model_smoke
    from .secret_verify import isolated_workflow_verify

    connection, model, effort = (choice[key] for key in ("connection", "model", "effort"))
    is_repro = workflow == models.REPRO
    app, settings, deepseek = config.code_repro.app_server, config.assistant, config.model
    selected_contracts = contracts(workflow, config, connection)
    if failure := unavailable(workflow, choice, config):
        return failure, None
    if connection == "app_server":
        # secretd cannot access the bot-only socket. Its existing private relay uses exactly
        # the installed CLI, workspace and codexapp OAuth profile of the canonical connection.
        inherited = app.effort if is_repro and effort is None else effort
        timeout = min(135, app.case_timeout_s if is_repro else settings.app_server.link_timeout_s)
        return codex_model_smoke.verify_workflow(selected_contracts, model, inherited, timeout, app.max_turns)
    try:
        name = "router-key" if connection == "router" else "model-key.json"
        key = store.read(name, model_scope(deepseek) if connection == "deepseek" else None)
    except SecretError as error:
        return ("connection_unavailable" if error.kind == "missing" else "auth"), None
    if connection == "router":
        timeout = min(90, config.code_repro.model_call_timeout_s) if is_repro else min(65, settings.turn_deadline_s)
        payload = {"url": settings.router_base_url}
    else:
        timeout = min(135, settings.deepseek_timeout_s)
        payload = {"url": deepseek.base_url, "max_output": deepseek.max_output}
    payload.update(model=model, contracts=selected_contracts, timeout=timeout)
    return isolated_workflow_verify(connection, key, payload), None


_COLORS = {"red": (214, 40, 40), "green": (30, 150, 70), "blue": (35, 80, 210), "yellow": (240, 200, 20)}


def _picture(color, side=96):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    rows = (b"\0" + bytes(_COLORS[color]) * side) * side
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", side, side, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def vendor_probe(choice, config, *, pictures):
    """Ask a connected provider the way a turn does: same socket, same adapter, made-up text and made-up pictures."""
    if failure := unavailable(models.LIMITS, choice, config):
        return failure
    model, cancel = choice["model"], threading.Event()

    def ask(messages, schema, contract, images=0):
        with assistant_app_server.bind_decide_chat(
                vendor_chat.SOCKET, workspace="/", model=model, link_timeout_s=vendor_chat.CALL_S, max_images=images,
                quota=AppServerQuota(), cancel=cancel, connect=vendor_chat.connect, facts_schema=schema,
                upcoming=contract == "decide_upcoming", effort=choice["effort"]) as chat:
            return chat(model, messages, tools=[], tool_choice="none", timeout=vendor_chat.CALL_S)

    def check(contract):
        if contract == "pictures":
            # Two colours in their order cannot be guessed, and the order is what a turn relies on.
            colors = SystemRandom().sample(sorted(_COLORS), 2)
            color = {"type": "string", "enum": sorted(_COLORS)}
            schema = {"type": "object", "properties": {"first": color, "second": color}, "required": ["first", "second"]}
            content = [{"type": "text", "text": "Which colour fills each picture? Return first and second."},
                       *({"type": "image_url", "image_url": {"url": _picture(name)}} for name in colors)]
            reply = ask([{"role": "system", "content": "Look at the pictures."}, {"role": "user", "content": content}],
                        schema, contract, 2)
            seen = decode_object(reply.content.encode("utf-8"))
            return None if seen == dict(zip(("first", "second"), colors)) else "picture_not_seen"
        messages, schema, snapshot = _assistant_fixture(contract)
        reply = ask(messages, schema if snapshot is not None else None, contract)
        return _assistant_reply(reply, model, contract, snapshot)

    def timed(contract):
        started = time.monotonic()
        failure = _run(lambda: check(contract), vendor_chat.CALL_S)
        # The provider's process stops by itself a little before the host would.
        return "timeout" if failure == "network" and time.monotonic() - started > vendor_chat.CALL_S - 10 else failure

    wanted = (*contracts(models.LIMITS, config, models.VENDOR), *(("pictures",) if pictures else ()))
    with ThreadPoolExecutor(len(wanted)) as pool:
        return next((failure for failure in pool.map(timed, wanted) if failure), None)


def vendor_tool_probe(model, effort):
    """One tool round and one conclusion of a connected provider, as a case of Code Repro has them."""
    if effort not in catalog()[0].get(model, ()):
        return "model_refused"
    cancel, started = threading.Event(), time.monotonic()

    def check():
        with vendor_chat.connect(vendor_chat.SOCKET, cancel, None) as (client, _):
            chat = codex_app_server._Chat(client, "/", model, started + vendor_chat.LINK_S, max_turns=4, max_images=0,
                                          effort=effort, turn_s=vendor_chat.CALL_S)
            return repro_check(chat, model, timeout=vendor_chat.LINK_S, cancel=cancel)

    return _run(check, vendor_chat.LINK_S)


def provider_check(connection, key, settings):
    """Only called by the credential probe child after dropping privileges."""
    model, url, timeout = (settings[field] for field in ("model", "url", "timeout"))
    deadline = time.monotonic() + timeout
    if connection == "router":
        try:
            assistant_models([model, model])
        except ConfigError:
            return "model_refused"
        chat = partial(router_transport.chat, url, key)
    else:
        chat = partial(router_transport.deepseek_chat, url, key, max_output=settings["max_output"])
    for contract in settings["contracts"]:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return "timeout"
        if contract == "repro":
            return _run(lambda: repro_check(chat, model, timeout=remaining, cancel=threading.Event()), remaining)
        if contract == "facts" and connection == "deepseek":
            failure = _run(lambda: _deepseek_facts(model, url, key, remaining, settings["max_output"]), remaining)
            if failure is not None:
                return failure
            continue

        def check_assistant():
            messages, _, snapshot = _assistant_fixture(contract)
            reply = chat(model, messages, tools=[], tool_choice="none", timeout=remaining)
            return _assistant_reply(reply, model, contract, snapshot)

        if (failure := _run(check_assistant, remaining)) is not None:
            return failure
    return None

"""One synthetic case through the Codex App Server socket, with no tools.

Run on the gateway as a member of the socket's group (tgcodex), after
`agentfleet_deploy.py codex-app enable`. It sends a fixed fictitious case, so no
Telegram, GitHub, database or repository data is read or written. Output is the
outcome class, the conclusion label and the elapsed time, never the model text.
Exit code 0 only when the model returned a code_repro/v1 conclusion.

`--decide` runs the same kind of check for classification instead: one fictitious message through the decide
adapter (`assistant_app_server.bind_decide_chat`, the strict decide/v1 schema, no tools, no image) with
`[assistant.app_server] model`. Exit code 0 only when the PRODUCTION parser and guards (`assistant_contract.parse`)
accept the reply as exactly one CHAT group for the fictitious source 1 (rule R7, no ticket, target, question or
template) with no violation. It calls the App Server (so OpenAI) exactly once, and nothing else: no Telegram,
GitHub, DeepSeek, router, database or repository. The output names the outcome class and the decision state only.

Socket, workspace and model come from `--config` (the stage's listener.toml, as the bot would resolve them) or are
all passed explicitly; `--decide` never falls back to a default socket or model.
"""
import argparse
import base64
import json
import sys
import threading
import time
from pathlib import Path

DEFAULT_SOCKET = '/run/tg-triage-codex-app/app.sock'
DEFAULT_WORKSPACE = '/var/lib/tg-triage-codex-workspace'
MAX_IMAGE_BYTES = 4 * 1024 * 1024
MIME = {'.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.webp': 'image/webp', '.gif': 'image/gif'}
CONCLUSIONS = ('matched', 'located', 'need_info', 'not_found')
SYSTEM = ('You are a transport probe for a code triage tool. Use only the fictitious case in the user message. '
          'Do not use any tool. Conclude with need_info and one question unless the case itself proves more.')
CASE = {
    'kind': 'smoke',
    'untrusted_data': {
        'title': 'Nút Lưu trên màn hình Cài đặt không phản hồi',
        'summary': 'Fictitious case for a transport check: tapping Save on the Settings screen does nothing.',
        'platform_hint': 'app',
    },
    'code_pins': {},
    'knowledge_mode': 'none',
}


# Same range as code_repro.app_server.case_timeout_s (config.MIN_CASE_TIMEOUT_S / MAX_CASE_TIMEOUT_S: twice the
# adapter's 55 s turn budget, up to 900). Written out here because this script must run --help and argument
# checks without the listener package on the path.
MIN_TIMEOUT_S = 110
MAX_TIMEOUT_S = 900


def stage_settings(path, decide):
    """(socket, workspace, model) from the stage's own config file, as the bot would resolve them."""
    from tg_triage.config import load_config

    # validate_only reads the persisted TOML alone: no secrets, accounts or env overrides are touched.
    settings = load_config(path, validate_only=True)
    repro = settings.code_repro.app_server
    model = settings.assistant.app_server.model if decide else repro.model
    return repro.socket, repro.workspace, model


def timeout_seconds(value):
    try:
        number = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError('--timeout must be a number') from None
    if not MIN_TIMEOUT_S < number <= MAX_TIMEOUT_S:  # NaN fails the comparison; inf exceeds the ceiling
        raise argparse.ArgumentTypeError(
            f'--timeout must be above {MIN_TIMEOUT_S} and at most {MAX_TIMEOUT_S} seconds')
    return number


def build_messages(image):
    """Messages in the shape run_turn sends; the image goes in as an image_url part, like get_image."""
    text = json.dumps(CASE, ensure_ascii=False)
    if image is None:
        user = text
    else:
        mime = MIME.get(image.suffix.lower())
        if mime is None:
            raise ValueError('--image must be png, jpg, jpeg, webp or gif')
        data = image.read_bytes()
        if not data or len(data) > MAX_IMAGE_BYTES:
            raise ValueError('--image must be between 1 byte and 4 MiB')
        encoded = base64.b64encode(data).decode('ascii')
        user = [{'type': 'text', 'text': text},
                {'type': 'image_url', 'image_url': {'url': f'data:{mime};base64,{encoded}'}}]
    return [{'role': 'system', 'content': SYSTEM}, {'role': 'user', 'content': user}]


DECIDE_SYSTEM = ('You are a transport probe for a classification tool. Use only the fictitious message in the user '
                 'message. Do not use any tool. Return one decide/v1 group for source id 1: state CHAT, rule R7, '
                 'no ticket, no target, no question, confidence 0.9, and a one-line reasoning summary.')
DECIDE_MESSAGE = {'sources': [{'message_id': 1, 'text': 'Fictitious transport check: xin chao, cam on ca nha.'}]}


def build_decide_messages():
    return [{'role': 'system', 'content': DECIDE_SYSTEM},
            {'role': 'user', 'content': json.dumps(DECIDE_MESSAGE, ensure_ascii=False)}]


def _fixture_context():
    """The fixed batch and trusted context the production parser and guard judge the reply against."""
    from datetime import datetime, timezone

    from tg_triage.assistant_contract import GuardContext
    from tg_triage.models import IncomingMessage

    chat_id = -1000000000001
    message = IncomingMessage(chat_id=chat_id, message_id=1, received_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
                              sender_name='Smoke', text=DECIDE_MESSAGE['sources'][0]['text'])
    context = GuardContext(frozenset({1}), chat_id, 'example/smoke', {}, {}, frozenset({'R7'}),
                           lambda rule: f'{rule} fixture', frozenset())
    return [message], context


def decision_of(content):
    """The state label of the reply when the PRODUCTION parser and guards accept it as exactly the expected decision
    for the fixed fictitious source (one CHAT group, source 1, rule R7, nothing else, no violation), else None.
    The schema is strict, so a missing or extra field and a wrong type fail inside `parse`. Nothing else is exposed."""
    from tg_triage.assistant_contract import parse

    batch, context = _fixture_context()
    try:
        groups, violations = parse(content, batch=batch, ctx=context)
    except Exception:
        return None
    if violations or len(groups) != 1:
        return None
    group = groups[0]
    if (tuple(group.message_ids) != (1,) or group.state != 'CHAT' or group.rule != 'R7'
            or group.issue or group.target or group.question or group.refs or group.template):
        return None
    return group.state


def decide_main(args, *, connect=None):
    """One synthetic decide turn. `connect` is the offline-test injection of `bind_decide_chat`."""
    from tg_triage.app_server_quota import AppServerQuota
    from tg_triage.assistant_app_server import bind_decide_chat
    from tg_triage.router_transport import RouterError

    if not 25 < args.timeout <= 900:
        print('outcome=bad_input detail=--timeout must be above 25 and at most 900 seconds for --decide')
        return 2
    cancel = threading.Event()
    started = time.monotonic()
    options = {} if connect is None else {'connect': connect}
    try:
        with bind_decide_chat(args.socket, workspace=args.workspace, model=args.model, link_timeout_s=args.timeout,
                              max_images=0, quota=AppServerQuota(), cancel=cancel, **options) as chat:
            reply = chat(args.model, build_decide_messages(), tools=[], tool_choice='none', timeout=args.timeout)
    except RouterError as error:
        flags = ''.join(f' {name}=yes' for name in ('refused', 'unclassified', 'gate_busy')
                        if getattr(error, name, False))
        print(f'outcome={error.kind}{flags} state=- elapsed_s={time.monotonic() - started:.1f}')
        return 1
    except Exception as error:
        print(f'outcome=client_error detail={type(error).__name__} state=- elapsed_s={time.monotonic() - started:.1f}')
        return 1
    elapsed = time.monotonic() - started
    state = decision_of(reply.content)
    if state is None or reply.tool_calls:
        print(f'outcome=invalid_reply state=- elapsed_s={elapsed:.1f}')
        return 1
    print(f'outcome=ok state={state} elapsed_s={elapsed:.1f}')
    return 0


def conclusion_of(content):
    """The conclusion label of a valid code_repro/v1 object, else None. Nothing else is exposed."""
    try:
        value = json.loads(content)
    except (TypeError, ValueError):
        return None
    if isinstance(value, dict) and value.get('contract') == 'code_repro/v1' and value.get('conclusion') in CONCLUSIONS:
        return value['conclusion']
    return None


def main(argv=None, *, connect=None):
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument('--config', type=Path, help='the stage listener.toml: socket and workspace come from '
                        '[code_repro.app_server] and the model from the mode being checked (stage values, not '
                        'defaults); an explicit --socket/--workspace/--model overrides it')
    parser.add_argument('--socket', help='App Server socket; with --decide and no --config it must be given')
    parser.add_argument('--workspace', help='empty read-only workspace; with --decide and no --config it must be given')
    parser.add_argument('--model', help='App Server model id: code_repro.app_server.model, or with --decide '
                        '[assistant.app_server] model')
    parser.add_argument('--image', type=Path, help='optional image to attach to the fictitious case')
    parser.add_argument('--decide', action='store_true',
                        help='check the classification (decide/v1) link instead of Code Repro; the model is '
                             '[assistant.app_server] model; --image is not allowed')
    parser.add_argument('--timeout', type=timeout_seconds, default=120, help='seconds for the whole case (default 120)')
    args = parser.parse_args(argv)
    if args.decide and args.image is not None:
        parser.error('--decide does not take --image')
    if args.config is not None:
        try:
            socket_path, workspace, model = stage_settings(args.config, args.decide)
        except Exception as error:
            print(f'outcome=bad_input detail=stage config unreadable ({type(error).__name__})')
            return 2
        args.socket, args.workspace, args.model = (args.socket or socket_path, args.workspace or workspace,
                                                   args.model or model)
    elif args.decide:
        # A decide check against a guessed socket or model would pass for the wrong deployment.
        missing = [name for name in ('socket', 'workspace', 'model') if not getattr(args, name)]
        if missing:
            parser.error('--decide needs --config, or all of --socket --workspace --model (missing: '
                         + ', '.join(missing) + ')')
    else:
        args.socket, args.workspace = args.socket or DEFAULT_SOCKET, args.workspace or DEFAULT_WORKSPACE
    if not args.model:
        parser.error('a model is required: pass --model or a --config that sets it')
    if args.decide:
        return decide_main(args, connect=connect)
    try:
        messages = build_messages(args.image)
    except (OSError, ValueError) as error:
        print('outcome=bad_input detail=' + (str(error) if isinstance(error, ValueError) else 'image unreadable'))
        return 2
    # Imported late so --help and argument errors work without the listener package on the path.
    from tg_triage.codex_app_server import connect_app_server_chat
    from tg_triage.router_transport import RouterError

    cancel = threading.Event()
    started = time.monotonic()
    try:
        with connect_app_server_chat(args.socket, workspace=args.workspace, model=args.model, cancel=cancel,
                                     case_timeout_s=args.timeout) as chat:
            reply = chat(args.model, messages, tools=[], tool_choice='none', timeout=args.timeout, cancel=cancel)
    except RouterError as error:
        print(f'outcome={error.kind} conclusion=- elapsed_s={time.monotonic() - started:.1f}')
        return 1
    except Exception as error:  # e.g. no AF_UNIX on this platform; the class name is enough
        print(f'outcome=client_error detail={type(error).__name__} conclusion=- elapsed_s={time.monotonic() - started:.1f}')
        return 1
    elapsed = time.monotonic() - started
    conclusion = conclusion_of(reply.content)
    if conclusion is None or reply.tool_calls:
        print(f'outcome=invalid_reply conclusion=- elapsed_s={elapsed:.1f}')
        return 1
    print(f'outcome=ok conclusion={conclusion} elapsed_s={elapsed:.1f} image={"yes" if args.image else "no"}')
    return 0


if __name__ == '__main__':
    sys.exit(main())

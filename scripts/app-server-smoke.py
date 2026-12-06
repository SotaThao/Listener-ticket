"""One synthetic case through the Codex App Server socket, with no tools.

Run on the gateway as a member of the socket's group (tgcodex), after
`agentfleet_deploy.py codex-app enable`. It sends a fixed fictitious case, so no
Telegram, GitHub, database or repository data is read or written. Output is the
outcome class, the conclusion label and the elapsed time, never the model text.
Exit code 0 only when the model returned a code_repro/v1 conclusion.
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


def conclusion_of(content):
    """The conclusion label of a valid code_repro/v1 object, else None. Nothing else is exposed."""
    try:
        value = json.loads(content)
    except (TypeError, ValueError):
        return None
    if isinstance(value, dict) and value.get('contract') == 'code_repro/v1' and value.get('conclusion') in CONCLUSIONS:
        return value['conclusion']
    return None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument('--socket', default=DEFAULT_SOCKET, help='App Server socket (default %(default)s)')
    parser.add_argument('--workspace', default=DEFAULT_WORKSPACE, help='empty read-only workspace (default %(default)s)')
    parser.add_argument('--model', required=True, help='App Server model id, as configured in code_repro.app_server.model')
    parser.add_argument('--image', type=Path, help='optional image to attach to the fictitious case')
    parser.add_argument('--timeout', type=timeout_seconds, default=120, help='seconds for the whole case (default 120)')
    args = parser.parse_args(argv)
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

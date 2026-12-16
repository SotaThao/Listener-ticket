"""Private entry point of a transient editor unit. Run with Python -IB, no imports from the app."""
import json
import os
import re
import subprocess
import sys


def _request():
    raw = sys.stdin.buffer.readline(512)
    if not raw.endswith(b"\n"):
        raise ValueError("missing authorization")
    return json.loads(raw)


def _reply(**payload):
    print(json.dumps(dict(ok=True, **payload)), flush=True)


def run(argv):
    if not sys.flags.isolated or not sys.flags.dont_write_bytecode or not argv or argv[0] != "/opt/agentfleet/gd2/bin/bwrap":
        return 2
    identity = os.environ.get("INVOCATION_ID", "")
    if not re.fullmatch("[a-f0-9]{32}", identity) or _request() != {"op":"identity"}:
        return 3
    _reply(invocation=identity, pid=os.getpid())
    # A delayed StartTransientUnit after the original writer died gets EOF, never authority.
    if _request() != {"op":"begin", "invocation":identity}:
        return 4
    with subprocess.Popen(argv, close_fds=True, env={"PATH":"/usr/bin:/bin", "LANG":"C.UTF-8"},
                          stderr=subprocess.DEVNULL) as child:
        _reply()
        return child.wait()


if __name__ == "__main__":
    try:
        sys.exit(run(sys.argv[1:]))
    except (OSError, ValueError, KeyError):
        sys.exit(5)

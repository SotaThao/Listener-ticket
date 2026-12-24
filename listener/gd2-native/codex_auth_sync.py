"""Publish the Codex login chosen in Admin to GĐ2, without the refresh token.

GĐ2 runs `codex exec` beside the app server. Two processes that hold the same refresh token can spend
it twice and lose the login, so GĐ2 gets a copy that can call the model but can never refresh. Only the
app server refreshes, under its session lock; this service notices the new token within seconds.
Runs as `codexapp`. Nothing from the login is logged.
"""
import json
import os
from pathlib import Path
import sys
import time

from tg_triage.codex_app_relay import GateError, _jwt_exp, active_home, read_auth

POLL_S = 2
# A GĐ2 run may last 15 minutes and the CLI wants a refresh 5 minutes before expiry. With less left the run
# would stall on a refresh it cannot do; without a login it fails at once and GĐ2 uses its fallback model.
MIN_LEFT_S = 1200


def published(raw, now):
    """The login GĐ2 may hold, or None when there is no usable ChatGPT login."""
    try:
        data = json.loads(raw)
        tokens = data["tokens"]
        if not all(type(tokens[key]) is str and tokens[key] for key in ("id_token", "access_token")):
            return None
        expires = _jwt_exp(tokens["access_token"])
        if expires is not None and expires - now < MIN_LEFT_S:
            return None
        kept = {key: tokens[key] for key in ("id_token", "access_token", "account_id") if key in tokens}
        result = dict(OPENAI_API_KEY=None, tokens=dict(kept, refresh_token=""), last_refresh=data.get("last_refresh"))
        if "auth_mode" in data:
            result["auth_mode"] = data["auth_mode"]
        return json.dumps(result).encode()
    except (KeyError, TypeError, ValueError, RecursionError):
        return None


def sync(home, target, now=time.time):
    """Make `target` match the account in use. Returns 'updated', 'removed' or None when nothing changed."""
    target = Path(target)
    try:
        raw = read_auth(active_home(home))
    except GateError:
        raw = None
    wanted = published(raw, now()) if raw is not None else None
    try:
        current = target.read_bytes()
    except FileNotFoundError:
        current = None
    if wanted == current:
        return None
    if wanted is None:
        # Logged out, unreadable or about to expire: GĐ2 must not go on with the previous account.
        target.unlink()
        return "removed"
    tmp = target.with_name(f".{target.name}.{os.getpid()}")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0), 0o640)
    with os.fdopen(fd, "wb") as stream:
        stream.write(wanted)
    os.replace(tmp, target)
    return "updated"


def main():
    home, target = sys.argv[1:3]
    while True:
        try:
            result = sync(home, target)
        except OSError as exc:
            result = "failed " + type(exc).__name__
        if result:
            print("gd2 codex login", result, flush=True)
        if "--once" in sys.argv:
            return 0 if result != "removed" and Path(target).exists() else 1
        time.sleep(POLL_S)


if __name__ == "__main__":
    sys.exit(main())

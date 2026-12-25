"""How much of its ChatGPT limits each Codex account has used, for the Admin page.

`tg-codex-quota.service` runs this as codexapp every few minutes. It asks the pinned App Server
(`account/rateLimits/read`), which starts no turn, on a throw-away CODEX_HOME. That home holds a copy of the
login without its refresh token, so the question can never spend the token the live sessions depend on, and
it needs no session lock. The account folders are only read.

The published file has percentages and reset times. An account is a digest there: no name, email or token.
"""

import hashlib
import json
from pathlib import Path
import sys
import tempfile
import time

from . import codex_accounts, codex_auth as auth
from .codex_app_relay import AUTH_FILE_LIMIT, _jwt_exp, registry
from .microbig_models import _publish, _read
from .secrets_store import SecretError

QUOTA = Path("/run/tg-codex-quota/quota.json")
ASK_S = 30.0
# The CLI wants a new token 5 minutes before the old one expires, and this copy cannot get one.
MIN_LEFT_S = 600
FRESH_S = 1800
_MOST_MINUTES = 366 * 1440


def _key(alias, account):
    return hashlib.sha256(json.dumps([alias, account]).encode()).hexdigest()


def _copy(raw, now):
    """The login without what could renew it, or None when only a renewed one would work."""
    try:
        auth.validate_auth_json(raw.decode("utf-8"))
    except (SecretError, UnicodeError):
        return None
    data = json.loads(raw)
    expires = _jwt_exp(data["tokens"]["access_token"])
    if expires is not None and expires - now < MIN_LEFT_S:
        return None
    tokens = {key: data["tokens"][key] for key in ("id_token", "access_token", "account_id") if key in data["tokens"]}
    kept = {key: data[key] for key in ("auth_mode", "last_refresh") if key in data}
    return json.dumps(dict(kept, OPENAI_API_KEY=None, tokens=dict(tokens, refresh_token=""))).encode()


def _windows(limits):
    """[minutes, used percent, reset time] for each limit, the longest first."""
    found = []
    for window in (limits.get("primary"), limits.get("secondary")):
        if window is None:
            continue
        minutes, used, resets = window.get("windowDurationMins"), window["usedPercent"], window.get("resetsAt")
        if (type(used) is not int or not (minutes is None or type(minutes) is int and 0 < minutes <= _MOST_MINUTES)
                or not (resets is None or type(resets) is int and 0 < resets < 1 << 40)):
            raise ValueError()
        found.append([minutes, min(max(used, 0), 100), resets])
    return sorted(found, key=lambda window: -(window[0] or 0))


def ask(login, command):
    """-> (state, windows). `login` means that only a new sign-in or a check of the account helps."""
    with tempfile.TemporaryDirectory(prefix="codex-quota-", ignore_cleanup_errors=True) as folder:
        directory = Path(folder)
        auth._write_private(directory / "auth.json", login)
        try:
            with auth.app_server(directory, command, timeout=ASK_S) as session:
                reply = session.call("account/rateLimits/read", None)
            if "error" in reply:
                return "login" if "401" in str(reply["error"]) else "failed", []
            return "ok", _windows(reply["result"]["rateLimits"])
        except (auth.VerifyError, ValueError, KeyError, TypeError, AttributeError):
            return "failed", []


def collect(home, command, before, now=time.time):
    saved = registry(home)
    rows = {"default": dict(alias="default", account=None)} if saved is None else saved["profiles"]
    result = {}
    for key, row in rows.items():
        name = _key(row["alias"], row["account"])
        try:
            login = _copy(auth._read_regular(codex_accounts._file(home, key), AUTH_FILE_LIMIT), now())
        except (OSError, ValueError):
            login = None
        state, windows = ask(login, command) if login else ("login", [])
        old = before.get(name)
        if state == "failed" and old and old["state"] == "ok":
            result[name] = old  # one lost answer: the last numbers stay until they are too old
        else:
            result[name] = dict(state=state, windows=windows, at=int(now()))
    return result


def attach(data, now=time.time):
    """Put the numbers beside the accounts Admin shows. An account that was not read yet gets none."""
    try:
        found = _read(QUOTA, public=True, limit=65536)["accounts"]
        for row in data["accounts"]:
            item = found.get(_key(row["alias"], row["account"] if data["managed"] else None))
            if item is None:
                continue
            fresh = 0 <= now() - item["at"] <= FRESH_S
            windows = [dict(minutes=minutes, used=used, resets=resets) for minutes, used, resets in item["windows"]]
            row["quota"] = dict(state=item["state"] if fresh else "failed", windows=windows if fresh else [])
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        pass  # The page of the accounts works without the numbers.
    return data


def main():
    try:
        before = _read(QUOTA, public=True, limit=65536)["accounts"]
    except (OSError, ValueError, KeyError):
        before = {}
    result = collect(auth.CODEX_HOME, [auth.CODEX_CLI, "app-server"], before, now=time.time)
    _publish(QUOTA, dict(v=1, accounts=result), 0o644)
    states = [item["state"] for item in result.values()]
    print("codex quota", *(f"{state}={states.count(state)}" for state in sorted(set(states))))
    return 0


if __name__ == "__main__":
    sys.exit(main())

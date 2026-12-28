"""How much of its limits or money each connected provider beside Codex has left, for the Admin page.

`tg-vendor-quota.service` runs this as tglistener, the owner of the logins, every few minutes. A CLI with a usage
command is asked in the sandbox the Agent uses (`usage` in gd2-native/vendors/NAME.json). A provider with a documented
balance address is asked with its key, which goes to that one address and nowhere else. Both start no turn.
For every other provider the page says that there is no way to know. Nothing here logs a login or an answer.
"""

from datetime import datetime
from decimal import Decimal, InvalidOperation
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

from . import codex_quota
from .codex_quota import FRESH_S
from .microbig_models import _publish, _read
from .vendor_connect import _NAME, LOADER, VENDORS, _described

QUOTA = Path("/run/tg-vendor-quota/quota.json")
# Admin has no Internet. It touches this file, and the .path units of both readers start them.
ASKED = Path("/run/tg-triage-admin/quota-asked")
AGAIN_S = 15
ASK_S, CONNECTING_S = 60, 20
_LIMIT = 256 * 1024


class Refused(Exception):
    """The provider does not take the login any more."""


def _amount(value):
    if type(value) not in (str, int, float):
        raise ValueError()
    return format(Decimal(str(value)).quantize(Decimal("0.01")), "f")


def _seconds(stamp):
    try:
        return int(datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp())
    except (AttributeError, ValueError, OverflowError):
        return None


def _window(used, *, group=None, label=None, minutes=None, resets=None, left=None):
    return dict(group=group, label=label, minutes=minutes, used=used, resets=resets, left=left)


def _money(kind, amount, currency):
    if currency not in ("USD", "CNY"):
        raise ValueError()
    return dict(kind=kind, amount=_amount(amount), currency=currency)


# --- answers: -> (windows, money) ---------------------------------------------------------------

def _deepseek(data):
    rows = data["balance_infos"]
    row = next((row for row in rows if Decimal(row["total_balance"]) > 0), rows[0])
    return [], _money("balance", row["total_balance"], row["currency"])


def _moonshot(data):
    return [], _money("balance", data["data"]["available_balance"], "USD")


def _openrouter(data):
    data = data["data"]
    limit, left = data.get("limit"), data.get("limit_remaining")
    if limit and left is not None:
        minutes = {"daily": 1440, "weekly": 10080, "monthly": 43200}.get(data.get("limit_reset"))
        used = 100 - int(100 * Decimal(str(left)) / Decimal(str(limit)))
        return [_window(min(max(used, 0), 100), minutes=minutes)], None
    return [], _money("spent", data["usage_monthly"], "USD")


def _minutes(text):
    if re.search(r"week", text, re.I):
        return 10080
    hours = re.search(r"(\d{1,3}|five)[ _-]?h(?:ou)?r?s?\b", text, re.I)
    if hours:
        return 60 * (5 if hours[1].lower() == "five" else int(hours[1])) or None
    return 1440 if re.search(r"\bda(?:y|ily)\b", text, re.I) else 43200 if re.search(r"month", text, re.I) else None


def _words(value):
    return re.sub(r"[^\w .,/&+()-]", "", value)[:40].strip() if type(value) is str else ""


def _antigravity(data):
    """`antigravity usage --json` 1.6.4: groups of models, each with its limits, in command.data."""
    data, windows = data["command"]["data"], []
    for group in data["groups"][:8]:
        name = re.sub(r"\s*models?$", "", _words(group.get("name")), flags=re.I)
        for row in group["buckets"][:8]:
            left, amount = row.get("remaining_fraction"), row.get("remaining_amount")
            if row.get("disabled") or left is None and amount is None:
                continue
            title = _words(row.get("name"))
            used = None if left is None else min(max(100 - int(100 * Decimal(str(left))), 0), 100)
            minutes = _minutes(" ".join(str(row.get(key) or "") for key in ("window", "name", "id")))
            windows.append(_window(used, group=name, label=title, minutes=minutes, resets=_seconds(row.get("reset_time")),
                                   left=_words(str(amount)) if left is None else None))
    if not windows:
        raise ValueError()
    return windows, None


COMMANDS = {"antigravity": _antigravity}
# One fixed address for each key.
ADDRESSES = {
    "deepseek": ("DEEPSEEK_API_KEY", "https://api.deepseek.com/user/balance", _deepseek),
    "moonshotai": ("MOONSHOT_API_KEY", "https://api.moonshot.ai/v1/users/me/balance", _moonshot),
    "openrouter": ("OPENROUTER_API_KEY", "https://openrouter.ai/api/v1/key", _openrouter),
}


# --- questions ----------------------------------------------------------------------------------

class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None  # the key must not follow a redirect to another place


def _get(url, key):
    question = urllib.request.Request(url, headers={"Authorization": "Bearer " + key, "Accept": "application/json", "User-Agent": "quota-reader/1.0"})
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({}), _Stay).open(question, timeout=ASK_S / 3) as reply:
            return reply.read(_LIMIT)
    except urllib.error.HTTPError as error:
        error.close()
        if error.code in (401, 403):
            raise Refused() from None
        raise


def _run(name, command):
    """The sandbox gives the CLI private copies of its login, so what it writes is dropped."""
    with tempfile.TemporaryDirectory(prefix="vendor-quota-") as folder:
        work = Path(folder) / "work" / "usage"
        work.mkdir(parents=True)
        program = os.fspath(VENDORS / name / "program")
        done = subprocess.run(
            [os.fspath(LOADER.parent / "microbig-sandbox.sh"), "--vendor", name, "--", *(word.replace("{program}", program) for word in command)],
            stdin=subprocess.DEVNULL, capture_output=True, timeout=ASK_S, cwd="/",
            env=dict(PATH="/usr/bin:/bin", LANG="C.UTF-8", MICROBIG_DATA=folder, GD2_TICKET_DIR=os.fspath(work), MICROBIG_VENDORS=os.fspath(VENDORS)))
    if done.returncode:
        if b"sign in" in done.stderr + done.stdout:
            raise Refused()
        raise ValueError()
    return done.stdout[:_LIMIT]


def ask(name):
    """-> (state, windows, money)"""
    try:
        command = (_described(name) or {}).get("usage")
        if command and name in COMMANDS:
            return "ok", *COMMANDS[name](json.loads(_run(name, command)))
        if name in ADDRESSES:
            variable, url, answer = ADDRESSES[name]
            lines = (VENDORS / name / "login/env").read_text(encoding="utf-8").splitlines()
            key = next(line.partition("=")[2] for line in lines if line.startswith(variable + "="))
            return "ok", *answer(json.loads(_get(url, key)))
        return "unknown", [], None
    except Refused:
        return "login", [], None
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError, StopIteration, InvalidOperation, subprocess.SubprocessError):
        return "failed", [], None  # urllib's URLError and HTTPError are OSErrors


def _connection(name):
    """Connecting a provider again makes its folder anew: numbers of the last account then no longer count."""
    return (VENDORS / name).stat().st_ino


def collect(before, now=time.time):
    result = {}
    for file in sorted(VENDORS.glob("*/vendor.json")):
        name = file.parent.name
        if not _NAME.fullmatch(name):
            continue
        try:
            made = _connection(name)
        except OSError:
            continue  # removed just now
        state, windows, money = ask(name)
        old = before.get(name)
        if state == "failed" and old and old["state"] == "ok" and old["made"] == made:
            result[name] = old
        else:
            result[name] = dict(state=state, windows=windows, money=money, at=int(now()), made=made)
    return result


def view(now=time.time):
    """For Admin, which runs as the same user."""
    shown = {}
    try:
        for name, item in _read(QUOTA, limit=_LIMIT)["providers"].items():
            try:
                if _connection(name) != item["made"]:
                    continue
            except OSError:
                continue
            fresh = 0 <= now() - item["at"] <= FRESH_S
            shown[name] = dict(state=item["state"] if fresh else "failed", windows=item["windows"] if fresh else [],
                               money=item["money"] if fresh else None)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return {}
    return shown


def reading():
    """For Admin: when each reader was last done, or None where the page cannot ask for a new reading."""
    if not ASKED.parent.is_dir():
        return None
    times = {}
    for name, file in (("codex", codex_quota.QUOTA), ("vendors", QUOTA)):
        try:
            times[name] = file.stat().st_mtime
        except OSError:
            pass
    return times or None


def read_again(now=time.time):
    """Ask both readers. -> the time of the question: a reading that is done later answers it."""
    try:
        asked = ASKED.stat().st_mtime
        if 0 <= now() - asked < AGAIN_S:
            return asked
    except FileNotFoundError:
        pass
    ASKED.write_text("1")
    return ASKED.stat().st_mtime


def verify_key(name, env_path):
    """Verify an API key before replacing a working connection. Returns ok, login or failed."""
    if name not in ADDRESSES:
        return "ok"
    try:
        variable, url, answer = ADDRESSES[name]
        lines = Path(env_path).read_text(encoding="utf-8").splitlines()
        key = next(line.partition("=")[2] for line in lines if line.startswith(variable + "="))
        data = json.loads(_get(url, key))
        if name == "deepseek" and isinstance(data, dict) and data.get("balance_infos") == []:
            return "ok"
        answer(data)
        return "ok"
    except Refused:
        return "login"
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError, StopIteration, InvalidOperation):
        return "failed"


def _settled(*, keep=False):
    """add-vendor.sh holds this lock while it connects or removes a provider. A CLI that runs then would look like a ticket."""
    import fcntl
    deadline = time.monotonic() + CONNECTING_S
    stream = LOADER.open("rb")
    try:
        while True:
            try:
                fcntl.flock(stream, fcntl.LOCK_SH | fcntl.LOCK_NB)
                if keep:
                    return stream
                fcntl.flock(stream, fcntl.LOCK_UN)
                stream.close()
                return True
            except BlockingIOError:
                if time.monotonic() > deadline:
                    stream.close()
                    return False
                time.sleep(0.5)
    except BaseException:
        stream.close()
        raise


def main():
    held = _settled(keep=True)
    if not held:
        print("vendor quota: a provider is being connected")
        return 0
    try:
        try:
            before = _read(QUOTA, limit=_LIMIT)["providers"]
        except (OSError, ValueError, KeyError):
            before = {}
        result = collect(before)
        _publish(QUOTA, dict(v=1, providers=result))
    finally:
        if hasattr(held, "close"):
            try:
                import fcntl
                fcntl.flock(held, fcntl.LOCK_UN)
            finally:
                held.close()
    print("vendor quota", *(f"{name}={item['state']}" for name, item in result.items()))
    return 0


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--verify":
        sys.exit({"ok": 0, "login": 2, "failed": 3}[verify_key(sys.argv[2], sys.argv[3])])
    sys.exit(main())

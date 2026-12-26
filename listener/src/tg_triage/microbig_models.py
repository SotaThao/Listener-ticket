"""The common models of GD2 and GD3, and which stage runs for which project.

Admin publishes both, the worker owns probe results. They live beside the reports of Microbig, whose Agents came first.
"""

import hashlib
import json
import os
from itertools import islice
from pathlib import Path
import re
import secrets
import stat
import threading
import time

from .codex_app_relay import EFFORT_VALUES, MODEL_RE, active_home
from .delivery_profiles import MICROBIG, NEXORA

DEFAULT = ("gpt-6.3-astra", "high")
STAGES = ("analysis", "execution")
# The model behind each one, or None. Settings saved before every project shared them have no such fields.
SPARES = tuple(stage + "_fallback" for stage in STAGES)
SLOTS = STAGES + SPARES
CATALOG = Path("/run/microbig-models/catalog.json")
HOME = Path("/var/lib/tg-triage-codex")
VENDORS = Path("/data/agent-vendors")
SETTINGS = "microbig-models.json"
RESULT = "model-check.json"
SWITCHES = "stage-switches.json"
# The stages that can be switched off, for every project that has a program for them. "legacy" is the first project.
SWITCHED = {NEXORA: ("gd2",), MICROBIG: ("gd2", "gd3")}
CHECK_TTL = 600
CHECK_INTERVAL = 30
# `vendor:model`. Routers name their models `maker/model`, which the relay of the other workflows does not take.
VENDOR_MODEL_RE = re.compile(r"[a-z][a-z0-9-]{0,30}:[A-Za-z0-9._:/@~-]{1,90}")
MOST = 2000  # one router alone offers hundreds
PROBLEMS = ("quota", "login", "timeout", "result", "picture")  # what a failed check may tell Admin
_WRITE_LOCK = threading.Lock()  # The sole writer is the threaded Admin server.


def defaults():
    return {key: dict(model=DEFAULT[0], effort=DEFAULT[1]) for key in STAGES}


def _valid(model):
    return isinstance(model, str) and bool((VENDOR_MODEL_RE if ":" in model else MODEL_RE).fullmatch(model))


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _read(path, *, public=False, limit=16384):
    if path.is_symlink() or path.parent.is_symlink():
        raise ValueError("unsafe model path")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit:
            raise ValueError("invalid model file")
        if os.name == "posix":
            if public:
                import pwd
                if info.st_uid != pwd.getpwnam("codexapp").pw_uid or info.st_mode & 0o022:
                    raise ValueError("invalid catalogue owner")
            elif info.st_uid != os.geteuid() or info.st_mode & 0o077:
                raise ValueError("invalid model permissions")
        raw = stream.read(limit + 1)
    if len(raw) > limit or type(data := json.loads(raw)) is not dict:
        raise ValueError("invalid model data")
    return data


def _publish(path, value, mode=0o600):
    tmp = path.with_name(".models-" + secrets.token_hex(16))
    with tmp.open("xb") as stream:
        try:
            if os.name == "posix":
                os.fchmod(stream.fileno(), mode)
            stream.write(json.dumps(value, separators=(",", ":")).encode())
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            stream.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    if os.name == "posix":
        fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def export_catalog():
    """Run as codexapp. Only publish visible IDs and efforts accepted by this Listener relay."""
    try:
        _export_active()
    except Exception:
        # A switch can leave the new account without a cache until its first real turn.
        # Never leave the previous profile's choices available on disk in that case.
        CATALOG.unlink(missing_ok=True)
        raise


def _vendor_options():
    """Models of the other Agent CLIs on this server, as `vendor:model`. listener/gd2-native/add-vendor.sh loads them."""
    options = {}
    for file in sorted(VENDORS.glob("*/vendor.json")):
        vendor = file.parent.name
        if not re.fullmatch(r"[a-z][a-z0-9-]{0,30}", vendor) or vendor == "codex":
            continue  # `.new` holds a vendor that is not connected yet.
        try:
            models = list(json.loads(file.read_bytes())["models"].items())
            # A model without efforts of its own runs without one, whatever is chosen, see vendor-agent.mjs.
            found = {f"{vendor}:{model}": [v for v in EFFORT_VALUES if v in (efforts if efforts != [] else ["medium"])] for model, efforts in models}
        except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
            continue  # One broken description must not hide the other vendors.
        options.update((model, efforts) for model, efforts in found.items() if _valid(model) and efforts)
    return options


def _export_active():
    home = active_home(HOME)
    vendors = _vendor_options()
    try:
        # Codex may write a 0644 cache inside its private account directory.
        rows = _read(home / "models_cache.json", public=True, limit=8 * 1024 * 1024)["models"]
    except FileNotFoundError:
        # The other vendors do not wait for the first turn of a new Codex account.
        if not vendors:
            raise
        rows = []
    options = {}
    for row in rows:
        if not isinstance(row, dict) or row.get("visibility") != "list":
            continue
        model = row.get("slug")
        levels = [v.get("effort") for v in row.get("supported_reasoning_levels", []) if isinstance(v, dict)]
        allowed = [effort for effort in EFFORT_VALUES if effort in levels]
        if _valid(model) and ":" not in model and allowed:
            options[model] = allowed
    options.update(islice(vendors.items(), MOST - len(options)))
    if not options or active_home(HOME) != home:
        raise ValueError("catalogue unavailable")
    # The version changes on a profile switch even when both accounts offer the same choices.
    _publish(CATALOG, dict(options=options, version=_digest([home.name, options]), at=int(time.time())), 0o644)
    if active_home(HOME) != home:
        raise ValueError("profile changed")


def catalog():
    try:
        value = _read(CATALOG, public=True, limit=512 * 1024)
        if not 0 <= time.time() - value["at"] <= 240:
            return {}, ""
        options, version = value["options"], value["version"]
        if (type(options) is not dict or not 0 < len(options) <= MOST or not isinstance(version, str)
                or len(version) != 64 or any(c not in "0123456789abcdef" for c in version)):
            return {}, ""
        for model, efforts in options.items():
            if (not _valid(model) or not isinstance(efforts, list) or not efforts
                    or efforts != [v for v in EFFORT_VALUES if v in efforts]):
                return {}, ""
        return options, version
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        return {}, ""


def _vendor(model):
    return model.partition(":")[0] if ":" in model else "codex"


def validate(pair, options=None):
    if type(pair) is not dict or pair.keys() not in (set(STAGES), set(SLOTS)):
        raise ValueError("invalid stages")
    for key, item in pair.items():
        if item is None and key in SPARES:
            continue
        if (type(item) is not dict or item.keys() != {"model", "effort"}
                or not _valid(item["model"])
                or item["effort"] not in EFFORT_VALUES
                or options is not None and item["effort"] not in options.get(item["model"], ())):
            raise ValueError("invalid model selection")
    for stage, spare in zip(STAGES, SPARES):
        # Models of one provider share its quota and login, so one of them cannot stand in for another.
        if pair.get(spare) and _vendor(pair[spare]["model"]) == _vendor(pair[stage]["model"]):
            raise ValueError("fallback of the same provider")
    return pair


def pinned(doc):
    # Legacy proposals predate the split. They could only run on DEFAULT, even after a settings change.
    # The model behind them is not part of a proposal: it is whichever the Owner has chosen when it is needed.
    pair = {key: validate(doc["models"])[key] for key in STAGES} if "models" in doc else defaults()
    if pair["analysis"] != dict(model=doc.get("model"), effort=doc.get("effort")):
        raise ValueError("inconsistent proposal")
    return pair


def settings(root):
    try:
        data = _read(root / "decisions" / SETTINGS)
    except FileNotFoundError:
        return dict(selected=defaults(), previous=None, check=None)
    validate(data["selected"])
    if data["previous"] is not None:
        validate(data["previous"])
    return data


def _check_status(root, job, version, now):
    if not job:
        return None
    selected = validate(job["selected"])
    state = "pending"
    try:
        result = _read(root / RESULT)
    except FileNotFoundError:
        result = {}
    if job["catalog"] != version:
        state = "expired"
    elif result.get("id") == job["id"] and result.get("state") in ("running", "ok", "failed"):
        state = result["state"]
    if state in ("running", "pending") and not 0 <= now - job["at"] < CHECK_TTL:
        state = "expired"
    status = dict(state=state, selected=selected, at=job["at"], **({"only": job["only"]} if "only" in job else {}))
    retry_after = job["at"] + CHECK_INTERVAL - int(now)
    if state not in ("pending", "running") and retry_after > 0:
        status["retry_after"] = retry_after
    if state == "failed" and result.get("problem") in PROBLEMS:
        status.update(problem=result["problem"], model=next((v["model"] for v in selected.values() if v and v["model"] == result.get("model")), None))
    return status


def view(root):
    data = settings(root)
    options, version = catalog()
    return dict(options=options, catalog=version, selected=data["selected"], previous=data["previous"],
                shared=data["selected"].keys() == set(SLOTS),
                revision=_digest(data), check=_check_status(root, data["check"], version, time.time()))


class Conflict(Exception):
    pass


class CheckRunning(Conflict):
    pass


class CheckCooldown(Conflict):
    def __init__(self, retry_after):
        super().__init__(retry_after)
        self.retry_after = retry_after


def change(root, args, actor):
    """Serialize compare-and-replace across all Admin tabs. No session data enters the settings file."""
    action = args.get("action")
    only = args.get("only")
    if (action not in ("check", "save", "restore")
            or args.keys() - ({"only"} if action == "check" else set()) != {"revision", "action", "catalog", "selected"}):
        raise ValueError("invalid action")
    with _WRITE_LOCK:
        data = settings(root)
        options, version = catalog()
        if not options or version != args["catalog"] or args["revision"] != _digest(data):
            raise Conflict()
        selected = validate(args["selected"], options)
        if "only" in args and (type(only) is not list or not only or len(set(map(str, only))) != len(only)
                               or any(type(slot) is not str or not selected.get(slot) for slot in only)):
            raise ValueError("invalid slots")
        now = int(time.time())
        if action == "check":
            prior = _check_status(root, data["check"], version, now)
            if prior and prior["state"] in ("pending", "running"):
                raise CheckRunning()
            if prior and "retry_after" in prior:
                raise CheckCooldown(prior["retry_after"])
            data["check"] = dict(selected=selected, at=now, catalog=version, id=secrets.token_hex(16),
                                 **({"only": only} if only else {}))
        else:
            if selected == data["selected"] or (action == "restore" and selected != data["previous"]):
                raise Conflict()
            if action == "save" and selected.keys() != set(SLOTS):
                raise Conflict()
            data.update(previous=data["selected"], selected=selected, check=None)
        data.update(actor=actor, action=action, at=now, operation=secrets.token_hex(16))
        _publish(root / "decisions" / SETTINGS, data)


def check_by_job(root, start, poll, stop):
    """Ask the Agent loops to try the selected models. They answer later, through a job. One job per request."""
    job = settings(root)["check"]
    if not job:
        return
    options, version = catalog()
    state, receipt = _check_status(root, job, version, time.time())["state"], root / RESULT
    try:
        record = _read(receipt)
    except FileNotFoundError:
        record = {}
    if record.get("state") == "running" and "job" in record:
        if record["id"] == job["id"] and state == "running":
            result = poll(record)
            if result is None:
                return
        else:
            # The Owner asked for something else, or no longer waits. Do not spend quota on it.
            stop(record)
            result = dict(state="failed")
        done = result["state"] == "done"
        # Never the words of a CLI: only what this page has a sentence for.
        known = {} if done or result.get("code") not in PROBLEMS else dict(problem=result["code"], model=result.get("model"))
        _publish(receipt, dict(id=record["id"], state="ok" if done else "failed", **known))
    if state == "pending":
        choices = validate(job["selected"], options)
        start(dict(id=job["id"], state="running"), receipt,
              [dict(v) for v in dict.fromkeys(tuple(v.items()) for slot, v in choices.items() if v and slot in job.get("only", SLOTS))])


def _switched_off(root):
    try:
        off = _read(root / "decisions" / SWITCHES)["off"]
    except FileNotFoundError:
        return {}
    if type(off) is not dict or any(type(stages) is not list for stages in off.values()):
        raise ValueError("invalid stage switches")
    return off


def _fixes_on(reports):
    # Unlike the older stage file, a lost or malformed opt-in must never start work.
    try:
        value = _read(reports / "decisions/gd3-enabled.json", limit=4096)
        return (set(value) == {"on", "actor", "at"} and value["on"] is True
                and bool(re.fullmatch(r"admin-ui\.[a-f0-9]{12}", value["actor"]))
                and type(value["at"]) is int and 0 < value["at"] <= time.time())
    except (OSError, ValueError, TypeError, RecursionError):
        return False


def switches(root, nexora=None):
    state = {}
    if root is not None:
        off = _switched_off(root)
        state = {project: {stage: stage not in off.get(project, ()) for stage in stages}
                 for project, stages in SWITCHED.items()}
    if nexora is not None:
        state.setdefault(NEXORA, {})["gd3"] = _fixes_on(nexora)
    return state


def switch(root, project, stage, on, actor, nexora=None):
    """Only new fixes take this choice into account. Leave work already under way alone."""
    if type(on) is not bool or type(project) is not str:
        raise ValueError("unknown stage")
    with _WRITE_LOCK:
        if project == NEXORA and stage == "gd3" and nexora is not None:
            path = nexora / "decisions/gd3-enabled.json"
            if path.is_symlink() or path.parent.is_symlink() or nexora.is_symlink():
                raise ValueError("unsafe switch path")
            _publish(path, dict(on=on, actor=actor, at=int(time.time())))
        else:
            if root is None or stage not in SWITCHED.get(project, ()):
                raise ValueError("unknown stage")
            state = switches(root)
            state[project][stage] = on
            off = {name: [key for key, value in stages.items() if not value] for name, stages in state.items()}
            _publish(root / "decisions" / SWITCHES, dict(off={k: v for k, v in off.items() if v}, actor=actor, at=int(time.time())))
        return switches(root, nexora)


if __name__ == "__main__":
    try:
        export_catalog()
    except FileNotFoundError:
        print("Waiting for the active App Server cache")

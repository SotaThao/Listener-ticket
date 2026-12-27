"""One root-owned main route. The ledger key never follows a GitHub rename."""

from dataclasses import replace
import hashlib
import json
import re

from . import secrets_store
from .config import ConfigError, valid_gh_repo
from .projects import group_ids

NAME = "main-project.json"
APPROVED = "personalprojectjob/telegram-agent"
APPROVED_ID = 1411467012
LIMIT = 2 ** 21
REF = re.compile(r"[0-9a-f]{32}")


def _data(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def encode(state):
    return _data(dict(state, checksum=hashlib.sha256(_data(state)).hexdigest())) + b"\n"


def _require(ok):
    if not ok:
        raise ValueError("invalid main project")


def check_choice(choice):
    _require(choice.keys() == {"groups", "titles", "since", "decide", "repo", "id", "public"})
    groups = group_ids(choice["groups"])
    keys = {str(chat) for chat in groups}
    _require(choice["titles"].keys() == keys and all(
        isinstance(s, str) and 0 < len(s) <= 128 for s in choice["titles"].values()))
    _require(choice["since"].keys() <= keys and all(
        type(s) is int and 0 < s < 2**53 for s in choice["since"].values()))
    decide = choice["decide"]
    _require(decide == [] or set(group_ids(decide)) <= set(groups))
    _require(valid_gh_repo(choice["repo"]) and len(choice["repo"]) <= 140
             and type(choice["id"]) is int and 0 < choice["id"] < 2**53
             and type(choice["public"]) is bool)


def validate(state):
    _require(state.keys() == {"version", "revision", "choice", "previous", "ledger",
                              "updated_by", "updated_at", "pending"})
    _require(type(state["version"]) is int and state["version"] == 1 and REF.fullmatch(state["revision"]))
    _require(valid_gh_repo(state["ledger"]) and re.fullmatch(r"admin-ui\.[0-9a-f]{12}", state["updated_by"]))
    _require(type(state["updated_at"]) is int and 0 < state["updated_at"] < 2**53)
    _require(type(state["pending"]) is bool)
    current, previous = state["choice"], state["previous"]
    check_choice(current)
    check_choice(previous)
    _require(current["id"] == previous["id"])
    for repo in (current["repo"], previous["repo"], state["ledger"]):
        if repo.casefold() == APPROVED:
            _require(current["id"] == APPROVED_ID)


def load(directory):
    """Only ENOENT means absent. Never treat a bad file as a wildcard."""
    from .secret_ipc import decode_object, RemoteError

    try:
        raw = secrets_store._read_choice_bytes(directory / NAME, NAME, secrets_store.PLATFORM,
                                              LIMIT, previous=False)
    except secrets_store.SecretError as error:
        if error.kind == "missing":
            return None
        raise ConfigError(f"{NAME}: {error.kind}") from None
    try:
        state = decode_object(raw)
        checksum = state.pop("checksum")
        _require(checksum == hashlib.sha256(_data(state)).hexdigest())
        validate(state)
        return state
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError, RemoteError):
        raise ConfigError(f"{NAME}: bad_format") from None


def apply(config):
    state = load(config.secrets.dir)
    if state is None:
        return config
    choice = state["choice"]
    raw = config.gd2_raw
    if (state["ledger"] != config.gh_repo or config.telegram.ops_chat_id in choice["groups"]
            or (raw.get("repo_id") and raw.get("repo") == state["ledger"]
                and raw["repo_id"] != choice["id"])):
        raise ConfigError(f"{NAME}: base_changed")
    tg = replace(config.telegram, chat_ids=tuple(choice["groups"]), listen_all_groups=False)
    # Empty TOML scope means ALL. Zero cannot be a Telegram group, including Ops.
    # A previously allowlisted read must not follow a new occupant of the old name.
    repos = tuple(choice["repo"] if name.casefold() == state["ledger"].casefold() else name
                  for name in config.assistant.github_repos)
    assistant = replace(config.assistant, decide_chat_ids=tuple(choice["decide"]) or (0,),
                        github_repos=repos)
    if raw.get("repo") == state["ledger"] and raw.get("repo_id") == choice["id"]:
        raw = dict(raw, repo=choice["repo"])
    return replace(config, telegram=tg, assistant=assistant, gh_repo=choice["repo"],
                   gd2_raw=raw, main_project=state)


def ledger_config(config):
    """GĐ1 proofs, URLs, plan hashes and GĐ2 keys use the original, immutable namespace."""
    state = getattr(config, "main_project", None)
    if state is None:
        return config
    return replace(config, gh_repo=state["ledger"])


def destination(config):
    state = getattr(config, "main_project", None)
    return state["choice"]["repo"] if state else config.gh_repo


def accepts(config, event):
    state = getattr(config, "main_project", None)
    if state:
        since = state["choice"]["since"].get(str(event.chat_id))
        if since:
            date = getattr(event, "date", None) or getattr(event, "received_at", None)
            return bool(date and date.timestamp() >= since)
    return True


def public_link(config, text):
    """Only remap generated GitHub links. Never rewrite evidence or stored snapshots."""
    if getattr(config, "main_project", None) and isinstance(text, str):
        return text.replace("https://github.com/" + config.main_project["ledger"] + "/issues/",
                            "https://github.com/" + destination(config) + "/issues/")
    return text

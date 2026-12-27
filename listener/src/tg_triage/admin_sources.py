"""The databases behind the overview pages: the main Listener's own, and one for each connected project."""

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

from .delivery_profiles import NEXORA, profile
from .projects import _check_state

# Every database counts its runs from 1. The public number of a project's run also says which database it is in,
# and the runs of the main Listener keep the numbers they always had. It stays an exact number in JavaScript.
RUN_BASE = 10**9
MAIN_NAME = "Dự án chính"


@dataclass(frozen=True)
class Source:
    db_path: Path | str = ""
    slot: int = 0
    project: int | None = None
    name: str = MAIN_NAME
    repo: str = ""
    chats: frozenset = frozenset()
    agents: Path | None = None  # what the GĐ2 and GĐ3 loops of this project leave behind
    ledger: str = ""

    def identity(self):
        return {"project_id": "legacy" if self.project is None else str(self.project), "project_name": self.name}

    @property
    def stages(self):
        if self.agents:
            return ("gd1", "gd2", "gd3")
        return ("gd1", "gd2") if self.project is None else ("gd1",)

    def catalogue_entry(self):
        entry = dict(self.identity(), repo=self.repo, stages=self.stages, owner_decisions=self.agents is not None)
        if self.project is None and self.agents:
            entry["release_repos"] = {r.key: r.name for r in profile(NEXORA).repositories}
            entry["release_sites"] = dict(profile(NEXORA).repository("fe").sites)
        return entry

    def public(self, run_id):
        return run_id if run_id is None else self.slot * RUN_BASE + run_id


MAIN = Source()


def sources(db_path, agents=None, directory=None):
    """The main database first, then the projects, and whether the list of projects could be read.

    `agents` maps the activation of a project to the folder of its Agent loops.
    """
    repo = os.environ.get("GH_REPO", "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
        repo = ""
    ledger = repo
    if directory is not None:
        from . import main_project
        from .config import ConfigError
        try:
            override = main_project.load(directory)
        except ConfigError:
            return [Source(db_path)], False
        if override:
            if override["ledger"] != ledger:
                return [Source(db_path)], False
            repo = override["previous" if override["pending"] else "choice"]["repo"]
    reports = (agents or {}).get(NEXORA) if ledger.casefold() == profile(NEXORA).repository("be").name else None
    main = Source(db_path, name=repo.rsplit("/", 1)[-1] or MAIN_NAME, repo=repo, agents=reports, ledger=ledger)
    root = Path(db_path).parent
    try:
        with (root / "project-routes.json").open("rb") as stream:
            state = json.loads(stream.read(2**20 + 1))
        _check_state(state)
    except FileNotFoundError:
        return [main], True
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return [main], False
    found, slots = [main], {0}
    for row in state["projects"]:  # the token of a project stays in here
        path = root / "projects" / row["generation"] / "triage.sqlite3"
        slot = int(row["generation"][:5], 16) + 1
        while slot in slots:
            slot += 1
        slots.add(slot)
        found.append(Source(path, slot, row["id"], row["name"], row["repo"], frozenset(row["groups"]),
                            (agents or {}).get(row["generation"])))
    return found, True


def owner(found, source, chat_id):
    """Whose run this is. A group handed over to a project left its older runs in the main database."""
    if source.project is not None:
        return source
    return next((item for item in found if chat_id in item.chats), source)


def cursor_text(places):
    """Where a reader stands in each database, "120,48213:7". Only the main one: the plain number."""
    if set(places) == {0}:
        return places[0]
    return ",".join(f"{slot}:{run_id}" if slot else str(run_id) for slot, run_id in sorted(places.items()))


def cursor_places(text):
    places = {}
    if not re.fullmatch(r"[0-9:,]{1,2000}", text):
        raise ValueError()
    for part in text.split(","):
        slot, colon, run_id = part.rpartition(":")
        if colon and not slot or not run_id or len(slot) > 8 or len(run_id) > 19 or int(slot or 0) in places:
            raise ValueError()
        places[int(slot or 0)] = int(run_id)
    return places

"""Case policy and verified QA guidance. Only Python handlers can expose a tool."""
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
import stat
from typing import NamedTuple

from .config import ConfigError
from .scenario_plans import _digest


class _Limits(NamedTuple):
    queue_minutes: int
    run_seconds: int
    max_retries: int


LIMITS = _Limits(queue_minutes=15, run_seconds=300, max_retries=2)
_REQUIRED = ("decision_ref", "topic_ref", "revision", "state", "source_refs", "facts_ref", "binding_digest")
_FACTS = {"bug": {"all": ("object", "observed")}, "task": {"all": ("object", "work")},
          "feedback": {"any": ("problem", "proposal")}}
_UI_INTENTS = ("bug", "task", "feedback")
_SKILLS = "receipts/SKILLS.sha256"
_ROLE = "listener/assistant/gd2-qa.md"
_BUSINESS = "receipts/TG-34.md"

# Only these lines are guidance. Never evaluate scripts, commands, links or other instructions.
_GUIDANCE = {"qa-tester": (36, 38), "test-generator": (26, 27, 50, 63, 64, 69),
             "e2e-setup": (77, 78), "evidence": (42, 43, 44, 45, 46)}


def configured():
    """Listener records additional plans only on explicit opt-in. It never opens the toolbox."""
    root = os.getenv("TG_GD2_TOOLBOX_ROOT", "")
    since = os.getenv("TG_GD2_TOOLBOX_SINCE", "")
    return (Path(root).is_absolute() and ".." not in Path(root).parts
            and bool(re.fullmatch(r"[1-9][0-9]{0,10}", since)) and int(since) <= 25340230079)


def text_granted(cfg):
    """A Bug publishing grant never implies permission to publish source assessments."""
    repo = os.getenv("TG_GD2_TEXT_REPO", "")
    return (cfg.enabled and cfg.publish and repo.isascii() and cfg.repo.isascii()
            and bool(re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", repo))
            and repo.casefold() == cfg.repo.casefold())


def _read(root, relative, expected):
    path = root / relative
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= 2**20
            or path.resolve(strict=True) != path):
        raise ValueError("toolbox_path")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("toolbox_hash")
    return raw.decode("utf-8")


@dataclass(frozen=True)
class Toolbox:
    since: int
    guidance: dict
    instructions: str
    sections: dict[str, str]
    digest: str

    def prompt(self, *steps):
        """Use only the host-selected sections of the pinned QA role."""
        return "\n\n".join([self.instructions, *(self.sections[key] for key in steps)])

    def route(self, plan):
        intent = plan["intent"]
        if (intent not in _FACTS or plan["state"] not in ("READY", "APPEND")
                or not all(plan.get(key) for key in _REQUIRED)
                or plan["output_template"] != intent + ".md"):
            raise ValueError("unsupported_case")
        return dict(template=plan["output_template"], **_FACTS[intent])

    def may_observe(self, intent):
        return intent in _UI_INTENTS and intent in _FACTS

    def skills(self, intent):
        if intent not in _FACTS:
            raise ValueError("unsupported_case")
        return dict(self.guidance)


def _verified(root, manifest):
    files = {}
    for row in manifest.splitlines():
        sha, name = row.split("  ")
        if name in files or not name or Path(name).is_absolute() or ".." in Path(name).parts:
            raise ValueError("invalid asset path")
        files[name] = _read(root, name, sha)
    return files


def load():
    if all(k not in os.environ for k in ("TG_GD2_TOOLBOX_ROOT", "TG_GD2_TOOLBOX_SINCE")):
        return None
    if not configured():
        raise ConfigError("gd2 toolbox requires absolute root and UTC cutover")
    root = Path(os.environ["TG_GD2_TOOLBOX_ROOT"])
    try:
        from .gd2_assessment import tool_schemas
        # The wheel pins all three roots of trust. External files are data only.
        pins = Path(__file__).with_name("gd2_assets.sha256").read_text(encoding="utf-8")
        assets = _verified(root, pins)
        if assets.keys() != {_ROLE, _BUSINESS, _SKILLS}:
            raise ValueError("invalid QA assets")
        files = _verified(root, assets[_SKILLS])
        guidance = {}
        for name, selected in _GUIDANCE.items():
            data = files[f"skills/{name}/SKILL.md"]
            lines = data.splitlines()
            guidance[name] = dict(sha256=hashlib.sha256(data.encode()).hexdigest(), lines=list(selected),
                                  guidance="\n".join(lines[i - 1] for i in selected))
        # Only the role and business excerpt may supply system instructions.
        role, business = assets[_ROLE].strip(), assets[_BUSINESS].strip()
        intro, *blocks = role.split("\n## ")
        sections = {}
        for block in blocks:
            name, body = block.split("\n", 1)
            if name in sections or not body.strip():
                raise ValueError("invalid QA section")
            sections[name] = body.strip()
        if not intro.strip() or not business or sections.keys() != {
                "discovery", "initial", "followup", "scenario", "selection", "assessment", "comparison", "source"}:
            raise ValueError("missing QA instructions")
        instructions = intro.strip() + "\n\n" + business
        digest = _digest([pins, tool_schemas(), _GUIDANCE, _FACTS, _REQUIRED, _UI_INTENTS, LIMITS])
        return Toolbox(int(os.environ["TG_GD2_TOOLBOX_SINCE"]), guidance, instructions, sections, digest)
    except (OSError, KeyError, ValueError, IndexError):
        raise ConfigError("gd2 toolbox unavailable or unverified") from None

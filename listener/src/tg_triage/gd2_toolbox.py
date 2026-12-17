"""Pinned, data-only QA catalog. Environment opt-in is external to the design artifacts."""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import stat

from .config import ConfigError

_DOC = "Docs/02-engineering/code-repro-runtime/"
_CATALOG = "a0c38e3c460cc16c59741d24544db9f80fa605fe80bb804af7762c65be42e965"
_WORKFLOW = "1eb810fb943f85d373b39245f3b954de51c9120b4feb812f8a4920963bbed8b0"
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
    catalog: dict
    workflow: dict
    guidance: dict
    digest: str = _CATALOG

    def route(self, plan):
        intent = plan["intent"]
        dispatch = self.catalog["dispatch"]
        spec = self.workflow["gd1"]["ready"][intent]
        route = self.catalog["routes"][intent]
        if (intent not in dispatch["intents"] or plan["state"] not in dispatch["eligible"]
                or not all(plan.get(key) for key in self.workflow["gd1"]["required"])
                or plan["output_template"] != spec["template"] or spec["template"] != route["template"]
                or spec["route"] != dispatch["entry"]):
            raise ValueError("unsupported_case")
        return route

    def skills(self, intent):
        names = list(_GUIDANCE) if intent == "bug" else ["qa-tester", "test-generator"]
        return {key: self.guidance[key] for key in names}


def load():
    if all(k not in os.environ for k in ("TG_GD2_TOOLBOX_ROOT", "TG_GD2_TOOLBOX_SINCE")):
        return None
    if not configured():
        raise ConfigError("gd2 toolbox requires absolute root and UTC cutover")
    root = Path(os.environ["TG_GD2_TOOLBOX_ROOT"])
    try:
        catalog = json.loads(_read(root, _DOC + "qa-toolbox.json", _CATALOG))
        workflow = json.loads(_read(root, _DOC + catalog["dispatch"]["workflow"], _WORKFLOW))
        assets = catalog["assets"]
        manifest = _read(root, assets["snapshot_manifest"], assets["snapshot_manifest_sha256"])
        files = {}
        for row in manifest.splitlines():
            sha, name = row.split("  ")
            files[name] = _read(root, name, sha)
        guidance = {}
        for skill in catalog["skills"]:
            name = skill["id"]
            lines = files[f"skills/{name}/SKILL.md"].splitlines()
            guidance[name] = dict(sha256=skill["sha256"], lines=list(_GUIDANCE[name]),
                                  guidance="\n".join(lines[i - 1] for i in _GUIDANCE[name]))
        return Toolbox(int(os.environ["TG_GD2_TOOLBOX_SINCE"]), catalog, workflow, guidance)
    except (OSError, KeyError, ValueError, IndexError):
        raise ConfigError("gd2 toolbox unavailable or unverified") from None

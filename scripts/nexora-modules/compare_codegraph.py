"""Compare observation paths with a same-pin legacy catalog, reporting counts only."""

import argparse
import json
from pathlib import Path

from tg_triage.code_redact import PathMatcher
from tg_triage.codegraph_indexer import TARGETS, read_projection


def compare(path, catalog):
    parts = {"be": catalog["be"], "fe_webapp": catalog["fe"]["webapp"], "fe_app": catalog["fe"]["app"]}
    commits = {target: item["commit"] for target, item in parts.items()}
    observation = read_projection(path, commits)
    if observation is None:
        return {"status": "projection_expired_or_pin_mismatch"}
    counts = {}
    for target, part in parts.items():
        repo, branch, _ = TARGETS[target]
        if part["repo"] not in (repo, f"vlink-group/{repo}") or part["branch"] != branch:
            return {"status": "catalog_target_mismatch"}
        # Controllers are separate from feature paths in the BE catalog.
        # Never count global routers as evidence that two paths share a module.
        modules = []
        for module in part["modules"]:
            paths = module["be_paths" if target == "be" else "fe_paths"]
            controllers = module.get("controllers", []) if target == "be" else []
            if (not isinstance(paths, list) or not isinstance(controllers, list)
                    or any(not isinstance(p, str) or not p for p in paths + controllers)):
                raise ValueError("invalid module paths")
            modules.append(PathMatcher(paths + controllers, ignore_case=False))
        count = {"same_module": 0, "different_modules": 0, "unmapped_paths": 0,
                 "unverified_anchors": 0}
        for entry in observation["targets"][target]["anchors"]:
            if entry["status"] == "unverified":
                count["unverified_anchors"] += 1
                continue
            for edge in entry["edges"]:
                left = {i for i, matcher in enumerate(modules) if matcher.matches(entry["anchor"]["path"])}
                right = {i for i, matcher in enumerate(modules) if matcher.matches(edge["path"])}
                if left & right:
                    count["same_module"] += 1
                elif left and right:
                    count["different_modules"] += 1
                else:
                    count["unmapped_paths"] += 1
        counts[target] = count
    return {"status": "compared", "http_links": "unverified_by_codegraph", "targets": counts}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("projection", type=Path)
    parser.add_argument("legacy_catalog", type=Path)
    args = parser.parse_args()
    try:
        with args.legacy_catalog.open(encoding="utf-8") as stream:
            result = compare(args.projection, json.load(stream))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        result = {"status": "comparison_input_invalid"}
    print(json.dumps(result, separators=(",", ":")))
    return int(result["status"] != "compared")


if __name__ == "__main__":
    raise SystemExit(main())

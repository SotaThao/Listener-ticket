"""Frozen Webapp source review. Neither a runtime allowlist nor permission to publish."""

from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re

# Refresh together only after checking both source graphs and the module-specific call sites.
INVENTORY_SHA256 = "3555141fcb9902007fe1753b2fbd31a16d21f5294bb9bfbd50e71c6ebbc06418"
CATALOG_SHA256 = "a1bddd421457712223ea721286d9aef02749dacd05ddbc452e9ce2755f520489"
FIELDS = ("unowned_components_review", "unowned_views_review", "shared_unowned_views_review")


def inspect_inventory(web, now, inventory):
    """Validate every entry against the pinned tree, including exact root ownership."""
    if (type(inventory) is not dict or inventory.keys() != {"pin", "entries"}
            or inventory["pin"] != web["commit"] or not re.fullmatch(r"[0-9a-f]{40}", web["commit"])
            or type(inventory["entries"]) is not dict or not inventory["entries"]):
        return {"inventory_invalid": ["pin_or_entries"]}
    entries = inventory["entries"]
    roots = {row["id"]: {p.removesuffix("/") for p in row["fe_paths"]} for row in web["modules"]}
    if len(roots) != len(web["modules"]):
        return {"inventory_invalid": ["duplicate_module"]}

    def direct(path):
        return {key for key, paths in roots.items()
                if any(path == p or path.startswith(p + "/") for p in paths)}

    def valid(path, row):
        if (path not in now or type(row) is not dict or row.keys() != {"blob", "kind", "owners"}
                or type(row["blob"]) is not str or not re.fullmatch(r"[0-9a-f]{40}", row["blob"])
                or now[path] not in ("100644 blob " + row["blob"], "100755 blob " + row["blob"])):
            return False
        kind, owners = row["kind"], row["owners"]
        if (type(owners) is not list or any(type(k) is not str or k not in roots for k in owners)
                or owners != sorted(set(owners)) or (kind == "test") != path.endswith(".test.tsx")):
            return False
        assigned = direct(path)
        if kind == "module":
            return (len(owners) == 1 and assigned == set(owners)
                    and path in roots[owners[0]] and not path.endswith(".test.tsx"))
        if assigned:
            return False
        if kind == "shared":
            return len(owners) >= 2
        if kind == "test":
            return len(owners) == 1 and set(owners) == direct(path.replace(".test.tsx", ".tsx"))
        if kind == "dev":
            return len(owners) == 1
        if kind == "global":
            return len(owners) <= 1
        return kind == "no-entry" and not owners

    invalid = sorted(p for p, row in entries.items() if not valid(p, row))
    # Do not allow a new component or view to inherit the shared-file exception by its directory.
    missing = sorted(p for p in now if p not in entries and (
        (p.startswith("src/components/") and p.endswith((".tsx", ".jsx")))
        or re.search(r"(View|Screen|Page|Route|Panel)\.[jt]sx?$", p)
    ) and not direct(p))
    return {key: paths for key, paths in (
        ("inventory_invalid", invalid), ("inventory_missing", missing)) if paths}


def classify_inventory(web, now, findings, digest):
    """Report raw matches even on success. Retain all previous deltas and unresolved entries."""
    source = Path(__file__).with_name("webapp-inventory.json")
    if source.is_symlink() or not source.is_file() or not 0 < source.stat().st_size < 1 << 20:
        raise ValueError("invalid_inventory")
    raw = source.read_bytes()
    if sha256(raw).hexdigest() != INVENTORY_SHA256:
        raise ValueError("inventory_changed")
    data = json.loads(raw)
    report = {"sha256": INVENTORY_SHA256, "counts": dict(Counter(
        r["kind"] for r in data["entries"].values())), "source_matches": {
        field: findings[field] for field in FIELDS if field in findings}}
    issues = inspect_inventory(web, now, data)
    if digest != CATALOG_SHA256:
        issues["inventory_catalog_review"] = ["catalog_changed"]
    if issues:
        findings.update(issues)
        return report
    # Only these three source queues can be classified. Route, matrix, revision, and
    # previous-version differences are never suppressed, even at an identical FE commit.
    reviewed = {path for path, row in data["entries"].items() if row["kind"] != "module"}
    for field in FIELDS:
        remaining = sorted(set(findings.get(field, ())) - reviewed)
        if remaining:
            findings[field] = remaining
        else:
            findings.pop(field, None)
    return report

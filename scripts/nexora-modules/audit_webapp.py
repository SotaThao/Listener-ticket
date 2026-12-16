"""Compare the Webapp QA matrix, reviewed catalog and sync-pinned Git trees.

This is a read-only review queue, never authority to run a browser or publish.
Exit 0 means no findings, 1 means review required, 2 means invalid inputs.
"""

import argparse
from collections import Counter
import hashlib
from itertools import groupby
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess

from webapp_inventory import classify_inventory
from tg_triage.code_catalog import load_document
from tg_triage.code_redact import _valid_path, contains_secret, is_denied
from tg_triage.code_tools import ALLOWED_REFS, GITHUB_REPOS
from tg_triage.codegraph_indexer import IndexFailure, read_ready_sync_status


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "duplicate_json_key")
    return result


def values(items):
    require(type(items) is list and items and all(type(s) is str and s and s == s.strip()
                                                  for s in items), "invalid_list")
    require(len(items) == len(set(items)), "duplicate_value")
    return set(items)


def matrix_rows(text):
    rows = []
    for table, lines in groupby(text.splitlines(), lambda s: s.strip().startswith("|")):
        if not table:
            continue
        cells = [[v.strip() for v in s.strip().strip("|").split("|")] for s in lines]
        if cells[0][0] != "Mã module":
            require(not any(row[0].startswith(chr(96)) for row in cells), "unknown_table")
            continue
        require(cells[0][1:3] == ["Vai tham khảo", "Điểm vào mẫu"] and len(cells) > 2
                and all(re.fullmatch(r":?-+:?", v) for v in cells[1]), "invalid_header")
        for row in cells[2:]:
            require(len(row) == len(cells[0]), "invalid_row")
            key, actors, route = row[:3]
            require(re.fullmatch(r"\x60[a-z0-9]+(?:-[a-z0-9]+)*\x60", key)
                    and re.fullmatch(r"\x60/[^\x60]*\x60", route), "invalid_binding")
            rows.append((key[1:-1], values([v.strip() for v in actors.split(",")]), route[1:-1]))
    return rows


def git(root, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_NO_LAZY_FETCH="1", GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0")
    return subprocess.check_output(
        ["git", "--no-replace-objects", "-C", str(root), *args], env=env,
        stderr=subprocess.DEVNULL, timeout=45,
    ).decode("utf-8")


def tree(root, sha):
    files = {}
    for entry in git(root, "ls-tree", "-rz", sha, "--", "src/").split("\0"):
        if entry:
            meta, path = entry.split("\t", 1)
            if meta.startswith(("100644 blob ", "100755 blob ")):
                require(_valid_path(path) and not is_denied(path) and not contains_secret(path), "unsafe_path")
                files[path] = meta
    require(files, "empty_source")
    return files


def revision(root, section):
    short = section["commit"]
    require(type(short) is str and re.fullmatch("[0-9a-f]{7,40}", short), "invalid_sha")
    full = git(root, "rev-parse", "--verify", "--end-of-options", short + "^{commit}").strip()
    require(re.fullmatch("[0-9a-f]{40}", full) and full.startswith(short), "invalid_sha")
    return full


def missing_paths(section, now, available):
    routers = values(section["router_files"])
    paths = routers | set(section["shared_paths"]) | {
        p for module in section["modules"] for p in module["fe_paths"]}
    declared = {p.removesuffix("/") for p in paths}
    require(all(p.startswith("src/") and _valid_path(p) and not is_denied(p)
                and not contains_secret(p) for p in declared), "invalid_root")
    return ((declared - available) | (routers - now.keys())
            | {p for p in paths if p.endswith("/") and p[:-1] in now})


def compare(web, rows, old, now, *, prior=None):
    """Compare exact IDs and their roles/sample routes, then walk source in reverse."""
    modules = web["modules"]
    require(all(re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", m["id"]) for m in modules), "invalid_id")
    ids = Counter(m["id"] for m in modules)
    matrix = Counter(key for key, _, _ in rows)
    issues = {
        "empty": [name for name, index in (("catalog", ids), ("matrix", matrix)) if not index],
        "duplicate_catalog": [k for k, n in ids.items() if n > 1],
        "duplicate_matrix": [k for k, n in matrix.items() if n > 1],
        "missing_matrix": ids.keys() - matrix.keys(), "extra_matrix": matrix.keys() - ids.keys(),
    }
    bindings = {}
    roots = set()
    for m in modules:
        actors = values(m["actors"])
        require(actors <= {"admin", "merchant", "customer", "staff", "public"}, "invalid_actor")
        bindings[m["id"]] = actors, values(m["routes"])
        roots.update(values(m["fe_paths"]))
    issues["actor_or_sample_mismatch"] = [
        k for k, actors, sample in rows if k in bindings
        and (actors != bindings[k][0] or sample not in bindings[k][1])]
    issues["missing_be_modules"] = [m["id"] for m in modules if not m["be_modules"]]
    issues["missing_embedded_source"] = {
        item[key] for row in modules for item in row.get("embedded", [])
        for key in ("source", "host_source") if key in item and item[key] not in now
    }
    routers = values(web["router_files"])
    # The FE generator puts all remaining files into shared_paths. Neither
    # that list nor the routing inventory identifies an owning module.
    owned = {p.removesuffix("/") for p in roots}
    shared = {p.removesuffix("/") for p in web["shared_paths"]}
    parents = {p: {str(d) for d in PurePosixPath(p).parents} for p in now}
    available = set(now).union(*parents.values())
    issues["missing_source"] = missing_paths(web, now, available)
    if prior is not None:
        before = {m["id"]: m for m in prior["modules"]}
        after = {m["id"]: m for m in modules}
        require(before and len(before) == len(prior["modules"]), "invalid_baseline")
        issues["added_module_ids_review"] = after.keys() - before.keys()
        issues["lost_module_ids_review"] = before.keys() - after.keys()
        issues["changed_bindings_review"] = {
            k for k in before.keys() & after.keys()
            if any(set(before[k][f]) != set(after[k][f]) for f in ("actors", "routes", "fe_paths"))
        }
        issues["changed_embedded_review"] = {
            k for k in before.keys() & after.keys()
            if before[k].get("embedded", []) != after[k].get("embedded", [])
        }
        issues["baseline_missing_source_review"] = missing_paths(prior, now, available)
        routers.update(prior["router_files"])
    issues["no_source_module"] = [m["id"] for m in modules
                                  if not any(p.removesuffix("/") in available for p in m["fe_paths"])]
    changed = {p for p in old.keys() | now.keys() if old.get(p) != now.get(p)}
    views = {p for p in now if re.search(r"(View|Screen|Page|Route|Panel)\.[jt]sx?$", p)}
    issues["unowned_views_review"] = {p for p in views if p not in owned and parents[p].isdisjoint(owned)}
    issues["shared_unowned_views_review"] = {
        p for p in issues["unowned_views_review"] if p in shared or not parents[p].isdisjoint(shared)}
    issues["unowned_components_review"] = {
        p for p in now if p.startswith("src/components/") and p.endswith((".jsx", ".tsx"))
        and p not in owned and parents[p].isdisjoint(owned)}
    issues["unowned_code_changes_review"] = {
        p for p in changed & now.keys() if p not in owned and parents[p].isdisjoint(owned)
        and p.endswith((".js", ".ts", ".jsx", ".tsx"))
    }
    issues["added_components_review"] = {p for p in now.keys() - old.keys()
                                         if p.endswith((".tsx", ".jsx"))}
    issues["routing_review"] = {p for p in changed if p in routers or re.search(
        r"route|menu|navigation|sidebar|navbar", p, re.I)}
    counts = {"catalog": len(modules), "matrix": len(rows), "views": len(views),
              "files": len(now), "changed_files": len(changed)}
    return counts, {k: sorted(v) for k, v in issues.items() if v}


def audit(a, out):
    limits = {"catalog": 8 << 20, "matrix": 2 << 20, "status": 64 << 10}
    if getattr(a, "baseline_catalog", None) is not None:
        limits["baseline_catalog"] = limits["catalog"]
    for key, limit in limits.items():
        source = getattr(a, key)
        require(source.is_file() and 0 < source.stat().st_size <= limit, "input_size")
    raw = {k: getattr(a, k).read_bytes() for k in limits}
    out["sha256"] = {k: hashlib.sha256(b).hexdigest() for k, b in raw.items()}
    data = json.loads(raw["catalog"], object_pairs_hook=unique)
    web = data["fe"]["webapp"]
    rows = matrix_rows(raw["matrix"].decode("utf-8-sig"))
    status = read_ready_sync_status(a.status)
    pins = out["pins"] = {}
    for target, root, doc in [("fe_webapp", a.fe, web), ("be", a.be, data["be"])]:
        head = status.repos[GITHUB_REPOS[target]].refs[ALLOWED_REFS[target]]
        require(re.fullmatch("[0-9a-f]{40}", head), "invalid_pin")
        base = revision(root, doc)
        require(git(root, "cat-file", "-t", head).strip() == "commit", "invalid_pin")
        require(git(root, "rev-parse", "--verify", "--end-of-options", ALLOWED_REFS[target] + "^{commit}").strip() == head, "sync_mismatch")
        pins[target] = {"baseline": base, "current": head}
    fe = pins["fe_webapp"]
    start = fe["baseline"]
    prior = None
    if "baseline_catalog" in raw:
        previous = json.loads(raw["baseline_catalog"], object_pairs_hook=unique)
        out["baseline_catalog_sha"] = load_document(previous, source="audit-baseline").sha256
        prior = previous["fe"]["webapp"]
        start = revision(a.fe, prior)
    out["fe_comparison"] = {"from": start, "to": fe["current"],
                            "mode": "prior_to_sync" if prior is not None else "catalog_to_sync"}
    now = tree(a.fe, fe["current"])
    counts, findings = compare(web, rows, tree(a.fe, start), now, prior=prior)
    out.update(counts=counts, findings=findings)
    drift = sorted(k for k, v in pins.items() if v["baseline"] != v["current"])
    if drift:
        findings["catalog_revision_review"] = drift
    out["canonical_catalog_sha"] = load_document(data, source="audit").sha256
    if getattr(a, "review_inventory", False):
        out["inventory"] = classify_inventory(web, now, findings, out["canonical_catalog_sha"])
    require(read_ready_sync_status(a.status).finished_at == status.finished_at, "stale_status")
    require(all(getattr(a, k).read_bytes() == v for k, v in raw.items()), "input_changed")
    return int(bool(findings))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("catalog", "matrix", "status", "fe", "be"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--baseline-catalog", type=Path, help="Previously reviewed catalog for source and ID deltas")
    parser.add_argument("--review-inventory", action="store_true",
                        help="Check the frozen source assignments and report classified paths separately")
    out = {"audit_only": True, "authorized": False}
    try:
        code = audit(parser.parse_args(), out)
    except (IndexFailure, OSError, ValueError, KeyError, TypeError, AttributeError, IndexError,
            RecursionError, subprocess.SubprocessError) as exc:
        out["failure"] = type(exc).__name__
        code = 2
    print(json.dumps(out, sort_keys=True, indent=2))
    return code


if __name__ == "__main__":
    raise SystemExit(main())

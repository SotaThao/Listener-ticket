"""Checks over GitHub's read APIs. Never probe permissions with a write."""
import base64
import os
from pathlib import Path
import subprocess
import tempfile

from .code_redact import contains_secret
from .delivery_flow import SHA1, changes_requested
from .delivery_github import GitHubError
from .nexora_intake import Hold, require, validate_patch
from .nexora_flow import positive


class Waiting(Hold):
    """GitHub is still working something out. Nothing is decided in this pass, nothing is withdrawn."""


def sha(value):
    require(isinstance(value, str) and SHA1.fullmatch(value), "Thiếu mã phiên bản Git")
    return value


def repository(hub, repo):
    info = hub.get("")
    require(info["id"] == repo.id and info["full_name"] == repo.name, "Sai kho mã")
    return info


def method(hub, repo, target):
    """Only a positively attested token, account and understood rules can authorise a merge."""
    try:
        info = repository(hub, repo)
        if info["permissions"]["push"] is not True or "repo" not in hub.scopes:
            return None
        choices = {m for m, k in (("merge", "allow_merge_commit"), ("squash", "allow_squash_merge"))
                   if info[k] is True}
        rules = hub.pages("/rules/branches/" + target)
        sets = hub.pages("/rulesets?includes_parents=true")
        ids = {item["id"] for item in sets if item["enforcement"] == "active"}
        if not rules or not {r["ruleset_id"] for r in rules} <= ids:
            return None
        for key in {r["ruleset_id"] for r in rules}:
            require(positive(key))
            detail = hub.get(f"/rulesets/{key}")
            require(detail["id"] == key and detail["enforcement"] == "active"
                    and detail["current_user_can_bypass"] in ("never", "always", "pull_requests"))
            # Bypass is never used, even if the account could use it.
            require({r["type"] for r in detail["rules"]} == {r["type"] for r in rules if r["ruleset_id"] == key})
        require(any(rule["type"] == "pull_request" for rule in rules))
        for rule in rules:
            kind = rule["type"]
            if kind == "pull_request":
                p = rule["parameters"]
                require(type(p["required_approving_review_count"]) is int and p["required_approving_review_count"] == 0
                        and p["require_code_owner_review"] is False and p["required_review_thread_resolution"] is False
                        and not p.get("required_reviewers") and not p.get("require_last_push_approval"))
                choices.intersection_update(p["allowed_merge_methods"])
            elif kind == "required_linear_history":
                choices.discard("merge")
            elif kind not in ("deletion", "non_fast_forward", "creation"):
                return None
        require(hub.get("/branches/" + target)["protected"] is True)
        classic = hub.get("/branches/" + target + "/protection")
        require(all(classic[k] is None for k in ("restrictions", "required_status_checks",
                                                  "required_pull_request_reviews")))
        require(not any(classic.get(k, {}).get("enabled") for k in
                        ("lock_branch", "required_signatures", "required_conversation_resolution")))
        if classic["required_linear_history"]["enabled"]:
            choices.discard("merge")
        return next((m for m in ("merge", "squash") if m in choices), None)
    except (GitHubError, OSError, ValueError, TypeError, KeyError, AttributeError):
        return None


def ref(hub, branch):
    return sha(hub.get("/git/ref/heads/" + branch)["object"]["sha"])


def commit(hub, version):
    obj = hub.get("/git/commits/" + sha(version))
    require(obj["sha"] == version)
    return sha(obj["tree"]["sha"]), [sha(p["sha"]) for p in obj["parents"]]


def contains(hub, version, tip):
    """Whether `version` is part of the history that ends at `tip`."""
    if version == tip:
        return True
    # The second page of a comparison has no files, which can be megabytes on a busy branch.
    value = hub.get(f"/compare/{version}...{tip}?per_page=1&page=2")
    require(value["base_commit"]["sha"] == version)
    return value["status"] in ("ahead", "identical")


def same_files(hub, before, after, paths):
    return before == after or (entries(hub, commit(hub, before)[0], paths)
                               == entries(hub, commit(hub, after)[0], paths))


def usable_base(hub, item, tip):
    """Others merge into master many times a day. An older base is good while its files are untouched."""
    base = item["base_sha"]
    require(contains(hub, base, tip), "Bản gốc không còn trong lịch sử master, cần phân tích lại")
    require(same_files(hub, base, tip, item["changed"]), "Tệp đã duyệt vừa đổi trên master, cần phân tích lại")


def entries(hub, tree, paths, *, missing_ok=False):
    result, seen = {}, {}
    for path in paths:
        current = tree
        parts = path.split("/")
        for index, part in enumerate(parts):
            if current not in seen:
                data = hub.get("/git/trees/" + sha(current))
                require(data["truncated"] is False, "Danh sách tệp bị cắt")
                seen[current] = data["tree"]
            matches = [entry for entry in seen[current] if entry["path"] == part]
            if missing_ok and not matches:
                break
            item, = matches
            current = sha(item["sha"])
            if index < len(parts)-1:
                require(item["type"] == "tree" and item["mode"] == "040000", "Thư mục không hợp lệ")
            else:
                require(item["type"] == "blob" and item["mode"] in ("100644", "100755"), "Tệp không hợp lệ")
                result[path] = item
    return result


def prepare(hub, repo, item, report, patch):
    validate_patch(repo.key, item, report, patch)
    info = repository(hub, repo)
    require(info["delete_branch_on_merge"] is False, "Cần giữ nhánh sau khi gộp thử")
    base = item["base_sha"]
    usable_base(hub, item, ref(hub, "master"))
    tree, _ = commit(hub, base)
    originals = entries(hub, tree, item["changed"])
    with tempfile.TemporaryDirectory(prefix="nx-patch-") as tmp:
        root = Path(tmp) / "work"
        for path, obj in originals.items():
            target = root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            blob = hub.get("/git/blobs/" + obj["sha"])
            require(blob["encoding"] == "base64")
            raw = base64.b64decode(blob["content"].replace("\n", ""), validate=True)
            require(len(raw) <= 120000 and "\x00" not in raw.decode())
            target.write_bytes(raw)
        env = dict(HOME=tmp, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_CEILING_DIRECTORIES=tmp,
                   GIT_TERMINAL_PROMPT="0", PATH=os.defpath, LC_ALL="C")
        for opts in (["--numstat", "-z"], ["--whitespace=error"]):
            output = subprocess.run(["/usr/bin/git", "apply", "--no-index", *opts, "-"], cwd=root, env=env,
                                    input=patch, capture_output=True, timeout=10, check=True).stdout
            if "--numstat" in opts:
                changed = [s.split("\t", 2)[2] for s in output.decode().split("\0") if s]
                require(sorted(changed) == sorted(originals), "Bản vá khác danh sách đã duyệt")
        require({p.relative_to(root).as_posix() for p in root.rglob("*") if not p.is_dir()} == set(originals))
        updates = []
        for path, original in originals.items():
            file = root / path
            require(file.is_file() and not file.is_symlink() and file.stat().st_size <= 120000)
            content = file.read_bytes().decode()
            require("\x00" not in content and not contains_secret(content), "Không thể công bố nội dung tệp")
            updates.append(dict(path=path, mode=original["mode"], type="blob", content=content))
    return dict(base_tree=tree, tree=updates)


def pull(hub, repo, row):
    pr = hub.get(f"/pulls/{row['github_number']}")
    head, base = pr["head"], pr["base"]
    require(pr["number"] == row["github_number"] and head["ref"] == row["branch"]
            and base["ref"] == row["target"] and all(end["repo"]["id"] == repo.id
            and end["repo"]["full_name"] == repo.name for end in (head, base)), "Sai kho hoặc nhánh PR")
    require(head["sha"] == row["head_sha"], "Nhánh nguồn đã đổi")
    return pr


def preview(hub, row, pr, item, tip):
    """The would-be merge of the approved head into `tip`: its tree, the tree already checked, commits carried."""
    head = row["head_sha"]
    require(pr["state"] == "open" and pr["merged"] is False, "PR đã đóng trên GitHub")
    if pr["mergeable"] is None or pr["mergeable_state"] == "unknown":
        raise Waiting("GitHub đang tính cây gộp thử")
    require(pr["mergeable"] is True and pr["mergeable_state"] in ("clean", "blocked", "unstable", "has_hooks", "draft"),
            "PR xung đột với nhánh đích")
    require(not changes_requested(hub.pages(f"/pulls/{pr['number']}/reviews")), "Có yêu cầu sửa PR")
    tree, parents = commit(hub, pr["merge_commit_sha"])
    # base.sha of a pull request stays at an old commit. The parents of the test merge tell the truth.
    if parents != [tip, head]:
        raise Waiting("GitHub đang tính cây gộp thử")
    checked_tree, sources = commit(hub, head)
    require(sources == [item["base_sha"]], "Nhánh sửa phải có đúng một lần ghi")
    if row["target"] == "master":
        expected = entries(hub, checked_tree, item["changed"])
        diff = hub.pages(f"/pulls/{pr['number']}/files")
        require(len(diff) == len(expected) and all(f["status"] == "modified" for f in diff)
                and {f["filename"]: f["sha"] for f in diff} == {p: v["sha"] for p, v in expected.items()},
                "PR vào master khác bản vá")
        carried = 0
    else:
        carried = hub.get(f"/compare/{tip}...{item['base_sha']}?per_page=1&page=2")["ahead_by"]
        require(type(carried) is int and carried >= 0, "Chưa đếm được thay đổi đi kèm")
    return tree, checked_tree, carried


def merged(hub, row, pr, item, tip):
    """What was merged, by whichever way. More commits may already lie on top of it."""
    version, head = sha(pr["merge_commit_sha"]), row["head_sha"]
    tree, parents = commit(hub, version)
    require(pr["merged_at"] and parents and (len(parents) == 1 or parents[1:] == [head]),
            "Lần gộp không chứa bản đã duyệt")
    require(contains(hub, version, tip), "Lần gộp không còn trên nhánh đích")
    if len(parents) == 1:
        # A squash names no source, so the files have to speak for it.
        found = entries(hub, tree, item["changed"])
        known = [commit(hub, head)[0], *([row["tree_sha"]] if row["tree_sha"] else [])]
        require(any(entries(hub, t, item["changed"]) == found for t in known), "Tệp sau khi gộp khác bản đã duyệt")
    else:
        # A busy target may contribute its own edits, but a merge must not silently keep the old file.
        paths = item["changed"]
        before = entries(hub, commit(hub, parents[0])[0], paths, missing_ok=True)
        found = entries(hub, tree, paths, missing_ok=True)
        approved = entries(hub, commit(hub, head)[0], paths)
        require(all(found.get(p) != before.get(p) or found.get(p) == approved[p] for p in paths),
                "Lần gộp đã bỏ thay đổi trong tệp đã duyệt")
    return version, parents[0], tree

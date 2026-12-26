"""A successful deployment job by itself says nothing about what the page is serving."""
from email.utils import parsedate_to_datetime
import json
import urllib.request

from . import delivery_files as files, nexora_git as git
from .delivery_github import _opener
from .delivery_worker import _timestamp
from .nexora_flow import positive
from .nexora_intake import require

NO_RUN = "Đã gộp · Chưa thấy lần dựng"


def workflow_name(repo):
    return ("Backend" if repo.rollout_step else "Frontend") + " CI/CD - Nexora"


def page(repo, target):
    url = repo.site(target) + ("/health" if repo.rollout_step else "/")
    request = urllib.request.Request(url, headers={"Cache-Control":"no-cache", "User-Agent":"tg-delivery"})
    with _opener().open(request, timeout=6) as response:
        return dict(status=response.status, content_type=response.headers.get_content_type(),
                    last_modified=response.headers.get("Last-Modified"))


def page_time(reading):
    require(reading["status"] == 200 and reading["content_type"] == "text/html" and reading["last_modified"],
            "Thiếu giờ cập nhật trang")
    modified = parsedate_to_datetime(reading["last_modified"])
    require(modified.tzinfo, "Thiếu giờ cập nhật trang")
    return modified.timestamp()


def succeeded(value):
    return value["status"] == "completed" and value["conclusion"] == "success"


def matches(repo, target, run):
    return (run["workflow_id"] == repo.workflow_id and run["path"] == repo.workflow_path
            and run["name"] == workflow_name(repo) and run["head_branch"] == target
            and all(run[k]["id"] == repo.id and run[k]["full_name"] == repo.name
                    for k in ("repository", "head_repository"))
            and positive(run["id"]) and positive(run["run_attempt"]))


def jobs(hub, run, attempt):
    return hub.pages(f"/actions/runs/{run['id']}/attempts/{attempt}/jobs", "jobs")


def interval(job):
    start, end = _timestamp(job["started_at"]), _timestamp(job["completed_at"])
    require(start and end and start <= end, "Thiếu giờ dựng")
    return start, end


def built(hub, repo, run, now):
    """The finished build and deployment of one run, or a reason why it proves nothing."""
    require(succeeded(run), "Lần dựng chưa xong hoặc không đạt")
    items = jobs(hub, run, run["run_attempt"])
    build, = [j for j in items if j["name"] == repo.build_job]
    deploy, = [j for j in items if j["name"] == repo.deploy_job]
    for job in (build, deploy):
        require(positive(job["id"]) and job["run_id"] == run["id"] and job["run_attempt"] == run["run_attempt"]
                and job["head_sha"] == run["head_sha"] and succeeded(job), "Công việc dựng hoặc triển khai chưa đạt")
    require(interval(build)[1] <= interval(deploy)[0] and interval(deploy)[1] <= now, "Giờ triển khai không khớp")
    return build, deploy


def observe(hub, repo, target, need, now, previous):
    """Any successful build that contains `need` proves it, so the next one makes up for a missing run."""
    recent = hub.get(f"/actions/workflows/{repo.workflow_id}/runs?branch={target}&per_page=50")["workflow_runs"]
    recent = sorted((r for r in recent if matches(repo, target, r)), key=lambda r: r["id"], reverse=True)
    known = {}
    def holds(run):
        if run["head_sha"] not in known:
            known[run["head_sha"]] = git.contains(hub, need, run["head_sha"])
        return known[run["head_sha"]]
    # Builds follow the branch, so when the newest one lacks the merge, all of them do.
    require(recent and holds(recent[0]), NO_RUN)
    reading = page(repo, target)
    if repo.rollout_step:
        runs = []
        for run in recent:
            if not holds(run):
                break
            runs.append(run)
        run = next((r for r in runs if succeeded(r)), runs[0])
        build, deploy = built(hub, repo, run, now)
        steps = [s for s in deploy["steps"] if s["name"] == repo.rollout_step]
        require(len(steps) == 1 and succeeded(steps[0]), "Thiếu bước Wait for rollout đạt")
        require(reading["status"] == 200 and reading["content_type"] == "text/plain", "Chưa đọc được trạng thái máy chủ")
        return dict(record(repo, target, run, build, deploy), served="rollout", step=repo.rollout_step, health=reading)
    modified, covering = page_time(reading), []
    for run in recent:
        if _timestamp(run["run_started_at"]) <= modified <= _timestamp(run["updated_at"]):
            build, = [j for j in jobs(hub, run, run["run_attempt"]) if j["name"] == repo.build_job]
            if build["started_at"] and _timestamp(build["started_at"]) <= modified <= (
                    _timestamp(build["completed_at"]) or modified):
                covering.append(run)
    require(covering and all(map(holds, covering)), "Trang chưa chạy bản mới")
    run = covering[0]
    proof = record(repo, target, run, *built(hub, repo, run, now))
    samples = previous.get("samples", []) if previous.get("run") == proof["run"] else []
    if samples and (samples[-1]["last_modified"] != reading["last_modified"] or samples[-1]["at"] > now):
        samples = []
    if not samples or now-samples[-1]["at"] >= 10:
        samples = [*samples[-2:], dict(at=now, **reading)]
    return dict(proof, samples=samples, served="page_time" if len(samples) == 3 else None)


def record(repo, target, run, build, deploy):
    url = f"https://github.com/{repo.name}/actions/runs/{run['id']}"
    def job(value):
        return dict(id=value["id"], started_at=value["started_at"], completed_at=value["completed_at"],
                    url=f"{url}/job/{value['id']}")
    return dict(run=dict(id=run["id"], attempt=run["run_attempt"], url=url), version=run["head_sha"],
                build_job=job(build), deploy_job=job(deploy), image=f"{target}-{run['head_sha']}", served=None)


def release(store, rows, env):
    versions, identity = {}, []
    for row in sorted(rows, key=lambda r:r["repo"]):
        if row["target"] != env:
            continue
        dep = store.one("SELECT * FROM deployments WHERE pr=? AND status='verified'", row["number"])
        require(dep and row["state"] == "verified", "Chưa đủ bản triển khai")
        versions[row["repo"]] = dep["merge_sha"]
        identity.append([env, row["repo"], dep["merge_sha"], dep["run_id"], dep["attempt"],
                         json.loads(dep["proofs"])["image"]])
    require(versions)
    return files.digest(identity), versions

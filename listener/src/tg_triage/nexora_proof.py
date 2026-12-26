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


def succeeded(value):
    return value["status"] == "completed" and value["conclusion"] == "success"


def jobs(hub, run, attempt):
    return hub.pages(f"/actions/runs/{run['id']}/attempts/{attempt}/jobs", "jobs")


def interval(job):
    start, end = _timestamp(job["started_at"]), _timestamp(job["completed_at"])
    require(start and end and start <= end, "Thiếu giờ dựng")
    return start, end


def observe(hub, repo, target, version, pin, now, previous):
    require(git.ref(hub, target) == version, "Nhánh đích đã đổi")
    require(hub.get(f"/contents/{repo.workflow_path}?ref={version}")["sha"] == git.sha(pin),
            "Quy trình dựng khác bản đã ghim")
    runs = hub.pages(f"/actions/workflows/{repo.workflow_id}/runs?branch={target}&event=push", "workflow_runs")
    runs = [r for r in runs if r["head_branch"] == target and r["event"] == "push"]
    candidates = [r for r in runs if r["head_sha"] == version]
    require(candidates, NO_RUN)
    selected = max(candidates, key=lambda r:r["id"])
    require(positive(selected["id"]))
    run = hub.get(f"/actions/runs/{selected['id']}")
    attempt = run["run_attempt"]
    require(positive(attempt) and all(run[k] == selected[k] for k in
            ("id", "run_attempt", "head_branch", "event", "head_sha")) and run["workflow_id"] == repo.workflow_id
            and run["path"] == repo.workflow_path and run["name"] == workflow_name(repo)
            and all(run[k]["id"] == repo.id and run[k]["full_name"] == repo.name for k in ("repository", "head_repository"))
            and succeeded(run), "Lần dựng chưa đạt hoặc sai phiên bản")
    items = jobs(hub, run, attempt)
    build, = [j for j in items if j["name"] == repo.build_job]
    deploy, = [j for j in items if j["name"] == repo.deploy_job]
    for job in (build, deploy):
        require(positive(job["id"]) and job["run_id"] == run["id"] and job["run_attempt"] == attempt
                and job["head_sha"] == version and succeeded(job), "Công việc dựng hoặc triển khai chưa đạt")
    start, end = interval(build)
    require(end <= interval(deploy)[0] and interval(deploy)[1] <= now, "Giờ triển khai không khớp")
    base_url = f"https://github.com/{repo.name}/actions/runs/{run['id']}"
    def job_data(job):
        return dict(id=job["id"], started_at=job["started_at"], completed_at=job["completed_at"],
                    url=f"{base_url}/job/{job['id']}")
    proof = dict(run=dict(id=run["id"], attempt=attempt, url=base_url), build_job=job_data(build),
                 deploy_job=job_data(deploy), image=f"{target}-{version}", served=None)
    if repo.rollout_step:
        steps = [s for s in deploy["steps"] if s["name"] == repo.rollout_step]
        require(len(steps) == 1 and succeeded(steps[0]), "Thiếu bước Wait for rollout đạt")
        reading = page(repo, target)
        require(reading["status"] == 200 and reading["content_type"] == "text/plain", "Chưa đọc được trạng thái máy chủ")
        return dict(proof, served="rollout", step=repo.rollout_step, health=reading)
    for other in runs:
        require(positive(other["id"]) and positive(other["run_attempt"]) and other["run_attempt"] <= 10)
        for i in range(1, other["run_attempt"] + 1):
            if (other["id"], i) == (run["id"], attempt):
                continue
            # A completed earlier run cannot overlap. Avoid one jobs request per historical push.
            if i == other["run_attempt"] and other.get("updated_at") and _timestamp(other["updated_at"]) < start:
                continue
            for job in jobs(hub, other, i):
                if job["name"] == repo.build_job and job["status"] != "skipped" and job["conclusion"] != "skipped":
                    a, b = interval(job)
                    require(b < start or a > end, "Hai lần dựng chồng giờ")
    reading = page(repo, target)
    require(reading["status"] == 200 and reading["content_type"] == "text/html" and reading["last_modified"],
            "Thiếu giờ cập nhật trang")
    modified = parsedate_to_datetime(reading["last_modified"])
    require(modified.tzinfo and start <= modified.timestamp() <= end, "Giờ trang nằm ngoài lần dựng")
    samples = previous.get("samples", []) if previous.get("run") == proof["run"] else []
    if samples and (samples[-1]["last_modified"] != reading["last_modified"] or samples[-1]["at"] > now):
        samples = []
    if not samples or now-samples[-1]["at"] >= 10:
        samples = [*samples[-2:], dict(at=now, **reading)]
    return dict(proof, samples=samples, served="page_time" if len(samples) == 3 else None)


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

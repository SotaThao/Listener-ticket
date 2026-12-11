"""Compare the current CodeGraph projection with the latest completed sync."""

from pathlib import Path

from tg_triage.code_sync_status import DEFAULT_STATUS
from tg_triage.code_tools import ALLOWED_REFS, GITHUB_REPOS
from tg_triage.codegraph_indexer import IndexFailure, PROJECTION, read_projection, read_ready_sync_status


def check(status_path, projection_path):
    try:
        status = read_ready_sync_status(status_path)
    except IndexFailure as exc:
        return 2, str(exc)
    commits = {target: status.repos[github].refs[ALLOWED_REFS[target]]
               for target, github in GITHUB_REPOS.items()}
    projection = read_projection(projection_path, commits)
    if projection is None or projection["issued_at"] != status.finished_at.timestamp():
        return 1, "projection_out_of_date"
    return 0, "projection_current"


if __name__ == "__main__":
    code, result = check(Path(DEFAULT_STATUS), PROJECTION)
    print(result)
    raise SystemExit(code)

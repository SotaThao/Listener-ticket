"""What differs between the projects GĐ3 can deliver. Constants only: no I/O, no clock, no secrets.

Microbig keeps its own constants in delivery_flow; this table only names its folders so that
Admin and the command line can find both projects by id.
"""
from dataclasses import dataclass
from pathlib import Path

MICROBIG = "1498903305"
NEXORA = "legacy"
TARGETS = ("staging", "master")  # the only order in which a release may move


@dataclass(frozen=True)
class Repository:
    key: str
    id: int
    name: str
    workflow_id: int
    workflow_path: str
    build_job: str
    deploy_job: str
    rollout_step: str | None  # the step that waits for the new version to serve; None: read the page
    sites: tuple[tuple[str, str], ...]

    @property
    def api(self):
        return "https://api.github.com/repos/" + self.name

    def site(self, target):
        return dict(self.sites)[target]


@dataclass(frozen=True)
class Profile:
    project: str
    label: str
    reports: Path
    delivery: Path
    work: Path
    config: Path
    repositories: tuple[Repository, ...] = ()

    def repository(self, key):
        for item in self.repositories:
            if item.key == key:
                return item
        raise KeyError(key)


PROFILES = {
    MICROBIG: Profile(MICROBIG, "Microbig", Path("/var/lib/microbig-review"), Path("/var/lib/microbig-delivery"),
                      Path("/data/agentfleet/microbig"), Path("/etc/tg-delivery")),
    # Backend first: it is released before the frontend that calls it.
    NEXORA: Profile(NEXORA, "Nexora", Path("/var/lib/nexora-review"), Path("/var/lib/nexora-delivery"),
                    Path("/data/agentfleet/nexora"), Path("/etc/tg-delivery-nexora"), (
        Repository("be", 1251871588, "vlink-group/vlink-nexora", 284575007, ".github/workflows/backend.yaml",
                   "Build & Push Docker Image (Golden Image)", "Deploy to ArgoCD", "Wait for rollout",
                   (("staging", "https://staging-api.nexoratouch.com"), ("master", "https://api.nexoratouch.com"))),
        Repository("fe", 1256728928, "vlink-group/vlink-nexora-fe", 292194261, ".github/workflows/frontend.yaml",
                   "Build & Push Docker Image", "Deploy to ArgoCD", None,
                   (("staging", "https://staging-web.nexoratouch.com"), ("master", "https://nexoratouch.com"))),
    )),
}


def profile(project):
    """The profile of a known project id; anything else is refused."""
    if not isinstance(project, str) or project not in PROFILES:
        raise ValueError("unknown project")
    return PROFILES[project]

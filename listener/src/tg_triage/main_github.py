"""Only transport names follow a verified move. Do not rewrite signed local evidence."""

from .attachments import GhCliUploader, UploadError
from .github_issues import GitHubError, GitHubIssues, GitHubNotSent
from .projects import ProjectError, repository_metadata


class MainGitHub(GitHubIssues):
    def __init__(self, config, *, opener=None):
        self.choice = config.main_project["choice"]
        super().__init__(config.main_project["ledger"], config.gh_token, opener=opener)
        self.destination = self.choice["repo"]
        transport = self.opener

        def pinned(request, **kwargs):
            if request.get_method() != "GET" or request.full_url.startswith(
                    "https://api.github.com/repos/" + self.destination + "/"):
                # Never match an issue by number from a later occupant of this slug.
                self.verify()
            return transport(request, **kwargs)

        self.opener = pinned

    def verify(self):
        try:
            data = repository_metadata(self)
            visibility = "public" if self.choice["public"] else "private"
            if (data["id"] != self.choice["id"] or data.get("visibility") != visibility
                    or data.get("private") is not (not self.choice["public"]) or data.get("archived") is not False):
                raise ProjectError("repo_mismatch")
        except (ProjectError, GitHubError):
            raise GitHubNotSent("Main repository identity or visibility changed") from None


class MainUploader(GhCliUploader):
    """The ledger uses the original slug. Only the verified destination receives uploads."""

    def __init__(self, config, github, **kwargs):
        super().__init__(config.main_project["ledger"], config.gh_token, **kwargs)
        self.github = github

    def _run(self, *arguments):
        try:
            if self.github.choice["public"] or not self.github.private_creation_destination_verified():
                raise UploadError("Private destination not verified")
        except GitHubError:
            raise UploadError("Private destination not verified") from None
        command = list(arguments)
        command[command.index("--repo") + 1] = self.github.destination
        return super()._run(*command)

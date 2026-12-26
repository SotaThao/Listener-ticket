"""Bounded GitHub client for one repository, plus the public Pages version file."""
import json
import re
import urllib.error
import urllib.parse
import urllib.request

from .delivery_flow import REPO, VERSION_URL

API = "https://api.github.com/repos/" + REPO
MAX_BYTES = 4_000_000
MAX_PAGES = 10
# Where GitHub keeps job logs. Each entry starts with a dot, so it only matches a real subdomain.
LOG_HOSTS = (".blob.core.windows.net", ".githubusercontent.com")
# GitHub rejected the request before doing anything; every other failure is unknown.
NOT_APPLIED = frozenset((401, 403, 404, 405, 409, 422))


class GitHubError(Exception):
    def __init__(self, status=0, *, applied_possible=True):
        super().__init__(f"github {status}")
        self.status = status
        self.applied_possible = applied_possible


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def _opener():
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)


def read_version(url=VERSION_URL, *, timeout=6):
    """The commit the public site reports, or None when it cannot be read exactly."""
    request = urllib.request.Request(url, headers={"Cache-Control": "no-cache", "User-Agent": "tg-delivery"})
    try:
        with _opener().open(request, timeout=timeout) as stream:
            data = stream.read(201)
        text = data.decode("ascii").strip()
    except (OSError, ValueError, urllib.error.URLError):
        return None
    return text if len(data) <= 200 and re.fullmatch("[0-9a-f]{40}", text) else None


class GitHub:
    def __init__(self, token, *, api=API, version_url=VERSION_URL, timeout=12):
        self._token = token
        self.api = api
        self.version_url = version_url
        self.timeout = timeout
        self.scopes = set()

    def ready(self, node_id):
        query = ("mutation($id: ID!) { markPullRequestReadyForReview(input: {pullRequestId: $id}) "
                 "{ pullRequest { id isDraft } } }")
        value, _ = self._call("POST", "https://api.github.com/graphql",
                              dict(query=query, variables=dict(id=node_id)))
        if value.get("errors"):
            raise GitHubError()
        return value["data"]["markPullRequestReadyForReview"]["pullRequest"]

    def _call(self, method, url, body=None):
        headers = {"Authorization": "Bearer " + self._token, "Accept": "application/vnd.github+json",
                   "User-Agent": "tg-delivery", "X-GitHub-Api-Version": "2022-11-28"}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with _opener().open(request, timeout=self.timeout) as stream:
                raw = stream.read(MAX_BYTES + 1)
                link = stream.headers.get("Link", "")
                if url == self.api:
                    self.scopes = {s.strip() for s in stream.headers.get("X-OAuth-Scopes", "").split(",")}
            if len(raw) > MAX_BYTES:
                raise GitHubError(0)
            return json.loads(raw) if raw else None, link
        except urllib.error.HTTPError as error:
            status = error.code
            error.close()
            raise GitHubError(status, applied_possible=status not in NOT_APPLIED) from None
        except GitHubError:
            raise
        except (OSError, ValueError):
            raise GitHubError(0) from None

    def _url(self, path):
        if path and not path.startswith(("/", "?")):
            raise ValueError("path")
        return self.api + path

    def get(self, path):
        return self._call("GET", self._url(path))[0]

    def post(self, path, body):
        return self._call("POST", self._url(path), body)[0]

    def put(self, path, body):
        return self._call("PUT", self._url(path), body)[0]

    def patch(self, path, body):
        return self._call("PATCH", self._url(path), body)[0]

    def job_log(self, job_id):
        """The end of one job log. GitHub answers with a short-lived link that must not get the token."""
        request = urllib.request.Request(self._url(f"/actions/jobs/{int(job_id)}/logs"), headers={
            "Authorization": "Bearer " + self._token, "Accept": "application/vnd.github+json",
            "User-Agent": "tg-delivery", "X-GitHub-Api-Version": "2022-11-28"})
        try:
            with _opener().open(request, timeout=self.timeout):
                raise GitHubError(0, applied_possible=False)
        except urllib.error.HTTPError as error:
            status, link = error.code, error.headers.get("Location", "")
            error.close()
        except (OSError, ValueError):
            raise GitHubError(0, applied_possible=False) from None
        host = urllib.parse.urlsplit(link)
        if status != 302 or host.scheme != "https" or host.username or not str(host.hostname).endswith(LOG_HOSTS):
            raise GitHubError(status if status != 302 else 0, applied_possible=False)
        try:
            with _opener().open(urllib.request.Request(link, headers={"User-Agent": "tg-delivery"}),
                                timeout=self.timeout) as stream:
                return stream.read(MAX_BYTES).decode("utf-8", errors="replace")
        except (OSError, ValueError):
            raise GitHubError(0, applied_possible=False) from None

    def pages(self, path, key=None):
        """Every page of a list, or a failure when there are too many to trust."""
        url = self._url(path + ("&" if "?" in path else "?") + "per_page=100")
        items = []
        for _ in range(MAX_PAGES):
            value, link = self._call("GET", url)
            page = value[key] if key else value
            if not isinstance(page, list):
                raise GitHubError(0)
            items.extend(page)
            match = re.search(r'<([^>]+)>;\s*rel="next"', link or "")
            if not match:
                return items
            url = match[1]
            if not url.startswith((self.api + "/", self.api + "?", self.api.split("/repos/")[0] + "/repositories/")):
                raise GitHubError(0)
        raise GitHubError(0)

    def version(self):
        return read_version(self.version_url, timeout=6)

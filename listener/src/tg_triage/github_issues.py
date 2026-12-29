"""Create an issue once, with fixed labels and safe error messages."""

import json
import logging
import re
from http import HTTPStatus
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .models import LABELS

LOG = logging.getLogger(__name__)
# Who works on the tickets of a repository. GitHub leaves out a name that has no access there.
ASSIGNEES = {"vlink-group/vlink-nexora": ("SotaThao",)}


def _label_names(data):
    """GitHub keeps the case of a label the repository already had: "bug" comes back as "Bug"."""
    names = [item.get("name") if isinstance(item, dict) else item for item in data.get("labels", [])]
    return [name.casefold() if name.casefold() in LABELS else name for name in names if isinstance(name, str)]


class GitHubError(RuntimeError):
    """GitHub failure that never contains response bodies or credentials."""


class GitHubConflict(GitHubError):
    """A proven pre-write mismatch: preserve the remotely edited issue."""


class GitHubNotSent(GitHubError):
    """The requested write definitely did not take effect."""


class GitHubReadbackHTTPError(GitHubError):
    """Status-only failure from the worker readback endpoints."""

    def __init__(self, status: int):
        self.status = status
        super().__init__("GitHub readback HTTP failure")


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class GitHubIssues:
    def __init__(self, repo: str, token: str, *, opener=None):
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
            raise ValueError("GH_REPO: expected owner/repo")
        if not token.strip() or any(ord(ch) < 32 or ord(ch) == 127 for ch in token):
            raise ValueError("GH_TOKEN: expected non-empty token without control characters")
        self.repo = self.destination = repo
        self._token = token
        self.opener = build_opener(_NoRedirect()).open if opener is None else opener

    def create_issue(self, issue) -> tuple[int, str | None]:
        if not issue.labels or not set(issue.labels) <= LABELS:
            raise ValueError("Issue labels must come from the fixed label set")
        body = {"title": issue.title, "body": issue.body, "labels": list(issue.labels)}
        if assignees := ASSIGNEES.get(self.destination.casefold()):
            body["assignees"] = list(assignees)
        request = Request(
            f"https://api.github.com/repos/{self.destination}/issues",
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"), method="POST",
            headers={"Authorization": f"Bearer {self._token}",
                     "Accept": "application/vnd.github+json",
                     "Content-Type": "application/json",
                     "X-GitHub-Api-Version": "2022-11-28"})
        try:
            with self.opener(request, timeout=30) as response:
                data = json.loads(response.read())
            if not isinstance(data, dict):
                raise ValueError
            number = data["number"]
            url = data.get("html_url")
            if type(number) is not int or number <= 0:
                raise ValueError
            expected = f"https://github.com/{self.destination}/issues/{number}"
            if not isinstance(url, str) or url.casefold() != expected.casefold():
                LOG.warning("GitHub URL mismatch issue_number=%s", number)
            # A usable number proves creation even if optional URL metadata is bad.
            # Never echo the returned URL in diagnostics.
            if not isinstance(url, str):
                url = None
            return number, url
        except HTTPError as error:
            code = error.code
            try:
                phrase = HTTPStatus(code).phrase
            except ValueError:
                phrase = "HTTP failure"
            error.close()
            raise GitHubError(f"GitHub HTTP {code}: {phrase}") from None
        except (URLError, OSError):
            raise GitHubError("GitHub connection failed") from None
        except (ValueError, TypeError, KeyError):
            raise GitHubError("GitHub returned an invalid response") from None

    def add_comment(self, issue_number, body, *, evidence=False):
        """Append once; the caller durably reserves this POST and never retries unknown outcomes."""
        if type(issue_number) is not int or issue_number <= 0 or not isinstance(body, str) or not body.strip():
            raise ValueError("Invalid issue comment")
        request = Request(
            f"https://api.github.com/repos/{self.destination}/issues/{issue_number}/comments",
            data=json.dumps({"body": body}, ensure_ascii=False).encode("utf-8"), method="POST",
            headers={"Authorization": f"Bearer {self._token}",
                     "Accept": "application/vnd.github+json", "Content-Type": "application/json",
                     "X-GitHub-Api-Version": "2022-11-28"})
        try:
            with self.opener(request, timeout=30) as response:
                data = json.loads(response.read(1024 * 1024 + 1))
            comment_id = data.get("id") if isinstance(data, dict) else None
            if type(comment_id) is not int or comment_id <= 0:
                raise ValueError
            return comment_id
        except HTTPError as error:
            status = error.code
            error.close()
            if evidence and status in (400, 401, 403, 404, 410, 422, 429):
                raise GitHubNotSent('GitHub rejected the evidence comment') from None
            raise GitHubError("GitHub comment HTTP failure") from None
        except (URLError, OSError, ValueError, TypeError):
            raise GitHubError("GitHub comment result is unknown") from None

    def _issue_request(self, number, method='GET', payload=None, etag=None):
        if type(number) is not int or number<=0:
            raise ValueError('Invalid fixed issue target')
        from .thinking import CURRENT, BudgetExhausted
        turn=CURRENT.get()
        if turn and method=='GET':
            turn.lookup()
        if turn and turn.is_set():
            if method=='PATCH': raise GitHubNotSent('Refresh deadline before PATCH')
            raise BudgetExhausted('decision_deadline_exhausted')
        headers={"Authorization":f"Bearer {self._token}","Accept":"application/vnd.github+json",
                 "Content-Type":"application/json","X-GitHub-Api-Version":"2022-11-28"}
        request=Request(f'https://api.github.com/repos/{self.destination}/issues/{number}',
            data=json.dumps(payload,ensure_ascii=False).encode() if payload is not None else None,
            method=method,headers=headers)
        try:
            with self.opener(request,timeout=min(15,max(.1,turn.remaining())) if turn else 15) as response:
                raw=response.read(1024*1024+1)
                if len(raw)>1024*1024: raise ValueError
                data=json.loads(raw)
                response_etag=getattr(response,'headers',{}).get('ETag')
            if (not isinstance(data,dict) or data.get('number')!=number or type(data.get('number')) is not int
                    or data.get('html_url','').casefold()!=f'https://github.com/{self.destination}/issues/{number}'.casefold()
                    or not isinstance(data.get('body'),str) or not isinstance(data.get('title'),str)):
                raise ValueError
            return data,response_etag
        except HTTPError as error:
            conflict=method=='PATCH' and error.code==412
            error.close()
            if conflict: raise GitHubConflict('Issue changed during refresh') from None
            raise GitHubError('GitHub refresh HTTP failure') from None
        except (URLError,OSError,ValueError,TypeError,AttributeError):
            raise GitHubError('GitHub refresh result is unknown') from None

    def refresh_issue(self, number, expected_sha, expected_title, marker, issue, *, expected_labels,
                      expected_evidence=None, body_only=False):
        """One guarded PATCH and readback; caller reserves the operation before invoking."""
        if not issue.labels or not set(issue.labels)<=LABELS:
            raise ValueError('Invalid managed issue labels')
        from .thinking import BudgetExhausted
        try:
            current,etag=self._issue_request(number)
        except (GitHubError,BudgetExhausted):
            raise GitHubNotSent('Refresh preflight failed before PATCH') from None
        if current.get('state')=='closed':
            raise GitHubConflict('Closed issue cannot be refreshed')
        if current['title']!=expected_title or marker not in current['body']:
            raise GitHubConflict('Issue has manual changes or wrong source')
        from .evidence_format import BODY_MAX_CHARS
        from .gd2_section import insert_section, split_section
        from .published_evidence import PublishedEvidence, PublishedEvidenceError, checked_suffix, digest
        baseline, outgoing = current['body'], issue.body
        try:
            # Only the Listener owns a section-free snapshot. Body-only writes
            # by GĐ2 must still match the entire body from their initial GET.
            section = None
            if not body_only:
                baseline, section, _ = split_section(baseline)
            if digest(baseline) != expected_sha or marker not in baseline:
                raise GitHubConflict('Issue has manual changes or wrong source')
            if expected_evidence is None:
                checked_suffix(current['body'])
                checked_suffix(outgoing)
            elif isinstance(expected_evidence,PublishedEvidence):
                expected_evidence.binding(self.repo,number,marker)
                expected_evidence.verify_body(baseline)
                checked_suffix(current['body'], expected_evidence.evidence_block)
                expected_evidence.verify_body(outgoing,current=False)
                expected_evidence.require_summary_for_write()
            else:
                raise PublishedEvidenceError('Invalid refresh Evidence receipt')
            if section is not None:
                evidence = expected_evidence.evidence_block if expected_evidence else None
                outgoing = insert_section(outgoing, section, evidence)
            if len(outgoing)>BODY_MAX_CHARS:
                raise PublishedEvidenceError('Issue body exceeds the write limit')
        except PublishedEvidenceError:
            raise GitHubConflict('Published Evidence could not be verified') from None
        labels=_label_names(current)
        if set(labels)&LABELS != set(expected_labels):
            raise GitHubConflict('Issue owned labels changed')
        preserved=[label for label in labels if label not in LABELS]
        desired=list(dict.fromkeys(preserved+list(issue.labels)))
        if body_only:
            if (current.get('state') != 'open' or 'pull_request' in current or issue.title != expected_title
                    or set(issue.labels) != set(expected_labels)):
                raise GitHubConflict('Invalid body-only refresh')
            payload = dict(body=outgoing)
        else:
            payload = dict(title=issue.title,body=outgoing,labels=desired)
        self._issue_request(number,'PATCH',payload)
        verified,_=self._issue_request(number)
        actual=set(_label_names(verified))
        if (verified['body']!=outgoing or verified['title']!=issue.title or marker not in verified['body']
                or not set(desired)<=actual or body_only and (
                    actual != set(desired) or verified.get('state') != 'open' or 'pull_request' in verified)):
            raise GitHubError('GitHub refresh readback did not verify')
        return number

    def lifecycle_snapshot(self, number):
        """GET an exact host-selected issue; returned URLs never choose a destination."""
        from datetime import datetime, timezone
        data,_=self._issue_request(number)
        if data.get('state') not in ('open','closed') or 'pull_request' in data:
            raise GitHubError('Invalid issue lifecycle state')
        return dict(number=number,repo=self.repo,state=data['state'],
                    observed_at=datetime.now(timezone.utc).isoformat(),updated_at=data.get('updated_at'))

    def verify_created_issue(self, number, issue):
        """Verify a known successful POST result without ever repeating creation."""
        data,_=self._issue_request(number)
        labels=set(_label_names(data))
        if (data['title']!=issue.title or data['body']!=issue.body or
                not set(issue.labels)<=labels or 'pull_request' in data):
            raise GitHubError('Created issue readback did not verify')
        return number

    def _readback_get(self, path: str, *, viewer=False) -> tuple[object, str]:
        """Bounded GET for worker reads, independent of the thinking turn."""
        from http.client import HTTPException

        try:
            resource = "/user" if viewer else f"/repos/{self.destination}" + (f"/{path}" if path else "")
            request = Request(
                "https://api.github.com" + resource,
                method="GET",
                headers={"Authorization": f"Bearer {self._token}",
                         "Accept": "application/vnd.github+json",
                         "X-GitHub-Api-Version": "2022-11-28"},
            )
            with self.opener(request, timeout=15) as response:
                status = getattr(response, "status", 200)
                if type(status) is not int:
                    raise ValueError
                if status != 200:
                    raise GitHubReadbackHTTPError(status)
                cap = 1024 * 1024
                raw = response.read(cap + 1)
                if len(raw) > cap:
                    raise ValueError
                headers = getattr(response, "headers", None)
                link = headers.get("Link", "") if headers is not None else ""
                if not isinstance(link, str):
                    raise ValueError
                return json.loads(raw), link
        except HTTPError as error:
            status = error.code
            error.close()
            if type(status) is not int:
                raise GitHubError("GitHub readback result is unknown") from None
            raise GitHubReadbackHTTPError(status) from None
        except (URLError, OSError, HTTPException, ValueError, TypeError, RecursionError):
            raise GitHubError("GitHub readback result is unknown") from None

    def authenticated_comment_author(self) -> str:
        data, _ = self._readback_get('', viewer=True)
        login = data.get('login') if isinstance(data, dict) else None
        if not isinstance(login, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]{0,38}', login):
            raise GitHubError('GitHub authenticated author could not be verified')
        return login.casefold()

    def read_repro_ticket(self, number, *, cancel, timeout):
        """Read the host-selected issue with a cancellable total deadline."""
        import socket
        import threading
        import time
        from http.client import HTTPException

        from .thinking_transport import DeadlineHTTPS, ProviderError, _addresses

        if type(number) is not int or number <= 0 or cancel.is_set():
            raise GitHubError('GitHub ticket read unavailable')
        host = 'api.github.com'
        deadline = time.monotonic() + timeout
        finished = threading.Event()
        connection = response = monitor = None
        try:
            address = _addresses(host, deadline)[0]
            if cancel.is_set():
                raise ValueError
            connection = DeadlineHTTPS(host, address, deadline)
            connection.connect()
            sock = connection.sock

            def interrupt():
                while not finished.is_set():
                    remaining = deadline - time.monotonic()
                    if cancel.is_set() or remaining <= 0:
                        try:
                            sock.shutdown(socket.SHUT_RDWR)
                        except OSError:
                            pass
                        return
                    finished.wait(min(0.05, remaining))

            monitor = threading.Thread(target=interrupt, daemon=True)
            monitor.start()
            if cancel.is_set() or time.monotonic() >= deadline:
                raise ValueError
            connection.request('GET', f'/repos/{self.destination}/issues/{number}', headers={
                'Authorization': f'Bearer {self._token}', 'Accept': 'application/vnd.github+json',
                'X-GitHub-Api-Version': '2022-11-28', 'User-Agent': 'tg-triage',
            })
            response = connection.getresponse()
            if response.status != 200:
                raise ValueError
            cap = 1024 * 1024
            raw = response.read(cap + 1)
            if len(raw) > cap or cancel.is_set() or time.monotonic() >= deadline:
                raise ValueError
            data = json.loads(raw)
            expected = f'https://github.com/{self.destination}/issues/{number}'
            if (not isinstance(data, dict) or type(data.get('number')) is not int or data['number'] != number
                    or str(data.get('html_url', '')).casefold() != expected.casefold() or 'pull_request' in data
                    or data.get('state') not in ('open', 'closed') or not isinstance(data.get('title'), str)
                    or data.get('body') is not None and not isinstance(data['body'], str)):
                raise ValueError
            body = (data.get('body') or '').encode('utf-8')
            return dict(number=number, repo=self.repo, state=data['state'], title=data['title'][:600],
                        body=body[:4096].decode('utf-8', errors='ignore'), body_truncated=len(body) > 4096)
        except (OSError, ProviderError, HTTPException, ValueError, TypeError, RecursionError):
            raise GitHubError('GitHub ticket read unavailable') from None
        finally:
            finished.set()
            if monitor is not None:
                monitor.join()
            if response is not None:
                response.close()
            if connection is not None:
                connection.close()

    def private_creation_destination_verified(self) -> bool:
        """Confirm the exact private repo whose Owner approved complete chat quotes."""
        from .attachments import creation_source_evidence_allowed

        if not creation_source_evidence_allowed(self.repo):
            return False
        data, _ = self._readback_get("")
        return (isinstance(data, dict) and data.get("id") == 1411467012
                and isinstance(data.get("full_name"), str)
                and data["full_name"].casefold() == self.destination.casefold()
                and data.get("private") is True and data.get("visibility") == "private")

    def issue_node(self, number: int) -> str:
        """Return the node ID of an exact issue, never that of a pull request."""
        if type(number) is not int or number <= 0:
            raise ValueError("Invalid fixed issue target")
        data, _ = self._readback_get(f"issues/{number}")
        if not isinstance(data, dict):
            raise GitHubError("Invalid issue node readback")
        url, node_id = data.get("html_url"), data.get("node_id")
        expected_url = f"https://github.com/{self.destination}/issues/{number}"
        if (type(data.get("number")) is not int or data["number"] != number
                or not isinstance(url, str) or url.casefold() != expected_url.casefold()
                or "pull_request" in data or not isinstance(node_id, str) or not node_id.strip()):
            raise GitHubError("Invalid issue node readback")
        return node_id

    @staticmethod
    def _comment_fields(comment) -> dict:
        if not isinstance(comment, dict):
            raise GitHubError("Invalid issue comment readback")
        comment_id, body = comment.get("id"), comment.get("body")
        if type(comment_id) is not int or comment_id <= 0 or not isinstance(body, str) or "user" not in comment:
            raise GitHubError("Invalid issue comment readback")
        user = comment["user"]
        author = user.get("login") if isinstance(user, dict) else None
        if user is not None and (not isinstance(author, str) or not author.strip()):
            raise GitHubError("Invalid issue comment readback")
        return {"id": comment_id, "author": author, "body": body}

    def list_comments(self, number: int, *, max_pages: int) -> list[dict]:
        """Return the complete bounded list, or fail if more pages remain."""
        if type(number) is not int or number <= 0:
            raise ValueError("Invalid fixed issue target")
        if type(max_pages) is not int or max_pages <= 0:
            raise ValueError("Invalid issue comment page limit")

        expected_url = f"https://api.github.com/repos/{self.destination}/issues/{number}"
        comments = []
        # Long comment bodies need smaller batches than lightweight REST lists.
        per_page = 15
        for page in range(1, max_pages + 1):
            # Link signals whether more results exist but cannot choose the URL
            # that receives the credential. The endpoint uses page numbers.
            data, link = self._readback_get(f"issues/{number}/comments?per_page={per_page}&page={page}")
            if not isinstance(data, list):
                raise GitHubError("Invalid issue comment readback")
            for comment in data:
                fields = self._comment_fields(comment)
                issue_url = comment.get("issue_url")
                if not isinstance(issue_url, str) or issue_url.casefold() != expected_url.casefold():
                    raise GitHubError("Invalid issue comment readback")
                comments.append(fields)
            if not re.search(r'<[^>]+>\s*;\s*rel="next"(?:\s*[,;]|\s*$)', link, re.IGNORECASE):
                return comments
        # A partial list cannot prove that a marker occurs exactly once.
        raise GitHubError("GitHub issue comment page limit reached")

    def get_comment(self, comment_id: int) -> dict:
        """Return the verified REST comment, retaining issue_url for the caller."""
        if type(comment_id) is not int or comment_id <= 0:
            raise ValueError("Invalid issue comment ID")
        comment, _ = self._readback_get(f"issues/comments/{comment_id}")
        fields = self._comment_fields(comment)
        issue_url = comment.get("issue_url")
        issue_pattern = rf"https://api\.github\.com/repos/{re.escape(self.destination)}/issues/[1-9][0-9]*"
        if (fields["id"] != comment_id or not isinstance(issue_url, str)
                or not re.fullmatch(issue_pattern, issue_url, re.IGNORECASE | re.ASCII)):
            raise GitHubError("Invalid issue comment readback")
        return comment

import io
import json
import traceback
import unittest
from email.message import Message
from unittest.mock import Mock
from urllib.error import HTTPError, URLError

from tg_triage.github_issues import GitHubError, GitHubIssues, GitHubReadbackHTTPError, _NoRedirect
from tg_triage.issue_format import Issue
from tests.helpers import FAKE_TOKEN, FakeHTTP


class GitHubTests(unittest.TestCase):
    def test_private_destination_check_requires_exact_repo_id_and_private_visibility(self):
        repo = "PersonalProjectJob/telegram-agent"
        metadata = {"id": 1411467012, "full_name": repo, "private": True, "visibility": "private"}
        http = FakeHTTP(metadata, dict(metadata, id=17), dict(metadata, visibility="public"),
                        dict(metadata, full_name="sandbox/triage"))
        client = GitHubIssues(repo, FAKE_TOKEN, opener=http)
        self.assertTrue(client.private_creation_destination_verified())
        for _ in range(3):
            self.assertFalse(client.private_creation_destination_verified())
        self.assertEqual([request.full_url for request, _ in http.calls],
                         [f"https://api.github.com/repos/{repo}"] * 4)
        other = GitHubIssues("sandbox/triage", FAKE_TOKEN, opener=http)
        self.assertFalse(other.private_creation_destination_verified())
        self.assertEqual(len(http.calls), 4)

    def issue(self):
        return Issue("[bug] Lỗi thử nghiệm", "Nội dung thử nghiệm", ("bug", "triage", "source:telegram"))

    def test_request_headers_body_timeout_and_result(self):
        http = FakeHTTP({"number": 42, "html_url": "https://github.com/sandbox/triage/issues/42"})
        client = GitHubIssues("sandbox/triage", FAKE_TOKEN, opener=http)
        self.assertEqual(client.create_issue(self.issue()), (42, "https://github.com/sandbox/triage/issues/42"))
        request, timeout = http.calls[0]
        self.assertEqual(request.full_url, "https://api.github.com/repos/sandbox/triage/issues")
        self.assertEqual(request.method, "POST")
        self.assertEqual(timeout, 30)
        headers = {key.lower(): value for key, value in request.header_items()}
        self.assertEqual(headers["authorization"], "Bearer ghp_TEST")
        self.assertEqual(headers["accept"], "application/vnd.github+json")
        self.assertEqual(headers["x-github-api-version"], "2022-11-28")
        self.assertEqual(json.loads(request.data)["labels"], list(self.issue().labels))

    def test_http_failure_has_status_and_does_not_echo_body_headers_or_reason(self):
        http = FakeHTTP(HTTPError("https://api.github.com/", 403, "ghp_TEST", {"secret": FAKE_TOKEN},
                                  io.BytesIO(FAKE_TOKEN.encode())))
        with self.assertRaises(GitHubError) as error:
            GitHubIssues("sandbox/triage", FAKE_TOKEN, opener=http).create_issue(self.issue())
        self.assertIs(type(error.exception), GitHubError)
        self.assertEqual(str(error.exception), "GitHub HTTP 403: Forbidden")
        self.assertNotIn(FAKE_TOKEN, str(error.exception))
        self.assertEqual(len(http.calls), 1)

    def test_connection_failure_is_safe_and_not_retried(self):
        http = FakeHTTP(URLError(FAKE_TOKEN))
        with self.assertRaisesRegex(GitHubError, "connection failed"):
            GitHubIssues("sandbox/triage", FAKE_TOKEN, opener=http).create_issue(self.issue())
        self.assertEqual(len(http.calls), 1)

    def test_invalid_responses_are_safe(self):
        for response in ({}, b"bad", {"number": True, "html_url": "bad"}):
            http = FakeHTTP(response)
            with self.assertRaisesRegex(GitHubError, "invalid response"):
                GitHubIssues("sandbox/triage", FAKE_TOKEN, opener=http).create_issue(self.issue())

    def test_non_allowlisted_labels_are_rejected_before_http(self):
        http = FakeHTTP()
        with self.assertRaises(ValueError):
            GitHubIssues("sandbox/triage", FAKE_TOKEN, opener=http).create_issue(Issue("x", "x", ("admin",)))
        self.assertEqual(http.calls, [])

    def test_redirects_are_refused_to_protect_authorization(self):
        self.assertIsNone(_NoRedirect().redirect_request(None, None, 302, "Found", {}, "https://attacker.invalid"))


class GitHubReadbackTests(unittest.TestCase):
    ISSUE_URL = "https://api.github.com/repos/sandbox/triage/issues/42"
    MARKED_BODY = "Evidence mới\n\n<!-- tg-evidence-update:fixture -->\n"

    def issue_response(self, **overrides):
        return {"number": 42, "html_url": "https://github.com/Sandbox/Triage/issues/42",
                "node_id": "I_example", "body": None, **overrides}

    def comment(self, comment_id=801, **overrides):
        return {"id": comment_id, "user": {"login": "triage-bot"}, "body": self.MARKED_BODY,
                "issue_url": self.ISSUE_URL, **overrides}

    def comment_page(self, comments, link=None):
        response = io.BytesIO(json.dumps(comments, ensure_ascii=False).encode("utf-8"))
        response.headers = Message()
        if link is not None:
            response.headers["link"] = link
        return response

    def test_readback_gets_in_same_thread_despite_exhausted_thinking_turn(self):
        from tg_triage.thinking import CURRENT, BudgetExhausted, Turn

        comment = self.comment()
        opener = Mock(side_effect=[
            self.comment_page(self.issue_response()),
            self.comment_page([comment]),
            self.comment_page(comment),
        ])
        client = GitHubIssues("sandbox/triage", FAKE_TOKEN, opener=opener)
        turn = Mock(spec=Turn)
        turn.is_set.return_value = True
        turn.lookup.side_effect = BudgetExhausted("lookup_budget_exhausted")
        token = CURRENT.set(turn)
        try:
            self.assertEqual(client.issue_node(42), "I_example")
            self.assertEqual(client.list_comments(42, max_pages=1), [
                {"id": 801, "author": "triage-bot", "body": self.MARKED_BODY},
            ])
            self.assertEqual(client.get_comment(801), comment)
        finally:
            CURRENT.reset(token)
        turn.lookup.assert_not_called()
        turn.is_set.assert_not_called()
        self.assertEqual([call.args[0].full_url for call in opener.call_args_list], [
            self.ISSUE_URL,
            f"{self.ISSUE_URL}/comments?per_page=15&page=1",
            "https://api.github.com/repos/sandbox/triage/issues/comments/801",
        ])
        for call in opener.call_args_list:
            self.assertEqual(call.args[0].method, "GET")
            self.assertIsNone(call.args[0].data)
            self.assertEqual(call.kwargs, {"timeout": 15})

    def test_issue_node_rejects_pull_requests_noncanonical_and_invalid_results(self):
        for response in (
            self.issue_response(pull_request={}),
            self.issue_response(html_url="https://github.com/unexpected/repo/issues/42"),
            self.issue_response(html_url=None),
            self.issue_response(number=43),
            self.issue_response(number=42.0),
            self.issue_response(node_id=" "),
            self.issue_response(node_id=42),
            self.issue_response(node_id=None),
        ):
            with self.subTest(response=response):
                http = FakeHTTP(response)
                with self.assertRaisesRegex(GitHubError, "Invalid issue node readback"):
                    GitHubIssues("sandbox/triage", FAKE_TOKEN, opener=http).issue_node(42)

    def test_list_comments_projects_paged_raw_comment_fields(self):
        # The Link URL is untrusted. Only the rel=next signal is used.
        opener = Mock(side_effect=[
            self.comment_page([self.comment()], '<https://elsewhere.invalid/next>; rel="next"'),
            self.comment_page([self.comment(802, user=None, body="unchanged")]),
        ])
        client = GitHubIssues("sandbox/triage", FAKE_TOKEN, opener=opener)
        self.assertEqual(client.list_comments(42, max_pages=3), [
            {"id": 801, "author": "triage-bot", "body": self.MARKED_BODY},
            {"id": 802, "author": None, "body": "unchanged"},
        ])
        self.assertEqual([call.args[0].full_url for call in opener.call_args_list], [
            f"{self.ISSUE_URL}/comments?per_page=15&page=1",
            f"{self.ISSUE_URL}/comments?per_page=15&page=2",
        ])
        for call in opener.call_args_list:
            self.assertEqual(call.args[0].method, "GET")
            self.assertEqual(call.kwargs, {"timeout": 15})

    def test_list_comments_empty_page_or_only_previous_link_is_terminal(self):
        opener = Mock(return_value=self.comment_page([], f'<{self.ISSUE_URL}/comments?page=1>; rel="prev"'))
        client = GitHubIssues("sandbox/triage", FAKE_TOKEN, opener=opener)
        self.assertEqual(client.list_comments(42, max_pages=1), [])
        self.assertEqual(opener.call_count, 1)

    def test_list_comments_never_returns_incomplete_marker_scan_at_limit(self):
        opener = Mock(return_value=self.comment_page(
            [self.comment()], f'<{self.ISSUE_URL}/comments?per_page=15&page=2>; rel="next"',
        ))
        client = GitHubIssues("sandbox/triage", FAKE_TOKEN, opener=opener)
        with self.assertRaisesRegex(GitHubError, "page limit reached"):
            client.list_comments(42, max_pages=1)
        self.assertEqual(opener.call_count, 1)

    def test_list_comments_accepts_a_full_page_of_long_comments_near_byte_cap(self):
        comment_body = "x" * 65536
        response = self.comment_page([self.comment(801 + i, body=comment_body) for i in range(15)])
        cap = 1024 * 1024
        self.assertGreater(len(response.getvalue()), cap * 9 // 10)
        self.assertLessEqual(len(response.getvalue()), cap)
        opener = Mock(return_value=response)
        client = GitHubIssues("sandbox/triage", FAKE_TOKEN, opener=opener)
        comments = client.list_comments(42, max_pages=1)
        self.assertEqual(len(comments), 15)
        self.assertTrue(all(comment["body"] == comment_body for comment in comments))
        self.assertEqual(opener.call_args.args[0].full_url, f"{self.ISSUE_URL}/comments?per_page=15&page=1")

    def test_list_comments_rejects_malformed_or_wrong_issue_comments(self):
        for response in (
            {"comments": []}, [None], [self.comment(True)], [self.comment(body=42)],
            [self.comment(user={"login": ""})], [self.comment(issue_url=self.ISSUE_URL.replace("/42", "/43"))],
        ):
            with self.subTest(response=response):
                client = GitHubIssues("sandbox/triage", FAKE_TOKEN, opener=Mock(return_value=self.comment_page(response)))
                with self.assertRaisesRegex(GitHubError, "Invalid issue comment readback"):
                    client.list_comments(42, max_pages=1)

    def test_get_comment_binds_comment_id_and_retains_issue_url_and_body(self):
        response = self.comment()
        http = FakeHTTP(response)
        client = GitHubIssues("sandbox/triage", FAKE_TOKEN, opener=http)
        self.assertEqual(client.get_comment(801), response)
        request, timeout = http.calls[0]
        self.assertEqual(request.full_url, "https://api.github.com/repos/sandbox/triage/issues/comments/801")
        self.assertEqual(request.method, "GET")
        self.assertEqual(timeout, 15)

    def test_get_comment_rejects_a_different_repo_or_id(self):
        for response in (
            self.comment(802),
            self.comment(issue_url="https://api.github.com/repos/other/triage/issues/42"),
            self.comment(issue_url=self.ISSUE_URL + "/comments"),
            self.comment(issue_url=None),
        ):
            with self.subTest(response=response):
                client = GitHubIssues("sandbox/triage", FAKE_TOKEN, opener=FakeHTTP(response))
                with self.assertRaisesRegex(GitHubError, "Invalid issue comment readback"):
                    client.get_comment(801)

    def test_readback_rejects_invalid_arguments_before_http(self):
        http = FakeHTTP()
        client = GitHubIssues("sandbox/triage", FAKE_TOKEN, opener=http)
        with self.assertRaises(ValueError):
            client.issue_node("42")
        with self.assertRaises(ValueError):
            client.list_comments(42, max_pages=True)
        with self.assertRaises(ValueError):
            client.list_comments(42, max_pages=0)
        with self.assertRaises(ValueError):
            client.get_comment(False)
        self.assertEqual(http.calls, [])

    def test_readback_byte_cap_and_safe_errors(self):
        raw = json.dumps(self.issue_response()).encode()
        oversized = raw + b" " * (1024 * 1024 + 1 - len(raw))
        for response in (
            oversized, URLError(FAKE_TOKEN), FAKE_TOKEN.encode(),
            HTTPError(self.ISSUE_URL, 403, FAKE_TOKEN, {}, io.BytesIO(FAKE_TOKEN.encode())),
        ):
            http = FakeHTTP(response)
            with self.assertNoLogs(level="DEBUG"), self.assertRaises(GitHubError) as error:
                GitHubIssues("sandbox/triage", FAKE_TOKEN, opener=http).issue_node(42)
            self.assertNotIn(FAKE_TOKEN, str(error.exception))
            self.assertEqual(len(http.calls), 1)

    def test_readback_http_failures_retain_only_status_for_all_new_methods(self):
        for method in (
            lambda client: client.issue_node(42),
            lambda client: client.list_comments(42, max_pages=1),
            lambda client: client.get_comment(801),
        ):
            for status in (404, 410, 429, 503):
                with self.subTest(status=status):
                    raw = io.BytesIO(f"untrusted body {FAKE_TOKEN}".encode())
                    http = FakeHTTP(HTTPError(self.ISSUE_URL, status, FAKE_TOKEN, {"extra": FAKE_TOKEN}, raw))
                    client = GitHubIssues("sandbox/triage", FAKE_TOKEN, opener=http)
                    with self.assertNoLogs(level="DEBUG"), self.assertRaises(GitHubReadbackHTTPError) as error:
                        method(client)
                    self.assertIsInstance(error.exception, GitHubError)
                    self.assertEqual(error.exception.status, status)
                    rendered = "".join(traceback.format_exception(error.exception))
                    self.assertNotIn(FAKE_TOKEN, rendered)
                    self.assertNotIn("untrusted body", rendered)
                    self.assertTrue(raw.closed)
                    self.assertEqual(len(http.calls), 1)

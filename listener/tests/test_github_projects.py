import io
import json
import pickle
import re
import traceback
import unittest
from collections import deque
from copy import deepcopy
from dataclasses import asdict
from email.message import Message
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.request import HTTPSHandler
from urllib.response import addinfourl

from tests.helpers import FAKE_TOKEN
from tg_triage import github_projects
from tg_triage.github_projects import BoardRef, GitHubProjects, ItemState, ProjectsError, ResolvedBoard


PROJECT_ID = "PVT_example"
FIELD_ID = "PVTSSF_status"
ITEM_ID = "PVTI_example"
CONTENT_ID = "I_example"
TODO_ID, DEFINE_ID = "f75ad846", "47fc9ee4"
ITEM_TIME = "2026-12-02T09:00:00Z"
STATUS_TIME = "2026-12-02T09:01:00Z"
STATUS_TYPE = "ProjectV2SingleSelectField"
VALUE_TYPE = "ProjectV2ItemFieldSingleSelectValue"
FIELD_VALUE_ID = "PVTSSFV_fixture"
RAW_DETAIL = "untrusted server details"
BOARD = ResolvedBoard(PROJECT_ID, FIELD_ID, {"Todo": TODO_ID, "Define": DEFINE_ID})
USER_REF = BoardRef("user", "SotaThao", 1, "Status", "Todo", "Define")


class FakeResponse(io.BytesIO):
    def __init__(self, value, *, headers=None):
        super().__init__(value if isinstance(value, bytes) else json.dumps(value).encode())
        self.headers = Message()
        for key, value in (headers or {}).items():
            self.headers[key] = value
        self.read_sizes = []

    def read(self, size=-1):
        self.read_sizes.append(size)
        return super().read(size)


class FakeOpener:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.calls = []

    def __call__(self, request, *, timeout):
        self.calls.append((request, timeout))
        response = next(self.responses)
        if isinstance(response, BaseException):
            raise response
        return response if isinstance(response, FakeResponse) else FakeResponse(response)


# Based on GitHub's ProjectV2 connections, single-select option list,
# item fieldValueByName and mutation examples, with synthetic IDs and times.
def connection(nodes, next_cursor=None):
    return {"nodes": nodes, "pageInfo": {"hasNextPage": next_cursor is not None, "endCursor": next_cursor}}


def status_field(name="Status"):
    return {"__typename": STATUS_TYPE, "id": FIELD_ID, "name": name,
            "options": [{"id": TODO_ID, "name": "Todo"}, {"id": DEFINE_ID, "name": "Define"}]}


def board_page(root, fields):
    return {"data": {root: {"projectV2": {"id": PROJECT_ID, "fields": fields}}}}


def issue_page(items, next_cursor=None):
    return {"data": {"node": {"__typename": "Issue", "id": CONTENT_ID,
                              "projectItems": connection(items, next_cursor)}}}


def status_identity(name="Status"):
    return {"data": {"node": {"__typename": STATUS_TYPE, "id": FIELD_ID, "name": name,
                              "project": {"id": PROJECT_ID}}}}


def read_item_node(*, archived=False, option_id=None, **overrides):
    value = None if option_id is None else {
        "__typename": VALUE_TYPE, "id": FIELD_VALUE_ID, "optionId": option_id, "updatedAt": STATUS_TIME, "field": {"id": FIELD_ID},
    }
    return {"data": {"node": {
        "__typename": "ProjectV2Item", "id": ITEM_ID, "type": "ISSUE", "isArchived": archived,
        "updatedAt": ITEM_TIME, "content": {"id": CONTENT_ID},
        "project": {"id": PROJECT_ID, "field": {"__typename": STATUS_TYPE, "id": FIELD_ID}},
        "fieldValueByName": value, **overrides,
    }}}


def add_receipt():
    return {"data": {"addProjectV2ItemById": {"item": {"id": ITEM_ID}}}}


def set_receipt(item_id=ITEM_ID):
    return {"data": {"updateProjectV2ItemFieldValue": {"projectV2Item": {"id": item_id}}}}


class GitHubProjectsSchemaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = Path(__file__).with_name("fixtures") / "github_projects_schema.json"
        cls.schema = json.loads(path.read_text(encoding="utf-8"))

    def assert_document_schema(self, document):
        # Walk the named operations, inline fragments and argument forms we send.
        # Unsupported syntax fails this check rather than skipping selections.
        tokens = deque(t for t in re.findall(r"#[^\r\n]*|\.\.\.|[_A-Za-z]\w*|-?\d+|[^,\s]", document)
                       if not t.startswith("#"))
        types = self.schema["types"]
        variables = {}

        def take(expected=None):
            self.assertTrue(tokens, "Unexpected end of GraphQL document")
            token = tokens.popleft()
            if expected is not None:
                self.assertEqual(token, expected)
            return token

        def accept(token):
            if tokens and tokens[0] == token:
                take()
                return True
            return False

        def selections(parent):
            self.assertIn(parent, types)
            take("{")
            while not accept("}"):
                field = take()
                if field == "...":
                    take("on")
                    selections(take())
                    continue
                if accept(":"):  # An alias does not change the schema field name.
                    field = take()
                coordinate = f"{parent}.{field}"
                spec = types[parent].get(field, self.schema["metaFields"].get(field))
                self.assertIsNotNone(spec, f"Unknown field {coordinate}")

                args = spec.get("args", {})
                supplied = set()
                if accept("("):
                    while not accept(")"):
                        arg = take()
                        self.assertIn(arg, args, f"Unknown argument {coordinate}.{arg}")
                        self.assertNotIn(arg, supplied)
                        supplied.add(arg)
                        take(":")
                        expected = args[arg]
                        if accept("$"):
                            variable = take()
                            self.assertIn(variable, variables)
                            self.assertIn(variables[variable], (expected, expected.rstrip("!") + "!"))
                        else:
                            value = take()
                            if value in ("true", "false"):
                                self.assertEqual(expected.rstrip("!"), "Boolean")
                            else:
                                self.assertRegex(value, r"^-?\d+$")
                                self.assertEqual(expected.rstrip("!"), "Int")
                self.assertTrue({arg for arg, kind in args.items() if kind.endswith("!")} <= supplied, coordinate)

                result = spec["type"].strip("[]!")
                if result in types:
                    selections(result)
                else:
                    self.assertFalse(tokens and tokens[0] == "{", f"Unexpected selection on {coordinate}")

        kind = take()
        self.assertIn(kind, ("query", "mutation"))
        take()  # Operation name.
        if accept("("):
            while not accept(")"):
                take("$")
                variable = take()
                take(":")
                name = take()
                variables[variable] = name + ("!" if accept("!") else "")
        selections(kind.capitalize())
        self.assertFalse(tokens, "Unvalidated tokens remain in GraphQL document")

    def test_every_document_field_and_argument_is_in_github_schema(self):
        documents = {name: doc for name, doc in vars(github_projects).items() if name.endswith("_QUERY")}
        board_template = documents.pop("_BOARD_QUERY")
        for owner in ("user", "organization"):
            documents[f"_BOARD_QUERY[{owner}]"] = board_template.replace("OWNER", owner)
        for name, doc in documents.items():
            with self.subTest(document=name):
                self.assert_document_schema(doc)

    def test_schema_check_rejects_wrong_fields_and_arguments_in_nested_selections(self):
        wrong_field = github_projects._READ_ITEM_QUERY.replace("optionId", "singleSelectOptionId")
        with self.assertRaisesRegex(AssertionError, r"ProjectV2ItemFieldSingleSelectValue\.singleSelectOptionId"):
            self.assert_document_schema(wrong_field)
        wrong_arg = github_projects._LOCATE_QUERY.replace("includeArchived: true", "archivedStates: true")
        with self.assertRaisesRegex(AssertionError, r"Issue\.projectItems\.archivedStates"):
            self.assert_document_schema(wrong_arg)


class GitHubProjectsTests(unittest.TestCase):
    def client(self, *responses, **kwargs):
        opener = FakeOpener(*responses)
        return GitHubProjects(FAKE_TOKEN, opener=opener, **kwargs), opener

    def check_error(self, code, proven, call, *args):
        with self.assertRaises(ProjectsError) as raised:
            call(*args)
        error = raised.exception
        self.assertEqual(error.code, code)
        self.assertIs(error.proven_not_written, proven)
        rendered = "".join(traceback.format_exception(error))
        self.assertNotIn(FAKE_TOKEN, rendered)
        self.assertNotIn(RAW_DETAIL, rendered)

    def test_resolve_user_project_and_options(self):
        field = status_field()
        field["options"].append({"id": "extra-option", "name": "In Progress"})
        client, opener = self.client(board_page("user", connection([field])))
        self.assertEqual(
            client.resolve_board(USER_REF),
            ResolvedBoard(PROJECT_ID, FIELD_ID, dict(BOARD.options, **{"In Progress": "extra-option"})),
        )
        request, timeout = opener.calls[0]
        self.assertEqual(request.full_url, "https://api.github.com/graphql")
        self.assertEqual(request.method, "POST")
        self.assertEqual(timeout, 15)
        headers = {key.lower(): value for key, value in request.header_items()}
        self.assertEqual(headers["authorization"], f"Bearer {FAKE_TOKEN}")
        self.assertEqual(headers["content-type"], "application/json")
        body = json.loads(request.data)
        self.assertEqual(body["variables"], {"owner": "SotaThao", "number": 1, "after": None})
        self.assertIn("user(login: $owner)", body["query"])
        self.assertIn("projectV2(number: $number)", body["query"])
        self.assertIn("... on ProjectV2SingleSelectField { options { id name } }", body["query"])
        self.assertNotIn("SotaThao", body["query"])

    def test_resolve_organization_paginates_fields(self):
        title = {"__typename": "ProjectV2Field", "id": "PVTF_title", "name": "Title"}
        client, opener = self.client(
            board_page("organization", connection([title], "field-cursor")),
            board_page("organization", connection([status_field()])),
        )
        ref = BoardRef("organization", "vlink-group", 51, "Status", "Todo", "Define")
        self.assertEqual(client.resolve_board(ref), BOARD)
        bodies = [json.loads(request.data) for request, _ in opener.calls]
        self.assertEqual(len(bodies), 2)
        self.assertTrue(all("organization(login: $owner)" in body["query"] for body in bodies))
        self.assertEqual([body["variables"] for body in bodies], [
            {"owner": "vlink-group", "number": 51, "after": None},
            {"owner": "vlink-group", "number": 51, "after": "field-cursor"},
        ])

    def test_resolve_distinguishes_explicit_denial_from_null(self):
        missing = {"user": {"projectV2": None}}
        for body, code in [
            ({"data": missing}, "not_found"),
            ({"data": {"user": None}}, "not_found"),
            ({"data": missing, "errors": [{"type": "NOT_FOUND", "message": RAW_DETAIL}]}, "not_found"),
            ({"data": missing, "errors": [{"type": "FORBIDDEN", "path": ["user", "projectV2"],
                                           "message": f"{FAKE_TOKEN} {RAW_DETAIL}"}]}, "forbidden"),
            ({"data": {"user": {}}}, "transport"),
        ]:
            with self.subTest(code=code):
                client, _ = self.client(body)
                self.check_error(code, True, client.resolve_board, USER_REF)

    def test_resolve_rejects_wrong_type_missing_and_duplicate_options(self):
        wrong_type = {"__typename": "ProjectV2Field", "id": FIELD_ID, "name": "Status"}
        only_todo = dict(status_field(), options=[{"id": TODO_ID, "name": "Todo"}])
        duplicate_ids = dict(status_field(), options=[{"id": TODO_ID, "name": name} for name in BOARD.options])
        for fields in ([], [wrong_type], [only_todo], [duplicate_ids], [status_field(), status_field()]):
            with self.subTest(fields=fields):
                client, _ = self.client(board_page("user", connection(fields)))
                self.check_error("invalid", True, client.resolve_board, USER_REF)

    def test_board_options_are_hashable_immutable_and_keep_mapping_semantics(self):
        options = {"Todo": TODO_ID, "Define": DEFINE_ID}
        board = ResolvedBoard(PROJECT_ID, FIELD_ID, options)
        reordered = ResolvedBoard(PROJECT_ID, FIELD_ID, {"Define": DEFINE_ID, "Todo": TODO_ID})
        self.assertEqual(board, reordered)
        self.assertEqual(hash(board), hash(reordered))
        self.assertEqual(hash(board.options), hash(reordered.options))
        self.assertEqual({board: "snapshot"}[reordered], "snapshot")
        options["Todo"] = "changed"
        self.assertEqual(board.options["Todo"], TODO_ID)
        self.assertEqual(board.options.get("Define"), DEFINE_ID)
        self.assertEqual(dict(board.options), {"Todo": TODO_ID, "Define": DEFINE_ID})
        with self.assertRaises(TypeError):
            board.options["Todo"] = "changed"

    def test_resolved_board_asdict_contains_independent_plain_options(self):
        snapshot = asdict(BOARD)
        self.assertEqual(snapshot, {
            "project_id": PROJECT_ID, "field_id": FIELD_ID, "options": {"Todo": TODO_ID, "Define": DEFINE_ID},
        })
        self.assertIs(type(snapshot["options"]), dict)
        snapshot["options"]["Todo"] = "local edit"
        self.assertEqual(BOARD.options["Todo"], TODO_ID)

    def test_resolved_board_deepcopy_and_pickle_preserve_frozen_options(self):
        for method, recreate in [("deepcopy", deepcopy), ("pickle", lambda board: pickle.loads(pickle.dumps(board)))]:
            with self.subTest(method=method):
                restored = recreate(BOARD)
                self.assertIsInstance(restored, ResolvedBoard)
                self.assertEqual(restored, BOARD)
                self.assertEqual(restored.options["Todo"], TODO_ID)
                self.assertEqual(hash(restored), hash(BOARD))
                self.assertEqual(hash(restored.options), hash(BOARD.options))
                with self.assertRaises(TypeError):
                    restored.options["Todo"] = "local edit"

    def test_locate_paginates_and_reads_archived_item_by_exact_ids(self):
        other = {"id": "PVTI_other", "isArchived": False, "project": {"id": "PVT_other"}}
        wanted = {"id": ITEM_ID, "isArchived": True, "project": {"id": PROJECT_ID}}
        client, opener = self.client(
            issue_page([None, other], "items-cursor"),
            issue_page([wanted]),
            status_identity("Configured Status"),
            read_item_node(archived=True, option_id=DEFINE_ID),
        )
        self.assertEqual(
            client.locate_item(BOARD, CONTENT_ID), ItemState(ITEM_ID, CONTENT_ID, True, DEFINE_ID, STATUS_TIME, FIELD_VALUE_ID),
        )
        bodies = [json.loads(request.data) for request, _ in opener.calls]
        self.assertEqual([body["variables"] for body in bodies], [
            {"contentId": CONTENT_ID, "after": None},
            {"contentId": CONTENT_ID, "after": "items-cursor"},
            {"fieldId": FIELD_ID},
            {"itemId": ITEM_ID, "fieldName": "Configured Status"},
        ])
        self.assertTrue(all("... on Issue" in b["query"] and "projectItems(" in b["query"]
                            and "includeArchived: true" in b["query"] for b in bodies[:2]))
        self.assertIn("fieldValueByName(name: $fieldName)", bodies[3]["query"])

    def test_locate_returns_none_only_for_readable_memberships_without_target_project(self):
        other = {"id": "PVTI_other", "isArchived": False, "project": {"id": "PVT_other"}}
        for items in ([], [other]):
            with self.subTest(items=items):
                client, opener = self.client(issue_page(items))
                self.assertIsNone(client.locate_item(BOARD, CONTENT_ID))
                self.assertEqual(len(opener.calls), 1)
        for body, code in [
            ({"data": {"node": None}}, "not_found"),
            ({"data": {"node": {"__typename": "PullRequest"}}}, "invalid"),
            ({"data": {"node": {"__typename": "Issue", "id": "I_other"}}}, "invalid"),
            ({"data": {"node": {"__typename": "Issue", "id": CONTENT_ID, "projectItems": None}}}, "transport"),
            (issue_page([None]), "transport"),
        ]:
            with self.subTest(code=code):
                client, _ = self.client(body)
                self.check_error(code, True, client.locate_item, BOARD, CONTENT_ID)

    def test_locate_forbidden_and_not_found_are_scoped_to_target_paths(self):
        for kind, path, code in [
            ("FORBIDDEN", ["node"], "forbidden"),
            ("FORBIDDEN", ["node", "projectItems"], "forbidden"),
            ("FORBIDDEN", ["node", "projectItems", "nodes", 0, "project"], "transport"),
            ("FORBIDDEN", ["unrelated"], "transport"),
            ("UNAUTHORIZED", ["node"], "transport"),
            ("NOT_FOUND", ["node"], "not_found"),
            ("NOT_FOUND", ["node", "projectItems"], "not_found"),
            ("NOT_FOUND", ["node", "projectItems", "nodes", 0, "project"], "transport"),
            ("NOT_FOUND", ["unrelated"], "transport"),
        ]:
            for data in ({}, {"data": {"node": None}}):
                with self.subTest(kind=kind, path=path, data=data):
                    reply = {**data, "errors": [
                        {"type": kind, "path": path, "message": f"{FAKE_TOKEN} {RAW_DETAIL}"},
                    ]}
                    client, opener = self.client(reply)
                    self.check_error(code, True, client.locate_item, BOARD, CONTENT_ID)
                    self.assertEqual(len(opener.calls), 1)

    def test_locate_verifies_readable_item_despite_other_membership_errors(self):
        wanted = {"id": ITEM_ID, "isArchived": True, "project": {"id": PROJECT_ID}}
        errors = [
            {"type": kind, "path": ["node", "projectItems", "nodes", index, "project"], "message": RAW_DETAIL}
            for index, kind in enumerate(("FORBIDDEN", "NOT_FOUND"))
        ]
        for pages in (
            ({**issue_page([None, None, wanted]), "errors": errors},),
            ({**issue_page([None, None], "more"), "errors": errors}, issue_page([wanted])),
        ):
            with self.subTest(pages=len(pages)), self.assertNoLogs(level="DEBUG"):
                client, opener = self.client(
                    *pages, status_identity(), read_item_node(archived=True, option_id=DEFINE_ID),
                )
                self.assertEqual(
                    client.locate_item(BOARD, CONTENT_ID), ItemState(ITEM_ID, CONTENT_ID, True, DEFINE_ID, STATUS_TIME, FIELD_VALUE_ID),
                )
                self.assertEqual(len(opener.calls), len(pages) + 2)

    def test_locate_incomplete_membership_does_not_prove_absence_after_later_clean_page(self):
        partial = {**issue_page([None], "more"), "errors": [
            {"type": "NOT_FOUND", "path": ["node", "projectItems", "nodes", 0, "project"], "message": RAW_DETAIL},
        ]}
        client, opener = self.client(partial, issue_page([]))
        self.check_error("transport", True, client.locate_item, BOARD, CONTENT_ID)
        self.assertEqual(len(opener.calls), 2)

    def test_locate_partial_membership_error_does_not_override_target_error(self):
        response = {"data": {"node": None}, "errors": [
            {"type": "FORBIDDEN", "path": ["node", "projectItems", "nodes", 0, "project"], "message": RAW_DETAIL},
            {"type": "NOT_FOUND", "path": ["node"], "message": RAW_DETAIL},
        ]}
        client, _ = self.client(response)
        self.check_error("not_found", True, client.locate_item, BOARD, CONTENT_ID)

    def test_locate_page_cap_means_absence_not_proven(self):
        cap = github_projects._LOCATE_PAGE_CAP
        client, opener = self.client(*(issue_page([], f"cursor-{page}") for page in range(cap)))
        self.check_error("transport", True, client.locate_item, BOARD, CONTENT_ID)
        self.assertEqual(len(opener.calls), cap)
        self.assertEqual(json.loads(opener.calls[-1][0].data)["variables"]["after"], f"cursor-{cap - 2}")

    def test_locate_requires_exact_content_id_on_item_readback(self):
        wanted = {"id": ITEM_ID, "isArchived": False, "project": {"id": PROJECT_ID}}
        client, _ = self.client(issue_page([wanted]), status_identity(), read_item_node(content={"id": "I_other"}))
        self.check_error("invalid", True, client.locate_item, BOARD, CONTENT_ID)

    def test_repeated_or_missing_cursor_cannot_prove_absence(self):
        missing_cursor = issue_page([])
        missing_cursor["data"]["node"]["projectItems"]["pageInfo"]["hasNextPage"] = True
        for responses in [
            (issue_page([], "repeat"), issue_page([], "repeat")),
            (missing_cursor,),
        ]:
            with self.subTest(responses=responses):
                client, opener = self.client(*responses)
                self.check_error("transport", True, client.locate_item, BOARD, CONTENT_ID)
                self.assertEqual(len(opener.calls), len(responses))

    def test_read_item_without_prior_resolve_reports_unset_status(self):
        client, _ = self.client(status_identity(), read_item_node())
        self.assertEqual(client.read_item(BOARD, ITEM_ID), ItemState(ITEM_ID, CONTENT_ID, False, None, ITEM_TIME))

    def test_read_item_rejects_mismatched_or_unprovable_state(self):
        for body, code in [
            (read_item_node(id="wrong-item"), "invalid"),
            (read_item_node(project={"id": "wrong-project"}), "invalid"),
            (read_item_node(project={"id": PROJECT_ID, "field": None}), "not_found"),
            (read_item_node(project={"id": PROJECT_ID, "field": {"__typename": STATUS_TYPE, "id": "wrong"}}),
             "invalid"),
            (read_item_node(type="REDACTED", content=None), "forbidden"),
            (read_item_node(isArchived=1), "transport"),
            (read_item_node(fieldValueByName={"__typename": "ProjectV2ItemFieldTextValue"}), "invalid"),
            (read_item_node(fieldValueByName={"__typename": VALUE_TYPE, "optionId": TODO_ID,
                                             "updatedAt": STATUS_TIME, "field": {"id": "wrong"}}), "invalid"),
            (read_item_node(fieldValueByName={"__typename": VALUE_TYPE, "optionId": None,
                                             "updatedAt": STATUS_TIME, "field": {"id": FIELD_ID}}), "transport"),
        ]:
            with self.subTest(body=body):
                client, _ = self.client(status_identity(), body)
                self.check_error(code, True, client.read_item, BOARD, ITEM_ID)

    def test_duplicate_add_returns_same_github_item_id(self):
        client, opener = self.client(add_receipt(), add_receipt())
        self.assertEqual(client.add_item(BOARD, CONTENT_ID), ITEM_ID)
        self.assertEqual(client.add_item(BOARD, CONTENT_ID), ITEM_ID)
        self.assertEqual(len(opener.calls), 2)
        for request, _ in opener.calls:
            body = json.loads(request.data)
            self.assertIn("addProjectV2ItemById(input: $input) { item { id } }", body["query"])
            self.assertEqual(body["variables"], {"input": {"projectId": PROJECT_ID, "contentId": CONTENT_ID}})

    def test_set_status_has_only_the_selected_field_and_returns_no_readback(self):
        client, opener = self.client(set_receipt(), status_identity(), read_item_node(option_id="new-option"))
        self.assertIsNone(client.set_status(BOARD, ITEM_ID, TODO_ID))
        self.assertEqual(len(opener.calls), 1)
        sent = json.loads(opener.calls[0][0].data)
        self.assertIn("updateProjectV2ItemFieldValue(input: $input) { projectV2Item { id } }", sent["query"])
        self.assertEqual(sent["variables"], {"input": {
            "projectId": PROJECT_ID, "itemId": ITEM_ID, "fieldId": FIELD_ID,
            "value": {"singleSelectOptionId": TODO_ID},
        }})
        # Return the actual option, even if it was added since resolve_board.
        self.assertEqual(client.read_item(BOARD, ITEM_ID).option_id, "new-option")

    def test_http_200_mutation_errors_with_partial_or_unknown_effect_are_ambiguous(self):
        name = "updateProjectV2ItemFieldValue"
        forbidden = {"type": "FORBIDDEN", "message": f"{RAW_DETAIL} {FAKE_TOKEN}"}
        unknown = {"type": "INTERNAL", "message": f"{RAW_DETAIL} {FAKE_TOKEN}"}
        for response in [
            {**set_receipt(), "errors": [forbidden]},
            {"data": None, "errors": [dict(forbidden, path=[name, "projectV2Item", "id"])]},
            {"errors": [dict(forbidden, path=[name, "projectV2Item", "id"])]},
            {"data": None, "errors": [unknown]},
            {"data": {name: None}, "errors": [unknown]},
            {"data": None, "errors": [forbidden, unknown]},
            {"errors": [dict(unknown, path=[name])]},
            {"data": None, "errors": [{"type": "RATE_LIMITED", "path": [name], "message": RAW_DETAIL}]},
        ]:
            with self.subTest(response=response), self.assertNoLogs(level="DEBUG"):
                client, opener = self.client(response)
                self.check_error("ambiguous", False, client.set_status, BOARD, ITEM_ID, TODO_ID)
                self.assertEqual(len(opener.calls), 1)

    def test_http_200_explicit_prewrite_rejections_are_proven_not_written(self):
        name = "addProjectV2ItemById"
        for body, code in [
            ({"errors": [{"extensions": {"code": "undefinedField"}, "message": RAW_DETAIL}]}, "invalid"),
            ({"errors": [{"type": "VALIDATION_FAILED", "message": RAW_DETAIL}]}, "invalid"),
            ({"data": {name: None}, "errors": [{"type": "NOT_FOUND", "path": [name],
                                              "message": RAW_DETAIL}]}, "not_found"),
            ({"data": None, "errors": [{"type": "FORBIDDEN", "message": RAW_DETAIL}]}, "forbidden"),
        ]:
            with self.subTest(code=code):
                client, opener = self.client(body)
                self.check_error(code, True, client.add_item, BOARD, CONTENT_ID)
                self.assertEqual(len(opener.calls), 1)

    def test_missing_or_mismatched_mutation_receipt_is_ambiguous(self):
        for response in ({"data": {"updateProjectV2ItemFieldValue": None}}, set_receipt("wrong-item"), {}):
            with self.subTest(response=response):
                client, opener = self.client(response)
                self.check_error("ambiguous", False, client.set_status, BOARD, ITEM_ID, TODO_ID)
                self.assertEqual(len(opener.calls), 1)

    def test_unknown_pathless_errors_without_data_do_not_prove_rejection(self):
        for errors in (
            [{"message": f"{FAKE_TOKEN} {RAW_DETAIL}"}, {"message": "another request error"}],
            [{"type": "FORBIDDEN", "message": RAW_DETAIL}, {"type": "UNRECOGNIZED", "message": RAW_DETAIL}],
        ):
            with self.subTest(errors=errors):
                body = {"errors": errors}
                read, reader = self.client(body)
                write, writer = self.client(body)
                self.check_error("transport", True, read.resolve_board, USER_REF)
                self.check_error("ambiguous", False, write.add_item, BOARD, CONTENT_ID)
                self.assertEqual(len(reader.calls), 1)
                self.assertEqual(len(writer.calls), 1)

    def test_timeout_message_after_applied_status_is_ambiguous_even_on_last_rate_point(self):
        applied = []

        def apply_then_timeout(request, *, timeout):
            update = json.loads(request.data)["variables"]["input"]
            applied.append(update["value"]["singleSelectOptionId"])
            return FakeResponse({
                "errors": [{"message": "Something went wrong while executing your query. "
                                       "This may be the result of a timeout."}],
            }, headers={"X-RateLimit-Remaining": "0"})

        client = GitHubProjects(FAKE_TOKEN, opener=apply_then_timeout)
        self.check_error("ambiguous", False, client.set_status, BOARD, ITEM_ID, TODO_ID)
        self.assertEqual(applied, [TODO_ID])

    def test_known_errors_without_data_choose_the_most_specific_proven_rejection(self):
        for kinds, code in [
            (["FORBIDDEN"], "forbidden"),
            (["VALIDATION_FAILED"], "invalid"),
            (["VALIDATION_FAILED", "NOT_FOUND"], "not_found"),
            (["VALIDATION_FAILED", "NOT_FOUND", "FORBIDDEN"], "forbidden"),
        ]:
            with self.subTest(kinds=kinds):
                body = {"errors": [{"type": kind, "message": RAW_DETAIL} for kind in kinds]}
                read, _ = self.client(body)
                write, _ = self.client(body)
                self.check_error(code, True, read.resolve_board, USER_REF)
                self.check_error(code, True, write.add_item, BOARD, CONTENT_ID)

    def test_insufficient_scopes_is_a_proven_permission_failure(self):
        for error_type in ({"type": "INSUFFICIENT_SCOPES"}, {"extensions": {"code": "INSUFFICIENT_SCOPES"}}):
            with self.subTest(error_type=error_type):
                body = {"errors": [{"message": RAW_DETAIL, **error_type}]}
                read, _ = self.client(body)
                write, _ = self.client(body)
                lookup, _ = self.client(body)
                self.check_error("forbidden", True, read.resolve_board, USER_REF)
                self.check_error("forbidden", True, write.add_item, BOARD, CONTENT_ID)
                self.check_error("forbidden", True, lookup.locate_item, BOARD, CONTENT_ID)

    def test_explicit_validation_codes_are_invalid_even_with_data_null(self):
        for kind in ("argumentNotAccepted", "missingRequiredArguments", "undefinedType", "fragmentSpreadImpossible"):
            with self.subTest(kind=kind):
                body = {"data": None, "errors": [{"extensions": {"code": kind}, "message": RAW_DETAIL}]}
                read, _ = self.client(body)
                write, _ = self.client(body)
                self.check_error("invalid", True, read.resolve_board, USER_REF)
                self.check_error("invalid", True, write.add_item, BOARD, CONTENT_ID)

    def test_rate_limit_uses_retry_after_and_primary_reset_times(self):
        epoch = 1_700_000_000
        for headers, delay in (
            ({"Retry-After": "130"}, 130),
            ({"Retry-After": "Tue, 14 Nov 2023 22:15:00 GMT"}, 100),
            ({"Retry-After": "13", "X-RateLimit-Remaining": "0", "X-RateLimit-Reset": str(epoch + 200)}, 200),
            ({"Retry-After": "invalid", "X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "invalid"}, None),
        ):
            with self.subTest(headers=headers), patch.object(github_projects.time, "time", return_value=epoch):
                body = io.BytesIO(b"")
                client, _ = self.client(HTTPError("https://api.github.com/graphql", 429, "limited", headers, body))
                with self.assertRaises(ProjectsError) as raised:
                    client.add_item(BOARD, CONTENT_ID)
                self.assertEqual(raised.exception.retry_after_s, delay)
                self.assertTrue(raised.exception.proven_not_written)

    def test_http_statuses_are_classified_without_using_raw_body_or_reason(self):
        for status, headers, code, proven in [
            (401, {}, "forbidden", True),
            (403, {}, "rate_limited", True),
            (403, {"X-RateLimit-Remaining": "0"}, "rate_limited", True),
            (403, {"Retry-After": "5"}, "rate_limited", True),
            (404, {}, "not_found", True),
            (422, {}, "invalid", True),
            (429, {}, "rate_limited", True),
            (503, {}, "ambiguous", False),
        ]:
            with self.subTest(status=status, headers=headers), self.assertNoLogs(level="DEBUG"):
                body = io.BytesIO(f"{FAKE_TOKEN} {RAW_DETAIL}".encode())
                client, opener = self.client(HTTPError("https://api.github.com/graphql", status,
                                                       f"{FAKE_TOKEN} {RAW_DETAIL}", headers, body))
                self.check_error(code, proven, client.add_item, BOARD, CONTENT_ID)
                self.assertEqual(len(opener.calls), 1)
                self.assertTrue(body.closed)

    def test_graphql_rate_limit_proof_without_data_depends_on_type_and_header(self):
        untyped = {"message": RAW_DETAIL}
        for errors, headers, write_code, proven in [
            ([untyped], {"x-ratelimit-remaining": "0"}, "ambiguous", False),
            ([untyped], {"retry-after": "5"}, "rate_limited", True),
            ([{"type": "RATE_LIMITED", "message": RAW_DETAIL}, untyped], {}, "rate_limited", True),
        ]:
            with self.subTest(errors=errors, headers=headers):
                body = {"errors": errors}
                read, _ = self.client(FakeResponse(body, headers=headers))
                write, _ = self.client(FakeResponse(body, headers=headers))
                self.check_error("rate_limited", True, read.resolve_board, USER_REF)
                self.check_error(write_code, proven, write.add_item, BOARD, CONTENT_ID)

    def test_timeout_and_connection_error_are_safe_and_never_retried(self):
        client, opener = self.client(TimeoutError(f"{FAKE_TOKEN} {RAW_DETAIL}"), timeout=2.5)
        self.check_error("ambiguous", False, client.add_item, BOARD, CONTENT_ID)
        self.assertEqual([timeout for _, timeout in opener.calls], [2.5])
        client, opener = self.client(URLError(f"{FAKE_TOKEN} {RAW_DETAIL}"))
        self.check_error("transport", True, client.resolve_board, USER_REF)
        self.assertEqual(len(opener.calls), 1)

    def test_response_byte_cap_including_valid_but_oversized_json(self):
        cap = 1024 * 1024
        read = json.dumps(board_page("user", connection([status_field()]))).encode()
        write = json.dumps(add_receipt()).encode()
        for content, code, proven in [(read, "transport", True), (write, "ambiguous", False)]:
            with self.subTest(code=code):
                response = FakeResponse(content + b" " * (cap + 1 - len(content)))
                client, opener = self.client(response)
                if proven:
                    self.check_error(code, proven, client.resolve_board, USER_REF)
                else:
                    self.check_error(code, proven, client.add_item, BOARD, CONTENT_ID)
                self.assertEqual(response.read_sizes, [cap + 1])
                self.assertEqual(len(opener.calls), 1)

    def test_invalid_json_is_redacted(self):
        with self.assertNoLogs(level="DEBUG"):
            client, _ = self.client(f"{FAKE_TOKEN} {RAW_DETAIL}".encode())
            self.check_error("ambiguous", False, client.add_item, BOARD, CONTENT_ID)

    def test_default_opener_does_not_follow_https_redirect(self):
        def redirect(handler, request):
            self.assertEqual(request.full_url, "https://api.github.com/graphql")
            headers = Message()
            headers["Location"] = "https://elsewhere.invalid/graphql"
            response = addinfourl(io.BytesIO(), headers, request.full_url, 302)
            response.msg = "Found"
            return response

        with patch("urllib.request.getproxies", return_value={}), patch.object(
            HTTPSHandler, "https_open", autospec=True, side_effect=redirect,
        ) as https_open:
            client = GitHubProjects(FAKE_TOKEN)
            self.check_error("ambiguous", False, client.add_item, BOARD, CONTENT_ID)
            self.assertEqual(https_open.call_count, 1)

    def test_invalid_target_does_not_send_request(self):
        client, opener = self.client()
        invalid_ref = BoardRef("user", "SotaThao", True, "Status", "Todo", "Define")
        self.check_error("invalid", True, client.resolve_board, invalid_ref)
        self.check_error("invalid", True, client.add_item, BOARD, " ")
        self.check_error("invalid", True, client.set_status, BOARD, ITEM_ID, "unknown-option")
        self.assertEqual(opener.calls, [])

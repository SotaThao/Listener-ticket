"""GitHub Projects v2 transport. Reservation, write guards and readback belong to the caller."""

import json
import math
import time
from collections.abc import Mapping
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from http.client import HTTPException
from types import MappingProxyType
from typing import Literal
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener

from .github_issues import _NoRedirect

_RESPONSE_CAP = 1024 * 1024
_LOCATE_PAGE_CAP = 10
_BOARD_PAGE_CAP = 10

_BOARD_QUERY = """
query ResolveBoard($owner: String!, $number: Int!, $after: String) {
  OWNER(login: $owner) {
    projectV2(number: $number) {
      id
      fields(first: 100, after: $after) {
        nodes {
          __typename
          ... on ProjectV2FieldCommon { id name }
          ... on ProjectV2SingleSelectField { options { id name } }
        }
        pageInfo { hasNextPage endCursor }
      }
    }
  }
}
"""
_LOCATE_QUERY = """
query LocateItem($contentId: ID!, $after: String) {
  node(id: $contentId) {
    __typename
    ... on Issue {
      id
      projectItems(first: 100, after: $after, includeArchived: true) {
        nodes { id isArchived project { id } }
        pageInfo { hasNextPage endCursor }
      }
    }
  }
}
"""
_STATUS_FIELD_QUERY = """
query StatusField($fieldId: ID!) {
  node(id: $fieldId) {
    __typename
    ... on ProjectV2SingleSelectField { id name project { id } }
  }
}
"""
_READ_ITEM_QUERY = """
query ReadItem($itemId: ID!, $fieldName: String!) {
  node(id: $itemId) {
    __typename
    ... on ProjectV2Item {
      id
      type
      isArchived
      updatedAt
      content { ... on Node { id } }
      project {
        id
        field(name: $fieldName) {
          __typename
          ... on ProjectV2FieldCommon { id }
        }
      }
      fieldValueByName(name: $fieldName) {
        __typename
        ... on ProjectV2ItemFieldSingleSelectValue {
          id
          optionId
          updatedAt
          field { ... on ProjectV2FieldCommon { id } }
        }
      }
    }
  }
}
"""
_ADD_QUERY = """
mutation AddItem($input: AddProjectV2ItemByIdInput!) {
  addProjectV2ItemById(input: $input) { item { id } }
}
"""
_SET_QUERY = """
mutation SetStatus($input: UpdateProjectV2ItemFieldValueInput!) {
  updateProjectV2ItemFieldValue(input: $input) { projectV2Item { id } }
}
"""

_ErrorCode = Literal["forbidden", "not_found", "invalid", "rate_limited", "transport", "ambiguous"]
_ERROR_TYPES = {
    "FORBIDDEN": "forbidden",
    "UNAUTHORIZED": "forbidden",
    "INSUFFICIENT_SCOPES": "forbidden",
    "NOT_FOUND": "not_found",
    "VALIDATION_FAILED": "invalid",
    "GRAPHQL_VALIDATION_FAILED": "invalid",
    "GRAPHQL_PARSE_FAILED": "invalid",
    "UNDEFINEDFIELD": "invalid",
    "VARIABLEMISMATCH": "invalid",
    "ARGUMENTNOTACCEPTED": "invalid",
    "MISSINGREQUIREDARGUMENTS": "invalid",
    "UNDEFINEDTYPE": "invalid",
    "FRAGMENTSPREADIMPOSSIBLE": "invalid",
    "RATE_LIMITED": "rate_limited",
    "RATELIMITED": "rate_limited",
}
_REJECTION_CODES = ("forbidden", "not_found", "invalid")
_ISSUE_TARGET_PATHS = (["node"], ["node", "id"], ["node", "projectItems"])


@dataclass(frozen=True)
class BoardRef:
    owner_type: Literal["user", "organization"]
    owner: str
    number: int
    field: str
    todo: str
    define: str


class _BoardOptions(Mapping[str, str]):
    """Hashable snapshot with normal mapping lookup and equality."""

    __slots__ = ("_entries",)

    def __new__(cls, entries):
        self = super().__new__(cls)
        object.__setattr__(self, "_entries", MappingProxyType(dict(entries)))
        return self

    def __setattr__(self, name, value):
        raise AttributeError("Board options are immutable")

    def __delattr__(self, name):
        raise AttributeError("Board options are immutable")

    def __getitem__(self, key: str) -> str:
        return self._entries[key]

    def __iter__(self):
        return iter(self._entries)

    def __len__(self) -> int:
        return len(self._entries)

    def __hash__(self) -> int:
        return hash(frozenset(self._entries.items()))

    def __deepcopy__(self, memo):
        # dataclasses.asdict deep-copies non-dataclass, non-container leaves.
        return dict(self._entries)


@dataclass(frozen=True)
class ResolvedBoard:
    project_id: str
    field_id: str
    options: Mapping[str, str]

    def __post_init__(self):
        object.__setattr__(self, "options", _BoardOptions(self.options))

    def __reduce__(self):
        # Pickle and deepcopy rebuild through __post_init__, not the proxy.
        return type(self), (self.project_id, self.field_id, dict(self.options))


@dataclass(frozen=True)
class ItemState:
    item_id: str
    content_id: str
    archived: bool
    option_id: str | None
    updated_at: str
    field_value_id: str | None = None


class ProjectsError(RuntimeError):
    """A safe error code and whether the operation is known not to have written."""

    def __init__(self, code: _ErrorCode, proven_not_written: bool, *, retry_after_s: int | None = None):
        self.code = code
        self.proven_not_written = proven_not_written
        self.retry_after_s = retry_after_s
        super().__init__(f"GitHub Projects: {code}")


def _protocol_error(mutation=None):
    return ProjectsError("ambiguous", False) if mutation else ProjectsError("transport", True)


def _has_text(value):
    return isinstance(value, str) and bool(value.strip())


def _object(value, mutation=None):
    if not isinstance(value, dict):
        raise _protocol_error(mutation)
    return value


def _text(value, mutation=None):
    if not _has_text(value):
        raise _protocol_error(mutation)
    return value


def _target(data, key):
    if key not in data:
        raise _protocol_error()
    if data[key] is None:
        # A private target can be masked as not found. Only explicit permission
        # errors or redaction provide evidence to classify it as forbidden.
        raise ProjectsError("not_found", True)
    return _object(data[key])


def _page(connection, seen):
    connection = _object(connection)
    nodes = connection.get("nodes")
    info = _object(connection.get("pageInfo"))
    more = info.get("hasNextPage")
    if not isinstance(nodes, list) or type(more) is not bool:
        raise _protocol_error()
    if not more:
        return nodes, None
    cursor = _text(info.get("endCursor"))
    if cursor in seen:
        raise _protocol_error()
    seen.add(cursor)
    return nodes, cursor


def _limited(headers, mutation):
    return headers is not None and (
        headers.get("Retry-After") is not None
        or (not mutation and headers.get("X-RateLimit-Remaining") == "0")
    )


def _rate_limit(headers):
    delays = []
    now = time.time()
    if headers is not None:
        retry_after = headers.get("Retry-After")
        if isinstance(retry_after, str):
            try:
                if retry_after.isascii() and retry_after.isdecimal():
                    delays.append(int(retry_after))
                else:
                    retry_at = parsedate_to_datetime(retry_after)
                    if retry_at.utcoffset() is not None:
                        delays.append(math.ceil(retry_at.timestamp() - now))
            except (ValueError, TypeError, OverflowError, OSError):
                pass
        if headers.get("X-RateLimit-Remaining") == "0":
            try:
                delays.append(math.ceil(int(headers.get("X-RateLimit-Reset")) - now))
            except (ValueError, TypeError, OverflowError):
                pass
    delay = max(delays, default=0)
    return ProjectsError("rate_limited", True, retry_after_s=delay if delay > 0 else None)


def _http_failure(status, mutation, headers=None):
    # GitHub's GraphQL endpoint can return a headerless 403 for secondary
    # rate limits. GraphQL field permissions are reported in the error payload.
    if status in (403, 429):
        return _rate_limit(headers)
    if status == 401:
        return ProjectsError("forbidden", True)
    if status == 404:
        return ProjectsError("not_found", True)
    if status in (400, 422):
        return ProjectsError("invalid", True)
    return _protocol_error(mutation)


def _error_type(error):
    extensions = error.get("extensions")
    for kind in (error.get("type"), extensions.get("code") if isinstance(extensions, dict) else None):
        if isinstance(kind, str) and kind.upper() in _ERROR_TYPES:
            return kind.upper()
    return None


def _error_code(error, *, issue_lookup):
    kind = _error_type(error)
    code = _ERROR_TYPES.get(kind)
    if issue_lookup and code in ("forbidden", "not_found"):
        path = error.get("path")
        if kind == "INSUFFICIENT_SCOPES" and path is None:
            return code  # Request-wide scope failure, not a denied membership.
        if kind not in ("FORBIDDEN", "NOT_FOUND", "INSUFFICIENT_SCOPES") or path not in _ISSUE_TARGET_PATHS:
            return None
    return code


def _membership_error(error):
    path = error.get("path") if isinstance(error, dict) else None
    return (isinstance(path, list) and len(path) >= 4 and path[:3] == ["node", "projectItems", "nodes"]
            and type(path[3]) is int and path[3] >= 0)


def _graphql_failure(payload, errors, headers, mutation, *, issue_lookup=False):
    if not isinstance(errors, list) or not errors or not all(isinstance(error, dict) for error in errors):
        return _protocol_error(mutation)
    codes = [_error_code(error, issue_lookup=issue_lookup) for error in errors]
    limited = "rate_limited" in codes or _limited(headers, mutation)
    rejection = next((code for code in _REJECTION_CODES if code in codes), None)
    at_root = not mutation or all(error.get("path") in (None, [mutation]) for error in errors)
    proven = rejection is not None and at_root and all(code in _REJECTION_CODES for code in codes)
    if "data" not in payload and at_root:
        # GitHub can omit data and path even after execution. In particular, a
        # zero remaining budget can mean a mutation used the last point.
        if limited:
            return _rate_limit(headers)
        if proven:
            return ProjectsError(rejection, True)
        return _protocol_error(mutation)
    if mutation:
        # Errors resolving the returned item can occur after a successful write.
        # Never treat a partial receipt or a nested error as a pre-write rejection.
        if proven and payload.get("data") in (None, {mutation: None}):
            return ProjectsError(rejection, True)
        return _protocol_error(mutation)
    if rejection == "forbidden":
        return ProjectsError("forbidden", True)
    if limited:
        return _rate_limit(headers)
    if rejection is not None:
        return ProjectsError(rejection, True)
    return _protocol_error()


def _validate_board(rb):
    if not isinstance(rb, ResolvedBoard) or not _has_text(rb.project_id) or not _has_text(rb.field_id):
        raise ProjectsError("invalid", True)


class GitHubProjects:
    def __init__(self, token, *, opener=None, timeout=15):
        if not _has_text(token) or any(ord(ch) < 32 or ord(ch) == 127 for ch in token):
            raise ProjectsError("invalid", True)
        if type(timeout) not in (int, float) or not 0 < timeout < float("inf"):
            raise ProjectsError("invalid", True)
        self._token = token
        self._opener = build_opener(_NoRedirect()).open if opener is None else opener
        self._timeout = timeout

    def _request(self, query, variables, *, mutation=None, issue_lookup=False):
        """Return GraphQL data and whether issue membership errors made it partial."""
        try:
            request = Request(
                "https://api.github.com/graphql",
                data=json.dumps({"query": query, "variables": variables}).encode("utf-8"),
                method="POST",
                headers={"Authorization": f"Bearer {self._token}",
                         "Accept": "application/vnd.github+json",
                         "Content-Type": "application/json"},
            )
            with self._opener(request, timeout=self._timeout) as response:
                headers = getattr(response, "headers", None)
                status = getattr(response, "status", 200)
                if status != 200:
                    raise _http_failure(status, mutation, headers)
                raw = response.read(_RESPONSE_CAP + 1)
                if len(raw) > _RESPONSE_CAP:
                    raise _protocol_error(mutation)
                payload = _object(json.loads(raw), mutation)
        except HTTPError as error:
            failure = _http_failure(error.code, mutation, error.headers)
            error.close()
            raise failure from None
        except (URLError, OSError, HTTPException, ValueError, TypeError, RecursionError):
            raise _protocol_error(mutation) from None
        errors = payload.get("errors", [])
        partial = (issue_lookup and isinstance(payload.get("data"), dict)
                   and isinstance(errors, list) and bool(errors) and all(_membership_error(e) for e in errors))
        if errors != [] and not partial:
            raise _graphql_failure(payload, errors, headers, mutation, issue_lookup=issue_lookup)
        return _object(payload.get("data"), mutation), partial

    def resolve_board(self, ref: BoardRef) -> ResolvedBoard:
        if (not isinstance(ref, BoardRef) or ref.owner_type not in ("user", "organization")
                or type(ref.number) is not int or not 0 < ref.number < 2**31
                or not all(_has_text(v) for v in (ref.owner, ref.field, ref.todo, ref.define))
                or ref.todo == ref.define):
            raise ProjectsError("invalid", True)

        query = _BOARD_QUERY.replace("OWNER", ref.owner_type)
        after, seen = None, set()
        project_id, status_field = None, None
        for _ in range(_BOARD_PAGE_CAP):
            data, _ = self._request(query, {"owner": ref.owner, "number": ref.number, "after": after})
            project = _target(_target(data, ref.owner_type), "projectV2")
            page_id = _text(project.get("id"))
            if project_id is not None and project_id != page_id:
                raise ProjectsError("invalid", True)
            project_id = page_id
            fields, after = _page(project.get("fields"), seen)
            for field in fields:
                field = _object(field)
                if _text(field.get("name")) == ref.field:
                    if status_field is not None or field.get("__typename") != "ProjectV2SingleSelectField":
                        raise ProjectsError("invalid", True)
                    status_field = field
            if after is None:
                break
        else:
            raise _protocol_error()

        if status_field is None:
            raise ProjectsError("invalid", True)
        options = status_field.get("options")  # A list, not a cursor connection.
        if not isinstance(options, list):
            raise _protocol_error()
        by_name, option_ids = {}, set()
        for option in options:
            option = _object(option)
            name, option_id = _text(option.get("name")), _text(option.get("id"))
            if name in by_name or option_id in option_ids:
                raise ProjectsError("invalid", True)
            by_name[name] = option_id
            option_ids.add(option_id)
        if ref.todo not in by_name or ref.define not in by_name:
            raise ProjectsError("invalid", True)
        return ResolvedBoard(project_id, _text(status_field.get("id")), by_name)

    def locate_item(self, rb: ResolvedBoard, content_id: str) -> ItemState | None:
        """Return absence only after exhausting a readable issue membership list."""
        _validate_board(rb)
        if not _has_text(content_id):
            raise ProjectsError("invalid", True)
        after, seen = None, set()
        incomplete = False
        for _ in range(_LOCATE_PAGE_CAP):
            data, partial = self._request(_LOCATE_QUERY, {"contentId": content_id, "after": after}, issue_lookup=True)
            # A membership error can bubble up to node:null. It is not proof
            # that the issue is missing. A readable item can still be verified.
            issue = _object(data.get("node")) if partial else _target(data, "node")
            incomplete = incomplete or partial
            if issue.get("__typename") != "Issue" or issue.get("id") != content_id:
                raise ProjectsError("invalid", True)
            items, after = _page(issue.get("projectItems"), seen)
            for item in items:
                project = item.get("project") if isinstance(item, dict) else None
                project_id = project.get("id") if isinstance(project, dict) else None
                if not _has_text(project_id):
                    incomplete = True
                    continue
                if project_id == rb.project_id:
                    state = self.read_item(rb, _text(item.get("id")))
                    if state.content_id != content_id:
                        raise ProjectsError("invalid", True)
                    return state
            if after is None:
                if incomplete:
                    raise _protocol_error()
                return None
        # More memberships remain. A bounded scan cannot prove absence.
        raise _protocol_error()

    def _mutation_item_id(self, query, variables, mutation, field):
        data, _ = self._request(query, variables, mutation=mutation)
        receipt = _object(data.get(mutation), mutation)
        item = _object(receipt.get(field), mutation)
        return _text(item.get("id"), mutation)

    def add_item(self, rb: ResolvedBoard, content_id: str) -> str:
        """GitHub returns the existing item ID for a duplicate add."""
        _validate_board(rb)
        if not _has_text(content_id):
            raise ProjectsError("invalid", True)
        return self._mutation_item_id(
            _ADD_QUERY, {"input": {"projectId": rb.project_id, "contentId": content_id}},
            "addProjectV2ItemById", "item",
        )

    def set_status(self, rb: ResolvedBoard, item_id: str, option_id: str) -> None:
        """Send a single non-CAS mutation. The caller owns the O7 snapshots."""
        _validate_board(rb)
        if not _has_text(item_id) or not _has_text(option_id) or option_id not in rb.options.values():
            raise ProjectsError("invalid", True)
        actual = self._mutation_item_id(
            _SET_QUERY, {"input": {"projectId": rb.project_id, "itemId": item_id,
                                   "fieldId": rb.field_id, "value": {"singleSelectOptionId": option_id}}},
            "updateProjectV2ItemFieldValue", "projectV2Item",
        )
        if actual != item_id:
            raise _protocol_error("updateProjectV2ItemFieldValue")

    def read_item(self, rb: ResolvedBoard, item_id: str) -> ItemState:
        _validate_board(rb)
        if not _has_text(item_id):
            raise ProjectsError("invalid", True)
        # Resolve the name from the pinned ID, including for boards restored from
        # a receipt. Confirm it still points to that same field in the item query.
        field_data, _ = self._request(_STATUS_FIELD_QUERY, {"fieldId": rb.field_id})
        field = _target(field_data, "node")
        if (field.get("__typename") != "ProjectV2SingleSelectField" or field.get("id") != rb.field_id
                or _object(field.get("project")).get("id") != rb.project_id):
            raise ProjectsError("invalid", True)
        name = _text(field.get("name"))
        data, _ = self._request(_READ_ITEM_QUERY, {"itemId": item_id, "fieldName": name})
        item = _target(data, "node")
        if item.get("__typename") != "ProjectV2Item" or item.get("id") != item_id:
            raise ProjectsError("invalid", True)
        if item.get("type") == "REDACTED":
            raise ProjectsError("forbidden", True)
        project = _object(item.get("project"))
        if project.get("id") != rb.project_id:
            raise ProjectsError("invalid", True)
        field = _target(project, "field")
        if field.get("__typename") != "ProjectV2SingleSelectField" or field.get("id") != rb.field_id:
            raise ProjectsError("invalid", True)

        content_id = _text(_object(item.get("content")).get("id"))
        archived = item.get("isArchived")
        if type(archived) is not bool or "fieldValueByName" not in item:
            raise _protocol_error()
        value = item["fieldValueByName"]
        if value is None:
            return ItemState(item_id, content_id, archived, None, _text(item.get("updatedAt")))
        value = _object(value)
        if (value.get("__typename") != "ProjectV2ItemFieldSingleSelectValue"
                or _object(value.get("field")).get("id") != rb.field_id):
            raise ProjectsError("invalid", True)
        # Use the field value's timestamp for a set option. An unreadable
        # optionId on a present value is not proof that Status is unset.
        return ItemState(item_id, content_id, archived, _text(value.get("optionId")),
                         _text(value.get("updatedAt")), _text(value.get("id")))

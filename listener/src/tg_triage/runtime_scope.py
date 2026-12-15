"""Narrow verified Webapp candidates for QA. No navigation or runtime grants."""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass

from .code_redact import PathMatcher, _valid_path, contains_secret, is_denied
from .code_tools import ALLOWED_REFS, GITHUB_REPOS

_ACTORS = frozenset({"merchant", "staff", "customer", "public"})
_ID = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_LITERAL = re.compile(r"@?[A-Za-z0-9_~-][A-Za-z0-9_.~-]*")
_PARAM = re.compile(r"@?:[A-Za-z][A-Za-z0-9_]*\??")
_QUERY = re.compile(r"(?:tab|section)=[A-Za-z0-9_-]+")


@dataclass(frozen=True, slots=True)
class ScopeResult:
    module_id: str | None
    reason: str
    candidates: tuple[str, ...] = ()


def _parts(value, *, template=False):
    # A root-relative screen identifier, never a URL to open.
    if type(value) is not str or not value.startswith("/") or len(value) > 1024:
        raise ValueError
    path, sep, query = value.rpartition("?")
    if not sep or "=" not in query:  # A trailing '?' can mark a catalog parameter.
        path, query = value, ""
    elif not _QUERY.fullmatch(query):
        raise ValueError
    parts = () if path == "/" else tuple(path[1:].split("/"))
    optional = False
    for part in parts:
        if template and _PARAM.fullmatch(part):
            if part.endswith("?"):
                optional = True
                continue
        elif not _LITERAL.fullmatch(part):
            raise ValueError
        if optional:  # Only a suffix of parameters may be omitted.
            raise ValueError
    return parts, query


def _rank(pattern, target):
    segments, query = pattern
    actual, actual_query = target
    if query != actual_query or len(actual) > len(segments):
        return None
    if any(not part.endswith("?") for part in segments[len(actual):]):
        return None
    literals = 0
    for part, value in zip(segments, actual):
        if ":" in part:
            if part.startswith("@") != value.startswith("@"):
                return None
        elif part == value:
            literals += 1
        else:
            return None
    return literals, -len(segments)


def _subset(values, known):
    return (type(values) in (list, tuple, set, frozenset) and len(values) <= len(known)
            and all(type(item) is str and item in known for item in values)
            and len(set(values)) == len(values))


def customer_screen(parts):
    """Reserved Webapp paths take precedence over /rewards/:businessId."""
    if len(parts) >= 2 and parts[0].lower() == "rewards":
        name = parts[1].lower()
        if name in ("apps", "messages", "community"):
            return name
    return None


def _matches_active_role(key, pattern, target, actor):
    """Narrow catalog hints to the active role required by Webapp's parent routes."""
    parts, query = target
    root = parts[0].lower() if parts else ""
    screen = customer_screen(parts)
    if screen:
        # Even an older catalog must not claim a reserved name as a business.
        return (actor == "customer" and parts[:2] == ("rewards", screen)
                and _parts(pattern, template=True)[0][:2] == parts[:2])
    if root == "dashboard":
        return actor == "merchant"
    if root != "staff":
        return True
    # AppRouter mounts this public InviteRoute outside the staff dashboard.
    if len(parts) >= 2 and parts[1].lower() == "invite":
        return (key == "staff-registration-invite" and pattern == "/staff/invite/:token"
                and parts[:2] == ("staff", "invite") and len(parts) == 3 and not query
                and actor in ("public", "staff"))
    return actor == "staff"


def valid_embedding(actor, pattern):
    """Require an exact host pattern, including any selector. Never use a wildcard."""
    if actor not in _ACTORS or "*" in pattern:
        return False
    try:
        target = _parts(pattern, template=True)
    except ValueError:
        return False
    return _matches_active_role("", pattern, target, actor)


def _lookup(modules, target, actor, embedded):
    if type(modules) is not list or not modules:
        raise ValueError
    known, hits = set(), []
    needs_action = False
    for row in modules:
        if type(row) is not dict:
            raise ValueError
        key, actors, routes = row.get("id"), row.get("actors"), row.get("routes")
        if type(key) is not str or not _ID.fullmatch(key) or key in known:
            raise ValueError
        if type(actors) is not list or not actors or not _subset(actors, _ACTORS | {"admin"}):
            raise ValueError
        if type(routes) is not list or not routes:
            raise ValueError
        known.add(key)
        seen = set()
        for pattern in routes:
            if type(pattern) is not str or pattern in seen:
                raise ValueError
            seen.add(pattern)
            if pattern in ("/dashboard/*", "/staff/*"):
                continue
            parsed = _parts(pattern, template=True)
            if parsed[1] and not target[1] and _rank((parsed[0], ""), target) is not None:
                needs_action = True
            rank = _rank(parsed, target)
            if rank is not None:
                hits.append((rank, key, actors, pattern))
    # Resolve static routes globally, before role or candidate filtering.
    best = max((hit[0] for hit in hits), default=None)
    matches = [(key, pattern) for rank, key, roles, pattern in hits if rank == best and actor in roles]
    # A guard may reject a match, never supply missing action evidence for a tie.
    needs_action |= len({key for key, _ in matches}) > 1
    eligible, extra = set(), {}
    for key, pattern in matches:
        if not _matches_active_role(key, pattern, target, actor):
            continue
        eligible.add(key)
        if embedded and (actor, key, pattern) in embedded:
            group = embedded[actor, key, pattern]
            if extra or not group or not group.keys() <= known:
                raise ValueError
            for child, (path, caller) in group.items():
                extra[child] = (path, caller, key)
    if eligible.intersection(extra):
        raise ValueError
    return known, eligible.union(extra), needs_action or bool(extra), extra


def select_scope(modules, *, candidate_ids, actor, route, action_ids=(), embedded=None,
                 cited_paths=()) -> ScopeResult:
    """Only pass trusted catalog rows and IDs from independent source/action evidence."""
    if type(actor) is not str or actor not in _ACTORS:
        return ScopeResult(None, "invalid_actor")
    try:
        target = _parts(route)
    except ValueError:
        return ScopeResult(None, "invalid_route")
    try:
        known, eligible, needs_action, extra = _lookup(modules, target, actor, embedded)
    except ValueError:
        return ScopeResult(None, "invalid_catalog")
    if not _subset(candidate_ids, known) or not candidate_ids:
        return ScopeResult(None, "invalid_candidates")
    if not _subset(action_ids, known):
        return ScopeResult(None, "invalid_actions")
    candidates = tuple(sorted(eligible.intersection(candidate_ids)))
    if not candidates:
        return ScopeResult(None, "no_match")
    if action_ids:
        if len(action_ids) != 1 or not set(action_ids).issubset(candidates):
            return ScopeResult(None, "action_conflict", candidates)
        candidates = tuple(action_ids)
    elif needs_action:
        return ScopeResult(None, "ambiguous", candidates)
    if candidates[0] in extra:
        source, caller, host = extra[candidates[0]]
        if (type(cited_paths) not in (list, tuple, set, frozenset) or source not in cited_paths
                or (caller is not None and (host not in candidate_ids or caller not in cited_paths))):
            return ScopeResult(None, "unverified_source")
    return ScopeResult(candidates[0], "selected", candidates)


def resolve_terminal_scope(catalog, run, *, expected_pins, actor, route, action_ids=()) -> ScopeResult:
    """Select a QA scenario from an accepted GĐ1 run. No access decision.

    expected_pins is independent, from the host's current successful source sync.
    This stricter step needs a reviewed full-SHA catalog. Legacy short SHAs remain
    valid hints for GĐ1 searches only.
    """
    reject = ScopeResult(None, "unverified_source")
    result = getattr(run, "result", None)
    pins = getattr(run, "pins", None)
    commits = getattr(catalog, "commits", None)
    digest = getattr(catalog, "sha256", None)
    if not all(isinstance(v, Mapping) for v in (result, pins, expected_pins, commits)):
        return reject
    if (getattr(run, "outcome", None) != "ok" or result.get("platform") != "webapp"
            or type(digest) is not str or not re.fullmatch("[0-9a-f]{64}", digest)
            or getattr(run, "catalog_sha", None) != digest):
        return reject
    for target in ("fe_webapp", "be"):
        pin, expected = pins.get(target), expected_pins.get(target)
        if (not isinstance(pin, Mapping) or pin.get("target") != target
                or pin.get("ref") != ALLOWED_REFS[target] or pin.get("stale") is not False
                or type(expected) is not str or not re.fullmatch("[0-9a-f]{40}", expected)
                or pin.get("sha40") != expected or commits.get(target) != expected):
            return reject
    modules = result.get("modules")
    if type(modules) not in (list, tuple) or not modules:
        return reject
    ids = set()
    for row in modules:
        if not isinstance(row, Mapping) or row.get("target") not in ("fe_webapp", "be"):
            return reject
        if row["target"] == "be":
            continue
        key = row.get("id")
        if type(key) is not str or not _ID.fullmatch(key) or key in ids:
            return reject
        ids.add(key)
    if not ids:
        return reject

    cited, excerpts = set(), set()
    for field in ("flow", "excerpts"):
        entries = result.get(field, ())
        if type(entries) not in (list, tuple):
            return reject
        for entry in entries:
            if not isinstance(entry, Mapping) or entry.get("target") not in ("fe_webapp", "be"):
                return reject
            if entry["target"] == "be":
                continue
            path = entry.get("path")
            if (not _valid_path(path) or not path.startswith("src/")
                    or is_denied(path) or contains_secret(path)):
                return reject
            cited.add(path)
            if field == "excerpts":
                excerpts.add(path)
    if not cited:
        return reject
    for key in ids:
        module = catalog._get_module("fe_webapp", key)
        if not module or not module.get("fe_paths"):
            return reject
        matcher = PathMatcher(module["fe_paths"], ignore_case=False)
        if not any(matcher.matches(path) for path in cited):
            return reject
    selected = catalog.resolve_webapp(candidate_ids=tuple(sorted(ids)), actor=actor,
                                      route=route, action_ids=action_ids, cited_paths=excerpts)
    if selected.module_id is None:
        return selected
    # CustomerCommunityLinkGate may POST on mount, including the messages
    # fallback to Community. A proven source match does not verify link status.
    if (customer_screen(_parts(route)[0]) in ("messages", "community")
            or selected.module_id == "customer-messages"):
        return ScopeResult(None, "customer_link_review", (selected.module_id,))
    return selected


def _inspect_job(store, config, catalog, *, job_id, run_id, status_path, actor, route, action_ids=()):
    from .code_repro_store import TerminalRun
    from .code_repro_worker_context import CaseInputError, copy_case
    from .codegraph_indexer import IndexFailure, read_ready_sync_status

    reject = ScopeResult(None, "unverified_source")
    if not all(type(k) is str and k for k in (job_id, run_id)):
        return reject, None
    try:
        status = read_ready_sync_status(status_path)
        expected = {k: status.repos[GITHUB_REPOS[k]].refs[ALLOWED_REFS[k]] for k in ("fe_webapp", "be")}
        with store.read_snapshot() as db:
            row = db.execute("""
                SELECT j.*, r.pins, r.catalog_sha, r.result
                FROM code_repro_jobs j JOIN code_repro_runs r ON r.job_id=j.job_id
                WHERE j.job_id=? AND r.run_id=? AND j.worker_epoch=r.worker_epoch
                  AND j.repo=r.repo AND j.issue_number IS r.issue_number
                  AND j.status='done' AND r.outcome='ok' AND r.published_at IS NULL
            """, (job_id, run_id)).fetchone()
            if row is None or copy_case(db, config, row).kind != "bug":
                return reject, None
        run = TerminalRun(run_id, "ok", pins=json.loads(row["pins"]), catalog_sha=row["catalog_sha"],
                          result=json.loads(row["result"]))
    except (CaseInputError, IndexFailure, KeyError, ValueError, TypeError, RecursionError):
        return reject, None
    scope = resolve_terminal_scope(catalog, run, expected_pins=expected,
                                   actor=actor, route=route, action_ids=action_ids)
    return scope, run.result


def preview_job(store, config, catalog, *, job_id, run_id, status_path, actor, route, action_ids=()):
    """Read one unpublished Listener result for QA. Never starts a runtime or changes a job."""
    scope, _ = _inspect_job(store, config, catalog, job_id=job_id, run_id=run_id,
                            status_path=status_path, actor=actor, route=route, action_ids=action_ids)
    return scope


@dataclass(frozen=True, slots=True)
class QaDraft:
    """Internal clarification only. A source match is neither a template nor an observation."""
    reason: str
    source_conclusion: str | None
    candidates: tuple[str, ...]
    focus: str
    questions: tuple[str, ...]
    expected: None = None
    actual: None = None


# Human prompts only. Never interpolate a route, model question or reporter text.
_SOURCE_REVIEW = QaDraft(
    "unverified_source", None, (), "Chưa xác minh được kết quả phân tích nguồn.",
    ("Lượt phân tích có đúng ticket, phiên bản mã nguồn và danh mục đang kiểm không?",),
)
_REVIEW = {
    "invalid_actor": ("Chưa xác định vai đang dùng.", "Người báo đang dùng vai nào khi gặp lỗi?"),
    "invalid_route": ("Thiếu thông tin màn hình.", "Màn hình và thẻ nào đang mở khi xảy ra lỗi?"),
    "no_match": ("Vai và màn hình chưa khớp với nguồn.", "Người báo dùng vai nào và vào màn hình từ mục nào?"),
    "invalid_catalog": ("Chưa xác minh được danh mục.", "Danh mục nào đã được kiểm trên cùng phiên bản?"),
    "invalid_candidates": ("Thiếu căn cứ chọn màn hình.", "Vị trí nào trong mã nguồn xác nhận màn hình đã báo?"),
    "invalid_actions": ("Chưa xác minh được thao tác.", "Người báo vừa chọn nút hoặc mục nào?"),
    "action_conflict": ("Thao tác chưa khớp màn hình.", "Ngay trước lỗi, người báo đang ở thẻ nào và đã làm gì?"),
    "customer_link_review": (
        "Mở màn hình có thể tự liên kết hồ sơ. Cần QA kiểm tra trước khi truy cập.",
        "Đã xác minh trạng thái liên kết và quyền thử trên dữ liệu cách ly chưa?",
    ),
}
_CLARIFY = (
    ({"community-calls", "community-chat"}, "Người báo đang nhắn tin hay thực hiện cuộc gọi?"),
    ({"community-feed", "community-shell"}, "Lỗi ở bảng tin hay khi chuyển mục trong Cộng đồng?"),
    ({"dashboard-overview", "dashboard-shell"}, "Lỗi ở phần tổng quan hay thanh điều hướng?"),
    ({"dashboard-overview", "dashboard-shell", "merchant-ai-assistant"},
     "Lỗi ở phần tổng quan, thanh điều hướng hay trợ lý của chủ tiệm?"),
    ({"oneqr-public-page", "reviews"}, "Lỗi ở trang OneQR hay phần đánh giá của cửa hàng?"),
    ({"pos-tickets-checkout"}, "Nhân viên đang xem đơn, thẻ quà, điểm hay trạng thái máy thanh toán?"),
    ({"pos-tickets-checkout", "pos-gift-card"}, "Lỗi ở chi tiết đơn đã hoàn tất hay trạng thái cấp thẻ quà?"),
    ({"pos-tickets-checkout", "pos-loyalty", "pos-card-payments-refunds"},
     "Lỗi ở đơn hàng, phần dùng điểm hay trạng thái máy thanh toán?"),
    ({"pos-tickets-checkout", "pos-services-catalog"}, "Lỗi ở báo giá hay danh sách dịch vụ trong báo giá?"),
    ({"pos-booking", "pos-salon-settings"}, "Lỗi ở thiết lập đặt lịch hay cài đặt chung của cửa hàng?"),
    ({"payout-methods", "settings-profile-security"}, "Lỗi ở cách nhận tiền hay hồ sơ và bảo mật?"),
    ({"customer-messages", "member-messages"}, "Người báo ở mục nào của Tin nhắn và vừa chọn nút gì?"),
    ({"ai-hub-voice"}, "Người báo ở chế độ nào của trợ lý và vừa dùng giọng nói hay nhập chữ?"),
    ({"subscriptions-billing"}, "Người báo đang xem thẻ nào trong mục quản lý gói dịch vụ?"),
    ({"touchpoints-qr-nfc"}, "Người báo đang xem mục mã QR hay thẻ NFC?"),
    ({"pos-front-desk-checkin"}, "Thẻ nào đang mở ở quầy và người báo vừa chọn mục gì?"),
    ({"staff-salons", "pos-front-desk-checkin"}, "Người báo đang chọn cửa hàng hay thao tác ở quầy?"),
    ({"customer-ai-assistant"}, "Lỗi ở phần trợ lý hay nội dung chính của trang?"),
    ({"customer-shop-app"}, "Người báo đến trang cửa hàng từ mục nào và vừa làm gì?"),
    ({"restaurant-guest", "customer-shop-app"}, "Người báo mở liên kết giới thiệu hay trang khách nhà hàng?"),
    ({"customer-ai-assistant", "customer-loyalty-app"}, "Lỗi ở trang tích điểm hay phần trợ lý trên trang?"),
    ({"customer-ai-assistant", "oneqr-public-page"}, "Lỗi ở trang OneQR hay ở phần trợ lý trên trang?"),
    ({"customer-ai-assistant", "customer-shop-app", "pos-spin-wheel"},
     "Lỗi ở trang cửa hàng, trợ lý hay vòng quay?"),
)
_SCREEN = {
    "pos-gift-card": "Lỗi ở quản lý thẻ hay khi xem trạng thái thẻ trên đơn đã hoàn tất?",
    "pos-loyalty": "Lỗi ở phần dùng điểm trên đơn hay màn cấu hình chương trình?",
    "pos-card-payments-refunds": "Lỗi ở trạng thái máy khi thanh toán hay màn giao dịch thẻ?",
    "reviews": "Đánh giá nằm trên trang công khai của tiệm hay trong màn quản lý đánh giá?",
    "merchant-ai-assistant": "Trợ lý có hiện trên trang tổng quan của chủ tiệm trước khi thao tác không?",
    "public-booking": "Trên trang công khai, lỗi xảy ra khi xem thực đơn hay ở bước nào của đặt lịch?",
    "staff-work-orders-calendar": "Nhân viên đang xem lịch hay phiếu công việc, ở ngày và chế độ nào?",
    "pos-booking": "Người báo đang xem lịch tại quầy hay cấu hình đặt lịch của cửa hàng?",
    "pos-services-catalog": "Người báo đang xem mục nào của danh mục, dùng bộ lọc nào và thấy kết quả gì?",
}


def _qa_draft(scope, result):
    from .evidence_format import CONTRACT, MAX_QUESTIONS

    if scope.reason == "unverified_source" or not isinstance(result, Mapping):
        return _SOURCE_REVIEW
    conclusion = result.get("conclusion")
    questions = result.get("questions")
    if (result.get("contract") != CONTRACT or result.get("platform") != "webapp"
            or conclusion not in ("matched", "need_info", "not_found")
            or result.get("confidence") not in ("high", "medium", "low")
            or type(result.get("needs_runtime_check")) is not bool
            or type(questions) is not list or len(questions) > MAX_QUESTIONS
            or any(type(q) is not str or not q.strip() for q in questions)
            or (conclusion == "need_info" and not questions)):
        return _SOURCE_REVIEW

    ids = scope.candidates
    if scope.reason in _REVIEW:
        focus, prompt = _REVIEW[scope.reason]
        return QaDraft(scope.reason, conclusion, ids, focus, (prompt,))
    if scope.reason == "ambiguous":
        prompt = next((q for choices, q in _CLARIFY if ids and choices.issuperset(ids)),
                      "Người báo đang ở thẻ nào và vừa thực hiện thao tác gì?")
        return QaDraft("ambiguous", conclusion, ids, "Cần phân biệt các thao tác trên cùng màn hình.",
                       (prompt, "Sau thao tác đó, người báo thấy hiện tượng gì trên màn hình?"))
    if scope.reason != "selected" or ids != (scope.module_id,):
        return _SOURCE_REVIEW

    reason, focus = {
        "matched": ("template_review", "Đã khớp mã nguồn. QA cần đối chiếu mẫu và điều kiện thử."),
        "need_info": ("need_info", "Nguồn chưa đủ để xác định phản ánh. Cần bổ sung thông tin."),
        "not_found": ("not_found", "Chưa tìm thấy căn cứ cho hiện tượng trong phiên bản đã kiểm."),
    }[conclusion]
    return QaDraft(reason, conclusion, ids, focus, (
        _SCREEN.get(scope.module_id, "Người báo đang ở mục nào và đã thấy hiện tượng gì?"),
        "Điều kiện ban đầu, thao tác và dữ liệu đối chứng nào đã được xác minh?",
        "Có tiêu chí nghiệm thu đã duyệt hoặc kỳ vọng được xác nhận trong ticket không?",
        "Nếu chưa có kỳ vọng, mẫu nào đã duyệt để chỉ quan sát hiện tượng?",
    ))


def preview_qa_draft(store, config, catalog, *, job_id, run_id, status_path, actor, route, action_ids=()) -> QaDraft:
    """Ask for missing evidence using the same validated job and run as preview_job."""
    scope, result = _inspect_job(store, config, catalog, job_id=job_id, run_id=run_id,
                                 status_path=status_path, actor=actor, route=route, action_ids=action_ids)
    return _qa_draft(scope, result)

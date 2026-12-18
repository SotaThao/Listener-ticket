"""Typed browser plans. A route is an index into a root-owned grant, never a supplied URL."""
import json
import re
import unicodedata

from .bug_actor import digest, need


OPS = ("read", "click", "tab", "fill", "select", "prepare")
STAFF_LIVE_OPS = ("mark", "read", "scroll", "wait")
LIVE_OPS = STAFF_LIVE_OPS + ("click", "tab", "hover", "select", "fill", "press")
LIVE_SCOPE = {"action", "module", "live", "route", "params", "write", "previous"}
FIELDS = {"route", "params", "steps", "check", "write", "previous"}
CATEGORY = "/api/v1/merchant/categories"
TAGS = "/api/v1/merchant/transaction-categories"
# AppRouter redirects. Resolve only when this module also owns the destination.
_REDIRECTS = {"/dashboard/pos/services": "/dashboard/pos/settings/services",
              "/dashboard/pos/categories": "/dashboard/pos/settings/services?servicesTab=categories"}
_SETUP = {CATEGORY: _REDIRECTS["/dashboard/pos/categories"], TAGS: "/dashboard/category-management"}
STAFF_ROUTES = {
    "staff-dashboard-home": {
        "/staff": "/staff",
    },
    "staff-earnings-payments": {
        "/staff/earnings": "/staff/earnings",
        "/staff/tips": "/staff/tips",
        "/staff/payments": "/staff/payments",
        "/staff/transactions": "/staff/transactions",
    },
    "staff-salons": {
        "/staff/salons": "/staff/salons",
    },
    "staff-work-orders-calendar": {
        "/staff/calendar": "/staff/calendar",
        "/staff/work-orders/:salonId?/:ticketId?": "/staff/work-orders",
    },
    "taxiq-staff": {
        "/staff/taxiq": "/staff/taxiq",
        "/staff/taxiq/deductions": "/staff/taxiq/deductions",
        "/staff/taxiq/receipts": "/staff/taxiq/receipts",
        "/staff/taxiq/logs": "/staff/taxiq/logs",
        "/staff/taxiq/income": "/staff/taxiq/income",
        "/staff/taxiq/payouts": "/staff/taxiq/payouts",
    },
}
QA = re.compile(r"GD2 QA [A-Za-z0-9][A-Za-z0-9 -]{0,38}")
LABEL = re.compile(r"[\w ,.'’()…&%+\-–—?]{1,80}")
UNSAFE = re.compile(r"\b(?:delete|remove|send|pay|refund|transfer|checkout|submit|publish|save|confirm|"
                    r"invite|password|otp|secret|impersonate|token|export|download|permission|logout|"
                    r"xoa|gui|thanh toan|chuyen tien|xac nhan|luu|mat khau|phan quyen)\b")


def folded(value):
    return "".join(c for c in unicodedata.normalize("NFD", value.casefold().replace("đ", "d"))
                   if not unicodedata.combining(c))


def label(value):
    need(type(value) is str and value == " ".join(value.split()) and LABEL.fullmatch(value)
         and not re.search(r"\w\.\w|\d{6,}|\w{32,}|https?|www\.", value, re.I))
    return value


def routes(module):
    """Only owner and public screens. A wildcard grants its shell, never arbitrary suffixes."""
    result = {}
    for index, template in enumerate(module["routes"], 1):
        path = "/dashboard" if template == "/dashboard/*" else template
        if path in _REDIRECTS:
            path = _REDIRECTS[path]
            if path.partition("?")[0] not in module["routes"]:
                continue
        if (not re.fullmatch(r"/[a-zA-Z0-9/:-]*(?:\?[a-zA-Z]+=[\w-]+)?", path) or "//" in path
                or re.search(r"/(?:join|sms-consent|w4-invite)(?:/|$)", path)
                or re.search(r"^/(?:staff|a|login|register|account|invite|reset-password|forgot-password|"
                             r"pos-device|checkin|touch|pay|join|onboarding|sms-consent|qr)(?:/|$)", path)
                or any(k not in ("tab", "settingsTab", "reportTab", "businessId", "businessSlug", "salonSlug")
                       for k in re.findall(r":(\w+)", path))):
            continue
        result[index] = path
    return result


def is_staff_module(name):
    return name in STAFF_ROUTES


def staff_routes(module):
    """Exact read-only staff screens for the 5 allowed staff modules."""
    allowed = STAFF_ROUTES.get(module.get("id"))
    if not allowed:
        return {}
    result = {}
    for index, template in enumerate(module["routes"], 1):
        path = allowed.get(template)
        if path:
            result[index] = path
    return result


def writable(grant, name):
    path = grant["writes"].get(name, {}).get("path")
    if path not in (CATEGORY, TAGS) or path == TAGS and path not in grant.get("seeded", []):
        return None
    endpoints = grant["modules"][name]["api_endpoints"]
    if all(op + " " + path + suffix in endpoints for op, suffix in
           (("GET", ""), ("POST", ""), ("PUT", "/:id"))):
        return path


def preparation_routes(grant, name, matched):
    allowed = _SETUP.get(writable(grant, name))
    return [index for index, path in matched.items() if path == allowed]


def _live_receipt(action, staff):
    """Only actor-produced log metadata is durable. Never persist values or DOM text."""
    steps, check = action["steps"], action["check"]
    allowed = STAFF_LIVE_OPS if staff else LIVE_OPS
    need(type(steps) is list and 1 <= len(steps) <= 48 and set(check) == {"label", "state"}
         and check["state"] in (("visible",) if staff else ("visible", "absent", "cropped")))
    for item in [*steps, check]:
        need(re.fullmatch(r"[a-zA-Z][a-zA-Z -]{0,28}( [0-9]{1,5})?", label(item["label"])))
    for step in steps:
        need(set(step) == {"op", "label", "value"} and step["op"] in allowed and step["value"] == "")


def validate(action, grant):
    live = action.get("live") is True
    need(action["action"] == "scenario")
    if live:
        need(set(action) in (LIVE_SCOPE, LIVE_SCOPE | {"steps", "check"})
             and action["write"] == "none" and action["previous"] == "")
    else:
        need(set(action) == FIELDS | {"action", "module"})
    name, index = action["module"], action["route"]
    need(type(name) is str and re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,119}", name) and type(index) is int)
    module = grant["modules"][name]
    need(module["id"] == name)
    staff = is_staff_module(name)
    if staff:
        need(isinstance(grant.get("staff"), dict)
             and set(grant["staff"]) == {"userprofile/me", "staff/profile"})
        path = staff_routes(module)[index]
    else:
        path = routes(module)[index]
    params = action["params"]
    need(type(params) is dict and set(params) == set(re.findall(r":(tab|settingsTab|reportTab)\b", path)))
    for key, value in params.items():
        need(type(value) is str and re.fullmatch(r"[a-z][a-z-]{0,35}", value)
             and not UNSAFE.search(folded(value)))
        path = path.replace(":" + key, value)
    if live:
        if "steps" in action:
            _live_receipt(action, staff)
        return path
    steps, check, write = action["steps"], action["check"], action["write"]
    need(type(steps) is list and 1 <= len(steps) <= 8 and set(check) == {"label", "state"}
         and check["state"] in ("visible", "absent") and write in ("none", "create", "edit"))
    label(check["label"])
    for i, step in enumerate(steps):
        need(set(step) == {"op", "label", "value"} and step["op"] in OPS)
        op, target, value = step["op"], label(step["label"]), step["value"]
        need((op == "prepare") == (i == 0 and write != "none"))
        if op == "prepare":
            need(target == "QA" and len(steps) >= 2 and QA.fullmatch(label(value))
                 and path == _SETUP.get(writable(grant, name)))
        elif op in ("fill", "select"):
            need(not UNSAFE.search(folded(target + " " + label(value))))
        else:
            need(value == "" and (op == "read" or not UNSAFE.search(folded(target))))
    previous = action["previous"]
    need((write == "edit" and QA.fullmatch(label(previous)) and previous != steps[0]["value"])
         or (write != "edit" and previous == ""))
    if staff:
        need(write == "none" and check["state"] == "visible" and params == {} and previous == ""
             and all(step["op"] == "read" for step in steps))
    return path


def auto_name(case_ref):
    # Letters avoid strings that resemble phone numbers or account numbers.
    return "GD2 QA " + "".join(chr(65 + int(c, 16)) for c in digest(case_ref)[:10])


def original_request(conn, topic_id, revision, action, case_ref):
    """A positive extraction from a negative or conditional Telegram message is not consent."""
    from .scenario_plans import _ref
    data, proof = conn.execute("""SELECT payload,proof FROM rules_scenario_plans
        WHERE topic_id=? AND revision=?""", (topic_id, revision)).fetchone()
    plan = json.loads(data)
    append = plan["state"] == "APPEND"
    facts = [f for f in plan["facts"] if not append or f["name"] == "append"]
    source_topic = json.loads(proof)[2] if append else topic_id
    messages = conn.execute("""SELECT m.chat_id,m.message_id,m.text FROM rules_sources s
        JOIN messages m USING(chat_id,message_id) WHERE s.topic_id=? LIMIT 2""", (source_topic,)).fetchall()
    need(len(messages) == 1)
    chat, mid, text = messages[0]
    need(text and all(f["basis_refs"] == [_ref("source", chat, mid)] for f in facts))
    requested(action, facts, case_ref)
    requested(action, [("work", text)], case_ref)


def requested(action, facts, case_ref):
    """Authorize from the verified revision, never the model packet or deduplicated report."""
    if action["write"] == "none":
        return
    rows = [(f["name"], f["text"]) if isinstance(f, dict) else f for f in facts]
    additions = [text for key, text in rows if key == "append"]
    # The current APPEND contains only the original and this revision's facts.
    # A repeated amendment never grants permission from an earlier command.
    parts = additions or [v for k, v in rows if k != "object"]
    full = " ".join(v for _, v in rows)
    norm = folded(full)
    need(not re.search(r"\b(?:khong|dung|chua|cam|neu|chi xem|never|not|no|avoid|if|without|don.t|unless)\b", norm)
         and not UNSAFE.search(norm) and not re.search(r"(?:@|://|www\.|\?)", norm))
    name = action["steps"][0]["value"]
    auto = auto_name(case_ref)
    # Allow only imperative requests, with no arbitrary tail after a name.
    prefix = (r"(?:(?:/task|/bug|/feedback|/feature) )?"
              r"(?:(?:vui long|nho|de nghi|hay|please|can|can ban) )?")
    subject = r" (?:mot |a |new )?(?:qa )?(?:danh muc|category)(?: qa)?(?: ten| named)?"
    if action["write"] == "create":
        command = r"(?:tao(?: moi)?|them|create|add)" + subject
        if name == auto and "gd2 qa " not in norm:
            need(re.search(r"\bqa\b", folded(" ".join(parts))))
        else:
            command += " " + re.escape(folded(name))
    else:
        previous = action["previous"]
        command = (r"(?:sua|doi ten|cap nhat|edit|rename|update)" + subject +
                   " " + re.escape(folded(previous)) + r" (?:thanh|sang|to) " + re.escape(folded(name)))
    need(len(parts) == 1 and re.fullmatch(prefix + command + r"[.!]?", folded(" ".join(parts[0].split()))))
    if name != auto:
        need(name in parts[0] and action["previous"] in parts[0])


def view(grant, action):
    path = validate(action, grant)
    name = action["module"]
    module = grant["modules"][name]
    reads = [v[4:] for v in module["api_endpoints"] if v.startswith("GET /api/v1/")]
    if TAGS not in grant.get("seeded", []):
        reads = [p for p in reads if not p.startswith(TAGS)]
    staff = is_staff_module(name)
    payload = dict(
        captureMode="scenario",
        action=action,
        scenario_sha=digest(action),
        path=path,
        reads=reads,
        endpoint=None if staff else (writable(grant, name) if action["write"] != "none" else None),
        identities=grant["staff"] if staff else grant["identities"],
        documentSha=grant["documentSha"],
        static=grant["static"],
    )
    if staff:
        payload["slot"] = "staff"
        if "staff_business" in grant:
            pin = grant["staff_business"]
            need(pin == grant["identities"]["merchant/business"])
            payload["staffBusiness"] = pin["digest"]
    return payload


def measure(action, sample):
    expected_role = "staff" if is_staff_module(action["module"]) else "owner"
    need(set(sample) == {"role", "action", "safe", "scenario_sha", "before", "after", "steps", "write"}
         and sample["role"] == expected_role and sample["action"] == "scenario" and sample["safe"] is True
         and sample["scenario_sha"] == digest(action) and sample["write"] == action["write"]
         and sample["steps"] == [s["op"] for s in action["steps"]])
    if action.get("live") is True:
        need(action["write"] == "none")
        _live_receipt(action, expected_role == "staff")
    elif expected_role == "staff":
        need(action["write"] == "none" and action["check"]["state"] == "visible"
             and all(step["op"] == "read" for step in action["steps"]))
    for frame in ("before", "after"):
        state = sample[frame]
        need(set(state) == {"ready", "subject"} and state["ready"] is True and type(state["subject"]) is bool)
    return "OBSERVED" if sample["after"]["subject"] else "NOT_OBSERVED"


def bug_verdict(action, measured):
    """A Bug checks the reported symptom. Task/Feedback keep raw visibility."""
    if action["action"] == "scenario" and action["check"]["state"] == "absent":
        return "NOT_OBSERVED" if measured == "OBSERVED" else "OBSERVED"
    return measured


def description(plan, visible):
    action = plan["scenario"]
    role_text = "vai nhân viên" if is_staff_module(action["module"]) else "vai chủ cửa hàng"
    lines = [f'Module {action["module"]} · Webapp · {role_text}.']
    if plan.get("source_path"):
        lines.append(f'Vị trí tham khảo — {plan["source_path"]} · dòng {plan["source_line"]} · Git {plan["source_sha"]}')
    labels = dict(read="Đọc", click="Chọn", tab="Mở thẻ", select="Chọn giá trị", fill="Nhập vào")
    labels.update(mark="Đánh dấu", scroll="Cuộn", wait="Chờ", hover="Trỏ vào", press="Dùng phím tại")
    for index, step in enumerate(action["steps"], 1):
        op = step["op"]
        if op == "prepare":
            verb = "Tạo" if action["write"] == "create" else "Đổi tên"
            text = verb + " một danh mục QA qua API và đọc lại theo mã bản ghi."
        else:
            text = f'{labels[op]} “{label(step["label"])}”'
            if op == "select" and not action.get("live"):
                text += f' — “{label(step["value"])}”'
        lines.append(f"{index}. {text}")
    actual = "hiển thị" if visible else "không hiển thị"
    expected = "hiển thị" if action["check"]["state"] == "visible" else "không hiển thị"
    if action["check"]["state"] == "cropped":
        expected = "bị cắt trong khung ảnh"
        actual = "bị cắt trong khung ảnh" if visible else "không bị cắt trong khung ảnh"
    lines += ["", f'Trạng thái cần đối chiếu — “{label(action["check"]["label"])}” {expected}.',
              f"Quan sát sau các bước trên — mục này {actual} trên màn hình đang kiểm tra.",
              "Ảnh đã che thông tin riêng tư. Kết quả chỉ áp dụng cho các bước trên."]
    return [text.replace("&", "và") for text in lines]

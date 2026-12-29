"""Owner price decisions. The ordered, append-only audit in secretd is the source of truth."""
from datetime import datetime, timezone
import hashlib
import json
import re
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from . import model_prices as feed, pricing_catalog as rates

VN = ZoneInfo("Asia/Ho_Chi_Minh")
LIMIT = 320 * 1024
EMPTY = "0" * 64
_NAME = re.compile(r"[a-z][a-z0-9_-]{0,30}")
_FINGERPRINT = re.compile(r"[0-9a-f]{64}")


class ValidationError(ValueError):
    """Only these messages may reach the page."""


ACTIONS = {
    "price": "Lưu giá model", "agent_price": "Agent tự cập nhật giá", "ignore": "Bỏ qua đề xuất",
    "withdraw": "Thu hồi giá", "plan": "Lưu gói tháng", "remove_plan": "Gỡ gói tháng",
}


def history_row(event):
    return dict(name="model-prices", actor=event["actor"], action=event["change"]["action"],
                ts=datetime.fromtimestamp(event["at"], timezone.utc).isoformat(timespec="seconds"),
                source="ui", result="saved")


def require(condition, message="Dữ liệu không hợp lệ."):
    if not condition:
        raise ValidationError(message)


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(encode(value)).hexdigest()


def month(value):
    require(isinstance(value, str) and re.fullmatch(r"20[0-9]{2}-(0[1-9]|1[0-2])", value), "Kiểm tra lại tháng.")
    return value


def local_month(ts):
    return datetime.fromtimestamp(ts, VN).strftime("%Y-%m")


def amount(value):
    try:
        return feed.amount(value)
    except ValueError as error:
        raise ValidationError(str(error)) from None


def source_link(value):
    require(isinstance(value, str) and len(value) <= 512)
    if value:
        try:
            parsed = urlsplit(value)
            port = parsed.port
        except ValueError:
            raise ValidationError("Dùng liên kết https hoặc để trống.") from None
        require(parsed.scheme == "https" and parsed.hostname and parsed.username is None
                and port != 0 and not re.search(r'[\s\\<>"\x00-\x1f\x7f]', value)
                and re.fullmatch(r"[A-Za-z0-9.-]+", parsed.hostname)
                and all(part and not part.startswith("-") and not part.endswith("-")
                        for part in parsed.hostname.split(".")), "Dùng liên kết https hoặc để trống.")
    return value


def card_prices(card):
    return [card.input_per_1m, card.cache_hit_per_1m, card.output_per_1m] if card else None


class Settings:
    def __init__(self, events=(), note=None):
        self.revision = EMPTY
        self.history = {}
        self.plans = {}
        self.ignored = {}
        self.note = note
        self.size = 0
        for event in events:
            self.apply(event)

    def catalog(self):
        return rates.Catalog((row for rows in self.history.values() for row in rows), self.note)

    def apply(self, event, *, preview=False):
        require(type(event) is dict and event.keys() == {"actor", "at", "change"})
        who, now, change = event["actor"], event["at"], event["change"]
        require(isinstance(who, str) and re.fullmatch(r"admin-ui\.[a-f0-9]{12}", who))
        require(type(now) in (int, float) and 0 < now < 4102444800 and type(change) is dict)
        self.size += len(encode(event)) + 1
        require(self.size <= LIMIT, "Lịch sử đã đầy. Liên hệ người vận hành để lưu trữ.")
        key = digest([self.revision, event])
        details = {"id": key, "actor": "Chủ", "at": now}
        kind = change.get("action")
        flags = []
        if kind == "plan":
            require(change.keys() == {"action", "id", "name", "price", "accounts", "from", "to", "connection"})
            name, conn = change["name"], change["connection"]
            require(isinstance(name, str) and 0 < len(name.strip()) <= 64 and name.isprintable(), "Kiểm tra tên gói.")
            require(isinstance(conn, str) and _NAME.fullmatch(conn) and conn != "ollama")
            require(type(change["accounts"]) is int and 1 <= change["accounts"] <= 10000, "Cần từ 1 đến 10.000 tài khoản.")
            start, end = month(change["from"]), change["to"]
            require(end is None or month(end) >= start, "Tháng kết thúc phải từ tháng bắt đầu trở đi.")
            ident = change["id"]
            require(ident is None or isinstance(ident, str) and ident in self.plans)
            for other in self.plans.values():
                if other["connection"] == conn and other["id"] != ident:
                    require(start > (other["to"] or "9999") or (end or "9999") < other["from"],
                            "Kết nối đã có gói trong tháng này. Hãy sửa gói hiện có.")
            self.plans[ident or key] = dict(change, **dict(details, id=ident or key),
                                            price=amount(change["price"]), name=name.strip())
        elif kind == "remove_plan":
            require(change.keys() == {"action", "id"} and isinstance(change["id"], str) and change["id"] in self.plans)
            del self.plans[change["id"]]
        else:
            model = change.get("model")
            require(feed.valid_model(model) and model == rates.normalize_model(model, "manual") and model != "ollama-local",
                    "Kiểm tra tên model (tối đa 128 ký tự).")
            rows = self.history.get(model, [])
            if kind == "withdraw":
                require(change.keys() == {"action", "model", "id"})
                row = next((v for v in rows if v["id"] == change["id"] and not v.get("withdrawn")), None)
                require(row is not None, "Giá này không còn hiệu lực.")
                row["withdrawn"] = details
                self.ignored.pop(model, None)
            elif kind == "ignore":
                require(change.keys() == {"action", "model", "proposal"})
                self._remember(model, change["proposal"])
            elif kind == "agent_price":
                require(change.keys() == {"action", "model", "platform", "prices", "source", "agent", "check_id"})
                platform, values = change["platform"], change["prices"]
                require(isinstance(platform, str) and _NAME.fullmatch(platform) and platform != "ollama",
                        "Nền tảng cần 1–31 ký tự thường, số, dấu gạch ngang hoặc gạch dưới.")
                base = rates._BY_CANONICAL.get(model)
                active = [row for row in rows if not row.get("withdrawn")]
                require(not base and not active, "Chỉ tự cập nhật cho model chưa có giá.")
                require(type(values) is list and len(values) == 3, "Nhập đủ ba mức giá.")
                prices = list(map(amount, values))
                require(prices[1] <= prices[0], "Giá bất thường cần bạn duyệt tay.")
                source = source_link(change["source"])
                require(bool(source), "Thiếu liên kết nguồn hợp lệ.")
                agent_label = change["agent"]
                require(isinstance(agent_label, str) and 0 < len(agent_label.strip()) <= 160 and agent_label.isprintable())
                check_id = change["check_id"]
                require(isinstance(check_id, str) and bool(re.fullmatch(r"[a-f0-9]{8,64}", check_id)))
                self.history.setdefault(model, []).append(dict(
                    details, actor="Agent · " + agent_label.strip(), model=model, platform=platform,
                    label=feed.PLATFORMS.get(platform, platform), prices=prices, start=now, fill=True,
                    source=source, origin="agent", check_id=check_id))
            else:
                require(kind == "price" and change.keys() == {
                    "action", "model", "platform", "prices", "start", "fill", "source", "proposal", "confirmed"})
                platform, values, start = change["platform"], change["prices"], change["start"]
                require(isinstance(platform, str) and _NAME.fullmatch(platform) and platform != "ollama",
                        "Nền tảng cần 1–31 ký tự thường, số, dấu gạch ngang hoặc gạch dưới.")
                base = rates._BY_CANONICAL.get(model)
                active = [row for row in rows if not row.get("withdrawn")]
                old = active[-1] if active else None
                require(platform == (base.platform if base else old["platform"] if old else platform),
                        "Nền tảng khác với giá đang dùng.")
                require(type(values) is list and len(values) == 3, "Nhập đủ ba mức giá.")
                prices = list(map(amount, values))
                if prices[1] > prices[0]:
                    flags.append("Giá đọc bộ nhớ đệm cao hơn giá đầu vào.")
                previous = old["prices"] if old else card_prices(base)
                if previous and any(max(a, b) > 5 * min(a, b) for a, b in zip(previous, prices)):
                    flags.append("Có mức giá tăng hoặc giảm hơn 5 lần.")
                require(type(change["confirmed"]) is bool and (preview or not flags or change["confirmed"]),
                        "Cần xác nhận mức giá bất thường.")
                require(type(change["fill"]) is bool and (not change["fill"] or not base and not active),
                        "Chỉ có thể tính bù khi thêm giá đầu tiên.")
                if start is not None:
                    require(isinstance(start, str) and re.fullmatch(r"20\d\d-\d\d-\d\d(?:T\d\d:\d\d)?", start),
                            "Kiểm tra ngày bắt đầu.")
                    try:
                        start = datetime.fromisoformat(start).replace(tzinfo=VN).timestamp()
                    except ValueError:
                        raise ValidationError("Kiểm tra ngày bắt đầu.") from None
                if change["proposal"] is not None:
                    self._remember(model, change["proposal"])
                self.history.setdefault(model, []).append(dict(
                    details, model=model, platform=platform, label=feed.PLATFORMS.get(platform, platform),
                    prices=prices, start=now if start is None else start, fill=change["fill"],
                    source=source_link(change["source"]), origin="proposal" if change["proposal"] else "manual"))
        self.revision = key
        return flags

    def _remember(self, model, signature):
        require(type(signature) is dict and signature and signature.keys() <= set(feed.SOURCES) | {"agent"})
        require(all(isinstance(value, str) and _FINGERPRINT.fullmatch(value) for value in signature.values()))
        self.ignored[model] = signature


def proposal(settings, catalog, model, data, now, *, search=False):
    card = catalog.at(model, now)
    if card and card.is_local:
        return None
    old = card_prices(card)
    choices, signature = [], {}
    for source, rows in (data.get("sources") or {}).items():
        if not rows or model not in rows:
            continue
        platform, *prices = rows[model]
        if card and platform != card.platform:
            continue
        signature[source] = digest(rows[model])
        off = bool(card and card.off_peak_multiplier != 1 and prices == [p * card.off_peak_multiplier for p in old])
        choices.append(dict(source=source, url=feed.SOURCES[source], platform=platform, prices=prices, off_peak=off))
    agent_results = data.get("results") if data.get("version") == 2 and data.get("status") == "done" else None
    if agent_results and model in agent_results:
        entry = agent_results[model]
        platform, prices, url = entry["platform"], entry["prices"], entry["source"]
        if not card or platform == card.platform:
            agent_label = "Agent · " + (data.get("agent") or {}).get("label", "AI")
            signature["agent"] = digest([platform, prices, url])
            off = bool(card and card.off_peak_multiplier != 1 and prices == [p * card.off_peak_multiplier for p in old])
            choices.append(dict(source=agent_label, url=url, platform=platform, prices=prices, off_peak=off))
    if not choices:
        return None
    # Two different DeepSeek lists may express the same rate, one at half price.
    # Never silently double an uncorroborated number.
    factor = card.off_peak_multiplier if card else .5
    for choice in choices:
        values = choice["prices"]
        peak = old if choice["off_peak"] else values
        if choice["platform"] == "deepseek" and factor == .5 and None not in values and any(values):
            for other in choices:
                if (other["platform"] == "deepseek" and not other["off_peak"]
                        and [n * 2 for n in values] == other["prices"] and values != old):
                    peak = other["prices"]
                    choice["off_peak"] = True
        choice["peak_prices"] = peak
    if not search:
        if all(c["peak_prices"] == old for c in choices):
            return None
        if signature.items() <= settings.ignored.get(model, {}).items():
            return None
    agree = len({(c["platform"], tuple(c["peak_prices"])) for c in choices}) == 1
    return dict(model=model, previous=old, choices=choices, signature=signature, agree=agree)


def estimate(turn, catalog):
    return rates.estimate_cost(turn["provider"], turn["model"], turn["tokens_in"], turn["tokens_out"],
                               cache_hit=turn["cache_hit_tokens"], reasoning_tokens=turn["reasoning_tokens"],
                               ts=turn["ts"], auth=turn.get("auth"), catalog=catalog)


def impact(turns, model, before, after):
    count, delta = 0, 0.0
    for turn in turns:
        if rates.normalize_model(turn["model"], turn["provider"]) != model:
            continue
        old, new = (estimate(turn, cat)["cost_usd"] for cat in (before, after))
        if old != new:
            count += 1
            delta += (new or 0) - (old or 0)
    return dict(count=count, delta=round(delta, 8))


def summarize(settings, turns, chosen, selected, now, data):
    catalog = settings.catalog()
    used, missing = set(chosen), {}
    plans = {p["connection"]: dict(p, total=p["price"] * p["accounts"], equivalent=0., missing=0,
                                    unknown=0, turns=0) for p in settings.plans.values()
             if p["from"] <= selected <= (p["to"] or "9999")}
    connections = {"codex", "antigravity", *(p["connection"] for p in settings.plans.values())}
    for turn in turns:
        provider = turn["provider"]
        name = rates.normalize_model(turn["model"], provider)
        est = estimate(turn, catalog)
        if est["billing_mode"] == "zero" and not turn["model_calls"]:
            continue
        if feed.valid_model(name):
            used.add(name)
            if est["cost_usd"] is None:
                missing[name] = missing.get(name, 0) + 1
        conn = rates.connection(provider)
        mode = rates.connection_mode(provider, turn.get("auth"))
        if mode == "oauth_equivalent" and conn:
            connections.add(conn)
        if conn not in plans or mode == "api" or est["billing_mode"] == "zero":
            continue
        if local_month(turn["ts"]) == selected:
            plan = plans[conn]
            if mode != "oauth_equivalent":
                plan["unknown"] += 1
            elif est["cost_usd"] is None:
                plan["missing"] += 1
            else:
                plan["turns"] += 1
                plan["equivalent"] += est["cost_usd"]
    for plan in plans.values():
        if not plan["turns"] and (plan["missing"] or plan["unknown"]):
            plan.update(equivalent=None, difference=None, ratio=None)
        else:
            plan.update(difference=plan["equivalent"] - plan["total"],
                        ratio=plan["equivalent"] / plan["total"] if plan["total"] else None)
    for name in used:
        if catalog.at(name, now) is None:
            missing.setdefault(name, 0)
    table = []
    for name in dict.fromkeys((*rates._BY_CANONICAL, *settings.history)):
        card = catalog.at(name, now)
        history = list(reversed(settings.history.get(name, [])))
        base = rates._BY_CANONICAL.get(name)
        if base:
            history.append(dict(origin="builtin", prices=card_prices(base), start=None))
        current = next((v for v in sorted(history, key=lambda r: r["start"] or 0, reverse=True)
                        if not v.get("withdrawn") and (v["start"] or 0) <= now), None)
        table.append(dict(model=name, platform=card.platform if card else history[0]["platform"],
                          label=card.platform_label if card else history[0]["label"], prices=card_prices(card),
                          current=current, history=history, peak=bool(card and card.off_peak_multiplier != 1),
                          reasoning=bool(card and card.reasoning_added_to_output)))
    agent_check = None
    if data.get("version") == 2:
        agent_check = {
            "id": data["id"], "status": data["status"], "started_at": data["started_at"],
            "checked": data["checked"], "agent": data["agent"], "requested": data["requested"],
            "found": sorted(data.get("results") or ()), "not_found": data.get("not_found") or [],
            "error": data.get("error"),
        }
    return dict(revision=settings.revision, note=settings.note, table=table, missing=missing,
                proposals=[p for name in sorted(used) if (p := proposal(settings, catalog, name, data, now))],
                checked=data.get("checked"), failed=[name for name, rows in (data.get("sources") or {}).items() if rows is None],
                agent_check=agent_check,
                month=selected, current_month=local_month(now), plans=list(settings.plans.values()),
                totals=list(plans.values()), connections=sorted(connections))

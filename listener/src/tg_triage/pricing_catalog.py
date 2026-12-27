"""Platform-aligned API token cost estimation for Listener Admin (GĐ1 + GĐ2)."""

import re
from bisect import bisect_right
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone


@dataclass(frozen=True)
class ModelRate:
    canonical: str
    platform: str
    platform_label: str
    input_per_1m: float
    cache_hit_per_1m: float
    output_per_1m: float
    off_peak_multiplier: float = 1.0
    reasoning_added_to_output: bool = False
    is_local: bool = False


# Official API rate cards (USD per 1M tokens) matching platforms used on gw-01.
# DeepSeek Peak window: Mon-Fri 01:00-04:00 & 06:00-10:00 UTC; Off-peak = 0.5x.
RATE_CARDS = (
    ModelRate("deepseek-flash", "deepseek", "DeepSeek", 0.30, 0.006, 1.20, off_peak_multiplier=0.5),
    ModelRate("deepseek-v4-pro", "deepseek", "DeepSeek", 1.32, 0.044, 3.96, off_peak_multiplier=0.5),
    ModelRate("deepseek-chat", "deepseek", "DeepSeek", 0.28, 0.028, 0.42),
    ModelRate("deepseek-reasoner", "deepseek", "DeepSeek", 0.28, 0.028, 0.42),
    ModelRate("gpt-6.3-astra", "openai", "OpenAI", 8.00, 0.40, 40.00),
    ModelRate("gpt-6.2-astra", "openai", "OpenAI", 8.00, 0.40, 40.00),
    ModelRate("gpt-6.1-sol", "openai", "OpenAI", 2.00, 0.10, 10.00),
    ModelRate("gpt-6-luna", "openai", "OpenAI", 0.10, 0.01, 0.50),
    ModelRate("gemini-4-hydrogen", "google", "Google Gemini", 1.50, 0.075, 7.50, reasoning_added_to_output=True),
    ModelRate("gemini-3.8-flash", "google", "Google Gemini", 0.75, 0.0375, 3.75, reasoning_added_to_output=True),
    ModelRate("ollama-local", "ollama", "Ollama (Local)", 0.0, 0.0, 0.0, is_local=True),
)
_BY_CANONICAL = {card.canonical: card for card in RATE_CARDS}

# Phase/stage to Vietnamese activity label for per-activity breakdown.
ACTIVITY_LABELS = {
    "assistant_decide": ("gd1", "GĐ1 · Phân loại (Trợ lý)"),
    "assistant_live": ("gd1", "GĐ1 · Trích xuất (Trợ lý)"),
    "extract": ("gd1", "GĐ1 · Trích xuất"),
    "early": ("gd1", "GĐ1 · Lọc nhanh bước 0"),
    "code_repro": ("gd1", "GĐ1 · Kiểm mã (Code Repro)"),
    "pending_merge": ("gd1", "GĐ1 · Nối tin chờ"),
    "followup_confirm": ("gd1", "GĐ1 · Xác nhận bổ sung"),
    "assistant_shadow": ("gd1", "GĐ1 · Chạy thử (Shadow)"),
    "gd2_qa": ("gd2", "GĐ2 · Tái hiện QA"),
    "gd3_fix": ("gd3", "GĐ3 · Sửa mã"),
    "gd3_repair": ("gd3", "GĐ3 · Sửa lỗi CI"),
    "gd3_live": ("gd3", "GĐ3 · Kiểm website thật"),
}

BILLING_LABELS = {
    "api": "API trực tiếp",
    "oauth_equivalent": "Quy đổi API",
    "local": "Local ($0)",
    "zero": "0 token",
    "unknown": "Chưa có bảng giá",
    "unclassified": "Chưa rõ cách thanh toán",
}


STAGE_LABELS = {
    "gd1": "GĐ1 · Phân loại & Tiếp nhận",
    "gd2": "GĐ2 · Tái hiện QA",
    "gd3": "GĐ3 · Sửa mã & kiểm tra",
}

_GH_ISSUE_URL_RE = re.compile(r"^https?://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/issues/(\d+)(?:[/?#].*)?$", re.I)
_GH_REPO_NUM_RE = re.compile(r"^([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)#(\d+)$")
_TICKET_NUM_RE = re.compile(r"(?:^|/|ticket-|#)(\d+)$", re.I)


def normalize_ticket_ref(value):
    """Return (canonical_key, display_label, github_url) for merging GĐ1 & GĐ2 ticket costs."""
    raw = (value or "").strip()
    if not raw:
        return None, None, None
    m = _GH_ISSUE_URL_RE.match(raw)
    if m:
        repo, num = m.group(1), m.group(2)
        return f"{repo.lower()}#{num}", f"#{num}", f"https://github.com/{repo}/issues/{num}"
    m = _GH_REPO_NUM_RE.match(raw)
    if m:
        repo, num = m.group(1), m.group(2)
        return f"{repo.lower()}#{num}", f"#{num}", f"https://github.com/{repo}/issues/{num}"
    m = _TICKET_NUM_RE.search(raw)
    if m:
        num = m.group(1)
        return f"#{num}", f"#{num}", None
    return raw.lower(), raw, None


def activity_info(phase, stage=None):
    key = (phase or "").strip()
    if stage == "gd2" or key.startswith("gd2"):
        return "gd2", "gd2_qa", ACTIVITY_LABELS["gd2_qa"][1]
    if stage == "gd3" and key not in ACTIVITY_LABELS:
        return "gd3", key or "gd3", "GĐ3 · " + (key or "Khác")
    if key in ACTIVITY_LABELS:
        st, label = ACTIVITY_LABELS[key]
        return st, key, label
    return "gd1", key or "other", f"GĐ1 · {key}" if key else "GĐ1 · Khác"


def is_deepseek_peak(ts):
    """DeepSeek Peak: Mon-Fri 01:00-04:00 or 06:00-10:00 UTC."""
    if ts is None:
        return True
    try:
        dt = datetime.fromtimestamp(float(ts), tz=timezone.utc)
    except (OSError, OverflowError, TypeError, ValueError):
        return True
    if dt.weekday() >= 5:
        return False
    return (1 <= dt.hour < 4) or (6 <= dt.hour < 10)


_EFFORT = re.compile(r"-(?:xhigh|high|medium|low|n)\Z")


def normalize_model(model, provider=None):
    """Remove known routing namespaces, the actual vendor prefix and the effort of a built-in model.
    Preserve case and every other suffix: a dated or special variant can have its own price."""
    prov = (provider or "").strip().lower()
    raw = (model or "").strip()
    if prov == "ollama":
        return "ollama-local"
    if not raw:
        return None
    prefix, sep, rest = raw.partition(":")
    if sep and (prefix == prov or prefix in ("antigravity", "openai", "google", "deepseek", "codex")):
        raw = rest
    prefix, sep, rest = raw.partition("/")
    if sep and prefix in ("cx", "ag", "openai", "google", "gemini", "deepseek"):
        raw = rest
    if (not prov and raw.startswith(("qwen", "llama", "mistral", "gemma", "phi"))
            and re.search(r":[0-9]+(?:\.[0-9]+)?[bB]$", raw)):
        return "ollama-local"
    # The router puts the effort into the name of its model. It never changes the price of a token.
    base = _EFFORT.sub("", raw)
    return base if base in _BY_CANONICAL else raw or None


def connection(provider):
    return "codex" if provider in ("codex", "app_server", "codex_app_server") else provider


def billing_mode(provider, rate_card, total_tokens, auth=None):
    if total_tokens <= 0:
        return "zero"
    if (rate_card is not None and rate_card.is_local) or provider == "ollama":
        return "local"
    # How the connection is paid is independent of whether we know the model's price.
    return connection_mode(provider, auth)


def connection_mode(provider, auth=None):
    if auth in ("login", "key"):
        return "oauth_equivalent" if auth == "login" else "api"
    # Only single-method transports can be classified from an old provider name.
    if connection(provider) in ("codex", "antigravity"):
        return "oauth_equivalent"
    if provider in ("deepseek", "openai", "google", "router", "9router", "gemini"):
        return "api"
    return "unclassified"


class Catalog:
    """Immutable for one request. Equal start times resolve to the last approved version."""
    def __init__(self, versions=(), note=None):
        self.note = note
        self.baseline = _BY_CANONICAL.copy()
        self.timeline = {}
        self.backfill = {}
        for entry in versions:
            if entry.get("withdrawn"):
                continue
            model, platform = entry["model"], entry["platform"]
            base = _BY_CANONICAL.get(model)
            factor = base.off_peak_multiplier if base else (0.5 if platform == "deepseek" else 1.0)
            card = ModelRate(model, platform, entry["label"], *entry["prices"], factor, platform == "google")
            if entry["fill"] and not base:
                self.backfill.setdefault(model, (entry["at"], card))
            self.timeline.setdefault(model, []).append((entry["start"], card))
        for rows in self.timeline.values():
            rows.sort(key=lambda pair: pair[0])

    def at(self, model, ts):
        rows = self.timeline.get(model)
        if rows and ts is not None:
            i = bisect_right(rows, ts, key=lambda pair: pair[0])
            if i:
                return rows[i - 1][1]
        if ts is not None and model in self.backfill:
            saved_at, card = self.backfill[model]
            if ts < saved_at:
                return card
        return self.baseline.get(model)


_DEFAULT = Catalog()
_REQUEST = ContextVar("price_catalog", default=None)


@contextmanager
def request_catalog(load):
    # Lazy: static assets, login and non-cost pages never open the settings socket.
    token = _REQUEST.set([load, None])
    try:
        yield
    finally:
        _REQUEST.reset(token)


def current():
    request = _REQUEST.get()
    if request is None:
        return _DEFAULT
    if request[1] is None:
        request[1] = request[0]()
    return request[1]


def estimate_cost(
    provider,
    model,
    tokens_in=0,
    tokens_out=0,
    *,
    cache_hit=0,
    reasoning_tokens=0,
    ts=None,
    auth=None,
    catalog=None,
):
    """Estimate USD cost for a single run, step, or GĐ2 ticket turn."""
    t_in = max(0, int(tokens_in or 0))
    t_out = max(0, int(tokens_out or 0))
    t_cache = min(t_in, max(0, int(cache_hit or 0)))
    t_reas = max(0, int(reasoning_tokens or 0))

    canonical = normalize_model(model, provider)
    card = (catalog or current()).at(canonical, ts)

    billable_in_miss = max(0, t_in - t_cache)
    if card is not None and card.reasoning_added_to_output:
        billable_out = t_out + t_reas
    else:
        billable_out = max(t_out, t_reas) if t_out == 0 and t_reas > 0 else t_out

    total_tokens = t_in + billable_out
    mode = billing_mode(provider, card, total_tokens, auth)

    if total_tokens <= 0:
        return {
            "cost_usd": 0.0,
            "billing_mode": "zero",
            "billing_label": BILLING_LABELS["zero"],
            "pricing_model": canonical,
            "platform": card.platform if card else None,
            "platform_label": card.platform_label if card else None,
            "rate_in": card.input_per_1m if card else None,
            "rate_cache": card.cache_hit_per_1m if card else None,
            "rate_out": card.output_per_1m if card else None,
            "peak": None,
            "billable_in_miss": 0,
            "billable_cache_hit": 0,
            "billable_out": 0,
        }

    if card is None:
        return {
            "cost_usd": None,
            "billing_mode": mode,
            "billing_label": BILLING_LABELS[mode],
            "pricing_model": None,
            "platform": None,
            "platform_label": None,
            "rate_in": None,
            "rate_cache": None,
            "rate_out": None,
            "peak": None,
            "billable_in_miss": billable_in_miss,
            "billable_cache_hit": t_cache,
            "billable_out": billable_out,
        }

    peak = None
    mult = 1.0
    if card.off_peak_multiplier != 1.0:
        peak = is_deepseek_peak(ts)
        mult = 1.0 if peak else card.off_peak_multiplier

    rate_in = card.input_per_1m * mult
    rate_cache = card.cache_hit_per_1m * mult
    rate_out = card.output_per_1m * mult
    cost = (
        billable_in_miss * rate_in
        + t_cache * rate_cache
        + billable_out * rate_out
    ) / 1_000_000.0

    return {
        "cost_usd": round(cost, 8),
        "billing_mode": mode,
        "billing_label": BILLING_LABELS[mode],
        "pricing_model": card.canonical,
        "platform": card.platform,
        "platform_label": card.platform_label,
        "rate_in": round(rate_in, 6),
        "rate_cache": round(rate_cache, 6),
        "rate_out": round(rate_out, 6),
        "peak": peak,
        "billable_in_miss": billable_in_miss,
        "billable_cache_hit": t_cache,
        "billable_out": billable_out,
    }


def rate_cards_public(ts=None):
    catalog = current()
    return [
        {
            "model": card.canonical,
            "platform": card.platform,
            "platform_label": card.platform_label,
            "input_per_1m": card.input_per_1m,
            "cache_hit_per_1m": card.cache_hit_per_1m,
            "output_per_1m": card.output_per_1m,
            "off_peak_multiplier": card.off_peak_multiplier,
            "reasoning_added_to_output": card.reasoning_added_to_output,
            "is_local": card.is_local,
        }
        for name in dict.fromkeys((*catalog.baseline, *catalog.timeline))
        if (card := catalog.at(name, ts))
    ]

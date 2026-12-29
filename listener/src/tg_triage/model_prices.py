"""Whole public catalogues in, bounded price triples out. No Listener configuration or credentials."""
import json
import math
import os
from pathlib import Path
import re
import stat
import tempfile
import time
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler, Request

SOURCES = {
    "LiteLLM": "https://raw.githubusercontent.com/BerriAI/litellm/main/model_prices_and_context_window.json",
    "models.dev": "https://models.dev/api.json",
}
PLATFORMS = {"openai": "OpenAI", "anthropic": "Anthropic", "google": "Google Gemini", "deepseek": "DeepSeek"}
_PLATFORM_RE = re.compile(r"[a-z][a-z0-9_-]{0,30}")
_HEX_ID = re.compile(r"[a-f0-9]{8,64}")
FILE = Path("/run/tg-model-prices/prices.json")
ASKED = Path("/run/tg-triage-admin/prices-asked")
MAX_SOURCE = 16 * 1024 * 1024
MAX_FILE = 1024 * 1024
MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:@~-]*(?:/[A-Za-z0-9._:@~-]+)*")


def valid_model(name):
    return (isinstance(name, str) and 1 <= len(name) <= 128 and MODEL.fullmatch(name)
            and not any(part in (".", "..") for part in name.split("/")))


def amount(value):
    if type(value) not in (int, float) or not 0 <= value <= 100000 or not math.isfinite(value):
        raise ValueError("Giá phải từ 0 đến 100.000 USD.")
    return float(value)


def _object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError()
    return result


def decode(raw, limit):
    if len(raw) > limit:
        raise ValueError()
    data = json.loads(raw.decode("utf-8"), object_pairs_hook=_object, parse_constant=amount)
    if type(data) is not dict:
        raise ValueError()
    return data


def _entries(data, source):
    if source == "LiteLLM":
        for key, row in data.items():
            if not isinstance(row, dict):
                continue
            provider = row.get("litellm_provider")
            if provider not in ("openai", "gemini", "deepseek"):
                continue
            name = key.removeprefix(provider + "/")
            if "/" not in name:
                yield ("google" if provider == "gemini" else provider), name, [
                    row.get(k) for k in ("input_cost_per_token", "cache_read_input_token_cost", "output_cost_per_token")]
    else:
        for platform in PLATFORMS:
            for name, row in data.get(platform, {}).get("models", {}).items():
                if not isinstance(row, dict) or "/" in name or row.get("id", name) != name:
                    continue
                cost = row.get("cost")
                if isinstance(cost, dict):
                    yield platform, name, [cost.get(k) for k in ("input", "cache_read", "output")]


def parse(source, raw):
    rows = {}
    for platform, name, prices in _entries(decode(raw, MAX_SOURCE), source):
        if not valid_model(name) or prices[0] is None or prices[2] is None:
            continue
        if source == "LiteLLM":
            prices = [None if x is None else round(amount(x) * 1_000_000, 10) for x in prices]
        row = [platform, *[None if x is None else amount(x) for x in prices]]
        if name in rows and rows[name] != row:  # ambiguous direct aliases
            rows[name] = None
        else:
            rows[name] = row
    result = {key: row for key, row in rows.items() if row is not None}
    if not result or len(result) > 4000:
        raise ValueError()
    return result


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None


def fetch(url):
    # models.dev answers 403 to the default name of urllib.
    request = Request(url, headers={"User-Agent": "model-price-reader/1.0"})
    with build_opener(ProxyHandler({}), _NoRedirect()).open(request, timeout=25) as response:
        if response.status != 200:
            raise ValueError()
        return response.read(MAX_SOURCE + 1)


def collect(get=fetch):
    results = {}
    for source, url in SOURCES.items():
        try:
            results[source] = parse(source, get(url))
        except Exception:  # network, encoding or schema failure is local to this source
            results[source] = None
    return {"checked": int(time.time()), "sources": results}


def _valid_https(value):
    from urllib.parse import urlsplit
    if not isinstance(value, str) or not value or len(value) > 512:
        return False
    if re.search(r'[\s\\<>"\x00-\x1f\x7f]', value):
        return False
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        return False
    return bool(
        parsed.scheme == "https" and parsed.hostname and parsed.username is None
        and port != 0 and re.fullmatch(r"[A-Za-z0-9.-]+", parsed.hostname)
        and all(part and not part.startswith("-") and not part.endswith("-")
                for part in parsed.hostname.split("."))
    )


def _validate_v2(value):
    keys = {"version", "id", "status", "started_at", "checked", "agent", "requested", "sources", "results", "not_found", "error"}
    if value.keys() != keys or value["version"] != 2:
        raise ValueError()
    if not isinstance(value["id"], str) or not _HEX_ID.fullmatch(value["id"]):
        raise ValueError()
    if value["status"] not in ("running", "done", "failed"):
        raise ValueError()
    now_cap = time.time() + 300
    if type(value["started_at"]) is not int or not 0 < value["started_at"] <= now_cap:
        raise ValueError()
    if value["checked"] is not None and (type(value["checked"]) is not int or not 0 < value["checked"] <= now_cap):
        raise ValueError()
    agent = value["agent"]
    if (type(agent) is not dict or not {"model", "effort", "provider", "label"} <= agent.keys()
            or not all(isinstance(agent[k], str) and 0 < len(agent[k]) <= 160 for k in ("model", "effort", "provider", "label"))):
        raise ValueError()
    for field in ("requested", "not_found"):
        items = value[field]
        if type(items) is not list or len(items) > 200 or any(not valid_model(m) for m in items):
            raise ValueError()
    if value["error"] is not None and (not isinstance(value["error"], str) or len(value["error"]) > 120):
        raise ValueError()
    if type(value["sources"]) is not dict:
        raise ValueError()
    results = value["results"]
    if type(results) is not dict or len(results) > 200:
        raise ValueError()
    for name, entry in results.items():
        if (not valid_model(name) or type(entry) is not dict
                or entry.keys() != {"platform", "prices", "source"}):
            raise ValueError()
        plat = entry["platform"]
        if not isinstance(plat, str) or not _PLATFORM_RE.fullmatch(plat) or plat == "ollama":
            raise ValueError()
        pts = entry["prices"]
        if type(pts) is not list or len(pts) != 3:
            raise ValueError()
        amount(pts[0])
        if pts[1] is not None:
            amount(pts[1])
        amount(pts[2])
        if not _valid_https(entry["source"]):
            raise ValueError()
    return value


def validate(raw):
    value = decode(raw, MAX_FILE)
    if value.get("version") == 2:
        return _validate_v2(value)
    if (value.keys() != {"checked", "sources"} or type(value["checked"]) is not int
            or not 0 < value["checked"] <= time.time() + 300
            or type(value["sources"]) is not dict or value["sources"].keys() != SOURCES.keys()):
        raise ValueError()
    for rows in value["sources"].values():
        if rows is None:
            continue
        if not isinstance(rows, dict) or not 0 < len(rows) <= 4000:
            raise ValueError()
        for name, row in rows.items():
            if (not valid_model(name) or "/" in name or type(row) is not list or len(row) != 4
                    or row[0] not in PLATFORMS):
                raise ValueError()
            amount(row[1])
            if row[2] is not None:
                amount(row[2])
            amount(row[3])
    return value


def read():
    try:
        with os.fdopen(os.open(FILE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
            if stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                return validate(stream.read(MAX_FILE + 1))
    except (OSError, ValueError, TypeError, OverflowError, RecursionError, AttributeError):
        pass
    return {"checked": None, "sources": {}}


def ask(payload=None):
    cooldown = 15 if payload is not None else 60
    try:
        if 0 <= time.time() - ASKED.stat().st_mtime < cooldown:
            return False
    except FileNotFoundError:
        pass
    raw = (json.dumps(payload, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
           if payload is not None else b"1")
    with os.fdopen(os.open(ASKED, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600), "wb") as stream:
        stream.write(raw)
        stream.flush()
    return True


def main():
    raw = json.dumps(collect(), separators=(",", ":"), allow_nan=False).encode()
    validate(raw)
    fd, name = tempfile.mkstemp(dir=FILE.parent)
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(raw)
            output.flush()
            os.fchmod(fd, 0o644)
        os.replace(name, FILE)
    finally:
        Path(name).unlink(missing_ok=True)


if __name__ == "__main__":
    main()

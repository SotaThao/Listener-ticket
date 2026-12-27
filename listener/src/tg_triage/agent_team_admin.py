"""The five-bot system on the Admin page. Its rules and its data belong to agent-team/core; this only asks that program.

Without AGENT_TEAM_FILE there is no such system here, and Admin is exactly what it was.
"""
from datetime import datetime, timedelta, timezone
import json
import logging
import math
import os
from pathlib import Path
import subprocess
from urllib.parse import parse_qs

from . import pricing_catalog

LOG = logging.getLogger(__name__)
LIMIT = 4 << 20
# Giving a permission, starting again, opening a channel, letting a machine in or out, adding or removing keys/connections/projects, and choosing report chat always ask for the password.
ALWAYS_ASK = frozenset((
    "uy-quyen", "uy-quyen-nhanh", "chay-lai", "kenh",
    "may-them", "may-duyet", "may-go",
    "gh-bat-dau", "gh-khoa", "gh-go",
    "ket-noi-them", "ket-noi-go", "bao-cao-chon",
    "du-an-luu", "du-an-bo", "tk-them",
))
# The next steps of a Telegram login (only work with the random `phien`), plus read-only group discovery from connected accounts.
NEVER_ASK = frozenset(("tk-ma", "tk-mat-khau", "tk-huy", "kenh-quet"))
# Explicit allowlist of commands whose non-secret `ket_qua` is returned to the Admin page as `result`.
RESULT_ACTIONS = frozenset((
    "gh-bat-dau", "gh-khoa", "gh-kiem", "gh-go", "gh-huy",
    "ket-noi-them", "ket-noi-kiem", "ket-noi-go", "kenh-quet",
    "bao-cao-chon", "bao-cao-gio", "bao-cao-thu", "bao-cao-tat",
    "du-an-doc", "du-an-luu", "du-an-bo",
    "he-chay-lai",
    "tk-them", "tk-ma", "tk-mat-khau", "tk-huy",
))


class Unavailable(Exception):
    pass


class AgentTeam:
    def __init__(self, file, program, node="node"):
        self.file, self.program, self.node = Path(file), Path(program), node

    @property
    def home(self):
        return self.file.parent

    def ask(self, **request):
        env = {"PATH": os.environ.get("PATH", os.defpath), "LANG": "C.UTF-8", "NODE_NO_WARNINGS": "1"}
        if "HOME" in os.environ:
            env["HOME"] = os.environ["HOME"]
        if os.name == "nt":
            env["SystemRoot"] = os.environ["SystemRoot"]
            # SQLite may need temporary files to sort a large queue.
            env.update({key: os.environ[key] for key in ("TEMP", "TMP") if key in os.environ})
        try:
            done = subprocess.run([self.node, os.fspath(self.program), os.fspath(self.file)], input=json.dumps(request).encode(),
                                  capture_output=True, timeout=20, env=env)
            if done.stderr:  # it holds no ticket text: only the stack of an unexpected error
                LOG.warning("agent team: %s", done.stderr[-2000:].decode("utf-8", "replace"))
            if len(done.stdout) > LIMIT:
                raise ValueError("too long")
            answer = json.loads(done.stdout)
            if type(answer["ok"]) is not bool:
                raise ValueError("answer")
            return answer
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
            LOG.warning("agent team unavailable exception=%s", type(error).__name__)
            raise Unavailable() from None


def configured(env=os.environ):
    if not env.get("AGENT_TEAM_FILE"):
        return None
    return AgentTeam(env["AGENT_TEAM_FILE"], env.get("AGENT_TEAM_PROGRAM", "/opt/agent-team/core/owner.mjs"), env.get("AGENT_TEAM_NODE", "node"))


_BOT_LABELS = {
    "listener": "Listener",
    "ba": "BA",
    "dev": "DEV",
    "qa": "QA & Release",
    "giao": "QA & Release",
    "dieu-phoi": "Điều phối",
    "bot-orca": "Bot Orca",
}
_TOKENS = ("tokens_in", "cache_hit_tokens", "tokens_out", "reasoning_tokens")
_COSTS = ("cost_usd", "api_cost_usd", "oauth_equivalent_usd")
_VN_TZ = timezone(timedelta(hours=7))


def _ts(value):
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) and num >= 0 else None


def _bounded(raw, minimum, maximum):
    if not raw or not raw.strip().isdigit():
        raise ValueError()
    num = int(raw.strip())
    if not (minimum <= num <= maximum):
        raise ValueError()
    return num


def _tally(**names):
    return dict(names, turns=0, model_turns=0, zero_token_turns=0, **dict.fromkeys(_TOKENS, 0), **dict.fromkeys(_COSTS, 0.0))


def _count(row, turn, est):
    row["turns"] += 1
    row["zero_token_turns" if est["billing_mode"] == "zero" else "model_turns"] += 1
    for name in _TOKENS:
        row[name] += turn[name]
    if est["cost_usd"] is not None:
        row["cost_usd"] += est["cost_usd"]
        kind = {"api": "api_cost_usd", "oauth_equivalent": "oauth_equivalent_usd"}.get(est["billing_mode"])
        if kind:
            row[kind] += est["cost_usd"]


def _close(row):
    for name in _COSTS:
        row[name] = round(row[name], 6)
    row["cache_hit_rate"] = round(row["cache_hit_tokens"] / row["tokens_in"] * 100.0, 1) if row["tokens_in"] else 0.0
    row["avg_cost_usd"] = round(row["cost_usd"] / row["model_turns"], 6) if row["model_turns"] else 0.0
    return row


def costs_view(home, query, now):
    """Estimate Agent system model usage and USD cost strictly from <home>/usage.jsonl."""
    params = parse_qs(query or "", keep_blank_values=True, max_num_fields=16)
    days = _bounded(params.get("days", ["7"])[0], 0, 3650)
    bot_filter = params.get("bot", ["all"])[0].strip().lower()
    if bot_filter not in ("all", *_BOT_LABELS):
        raise ValueError()
    cutoff = None if days == 0 else now - days * 86400
    path = Path(home) / "usage.jsonl"
    turns = []
    if path.exists():
        try:
            with path.open("r", encoding="utf-8", errors="replace") as stream:
                for line in stream:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        entry = json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(entry, dict):
                        continue
                    ts = _ts(entry.get("ts"))
                    if ts is None or (cutoff is not None and ts < cutoff):
                        continue
                    bot = str(entry.get("stage") or entry.get("phase") or "unknown").strip().lower()
                    if bot == "giao":
                        bot = "qa"
                    if bot_filter != "all" and bot != bot_filter:
                        continue
                    turns.append({
                        "ts": ts,
                        "bot": bot,
                        "provider": entry.get("provider"),
                        "model": entry.get("model"),
                        "ticket_key": str(entry.get("ticket_key") or ""),
                        "ticket_ref": entry.get("ticket_ref") or entry.get("ticket_key") or "",
                        **{name: int(entry.get(name) or 0) for name in _TOKENS},
                    })
        except OSError:
            turns = []
    turns.sort(key=lambda item: item["ts"], reverse=True)

    total = _tally()
    unknown = 0
    by_bot, by_model, by_ticket, by_day = {}, {}, {}, {}
    for turn in turns:
        est = pricing_catalog.estimate_cost(
            turn["provider"], turn["model"], turn["tokens_in"], turn["tokens_out"],
            cache_hit=turn["cache_hit_tokens"], reasoning_tokens=turn["reasoning_tokens"], ts=turn["ts"],
        )
        cost, mode = est["cost_usd"], est["billing_mode"]
        unknown += mode == "unknown"
        bot = turn["bot"]
        brow = by_bot.setdefault(bot, _tally(bot=bot, bot_label=_BOT_LABELS.get(bot, bot)))
        day_key = datetime.fromtimestamp(turn["ts"], tz=_VN_TZ).strftime("%Y-%m-%d")
        drow = by_day.setdefault(day_key, _tally(day=day_key, label=datetime.fromtimestamp(turn["ts"], tz=_VN_TZ).strftime("%d/%m")))
        for row in (total, brow, drow):
            _count(row, turn, est)
        if mode != "zero":
            model_name = est["pricing_model"] or turn["model"] or "Chưa rõ"
            prov_name = turn["provider"] or est["platform"] or "unknown"
            mrow = by_model.setdefault((prov_name, model_name, mode), _tally(
                provider=prov_name, model=model_name,
                platform_label=est["platform_label"] or prov_name,
                billing_mode=mode, billing_label=est["billing_label"],
            ))
            _count(mrow, turn, est)
        t_ref = str(turn["ticket_ref"] or "").strip()
        t_key = str(turn["ticket_key"] or "").strip()
        if t_ref or t_key:
            key = t_key or t_ref
            trow = by_ticket.setdefault(key, _tally(ticket_key=t_key, ticket_ref=t_ref or f"#{t_key}", latest_ts=turn["ts"]))
            if turn["ts"] > trow["latest_ts"]:
                trow["latest_ts"] = turn["ts"]
            _count(trow, turn, est)

    def by_cost(rows):
        return sorted(map(_close, rows.values()), key=lambda row: (row["cost_usd"], row["turns"]), reverse=True)

    _close(total)
    trend = [_close(by_day[k]) for k in sorted(by_day.keys())[-14:]]
    return {
        "summary": {
            "days": days,
            "bot": bot_filter,
            "total_cost_usd": total["cost_usd"],
            "total_turns": total["turns"],
            "unknown_model_turns": unknown,
            "avg_cost_per_model_turn": total["avg_cost_usd"],
            **{name: total[name] for name in ("api_cost_usd", "oauth_equivalent_usd", "model_turns",
                                              "zero_token_turns", "cache_hit_rate", *_TOKENS)},
        },
        "by_day": trend,
        "by_bot": by_cost(by_bot),
        "by_model": by_cost(by_model),
        "by_ticket": by_cost(by_ticket)[:20],
        "notes": [
            "Chi phí được ước tính theo bảng giá niêm yết của từng model từ tệp usage.jsonl của Agent system.",
            "Token của lượt sửa chạy qua Orca trên máy trạm chưa được Orca báo nên chưa cộng vào chi phí.",
        ],
    }

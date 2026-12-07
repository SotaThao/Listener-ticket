"""Daily Code Repro report from a read-only copy of the Listener database.

Counts, outcome codes, conclusion codes and durations only. It never selects chat text, code,
Evidence, issue bodies or credentials, and never creates a Store or writes a row. From a run's
stored result it reads the single `conclusion` field and prints it only when it is one of the
contract values; anything else is counted as `other`. Tool calls come from the Code Repro rows of the
classification capture (phase `code_repro`): only the tool name, the error code and the step kind
(`phase` of the stored result) are read, as counts.
A missing table or column prints n/a for that figure instead of failing.
"""
import argparse
import math
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

PROVIDER = 'app_server'
OUTCOME = re.compile(r'[a-z][a-z0-9_]{0,39}')
TOOL_ERROR = re.compile(r'[a-z][a-z0-9_]{0,39}(?::[a-z][a-z0-9_]{0,39})?')  # code or code:detail
CAPTURE_PHASE = 'code_repro'  # classification_runs.phase written by code_repro_trace
CONCLUSIONS = ('matched', 'located', 'need_info', 'not_found')  # evidence_format conclusion enum
NA = 'n/a'


def open_readonly(path):
    database = sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True, timeout=5)
    database.execute('PRAGMA query_only=ON')
    return database


def query(database, sql, parameters=()):
    """Rows, or None when the table/column of this figure does not exist in this database."""
    try:
        return database.execute(sql, parameters).fetchall()
    except sqlite3.OperationalError:
        return None


def outcome_label(value):
    return value if isinstance(value, str) and OUTCOME.fullmatch(value) else 'other'


def tool_error_label(value):
    return 'ok' if value is None else value if isinstance(value, str) and TOOL_ERROR.fullmatch(value) else 'other'


def conclusion_label(value):
    return value if isinstance(value, str) and value in CONCLUSIONS else 'other'


def percentile(values, fraction):
    ordered = sorted(values)
    return ordered[max(0, math.ceil(fraction * len(ordered)) - 1)]


def seconds(started, finished):
    try:
        delta = datetime.fromisoformat(finished) - datetime.fromisoformat(started)
    except (TypeError, ValueError):
        return None
    value = delta.total_seconds()
    return value if value >= 0 else None


def gather(database, now, days):
    since = now.astimezone(timezone.utc) - timedelta(days=days)
    iso = since.isoformat(timespec='microseconds')
    report = {}
    rows = query(database, "SELECT substr(finished_at,1,10), outcome, count(*) FROM code_repro_runs "
                           "WHERE finished_at >= ? GROUP BY 1, 2", (iso,))
    if rows is None:
        report['runs'] = None
    else:
        runs = defaultdict(Counter)
        for day, outcome, count in rows:
            runs[day][outcome_label(outcome)] += count
        report['runs'] = runs
    # Only the conclusion field of a stored result is read; a result that is not valid JSON counts as other.
    rows = query(database, "SELECT substr(finished_at,1,10), "
                           "CASE WHEN json_valid(result) THEN json_extract(result, '$.conclusion') END, count(*) "
                           "FROM code_repro_runs WHERE result IS NOT NULL AND finished_at >= ? GROUP BY 1, 2", (iso,))
    if rows is None:
        report['conclusions'] = None
    else:
        conclusions = defaultdict(Counter)
        for day, conclusion, count in rows:
            conclusions[day][conclusion_label(conclusion)] += count
        report['conclusions'] = conclusions
    rows = query(database, "SELECT substr(finished_at,1,10), started_at, finished_at FROM code_repro_runs "
                           "WHERE finished_at >= ?", (iso,))
    if rows is None:
        report['timing'] = None
    else:
        timing = defaultdict(list)
        for day, started, finished in rows:
            value = seconds(started, finished)
            if value is not None:
                timing[day].append(value)
        report['timing'] = timing
    rows = query(database, "SELECT date(ts,'unixepoch'), outcome, count(*) FROM model_usage "
                           "WHERE provider = ? AND ts >= ? GROUP BY 1, 2", (PROVIDER, since.timestamp()))
    if rows is None:
        report['usage'] = None
    else:
        usage = defaultdict(Counter)
        for day, outcome, count in rows:
            usage[day][outcome_label(outcome)] += count
        report['usage'] = usage
    # Tool calls of the Code Repro runs recorded in the classification capture: counts only. The
    # result's phase is the single field read from result_json; the rest of it is never selected.
    rows = query(database, "SELECT date(r.created_at,'unixepoch'), "
                           "CASE WHEN json_valid(t.result_json) THEN json_extract(t.result_json, '$.phase') END, "
                           "t.tool, t.error, count(*) "
                           "FROM classification_tool_calls t JOIN classification_runs r ON r.run_id = t.run_id "
                           "WHERE r.phase = ? AND r.created_at >= ? GROUP BY 1, 2, 3, 4",
                 (CAPTURE_PHASE, since.timestamp()))
    if rows is None:
        report['tools'] = None
    else:
        tools = defaultdict(lambda: defaultdict(Counter))
        for day, phase, tool, error, count in rows:
            tools[day][(outcome_label(phase), outcome_label(tool))][tool_error_label(error)] += count
        report['tools'] = tools
    # A repro job is parked behind an intent; the issue exists once the intent is proven or done.
    rows = query(database, "SELECT substr(j.created_at,1,10), count(*) FROM code_repro_jobs j "
                           "JOIN rules_creation_intents i ON i.intent_id = j.intent_id "
                           "WHERE j.kind = 'create' AND i.write_kind = 'create' "
                           "AND i.state IN ('issue_proven','done') AND j.created_at >= ? GROUP BY 1", (iso,))
    report['issues'] = None if rows is None else dict(rows)
    rows = query(database, "SELECT substr(published_at,1,10), count(*) FROM code_repro_runs "
                           "WHERE published_at IS NOT NULL AND published_at >= ? GROUP BY 1", (iso,))
    report['published'] = None if rows is None else dict(rows)
    return report


def counts(counter):
    return ' '.join(f'{name}={counter[name]}' for name in sorted(counter)) or '-'


def conclusion_shares(counter):
    total = sum(counter.values())
    shares = ' '.join(f'{name}={counter[name]} ({100 * counter[name] / total:.1f}%)'
                      for name in (*CONCLUSIONS, 'other'))
    return f'n={total} {shares}'


def render(report, days):
    lines = [f'Code Repro report, last {days} day(s), UTC dates']
    sections = (
        ('runs', 'Code repro runs by outcome', lambda value: counts(value)),
        ('usage', f'model_usage provider={PROVIDER} by outcome (rate_limited, auth are the stop signals)',
         lambda value: counts(value) + ' | rate_limited={} auth={}'.format(
             value.get('rate_limited', 0), value.get('auth', 0))),
    )
    for key, title, show in sections:
        lines += ['', title]
        if report[key] is None:
            lines.append(f'  {NA}')
        for day in sorted(report[key] or ()):
            lines.append(f'  {day}  {show(report[key][day])}')
        if report[key] is not None and not report[key]:
            lines.append('  none')
    lines += ['', 'Conclusion share of runs with a stored result (matched, located, need_info, not_found)']
    if report['conclusions'] is None:
        lines.append(f'  {NA}')
    else:
        lines += [f'  {day}  {conclusion_shares(report["conclusions"][day])}'
                  for day in sorted(report['conclusions'])] or ['  none']
    lines += ['', 'Run duration, seconds (finished_at - started_at)']
    if report['timing'] is None:
        lines.append(f'  {NA}')
    else:
        for day in sorted(report['timing']):
            values = report['timing'][day]
            lines.append(f'  {day}  n={len(values)} p50={percentile(values, 0.5):.1f} p95={percentile(values, 0.95):.1f}')
        if not report['timing']:
            lines.append('  none')
    lines += ['', 'Tool calls in the Code Repro capture, by step kind (phase), tool and error (counts only)']
    if report['tools'] is None:
        lines.append(f'  {NA}')
    else:
        for day in sorted(report['tools']):
            for (phase, tool), errors in sorted(report['tools'][day].items()):
                lines.append(f'  {day}  {phase} {tool}: {counts(errors)}')
        if not report['tools']:
            lines.append('  none')
    for key, title in (('issues', 'Issues created from repro jobs (intent issue_proven or done)'),
                       ('published', 'Runs with published Evidence')):
        lines += ['', title]
        if report[key] is None:
            lines.append(f'  {NA}')
        else:
            lines += [f'  {day}  {report[key][day]}' for day in sorted(report[key])] or ['  none']
    return '\n'.join(lines)


def positive_days(value):
    number = int(value)
    if not 1 <= number <= 365:
        raise argparse.ArgumentTypeError('--days must be between 1 and 365')
    return number


def main(argv=None, *, now=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--db', required=True, type=Path, help='SQLite file, opened mode=ro')
    parser.add_argument('--days', type=positive_days, default=1, help='window in days (default 1)')
    args = parser.parse_args(argv)
    try:
        with closing(open_readonly(args.db)) as database:
            print(render(gather(database, now or datetime.now(timezone.utc), args.days), args.days))
    except sqlite3.Error:
        print('Cannot open the database read-only', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

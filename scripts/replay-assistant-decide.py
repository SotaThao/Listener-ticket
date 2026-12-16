#!/usr/bin/env python3
"""Compare the assistant with classification history from a standalone SQLite copy.

The assistant under test is the production one: the decide turn over the Codex App Server
(`[assistant.app_server]`), with no router and no DeepSeek fallback (this tool measures the App Server alone).

What leaves this machine: a live run (no injected runtime) sends the text of every replayed batch (chat
messages, read-only tool results, never images) to OpenAI through the relay socket and the bot's OAuth account,
and spends its quota. It needs `--confirm-remote` and prints that notice first. Nothing here calls Telegram,
GitHub, DeepSeek or the router, and nothing is written to the database copy.

The output file holds ids, recorded and replayed states, templates, per-call provider/model/error codes,
token counts and guard names. Never chat text, raw model output or credentials. It is a NEW file, created
exclusively with mode 0600 and kept open for the whole invocation (`--compare` writes both passes through it).

Cohort (fixed from the copy alone, before any provider call; `--cohort-only` stops there). One decide batch per
unique (chat, fingerprint); its latest run is the baseline. A batch is COMPARABLE, and may count toward a gate,
only when the copy PROVES that the replay gives the model the same input the baseline had. The audit does not
record a complete input snapshot. Even a batch without earlier messages may have seen other messages, topics
or GitHub tool results. Existing copies therefore have no provably comparable batches. Each batch is excluded
from the gate with its reason counted and
reported by baseline state: superseded, a baseline that is not a decision (HOLD, ESCALATED, missing, unknown), a
multi-group baseline, APPEND, a batch that named a ticket or saw ticket candidates, image, document and reply
batches, another rules fingerprint, runs of other phases, a batch that cannot be serialized, and
`input_not_provable` (the baseline's complete input and tool evidence cannot be established).
The gate reports zero coverage and `insufficient` before any
provider call. The Owner chooses `--limit` and, for a gate, both `--min-agreement` and `--min-samples`: neither
has a default, and nothing here lowers them to reach a sample.

`--diagnostic-reconstructed` additionally replays the `input_not_provable` batches with history rebuilt from the
copy. Their result is DIAGNOSTIC ONLY: never comparable, never in a denominator or a floor, reported on its own,
and refused together with a gate (`--min-agreement`/`--min-samples`).
"""

import argparse
import copy
from collections import Counter
from contextlib import closing
from dataclasses import replace
from importlib import import_module
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import sqlite3
import stat
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
p8 = import_module('eval-assistant-p8')

from tg_triage.assistant_contract import PHASE_DECIDE, STATES
from tg_triage.store import Store, _to_message


LIVE_ROOT = PurePosixPath('/var/lib/agentfleet/tg')


class ReplayInputError(ValueError):
    pass


class ReplayGateError(Exception):
    """The replay finished, but the Owner's gate is not met: too few samples or agreement below the threshold."""

    def __init__(self, agreement, threshold, samples, minimum):
        shown = 'n/a' if agreement is None else f'{agreement:.1%}'
        reasons = []
        if samples < minimum:
            reasons.append(f'only {samples} comparable samples, fewer than the minimum {minimum}')
        if agreement is None or agreement < threshold:
            reasons.append(f'agreement {shown} is below the threshold {threshold:.1%}')
        super().__init__('Replay gate not met: ' + '; '.join(reasons))


def _gate_combine(errors):
    """One error for several passes, each named by its pack mode (the message holds counts only)."""
    combined = ReplayGateError.__new__(ReplayGateError)
    Exception.__init__(combined, '; '.join(f"[{getattr(error, 'mode', '?')}] {error}" for error in errors))
    return combined


ReplayGateError.combine = staticmethod(_gate_combine)


def unit_interval(value):
    """A finite number in [0, 1]: NaN, infinities and anything outside are refused (argparse type and API)."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError('expected a number between 0 and 1') from None
    if not math.isfinite(number) or not 0.0 <= number <= 1.0:
        raise argparse.ArgumentTypeError('expected a finite number between 0 and 1')
    return number


def positive_count(value):
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError('expected a whole number of at least 1') from None
    if isinstance(value, bool) or number < 1 or (isinstance(value, float) and value != number):
        raise argparse.ArgumentTypeError('expected a whole number of at least 1')
    return number


def validate_gate(min_agreement, min_samples, limit):
    """Before any sample is read or anything leaves the machine. The gate is the Owner's: both numbers are
    given together or not at all, and there is no default for either."""
    if limit is not None and (type(limit) is not int or limit < 1):
        raise ReplayInputError('The replay limit must be a positive whole number.')
    if (min_agreement is None) != (min_samples is None):
        raise ReplayInputError('A gate needs both --min-agreement and --min-samples (the Owner sets each).')
    try:
        if min_agreement is not None:
            min_agreement = unit_interval(min_agreement)
        if min_samples is not None:
            min_samples = positive_count(min_samples)
    except argparse.ArgumentTypeError as error:
        raise ReplayInputError('Replay gate: ' + str(error)) from None
    return min_agreement, min_samples


def _live_path(path):
    posix = path.as_posix()
    if path.drive:
        posix = posix.removeprefix(path.drive.replace('\\', '/')).casefold()
    return PurePosixPath(posix).is_relative_to(LIVE_ROOT)


def _copy_path(path):
    candidate = Path(path).expanduser()
    if _live_path(candidate) or _live_path(candidate.resolve()):
        raise ReplayInputError('Replay refuses the live database path. Pass a SQLite copy outside /var/lib/agentfleet/tg.')
    source = candidate.resolve()
    if not source.is_file():
        raise ReplayInputError('Replay requires an existing SQLite copy.')
    if source.stat().st_nlink > 1:
        # A hard link is another name for the same file: resolve() cannot see it, and the live database could be
        # the other name. Only an independent copy (for example `sqlite3 <DB> ".backup <COPY>"`) is accepted.
        raise ReplayInputError('Replay requires an independent SQLite copy, not a file with several names (hard link).')
    wal = Path(str(source) + '-wal')
    if wal.exists() and wal.stat().st_size:
        raise ReplayInputError('Replay requires a standalone SQLite backup with its WAL checkpointed.')
    return source


def _is_link(path):
    """A symlink (also a dangling one) or, on Windows, a junction: another name for some other place."""
    junction = getattr(os.path, 'isjunction', None)
    return os.path.islink(path) or bool(junction and junction(path))


def _output_path(path, source, config_path):
    """The path to create, and nothing created yet.

    The name the user gave is kept for the exclusive create (`O_EXCL|O_NOFOLLOW` then refuses a link at that
    name, dangling or not, instead of creating its target). Only the directory part is resolved, so an alias of the
    directory leads to the real directory; the fully resolved path is used for the protected-zone checks only."""
    given = Path(path).expanduser()
    if given.name in ('', '.', '..'):
        raise ReplayInputError('Replay output must name a new file.')
    output = given.parent.resolve() / given.name  # lexical final name, real directory
    followed = output.resolve()  # where a link at that name would lead (even if nothing is there yet)
    protected = [source, Path(config_path).resolve()]
    protected.extend(Path(str(source) + suffix) for suffix in ('-wal', '-shm', '-journal'))
    for candidate in (output, followed):
        if (_live_path(candidate) or candidate in protected or
                (candidate.exists() and any(item.exists() and candidate.samefile(item) for item in protected))):
            raise ReplayInputError('Replay output must be separate from the database, its sidecars, and the config.')
    if _is_link(output):
        raise ReplayInputError('Replay output must be a new file, not a link (symlink or junction).')
    if output.exists() and output.is_file() and output.stat().st_nlink > 1:
        # Writing it would also change every other name of the file, which may be a live file.
        raise ReplayInputError('Replay output must not be an existing file with several names (hard link).')
    return output


class ResultFile:
    """The result file of one invocation: created exclusively, private, regular, and kept open for every pass.

    It is created only once the cohort is fixed and before the first provider call, never overwritten or appended
    to by path (an existing file, a symlink or a junction at that path is refused), and `--compare` writes its
    second pass through the same descriptor."""

    def __init__(self, path, source, config_path):
        self.path = _output_path(path, source, config_path)
        self._file = None

    def file(self):
        if self._file is None:
            flags = (os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0)
                     | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_CLOEXEC', 0))
            try:
                descriptor = os.open(self.path, flags, 0o600)  # POSIX mode 0600 (the umask can only narrow it)
            except FileExistsError:
                raise ReplayInputError('Replay output already exists; choose a new file name.') from None
            except OSError:
                raise ReplayInputError('Replay output cannot be created here.') from None
            try:
                info = os.fstat(descriptor)
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    raise ReplayInputError('Replay output must be a new regular file with one name.')
                if hasattr(os, 'geteuid') and info.st_uid != os.geteuid():
                    raise ReplayInputError('Replay output must belong to the account running replay.')
                if hasattr(os, 'fchmod'):
                    os.fchmod(descriptor, 0o600)
                self._file = os.fdopen(descriptor, 'w', encoding='utf-8', newline='\n')
            except BaseException:
                if self._file is None:
                    os.close(descriptor)
                raise
        return self._file

    def write(self, row):
        handle = self.file()
        handle.write(json.dumps(row, ensure_ascii=False) + '\n')
        handle.flush()

    def close(self):
        if self._file is not None:
            self._file.close()
            self._file = None


def _sources(db, run):
    if run['id_space'] != 'message':
        return (), 'legacy_id_space'
    try:
        ids = json.loads(run['message_ids'])
    except (TypeError, ValueError):
        return (), 'invalid_message_ids'
    if (not isinstance(ids, list) or not ids
            or any(type(mid) is not int or not 0 < mid < 2**63 for mid in ids)
            or len(set(ids)) != len(ids)):
        return (), 'invalid_message_ids'
    rows = [db.execute('SELECT * FROM messages WHERE chat_id=? AND message_id=?',
                       (run['chat_id'], mid)).fetchone() for mid in ids]
    if any(row is None for row in rows):
        return (), 'missing_source'
    return tuple(_to_message(row) for row in rows), None


BASELINE_EXCLUDED = {
    None: 'baseline_missing', 'HOLD': 'baseline_not_a_decision', 'ESCALATED': 'baseline_not_a_decision',
    'SUPERSEDED': 'superseded', 'MULTI': 'multi_group_baseline',
    'APPEND': 'append_needs_ticket_evidence', 'APPEND_CLOSED': 'append_needs_ticket_evidence',
}


def _needs_ticket_evidence(run):
    """The recorded decision saw ticket candidates (or named an existing ticket) that the replay cannot rebuild.

    `ticket_ref` of a READY run is the ticket created AFTER the decision (the audit links it once the issue
    exists): it is an output, not input evidence. For any other state a recorded reference was known beforehand.
    Candidates are recorded per group only when there were any, so an `outcomes_json` that parses and shows none is
    proof of none; a missing or unreadable one proves nothing."""
    if run['ticket_ref'] and run['final_state'] != 'READY':
        return True
    try:
        outcomes = json.loads(run['outcomes_json'])
    except (TypeError, ValueError):
        return True  # unreadable evidence is not evidence
    if not isinstance(outcomes, list):
        return True
    return any(isinstance(group, dict) and (group.get('recent_ticket_candidates') or group.get('question_candidate_numbers'))
               for group in outcomes)


def _read_context(db, snapshot, sources):
    """The read-only history production gave this batch, rebuilt from the immutable `messages` rows of the copy.

    It is the same rule as `Store.autonomous_read_context` for a batch without replies: the newest messages of the
    chat before the first source (at most 40 looked at, 8 kept, none received after the earliest source). It is
    empty when the rules snapshot has no extensions, exactly as in production."""
    from tg_triage.store import _aware, _to_message

    if not snapshot.extensions or not sources:
        return ()
    first = min(sources, key=lambda m: m.message_id)
    cutoff = min(_aware(m.received_at) for m in sources)
    rows = db.execute('SELECT * FROM messages WHERE chat_id=? AND message_id<? ORDER BY message_id DESC LIMIT 40',
                      (first.chat_id, first.message_id)).fetchall()
    messages = [_to_message(row) for row in rows]
    return tuple(reversed([m for m in messages if _aware(m.received_at) <= cutoff][:8]))


def _exclusion(original, run, snapshot):
    """(reason, sources, read_context, history) for one unique batch. `reason` is None only when the copy PROVES
    the replay input equals the baseline's: `history == 'proven'`. The first matching reason wins.

    Historical rows lack a complete snapshot of the tool inputs/results. Even if history rebuilds to an empty
    tuple, the baseline could have read messages outside that window, topics or tickets."""
    state = run['final_state']
    if state in BASELINE_EXCLUDED:
        return BASELINE_EXCLUDED[state], (), (), None
    if state not in STATES:
        return 'baseline_unknown_state', (), (), None
    if run['id_space'] != 'message':
        return 'legacy_id_space', (), (), None
    if _needs_ticket_evidence(run):
        return 'needs_ticket_evidence', (), (), None
    if run['rules_fingerprint'] != snapshot.fingerprint:
        return 'rules_changed_since_baseline', (), (), None  # another rule set may have shaped its input
    if run['image_ids'] not in (None, '', '[]'):
        return 'image_case_without_pixels', (), (), None  # the pixels are gone: the caption alone is another case
    sources, reason = _sources(original, run)
    if reason:
        return reason, (), (), None
    if any(message.has_image or message.has_document for message in sources):
        return ('image_case_without_pixels' if any(m.has_image for m in sources) else 'document_case'), (), (), None
    if any(message.reply_to_id is not None for message in sources):
        return 'needs_reply_target_evidence', (), (), None
    return 'input_not_provable', sources, _read_context(original, snapshot, sources), 'reconstructed'


class Cohort:
    """The replay dataset, fixed from the copy alone, before the first provider call."""

    def __init__(self):
        self.scanned_runs = 0
        self.other_phase_runs = 0
        self.unique_batches = 0
        self.excluded = Counter()
        self.eligible = []  # (run, sources, read_context, history), newest first, one per unique batch
        self.diagnostic = []  # input_not_provable batches with rebuilt history: for --diagnostic-reconstructed only
        self.by_state = {}  # baseline state -> {'unique': n, 'eligible': n, 'excluded': Counter()}

    def state(self, name):
        return self.by_state.setdefault(name or 'UNRECORDED', dict(unique=0, eligible=0, excluded=Counter()))

    def exclude(self, run, reason):
        self.excluded[reason] += 1
        self.state(run['final_state'])['excluded'][reason] += 1

    def report(self, selected):
        eligible = len(self.eligible)
        coverage = eligible / self.unique_batches if self.unique_batches else None
        return dict(scanned_runs=self.scanned_runs, other_phase_runs=self.other_phase_runs,
                    unique_batches=self.unique_batches, eligible=eligible, selected=selected,
                    excluded=dict(sorted(self.excluded.items())),
                    coverage=None if coverage is None else round(coverage, 4),
                    history=dict(sorted(Counter(item[3] for item in self.eligible).items())),
                    diagnostic_candidates=len(self.diagnostic),
                    by_state={name: dict(unique=info['unique'], eligible=info['eligible'],
                                         coverage=round(info['eligible'] / info['unique'], 4) if info['unique'] else None,
                                         excluded=dict(sorted(info['excluded'].items())))
                              for name, info in sorted(self.by_state.items())})


def select_cohort(original, snapshot):
    """One decide batch per unique (chat, fingerprint): the latest run is its baseline. Only text batches whose
    input the copy proves equal to the baseline's are eligible; everything else is excluded from the gate with a
    stated reason, counted by reason and by baseline state."""
    cohort = Cohort()
    latest = {}
    for run in original.execute('SELECT * FROM classification_runs ORDER BY run_id DESC'):
        cohort.scanned_runs += 1
        if run['phase'] != PHASE_DECIDE:
            cohort.other_phase_runs += 1  # propose, shadow, Code Repro, follow-up rounds: not decide baselines
            continue
        key = (run['chat_id'], run['batch_fingerprint'] or run['message_ids'])
        latest.setdefault(key, run)  # newest first: the first one seen is the batch's final run
    cohort.unique_batches = len(latest)
    for run in latest.values():
        cohort.state(run['final_state'])['unique'] += 1
        reason, sources, context, history = _exclusion(original, run, snapshot)
        if reason:
            cohort.exclude(run, reason)
            if reason == 'input_not_provable':
                cohort.diagnostic.append((run, sources, context, history))
        else:
            cohort.eligible.append((run, sources, context, history))
            cohort.state(run['final_state'])['eligible'] += 1
    cohort.eligible.sort(key=lambda item: item[0]['run_id'], reverse=True)
    cohort.diagnostic.sort(key=lambda item: item[0]['run_id'], reverse=True)
    return cohort


def _ticket_number(ref, repo):
    if ref is None:
        return None
    if re.fullmatch(r'#?[1-9][0-9]*', str(ref)):
        return int(str(ref).lstrip('#'))
    match = re.fullmatch(r'https://github\.com/([^/]+/[^/]+)/issues/([1-9][0-9]*)/?', str(ref), re.I)
    return int(match[2]) if match and match[1].casefold() == repo.casefold() else ref


def _comparison(groups, row, repo):
    actual = groups[0].state if len(groups) == 1 else 'MULTI' if groups else 'NO_DECISION'
    actual_template = p8.recorded_template(groups[0].template) if len(groups) == 1 else None
    expected_template = p8.recorded_template(row['template'])
    # A dry run can compare APPEND targets. READY never allocates a new ticket number.
    target_numbers = sorted({group.target['number'] for group in groups
                             if group.state in ('APPEND', 'APPEND_CLOSED') and group.target})
    actual_ticket = target_numbers[0] if len(target_numbers) == 1 else target_numbers or None
    expected_ticket = _ticket_number(row['ticket_ref'], repo)
    expected_create = row['final_state'] == 'READY'
    if row['final_state'] == 'MULTI':
        try:
            outcomes = json.loads(row['outcomes_json'] or '[]')
        except (TypeError, ValueError):
            outcomes = []
        states = [group.get('state') or group.get('final_state') for group in outcomes
                  if isinstance(group, dict)] if isinstance(outcomes, list) else []
        expected_create = 'READY' in states if states and all(states) else None
    return dict(actual_state=actual, actual_template=actual_template, actual_ticket_ref=actual_ticket,
                expected_template=expected_template, actual_groups=[
                    dict(message_ids=list(group.message_ids), state=group.state, template=group.template)
                    for group in groups],
                ticket_ref_agrees=(expected_ticket == actual_ticket
                                   if groups and all(g.state != 'READY' for g in groups)
                                   and row['final_state'] != 'READY' else None),
                ticket_agrees=bool(groups) and any(g.state in p8.TICKET_STATES for g in groups)
                    == (row['final_state'] in p8.TICKET_STATES),
                creation_agrees=(bool(groups) and any(g.state == 'READY' for g in groups) == expected_create
                                 if expected_create is not None else None),
                template_agrees=bool(groups) and actual_template == expected_template,
                passed=bool(groups) and actual == row['final_state'] and actual_template == expected_template)


def _print_confusion(rows):
    rows = [row for row in rows if row.get('comparable', True)]  # only what could be graded
    counts = Counter((row['expected_state'] or 'UNRECORDED', row['actual_state']) for row in rows)
    expected = sorted({state for state, _ in counts})
    actual = sorted({state for _, state in counts})
    print('Confusion matrix (graded rows: recorded rows, replay columns)')
    print('\t'.join(['Recorded', *actual]))
    for state in expected:
        print('\t'.join([state, *(str(counts[state, result]) for result in actual)]))
    tickets = [row['ticket_ref_agrees'] for row in rows if row['ticket_ref_agrees'] is not None]
    print(f'Ticket reference agreement {sum(tickets)}/{len(tickets)}')


REMOTE_NOTICE = (
    'REMOTE CALLS: this replay sends the text of up to {limit} unique recorded batches (chat messages and read-only '
    'tool results, no images) to OpenAI through the Codex App Server socket {socket}, model {model}, using the '
    'bot OAuth account and its shared quota. DeepSeek, the router, Telegram and GitHub are never called; the '
    'database copy is opened read-only.')
# The fields a result row may carry. Anything else is a bug: a row must never hold chat text or raw output.
ROW_FIELDS = frozenset((
    'run_id chat_id message_ids expected_state expected_ticket_ref skipped comparable sent history diagnostic '
    'diagnostic_passed error_class '
    'pack_mode pack_fingerprint core_pack_fingerprint actual_state actual_template actual_ticket_ref '
    'expected_template actual_groups ticket_ref_agrees ticket_agrees creation_agrees template_agrees passed '
    'outcome calls sent_calls guard_violations model_calls model tokens_in tokens_out cached_tokens get_rule_calls '
    'get_rule_ids latency_ms').split())
# The closing row of every pass: counts and a fixed status, never a batch. It is what makes an aborted or
# partial artifact readable on its own.
SUMMARY_FIELDS = frozenset((
    'pass_summary pack_mode status error scanned_runs unique_batches eligible selected sent evaluated '
    'skipped_by_reason agreement gate diagnostic_sent diagnostic_graded diagnostic_agreement min_samples '
    'unrecorded_calls '
    'min_agreement').split())
# A sent turn that ended without a decision is graded only when the MODEL's output was the failure. Anything else
# (a quota, a budget that ran out, an unreachable link) says nothing about the model and is reported, not graded.
MODEL_FAILURES = frozenset(('schema', 'truncated', 'model_refused', 'limit_reached'))


def _require_remote_ready(settings, limit, confirm_remote):
    """A live run needs its consent, its model and an explicit go-ahead, and says what leaves the machine."""
    app = settings.assistant.app_server
    if not settings.model.cloud_consent:
        raise ReplayInputError('Replay over the App Server needs model.cloud_consent = true in the config.')
    if not app.model:
        raise ReplayInputError('Replay over the App Server needs [assistant.app_server] model in the config.')
    if not confirm_remote:
        raise ReplayInputError('A live replay sends batch text to OpenAI. ' + REMOTE_NOTICE.format(
            limit=limit, socket=settings.code_repro.app_server.socket, model=app.model)
            + ' Pass --confirm-remote to run it.')
    print(REMOTE_NOTICE.format(limit=limit, socket=settings.code_repro.app_server.socket, model=app.model),
          file=sys.stderr)


def _print_providers(rows):
    """Aggregate only: calls and failures per provider across the replayed batches."""
    calls = Counter()
    failures = Counter()
    for row in rows:
        for call in row.get('calls', ()):
            calls[call.get('provider')] += 1
            failures[call.get('provider')] += call.get('error_class') is not None
    print('Provider calls (failed)')
    for provider in sorted(calls, key=str):
        print(f'{provider}\t{calls[provider]} ({failures[provider]})')


def _print_cohort(report, *, agreement=None, executed=None, counts=None):
    """The selection the Owner approves: counts and reasons only, never a batch."""
    print('Replay cohort (decided from the copy before any provider call)')
    for name in ('scanned_runs', 'other_phase_runs', 'unique_batches', 'eligible', 'selected', 'coverage'):
        print(f'{name}\t{report[name]}')
    print('excluded (unique batches, first matching reason)')
    for reason, count in report['excluded'].items():
        print(f'  {reason}\t{count}')
    print('evidence of the eligible batches')
    for history, count in report['history'].items():
        print(f'  {history}\t{count}')
    print(f"diagnostic_candidates (input_not_provable, never in a gate)\t{report['diagnostic_candidates']}")
    if not report['eligible']:
        print('NO batch is provably comparable: coverage is zero and a gate would be insufficient')
    print('by recorded state (unique, eligible, coverage)')
    for name, info in report['by_state'].items():
        print(f"  {name}\t{info['unique']}\t{info['eligible']}\t{info['coverage']}")
        for reason, count in info['excluded'].items():
            print(f'    {reason}\t{count}')
    if counts is not None:
        shown = 'n/a' if agreement is None else f'{agreement:.1%}'
        print(f"sent\t{counts['sent']}\nevaluated\t{counts['evaluated']}\nagreement (state+template)\t{shown}")
        print(f"sent calls missing capture\t{counts['unrecorded_calls']}")
        if counts['diagnostic_sent']:
            shown_diag = ('n/a' if not counts['diagnostic_graded']
                          else f"{counts['diagnostic_passed'] / counts['diagnostic_graded']:.1%}")
            print(f"DIAGNOSTIC ONLY (not comparable, not in any gate): sent {counts['diagnostic_sent']}, graded "
                  f"{counts['diagnostic_graded']}, agreement {shown_diag}")
        print('not graded (batches that were not sent or gave nothing to grade, by reason)')
        for reason, count in sorted(counts['skipped'].items()):
            print(f'  {reason}\t{count}')


def _classify(metrics):
    """(sent, gradable, reason) for one replayed batch.

    A batch is `sent` when the transport's send hook fired, even when capture failed.
    One that was not sent is no decision at all: it is never counted against the model. A sent batch is gradable
    when it yielded a decision, was rejected by a guard, or the model's own output failed; a sent batch that ended
    on infrastructure or on the budget is reported but not graded."""
    outcome, error = metrics.get('outcome'), metrics.get('error_class')
    sent = metrics['sent_calls'] > 0
    if not sent:
        return False, False, 'not_sent_' + ('deadline' if error == 'turn_budget_exhausted' else error or outcome or 'unknown')
    if outcome in ('done', 'guard') or (outcome == 'model_error' and (error in MODEL_FAILURES or error in p8.GUARDS)):
        return True, True, None
    return True, False, 'no_decision_' + (error or outcome or 'unknown')


def run_replay(*, db, config, limit=200, out, runtime_factory=None, pack_mode=None, bind=None,
               confirm_remote=False, min_agreement=None, min_samples=None, cohort_only=False, diagnostic=False,
               cohort=None, gate_errors=None):
    """`runtime_factory` and `bind` are the offline injections (a fake runtime, a fake App Server chat): with
    either one nothing leaves the machine. Without them the run is live and needs `confirm_remote`.

    Order: validate the gate numbers; check the copy and the output path; select the cohort from the copy alone
    (a caller may pass the one it already froze, `--compare`) and build every job locally; fail the gate when the
    cohort is too small; only then create the result file and call the provider. Every batch gets its own deadline
    when it starts. `out` is a path or a `ResultFile` the caller keeps open across passes (`--compare`).

    A gate that is not met raises `ReplayGateError` after the pass is written, unless `gate_errors` (a list) is
    given: then it is appended and the caller decides once every pass has finished."""
    min_agreement, min_samples = validate_gate(min_agreement, min_samples, limit)
    if diagnostic and (min_agreement is not None or min_samples is not None):
        raise ReplayInputError('A diagnostic replay of unproven batches cannot be combined with a gate '
                               '(--min-agreement/--min-samples): its result is never comparable.')
    source = _copy_path(db)
    if out is None and not cohort_only:
        raise ReplayInputError('--out is required unless --cohort-only')
    result = out if isinstance(out, ResultFile) or out is None else ResultFile(out, source, config)
    owns_result = result is not out and result is not None
    settings = p8.offline_config(config)
    pack_mode = settings.assistant.pack_mode if pack_mode is None else pack_mode
    # This tool measures the App Server alone: no DeepSeek fallback (it is a hosted call of its own).
    settings = replace(settings, model=replace(settings.model, provider='ollama'))
    live = runtime_factory is None and bind is None
    if live and not cohort_only:
        _require_remote_ready(settings, limit, confirm_remote)
    snapshot, pack = p8._load_decision_rules(), p8.load_pack('decide', pack_mode)
    rows = []
    counts = dict(sent=0, evaluated=0, skipped=Counter(), unrecorded_calls=0, diagnostic_sent=0, diagnostic_graded=0,
                  diagnostic_passed=0)
    status, error_name, report, gate = 'aborted', None, None, 'none'

    def finish_pass():
        graded = sum(row['passed'] for row in rows if row['comparable'])
        return graded / counts['evaluated'] if counts['evaluated'] else None

    try:
        with tempfile.TemporaryDirectory(prefix='assistant-replay-') as directory:
            audit_path = str(Path(directory) / 'replay.sqlite3')
            assistant = replace(settings.assistant, mode='live', authority='decide', enabled=True,
                                pack_mode=pack_mode, decide_chat_ids=(), github_token=None, github_token_file='',
                                github_repos=())
            config = replace(settings, mode='dry-run', db_path=audit_path, assistant=assistant,
                             gh_token='', telegram=replace(settings.telegram, chat_ids=(), listen_all_groups=False,
                                                           ops_chat_id=None, source_reactions=False))
            store = Store(audit_path)
            try:
                rules = p8.rule_lookup(audit_path, pack.text, snapshot)
                if cohort is None:
                    uri = source.as_uri() + '?mode=ro&immutable=1'
                    with closing(sqlite3.connect(uri, uri=True)) as original:
                        original.row_factory = sqlite3.Row
                        original.execute('PRAGMA query_only=ON')
                        cohort = select_cohort(original, snapshot)
                # Fix the dataset now: build every job locally, so a batch that cannot be serialized never
                # reaches the provider and the numbers below are final before the first call. (A job's deadline is
                # NOT fixed here: it starts when its batch does.) Work on a copy: a frozen cohort is shared.
                excluded, proven = Counter(cohort.excluded), list(cohort.eligible)
                # Unproven batches join the SELECTION only as diagnostics; `eligible` in the report stays the
                # provably comparable ones.
                pool = sorted(proven + (cohort.diagnostic if diagnostic else []),
                              key=lambda item: item[0]['run_id'], reverse=True)
                selected = []
                serialization_errors = Counter()
                for item in pool:
                    run, sources, context, history = item
                    if len(selected) >= limit:
                        break
                    try:
                        selected.append((run, sources, history,
                                         p8.decide_job(config, snapshot, rules, sources, read_context=context)))
                    except p8.FixtureError:
                        serialization_errors[history, run['final_state']] += 1
                        if history == 'proven':
                            proven.remove(item)
                shown = copy.copy(cohort)
                shown.excluded, shown.eligible = excluded, proven
                shown.by_state = {name: dict(info, excluded=Counter(info['excluded']))
                                  for name, info in cohort.by_state.items()}
                for (history, state), count in sorted(serialization_errors.items()):
                    if history == 'proven':
                        shown.state(state)['eligible'] -= count
                        shown.state(state)['excluded']['batch_cannot_be_serialized'] += count
                        excluded['batch_cannot_be_serialized'] += count
                    else:
                        print(f'Diagnostic batches that could not be serialized ({state})\t{count}')
                report = shown.report(len(selected))
                _print_cohort(report)
                if cohort_only:
                    return []
                if min_samples is not None and len(selected) < min_samples:
                    # Before any call, and before any file exists. Too few samples is stated, never graded.
                    error = ReplayGateError(None, min_agreement, len(selected), min_samples)
                    status = 'insufficient'
                    error.mode = pack_mode
                    if gate_errors is None:
                        raise error
                    gate_errors.append(error)
                    return []
                if not selected:
                    raise ReplayInputError('No recorded batch can be replayed with the evidence its baseline had: '
                                           'the cohort is empty (insufficient). Nothing was sent.')
                result.file()  # create the result file now: a path that cannot be opened must stop us before any call
                runtime = p8.decide_runtime(config, store, pack, runtime_factory, **({'bind': bind} if bind else {}))
                for run, sources, history, job in selected:
                    # Restrict local read tools to this batch. Historical DB state would reveal later
                    # messages and decisions to the model.
                    with store.connection:
                        store.connection.execute('DELETE FROM messages')
                    for message in sources:
                        store.enqueue(message)
                    groups, metrics = p8.decide_result(runtime, store, job)  # starts this batch's own deadline
                    sent, gradable, reason = _classify(metrics)
                    diag = history != 'proven'  # rebuilt, unproven input: a diagnostic, never comparable
                    comparison = _comparison(groups, run, config.gh_repo) if gradable else dict(actual_state=None,
                                                                                                 passed=None)
                    verdict = comparison.pop('passed', None)
                    row = dict(run_id=run['run_id'], chat_id=run['chat_id'],
                               message_ids=[message.message_id for message in sources],
                               expected_state=run['final_state'], expected_ticket_ref=run['ticket_ref'],
                               skipped=reason, comparable=gradable and not diag, sent=sent, history=history,
                               diagnostic=diag, diagnostic_passed=verdict if diag else None,
                               passed=None if diag else verdict,
                               pack_mode=pack_mode, pack_fingerprint=pack.fingerprint,
                               core_pack_fingerprint=pack.core.fingerprint if pack.core else None,
                               **comparison, **metrics)
                    unexpected = set(row) - ROW_FIELDS
                    if unexpected:
                        raise ReplayInputError('Replay row has unexpected fields: ' + ', '.join(sorted(unexpected)))
                    rows.append(row)
                    counts['sent'] += sent
                    counts['unrecorded_calls'] += max(0, metrics['sent_calls'] - len(metrics['calls']))
                    if diag:
                        counts['diagnostic_sent'] += sent
                        counts['diagnostic_graded'] += gradable
                        counts['diagnostic_passed'] += bool(gradable and verdict)
                        if reason:
                            counts['skipped'][reason] += 1
                    else:
                        counts['evaluated'] += gradable
                        if reason:
                            counts['skipped'][reason] += 1
                    result.write(row)
                status = 'complete'
                if min_agreement is not None:
                    now = finish_pass()
                    gate = 'met' if (counts['evaluated'] >= min_samples and now is not None
                                     and now >= min_agreement) else 'not_met'
            except BaseException as error:
                error_name = type(error).__name__
                raise
            finally:
                store.close()
    finally:
        try:
            if result is not None and report is not None and rows is not None and result._file is not None:
                # The closing row of the pass. Written whatever happened, so a partial file says what it is.
                agreement = finish_pass()
                result.write(dict(pass_summary=True, pack_mode=pack_mode, status=status, error=error_name,
                                  scanned_runs=report['scanned_runs'], unique_batches=report['unique_batches'],
                                  eligible=report['eligible'], selected=report['selected'], sent=counts['sent'],
                                  unrecorded_calls=counts['unrecorded_calls'],
                                  evaluated=counts['evaluated'], skipped_by_reason=dict(counts['skipped']),
                                  diagnostic_sent=counts['diagnostic_sent'],
                                  diagnostic_graded=counts['diagnostic_graded'],
                                  diagnostic_agreement=(counts['diagnostic_passed'] / counts['diagnostic_graded']
                                                        if counts['diagnostic_graded'] else None),
                                  agreement=agreement, gate=gate, min_samples=min_samples,
                                  min_agreement=min_agreement))
        except Exception:
            pass  # the summary is best effort; the original error (if any) is what must surface
        if owns_result:
            result.close()
    agreement = finish_pass()
    graded = [row for row in rows if row['comparable']]
    _print_confusion(rows)
    _print_cohort(report, agreement=agreement, counts=counts)
    _print_providers(rows)
    p8.print_summary(graded)
    p8.print_pack_comparison({pack_mode: graded})
    if min_agreement is not None:
        # The gate is the Owner's: no default for either number, and it only decides this tool's exit status.
        # It looks at graded batches only: one that was never sent is not a disagreement and not a sample.
        if counts['evaluated'] < min_samples or agreement is None or agreement < min_agreement:
            error = ReplayGateError(agreement, min_agreement, counts['evaluated'], min_samples)
            error.mode = pack_mode
            if gate_errors is None:
                raise error
            gate_errors.append(error)
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', required=True)
    parser.add_argument('--config', required=True)
    parser.add_argument('--limit', type=positive_count, default=200,
                        help='At most this many unique batches are replayed (newest eligible first)')
    parser.add_argument('--out', help='A NEW file (created exclusively, mode 0600); never overwritten. '
                        'Required unless --cohort-only, which writes no file')
    parser.add_argument('--pack-mode', choices=('full', 'core'), help='Defaults to the configured assistant.pack_mode')
    parser.add_argument('--compare', action='store_true',
                        help='Replay both pack modes on the same frozen cohort; the exit status is decided after '
                             'both passes are written')
    parser.add_argument('--cohort-only', action='store_true',
                        help='Select and report the cohort from the copy and stop: no provider call, no result file')
    parser.add_argument('--diagnostic-reconstructed', dest='diagnostic', action='store_true',
                        help='ALSO replay input_not_provable batches with history '
                             'rebuilt from the copy. Diagnostic only: never comparable, never in a denominator or '
                             'a floor, and refused together with --min-agreement/--min-samples. By default only '
                             'batches whose input the copy proves equal to the baseline are replayed')
    parser.add_argument('--confirm-remote', action='store_true',
                        help='Allow the live run to send batch text to OpenAI through the App Server socket')
    parser.add_argument('--min-agreement', type=unit_interval, default=None,
                        help='Gate: exit 3 when exact state+template agreement over the graded batches is below '
                             'this fraction in [0, 1] (Owner-set; no default; needs --min-samples)')
    parser.add_argument('--min-samples', type=positive_count, default=None,
                        help='Gate: exit 3 when fewer batches than this could be graded (Owner-set; no default)')
    args = parser.parse_args(argv)
    result = None
    try:
        options = vars(args)
        compare = options.pop('compare')
        selected = options.pop('pack_mode')
        validate_gate(options['min_agreement'], options['min_samples'], options['limit'])  # before anything is read
        if options['diagnostic'] and (options['min_agreement'] is not None or options['min_samples'] is not None):
            raise ReplayInputError('A diagnostic replay of unproven batches cannot be combined with a gate '
                                   '(--min-agreement/--min-samples): its result is never comparable.')
        modes = ('full', 'core') if compare else (selected,)
        source = _copy_path(options['db'])
        if options['out'] is None and not options['cohort_only']:
            raise ReplayInputError('--out is required unless --cohort-only')
        result = None if options['out'] is None else ResultFile(options['out'], source, options['config'])
        # The cohort is selected once and shared by every pass, so both measure the very same batches.
        snapshot = p8._load_decision_rules()
        uri = source.as_uri() + '?mode=ro&immutable=1'
        with closing(sqlite3.connect(uri, uri=True)) as original:
            original.row_factory = sqlite3.Row
            original.execute('PRAGMA query_only=ON')
            frozen = select_cohort(original, snapshot)
        results, gate_errors = {}, []
        for mode in modes:
            call = dict(options, db=source, out=result, cohort=frozen, gate_errors=gate_errors)
            results[mode] = run_replay(**call, pack_mode=mode)
            if gate_errors and not result_started(result):
                break  # too few samples before any call: nothing ran, nothing to compare
        if compare and not options['cohort_only'] and any(results.values()):
            p8.print_pack_comparison({mode: [row for row in rows if row['comparable']]
                                      for mode, rows in results.items() if rows})
        if gate_errors:
            raise ReplayGateError.combine(gate_errors) if compare else gate_errors[0]
    except ReplayGateError as error:
        print(str(error), file=sys.stderr)
        return 3
    except (ReplayInputError, p8.DecideRuntimeUnavailable) as error:
        print(str(error), file=sys.stderr)
        return 2
    except Exception as error:
        print('Replay failed: ' + type(error).__name__, file=sys.stderr)
        return 2
    finally:
        if result is not None:
            result.close()
    return 0


def result_started(result):
    """Whether any row was written (the file exists): after that, a failed gate no longer means `nothing ran`."""
    return result is not None and result._file is not None


if __name__ == '__main__':
    raise SystemExit(main())

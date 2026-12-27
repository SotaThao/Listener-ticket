"""Best-effort Code Repro trace in the classification capture tables (no migration).

One Code Repro attempt is one `classification_runs` row (phase `code_repro`) so the Admin
"Thinking & công cụ" block can show it. Step 1 (Listener reads code itself) is model-call seq 0
with link `listener`; each model request is seq >= 1; every tool call, including refused and
duplicate ones, is a `classification_tool_calls` row.

Privacy: tool arguments are redacted (`issue_format.redact` + `code_redact.redact_text`) and
shortened; tool results keep only ids, scores, paths, line ranges and counts. Code lines, commit
subjects and message text never enter the tables. Model output is stored redacted and bounded.

Every write is best effort: failures are swallowed and logged by exception type only, and nothing
is written while the caller's transaction is open (the worker records after its transaction).
"""

import hashlib
import json
import logging
import math
import re
import threading

from . import classification_log as log
from .code_redact import REDACTED, RedactError, _valid_path, redact_text
from .issue_format import EMAIL_PLACEHOLDER, PHONE_PLACEHOLDER, _EMAIL, redact as redact_contact
from .router_transport import CAPTURE_TEXT_BYTES

LOG = logging.getLogger(__name__)
PHASE_CODE_REPRO = log.PHASE_CODE_REPRO
FINAL_STATE_CODE_REPRO = log.FINAL_STATE_CODE_REPRO
SEED_LINK = 'listener'
SEED_MODEL = 'Bước 1 · Listener'
TURN_KEY_PREFIX = PHASE_CODE_REPRO + ':'
ARG_TEXT_MAX = 200
SEARCH_QUERY_MAX = 80
ID_TEXT_MAX = 80
PATH_TEXT_MAX = 300
HINT_TEXT_MAX = 400
OUTPUT_TEXT_MAX = 20000
SUMMARY_HITS_MAX = 20
_SCAN_MAX = 4000
_QUERY_NUMBER = re.compile(r"(?<!\w)\+?\d(?:[ -]?\d){8,}(?!\w)")
_TOKEN = re.compile(r'[A-Za-z0-9_.:+-]{1,64}')
_TOOL_FIELDS = {
    "find_modules": ("query", "platform"),
    "get_module": ("target", "id"),
    "search_code": ("target", "query", "prefix", "scope", "cursor"),
    "read_file": ("target", "path", "scope", "cursor", "from", "to"),
    "list_dir": ("target", "path", "scope", "cursor"),
    "file_history": ("target", "path", "scope"),
    "get_messages": ("ids",),
    "get_image": ("image_id",),
    "get_ticket": ("number",),
}
_ENUM_FIELDS = {
    "target": {"be", "fe_webapp", "fe_app"},
    "platform": {"be", "webapp", "app", "both"},
    "scope": {"modules", "repo"},
}
_NUMBER_FIELDS = frozenset(("from", "to", "number"))


def turn_key(job_id, worker_epoch):
    return f'{TURN_KEY_PREFIX}{job_id}:{worker_epoch}'


def parse_turn_key(key):
    """Return (job_id, worker_epoch) for a Code Repro turn key, else None."""
    if not isinstance(key, str) or not key.startswith(TURN_KEY_PREFIX):
        return None
    job_id, separator, epoch = key[len(TURN_KEY_PREFIX):].rpartition(':')
    return (job_id, epoch) if separator and job_id and epoch else None


def _token(value):
    return value if isinstance(value, str) and _TOKEN.fullmatch(value) else None


def _count(value):
    return value if type(value) is int and value >= 0 else None


def _scrub(value, limit, *, scan=_SCAN_MAX, mask_query_numbers=False):
    """Redact secrets, e-mail addresses and phone numbers, then shorten to `limit` characters."""
    text = value if isinstance(value, str) else str(value)
    clipped = len(text) > scan
    try:
        text = redact_text(text[:scan])
        if mask_query_numbers:
            # Scrub email before changing numeric usernames, and match long runs before the phone redactor.
            text = _QUERY_NUMBER.sub(PHONE_PLACEHOLDER, _EMAIL.sub(EMAIL_PLACEHOLDER, text))
        text = redact_contact(text)
    except (RedactError, ValueError, RecursionError):
        return REDACTED
    return text[:limit - 1] + '…' if len(text) > limit or clipped else text


def _dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), sort_keys=True)


def _capture_args(name, raw):
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (ValueError, RecursionError):
            return {}
    if not isinstance(raw, dict):
        return {}
    cleaned = {}
    for key in _TOOL_FIELDS.get(_capture_name(name), ()):
        if key not in raw:
            continue
        value = raw[key]
        if value is None:
            cleaned[key] = None
        elif key == "query" and isinstance(value, str):
            cleaned["query_chars"] = len(value)
            # Module lookup can use the original report as its query.
            if name == "search_code":
                cleaned[key] = _scrub(value, SEARCH_QUERY_MAX, mask_query_numbers=True)
        elif key in _ENUM_FIELDS and isinstance(value, str) and value in _ENUM_FIELDS[key]:
            cleaned[key] = value
        elif key in _NUMBER_FIELDS and type(value) is int and 0 <= value <= 2**63 - 1:
            cleaned[key] = value
        elif key == "ids" and isinstance(value, list):
            cleaned[key] = [item for item in value[:20] if type(item) is int and 0 < item <= 2**63 - 1]
        elif key in ("path", "prefix") and isinstance(value, str) and (not value or _valid_path(value)):
            cleaned[key] = _scrub(value, ARG_TEXT_MAX)
        elif key == "id" and _token(value):
            cleaned[key] = _scrub(value, ID_TEXT_MAX)
        elif key == "image_id" and isinstance(value, str) and re.fullmatch(r"[0-9]{1,3}", value):
            cleaned[key] = value
        elif key == "cursor" and isinstance(value, str) and re.fullmatch(r"[a-f0-9]{32}", value):
            cleaned[key] = value
    return cleaned


def _capture_name(name):
    return name if isinstance(name, str) and name in _TOOL_FIELDS else "unknown"


def _capture_calls(calls, limit=OUTPUT_TEXT_MAX):
    parts, chars, size = [], 2, 2
    for call in calls:
        item = _dump(call)
        separator = bool(parts)
        chars += len(item) + separator
        size += len(item.encode("utf-8")) + separator
        if chars > limit or size > CAPTURE_TEXT_BYTES:
            break
        parts.append(item)
    return "[" + ",".join(parts) + "]" if parts else None


def _field(result, name):
    return result.get(name) if isinstance(result, dict) else getattr(result, name, None)


def _shape(value, keys):
    return {key: value.get(key) for key in keys if value.get(key) is not None}


def _rows(value):
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def _summary(name, args, envelope):
    """Counts, ids and positions of an ok result. Never code lines, subjects or message text."""
    if not isinstance(envelope, dict) or envelope.get('ok') is not True:
        return {}
    data = envelope.get('untrusted_data')
    summary = {}
    try:
        if name == 'find_modules' and isinstance(data, dict):
            summary['modules'] = {
                _scrub(target, 16): [
                    {key: value for key, value in (
                        ('id', _scrub(row.get('id'), ID_TEXT_MAX) if row.get('id') is not None else None),
                        ('score', row.get('score') if type(row.get('score')) in (int, float) else None))
                     if value is not None}
                    for row in _rows(rows)[:10]]
                for target, rows in data.items() if isinstance(target, str) and isinstance(rows, list)}
        elif name == 'get_module' and isinstance(data, dict):
            module = data.get('module')
            summary.update(target=_token(data.get('target')))
            if isinstance(args, dict) and args.get('id') is not None:
                summary['id'] = _scrub(args['id'], ID_TEXT_MAX)
            if isinstance(module, dict):
                summary['fields'] = {key: len(item) for key, item in list(module.items())[:16]
                                     if _token(key) and isinstance(item, list)}
        elif name in ('search_code', 'read_file', 'list_dir', 'file_history') and isinstance(data, dict):
            summary['target'] = _token(data.get('target'))
            if data.get('path') is not None:
                summary['path'] = _scrub(data['path'], PATH_TEXT_MAX)
            if name == 'search_code':
                hits = _rows(data.get('hits'))
                summary.update(scope=_token(data.get('searched_scope')), hits=len(hits),
                               scan_incomplete=data.get('scan_incomplete') is True,
                               has_more=data.get('cursor') is not None,
                               positions=[[_scrub(hit.get('path'), PATH_TEXT_MAX), _count(hit.get('line'))]
                                          for hit in hits[:SUMMARY_HITS_MAX]])
            elif name == 'read_file':
                summary.update({'from': _count(data.get('from')), 'to': _count(data.get('to')),
                                'lines': len(data['lines']) if isinstance(data.get('lines'), list) else None,
                                'has_more': data.get('cursor') is not None})
            elif name == 'list_dir':
                entries = _rows(data.get('entries'))
                summary.update(entries=len(entries), dirs=sum(row.get('kind') == 'dir' for row in entries),
                               files=sum(row.get('kind') == 'file' for row in entries),
                               has_more=data.get('cursor') is not None)
            else:
                summary['commits'] = len(data['commits']) if isinstance(data.get('commits'), list) else None
        elif name == 'get_messages' and isinstance(data, list):
            summary.update(count=len(data), refs=[row['ref'] for row in _rows(data)[:SUMMARY_HITS_MAX]
                                                  if _count(row.get('ref')) is not None])
        elif name == 'get_image' and isinstance(data, dict):
            summary['image_id'] = _token(data.get('image_id'))
        elif name == 'get_ticket' and isinstance(data, dict):
            summary.update(number=_count(data.get('number')), state=_token(data.get('state')))
    except (AttributeError, KeyError, TypeError, ValueError):
        return {}
    return {key: value for key, value in summary.items() if value is not None}


def _failed(error):
    LOG.warning('Code repro trace failed exception=%s', type(error).__name__)


class _NullTrace:
    """Same interface as ReproTrace; records nothing."""

    run_id = None
    enabled = False

    def seed_step(self, commands=(), *, started_at=None, latency_ms=0, status=None):
        return None

    def model_call(self, model, *, started_at=None, latency_ms=0, timeout_s=None, reply=None,
                   error_class=None, provider=None, effort=None):
        return None

    def tool_call(self, phase, name, args, envelope, started_at=None, latency_ms=0, fixes=()):
        return None

    def close(self, outcome, result=None, counters=None, *, catalog_sha=None):
        return None


NULL_TRACE = _NullTrace()


class ReproTrace:
    enabled = True

    def __init__(self, store, run_id, opened):
        self._store, self.run_id, self._opened = store, run_id, opened
        self._lock = threading.Lock()
        self._model_seq = 0
        self._tool_seq = 0
        self._model_calls = 0
        self._tokens = dict(tokens_in=0, tokens_out=0, cache_hit_tokens=0)
        self._reasoning = None
        self._provider = self._model = self._finish = None
        self._effort = self._auth_kind = None
        self._closed = False
        self._latency = 0

    @classmethod
    def open(cls, store, *, job, case, catalog_sha=None):
        """Insert the run row; never raises. Returns NULL_TRACE when it cannot be recorded.

        `catalog_sha` is optional; without it the rules_fingerprint column stays empty.
        """
        try:
            job_id, epoch = _get(job, 'job_id'), _get(job, 'worker_epoch')
            sources = [(ref, message) for ref, message in case.sources
                       if type(ref) is int and ref > 0]
            if not isinstance(job_id, str) or not isinstance(epoch, str) or not job_id or not epoch or not sources:
                raise ValueError('incomplete trace identity')
            chat_id = sources[0][1].chat_id
            now = store.clock()
            fingerprint = hashlib.sha256(f'{PHASE_CODE_REPRO}:{job_id}'.encode('utf-8')).hexdigest()
            values = dict(
                created_at=now.timestamp(), turn_key=turn_key(job_id, epoch), topic_id=_topic(store, job),
                phase=PHASE_CODE_REPRO, mode='live', batch_fingerprint=fingerprint, chat_id=chat_id,
                message_ids=_dump([ref for ref, _ in sources]), id_space='topic_ref',
                rules_fingerprint=catalog_sha if isinstance(catalog_sha, str) else '',
                final_state=FINAL_STATE_CODE_REPRO, outcomes_json='[]', log_thread_id=None,
                model_calls=0, tokens_in=0, tokens_out=0, cache_hit_tokens=0, cost=0.0, fallback=0,
                _source_keys=tuple((ref, message.chat_id, message.message_id) for ref, message in sources))
            with store._lock:
                connection = store.connection
                if connection.in_transaction:
                    LOG.warning('Code repro trace skipped: active transaction')
                    return NULL_TRACE
                with connection:
                    first, earlier = connection.execute(
                        'SELECT MIN(run_id), COUNT(*) FROM classification_runs WHERE phase=? AND batch_fingerprint=?',
                        (PHASE_CODE_REPRO, fingerprint)).fetchone()
                    values.update(log_thread_id=first, attempt_no=earlier + 1)
                    run_id = log._insert_run(connection, values)
            return cls(store, run_id, now)
        except Exception as error:
            _failed(error)
            return NULL_TRACE

    # -- recording -----------------------------------------------------------------------------

    def seed_step(self, commands=(), *, started_at=None, latency_ms=0, status=None):
        """Model-call seq 0: step 1, where Listener issues the commands itself.

        `commands` is an iterable of (tool_name, arguments); each command is recorded separately
        with `tool_call(...)`. `status` is a short enum such as ok or partial.
        """
        try:
            calls = _capture_calls(
                dict(id=f'seed-{index}', name=_capture_name(name), arguments=_dump(_capture_args(name, args)))
                for index, (name, args) in enumerate(commands, 1))
            with self._lock:
                if self._closed:
                    return
            log.record_model_call(
                self._store, self.run_id, 0, link=SEED_LINK, model=SEED_MODEL,
                started_at=self._when(started_at), latency_ms=_ms(latency_ms),
                finish_reason='tool_calls' if calls else 'stop', content_text=_token(status),
                tool_calls_json=calls)
            self._touch()
        except Exception as error:
            _failed(error)

    def model_call(self, model, *, started_at=None, latency_ms=0, timeout_s=None, reply=None,
                   error_class=None, provider=None, effort=None):
        """One model request (seq >= 1). `reply` is the RouterReply, or None when the call failed."""
        try:
            with self._lock:
                if self._closed:
                    return
                self._model_seq += 1
                seq = self._model_seq
                self._model_calls += 1
            details = dict(model=_scrub(model, 120) if model else None, latency_ms=_ms(latency_ms),
                           timeout_s=timeout_s if type(timeout_s) in (int, float) and math.isfinite(timeout_s) else None,
                           error_class=error_class)
            link = _token(provider) or 'router'
            if reply is not None:
                content = None if reply.tool_calls else _long_text(reply.content)
                calls = (dict(id=_scrub(call.id, 64), name=_capture_name(call.name),
                              arguments=_dump(_capture_args(call.name, call.arguments))) for call in reply.tool_calls)
                served = getattr(reply, 'model', None) or model
                details.update(
                    model=_scrub(served, 120) if served else None,
                    latency_ms=_ms(getattr(reply, 'latency_ms', latency_ms)),
                    finish_reason=_token(reply.finish_reason),
                    prompt_tokens=_count(reply.prompt_tokens) or 0,
                    completion_tokens=_count(reply.completion_tokens) or 0,
                    reasoning_tokens=_count(getattr(reply, 'reasoning_tokens', None)),
                    cached_tokens=_count(getattr(reply, 'cached_tokens', 0)) or 0,
                    content_text=content,
                    tool_calls_json=_capture_calls(calls, OUTPUT_TEXT_MAX - len(content or "")))
                with self._lock:
                    self._tokens['tokens_in'] += details['prompt_tokens']
                    self._tokens['tokens_out'] += details['completion_tokens']
                    self._tokens['cache_hit_tokens'] += details['cached_tokens']
                    if details['reasoning_tokens'] is not None:
                        self._reasoning = (self._reasoning or 0) + details['reasoning_tokens']
                    self._finish = details.get('finish_reason') or self._finish
            with self._lock:
                self._provider = _token(provider) or self._provider
                self._model = details.get('model') or self._model
                self._effort = _token(effort)
                auth = getattr(reply, 'auth_kind', None)
                self._auth_kind = details['auth_kind'] = auth if auth in ('key', 'login') else None
            # The provider that ran the call (the trace names the App Server link `codex_app_server`).
            log.record_model_call(self._store, self.run_id, seq, link=link, provider=(
                'app_server' if link == 'codex_app_server' else link if link != 'listener' else None),
                started_at=self._when(started_at), **details)
            self._touch()
        except Exception as error:
            _failed(error)

    def tool_call(self, phase, name, args, envelope, started_at=None, latency_ms=0, fixes=()):
        """One tool call: step 1 command, model request, refused or duplicate command.

        `args` are the normalized arguments, `envelope` the result dict, `fixes` the normalization
        codes applied to the arguments.
        """
        try:
            with self._lock:
                if self._closed:
                    return
                seq = self._tool_seq
                self._tool_seq += 1
            tool = _token(name) or 'unknown'
            envelope = envelope if isinstance(envelope, dict) else {}
            error = None
            if envelope.get('ok') is not True:
                error = _token(envelope.get('error')) or 'unknown'
            detail = _token(envelope.get('detail'))
            if not fixes and isinstance(envelope.get('normalized'), (list, tuple)):
                fixes = envelope['normalized']
            result = dict(
                phase=_token(phase) or 'unknown', error=error, detail=detail,
                hint=_scrub(envelope['hint'], HINT_TEXT_MAX) if isinstance(envelope.get('hint'), str) else None,
                normalized=[code for code in (_token(item) for item in list(fixes or ())[:16]) if code],
                summary=_summary(tool, args, envelope))
            try:
                size = len(json.dumps(envelope, ensure_ascii=False, default=str).encode('utf-8'))
            except (TypeError, ValueError, RecursionError):
                size = 0
            cleaned = _capture_args(tool, args)
            log.record_tool_call(
                self._store, self.run_id, seq, tool, args_json=cleaned, result_bytes=size,
                latency_ms=_ms(latency_ms), error=(f'{error}:{detail}' if error and detail else error),
                result_json=_dump(result), started_at=self._when(started_at),
                args_full_json=_dump(cleaned))
            self._touch()
        except Exception as error:
            _failed(error)

    def close(self, outcome, result=None, counters=None, *, catalog_sha=None):
        """Final provider/model/token totals and a numbers-and-enums outcome; idempotent."""
        try:
            with self._lock:
                if self._closed:
                    return
                self._closed = True
            outcome = _token(outcome) or 'technical_error'
            group = dict(outcome=outcome, **_result_enums(result))
            clean = {key: value for key, value in (counters or {}).items()
                     if _token(key) and type(value) is int and value >= 0} if isinstance(counters, dict) else {}
            if clean:
                group['counters'] = dict(sorted(clean.items())[:16])
            values = dict(model=self._model, provider=self._provider, effort=self._effort, finish_reason=self._finish,
                          auth_kind=self._auth_kind,
                          reasoning_tokens=self._reasoning, error_class=None if outcome == 'ok' else outcome,
                          outcomes_json=_dump([group]),
                          model_calls=max(self._model_calls, clean.get('model_calls', 0)),
                          **self._tokens)
            if catalog_sha is not None:
                values['rules_fingerprint'] = catalog_sha
            self._update(values, latency=True)
        except Exception as error:
            _failed(error)

    # -- helpers -------------------------------------------------------------------------------

    def _when(self, started_at):
        if type(started_at) in (int, float) and math.isfinite(started_at):
            return float(started_at)
        return self._store.clock().timestamp()

    def _touch(self):
        with self._lock:
            if self._closed:
                return
            calls = self._model_calls
        self._update(dict(model_calls=calls), latency=True)

    def _update(self, values, *, latency=False):
        store = self._store
        with store._lock:
            if latency:
                # Strictly increasing: every step changes the value the Admin stream watches.
                elapsed = int((store.clock() - self._opened).total_seconds() * 1000)
                self._latency = values['latency_ms'] = max(elapsed, self._latency + 1)
            connection = store.connection
            if connection.in_transaction:
                LOG.warning('Code repro trace skipped: active transaction')
                return
            with connection:
                connection.execute('UPDATE classification_runs SET ' + ','.join(f'{key}=?' for key in values)
                                   + ' WHERE run_id=?', (*values.values(), self.run_id))


def _get(row, key):
    try:
        return row[key]
    except (KeyError, IndexError, TypeError):
        return None


def _topic(store, job):
    """The rules topic of a create job; followup jobs have none."""
    intent = _get(job, 'intent_id')
    if _get(job, 'kind') != 'create' or not isinstance(intent, str):
        return None
    try:
        with store._lock:
            row = store.connection.execute('SELECT topic_id FROM rules_creation_intents WHERE intent_id=?',
                                           (intent,)).fetchone()
    except Exception:
        return None
    return row[0] if row and isinstance(row[0], str) else None


def _ms(value):
    return value if type(value) is int and value >= 0 else (
        max(0, int(value)) if type(value) is float and math.isfinite(value) else 0)


def _long_text(value):
    return _scrub(value, OUTPUT_TEXT_MAX, scan=OUTPUT_TEXT_MAX) if isinstance(value, str) and value else None


def _result_enums(result):
    """Enums, booleans and counts only; any other field of the result is dropped."""
    group = {}
    if result is None:
        return group
    for name in ('conclusion', 'confidence', 'platform'):
        value = _token(_field(result, name))
        if value:
            group[name] = value
    for name in ('modules', 'excerpts', 'questions'):
        items = _field(result, name)
        if isinstance(items, (list, tuple)):
            group[name] = len(items)
    flag = _field(result, 'needs_runtime_check')
    if type(flag) is bool:
        group['needs_runtime_check'] = flag
    return group

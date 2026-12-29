"""Pipeline-owned assistant wiring. Disabled pipelines never instantiate this module.

Shadow admission is synchronous and bounded; model work starts on the next sweep,
in a separate worker after foreground commits. Queue, attempts and breakers are
in memory (lost on restart). The worker has no GitHub/Telegram writing interface.

Links (Owner 08/12/2026: classification no longer calls 9router): ``app_server`` (the Codex App Server,
through ``assistant_app_server.bind_decide_chat``) then ``deepseek`` (text only, needs
``model.cloud_consent``). A connected provider the Owner chose for the time Codex has no quota left (``vendor``, see
``vendor_chat``) takes the place of ``deepseek``, only for that time. The Owner can also make such a provider the
primary link (``_primary``): it then runs the same turn in the place of ``app_server``, with a quota of its own, and a
Codex model may be what answers when that quota is used up. Every variant uses its primary link when it has consent: the
decide turn with the decide/v1 conclusion, the propose, shadow and topic_ref turns with the grouped-facts
conclusion (``facts_schema``), which needs a configured model or an activated Admin choice. Without a
model those three variants use only the consented DeepSeek fallback. Nothing reaches a router (an injected
test/eval transport, see ``__init__``, is the only other way a link exists). Infrastructure failures never
spend an attempt (``AttemptTracker`` WAIT_INFRA, 24 h); a content refusal of the model spends exactly one,
is never repaired, never recorded in a breaker and never sent to another provider.

Q2, priority on the shared quota (``app_server_quota``): while a classification turn runs on the App Server,
and while a message waits because of the shared quota (a usage-limit cooldown or the busy session gate), Code
Repro does not start a case. The claim is per message and ends when the message is done, answered by
DeepSeek, expired (24 h), loses consent, or the service closes. A wait caused only by classification's own
link (auth or model unsupported, its own breaker, its cap, no consent) holds no claim.
"""
import copy
import hashlib
import json
import logging
import threading
import time
from collections import OrderedDict
from contextlib import ExitStack, nullcontext
from dataclasses import replace
from types import SimpleNamespace

from agentfleet_common.ai_transport import redact, read_key, ProviderError

from . import assistant, assistant_app_server, classification_log, router_transport, vendor_chat, workflow_models
from .app_server_quota import QUOTA, AppServerQuota
from .assistant_contract import PHASE_DECIDE, GroupDecision, bind_for_listener
from .assistant_errors import ToolDenied, ToolUnavailable
from .assistant_github import GitHubReader
from .assistant_local import LocalReader
from .assistant_pack import AssistantPackError
from .assistant_loop import AssistantQueue, AttemptTracker, CircuitBreaker, DailyCap, LINKS, RateLimiter
from .assistant_tools import ToolBox
from .attachments import VISION_MAX_IMAGES
from .config import AssistantAppServerConfig

LOG = logging.getLogger(__name__)
SHUTDOWN_JOIN_S = 5.0  # systemd/tg-triage.service TimeoutStopSec=150
LIVE_DRAIN_S = 20
LIVE_GRANT_LEASE_S = 2 * LIVE_DRAIN_S
TOPIC_PROPOSAL_CACHE_SIZE = 256


# The provider that ran a call, by link. The retired router pair (only an injected test transport has it) is
# `router`, as on the rows written before the move; DeepSeek is priced by its own table, the App Server is not.
# A connected provider is told by its own name, the first part of `vendor:model`.
CALL_PROVIDERS = {'app_server': 'app_server', 'deepseek': 'deepseek', 'gemini': 'router', 'gpt': 'router'}


def _usage_outcome(error):
    """The fixed outcome code of a failed call for `model_usage` (never text from the error)."""
    if getattr(error, 'refused', False):
        return 'model_refused'
    if getattr(error, 'unclassified', False):
        return 'other'
    if getattr(error, 'gate_busy', False):
        return 'gate_busy'
    kind = getattr(error, 'kind', None)
    return kind if isinstance(kind, str) and kind.isidentifier() else 'error'


def _attempt_outcome(result):
    if result is None or result.outcome == 'infra' or result.infra:
        return 'infra'
    return 'ok' if result.outcome == 'ok' else 'failed'


def _batch_outcome(result, parts):
    outcomes = [_attempt_outcome(part) for part in parts]
    if 'failed' in outcomes: return 'failed'
    if 'infra' in outcomes: return 'infra'
    return 'ok' if result is not None else 'failed'


def batch_fingerprint(sources):
    keys = sorted([m.chat_id, m.message_id] for m in sources)
    return hashlib.sha256(classification_log._json(keys).encode('utf-8')).hexdigest()


def _topic_evidence(user):
    return hashlib.sha256(classification_log._json(user).encode('utf-8')).digest()


def redact_data(text):
    """Use CloudProvider's SAME redactor, preserving typed IDs in JSON packets."""
    try:
        value = json.loads(text)
    except (ValueError, TypeError):
        return redact(text)
    if not isinstance(value, (dict, list)):
        return redact(text)
    def clean(item):
        if isinstance(item, str): return redact(item)
        if isinstance(item, list): return [clean(v) for v in item]
        if isinstance(item, dict): return {k: clean(v) for k, v in item.items()}
        return item
    return json.dumps(clean(value), ensure_ascii=False)


def _decide_payload(data):
    """Read the rules_extraction packet and its separately serialized pixels."""
    body = data.get('body', data)
    if 'messages' in body:
        user = body['messages'][1]
        return json.loads(user['content']), user.get('images', ())
    packet = data.get('packet', data)
    if isinstance(packet, str):
        packet = json.loads(packet)
    return {key: value for key, value in packet.items()
            if key not in ('images', 'image_paths', 'documents', 'read_context')}, ()


def visible_recent_candidates(recent_targets, upcoming_targets=None):
    real = [{key: row[key] for key in ('number', 'repo', 'chat_id', 'title', 'source_message_id',
                                      'source_excerpt', 'received_at', 'evidence') if key in row}
            for row in recent_targets.values()]
    if not upcoming_targets:
        return real
    upcoming = [dict(kind='upcoming', candidate_id=candidate_id,
                     **{key: row[key] for key in ('title', 'source_message_id', 'source_excerpt', 'received_at')})
                for candidate_id, row in upcoming_targets.items()]
    from .recent_tickets import candidate_order
    return sorted(real + upcoming, key=candidate_order, reverse=True)


def _decide_outcomes(result, sources, repo, recent_targets, upcoming_targets=None):
    groups = result.decisions or ()
    violations = result.violations or ()
    recent = [{key: row[key] for key in ('number', 'candidate_id', 'kind', 'source_message_id',
                                       'received_at', 'evidence') if key in row}
              for row in visible_recent_candidates(recent_targets, upcoming_targets)]
    projected = []
    for index, group in enumerate(groups):
        projected.append(dict(
            message_ids=list(group.message_ids), state=group.state, rule=group.rule,
            rule_text=group.rule_text, template=group.template,
            ticket_ref=(f"https://github.com/{repo}/issues/{group.target['number']}"
                        if group.target and group.targets and group.state in ('APPEND', 'APPEND_CLOSED')
                        and group.target['basis'] not in ('recent', 'upcoming')
                        and result.outcome == 'ok' else None),
            confidence=group.confidence, reasoning_summary=redact(group.reasoning_summary),
            violations=[dict(guard=v.guard, detail=redact(v.detail)) for v in violations
                        if v.group_index in (None, index)],
            related=list(dict.fromkeys(
                [ref['number'] for ref in group.refs] + list(group.related) +
                ([group.target['number']] if group.target and group.targets and group.relation
                 and group.target['basis'] != 'upcoming'
                 and group.state not in ('APPEND', 'APPEND_CLOSED') else []))),
            question_block=group.question['block_id'] if group.question else None))
        if getattr(result, 'docs_context', None) is not None:
            projected[-1].update(decision_mode="docs_only", omitted_fields=list(group.omitted_fields))
        if recent:
            projected[-1]['recent_ticket_candidates'] = recent
            projected[-1]['target'] = dict(group.target) if group.target else None
            if group.question_candidate_numbers:
                projected[-1]['question_candidate_numbers'] = list(group.question_candidate_numbers)
    if not groups and (violations or recent):
        projected.append(dict(message_ids=[m.message_id for m in sources], state='HOLD',
            rule=None, rule_text=None, template=None, ticket_ref=None,
            confidence=None, reasoning_summary=None, related=[], question_block=None,
            violations=[dict(guard=v.guard, detail=redact(v.detail)) for v in violations]))
        if recent:
            projected[-1]['recent_ticket_candidates'] = recent
        if getattr(result, 'docs_context', None) is not None:
            projected[-1].update(decision_mode="docs_only", omitted_fields=[],
                                 requested_states=list(result.requested_states))
    return classification_log._json(projected)


class _BreakerView:
    def __init__(self, runtime, breaker):
        self.runtime, self.breaker = runtime, breaker

    def allow(self):
        return self.breaker.allow()

    def record_success(self):
        self.breaker.record_success()
        self.runtime._why_open.pop(self.breaker.name, None)

    def cancel_probe(self):
        self.breaker.cancel_probe()

    def record_failure(self, kind):
        # Local admission failure is not a failure of an upstream link.
        if self.runtime._budget_blocked:
            self.breaker.cancel_probe()
            return
        self.breaker.record_failure(kind)
        if self.breaker.state == 'open':
            self.runtime._why_open[self.breaker.name] = kind  # Q2: a quota wait versus the link's own fault
        if kind in ('auth', 'unsupported'):
            LOG.warning('Assistant %s breaker open link=%s cooldown_s=3600', kind, self.breaker.name)
            # Shadow's audit-only boundary also applies to auth notices.
            if self.runtime.settings.mode == 'live' and self.runtime.ops_notice:
                try:
                    self.runtime.ops_notice('Assistant %s breaker open: %s' % (kind, self.breaker.name))
                except Exception as error:
                    LOG.warning('Assistant ops notice failed exception=%s', type(error).__name__)


class AssistantExtractor:
    """One instance per pipeline/process; one serialized turn, one ToolBox per run."""
    def __init__(self, config, store, pack_text, *, bind=None, chat=None, quota=QUOTA, clock=time.monotonic,
                 wall_clock=time.time, ops_notice=None, core_pack=None, secrets_store=None):
        self.config, self.settings, self.store = config, config.assistant, store
        self.secrets_store = secrets_store
        self.pack_text, self.clock, self.ops_notice = pack_text, clock, ops_notice
        core_enabled = getattr(self.settings, 'pack_mode', 'full') == 'core'
        self.core_pack = core_pack if core_enabled else None
        if core_enabled and self.core_pack is None:
            raise AssistantPackError('core mode requires the verified assistant core bundle')
        self.wall_clock = wall_clock
        self.repro_arbiter = None
        # `bind` opens one decide turn's App Server chat (tests inject a fake). `quota` is the process-wide
        # ChatGPT quota shared with Code Repro.
        # `chat` (an attribute tests and the offline eval harness may also set later) is an injected transport
        # with the router chat signature. Nothing in production passes it and nothing here builds a router
        # chat. When set it stands in for the App Server chat of the decide turn, and the variants that have
        # no App Server contract (propose, shadow, topic_ref) run on it through two legacy-named links, as
        # the loop always did. Without it those variants have DeepSeek only.
        self._bind = bind
        self.chat = chat
        self.quota = quota
        self._cancel = threading.Event()
        self.breakers = {name: CircuitBreaker(name, clock=clock) for name in LINKS}
        self.attempts = AttemptTracker(clock=clock)
        self.limiter = RateLimiter(self.settings.max_calls_per_minute, clock=clock)
        self.pace_app_server = None  # offline replay/eval can wait for a rate slot at turn/start
        # `cap` counts App Server calls (`[assistant.app_server] daily_cap`); DeepSeek calls count against
        # the older `[assistant] daily_cap`.
        self.app = getattr(self.settings, 'app_server', None) or AssistantAppServerConfig()
        self.cap = DailyCap(self.app.daily_cap, clock=wall_clock)
        self.deepseek_cap = DailyCap(self.settings.daily_cap, clock=wall_clock)
        self.queue = AssistantQueue(clock=clock, max_size=self.settings.queue_max)
        self._jobs = {}
        self._queue_lock = threading.Lock()
        self._turn_lock = threading.Lock()
        self._worker = None
        self._budget_blocked = False
        self._outage = False
        self._blocked_until = 0
        self._budget_reason = None
        self._closing = False
        self._live_waiting = {}  # fingerprint -> grouped image extraction needs an explicit model
        self._live_ready = None
        self._live_ready_at = None
        self._live_grant_at = 0
        self._live_admitted = set()
        self._topic_proposals = OrderedDict()
        self._pending_merges = OrderedDict()  # bounded in-flight topic and verified reply facts
        self._app_waiting = {}  # fingerprint -> carries images; messages that wait on the shared quota or gate
        self._app_running = set()  # fingerprints whose classification turn is running on the App Server
        self._why_open = {}  # link -> the failure kind that opened its breaker
        self._cap_until = {}  # link -> monotonic second its daily cap lifts
        self._vendor_quotas = {}  # model of a connected provider that is the primary link -> its own cooldown
        self._pending_lock = threading.Lock()
        self._legacy_links()  # an injected transport brings its two links' breakers from the start

    # --- which links a message may use now -------------------------------------------------------

    def _decides(self, chat_id):
        settings = self.settings
        chats = getattr(settings, 'decide_chat_ids', ())
        return getattr(settings, 'authority', None) == 'decide' and (not chats or chat_id in chats)

    def _app_consent(self, images):
        """The App Server link sends chat text (and pixels) to OpenAI: same consent gate as DeepSeek."""
        model = self.config.model
        return bool(model.cloud_consent and (not images or model.cloud_image_consent))

    def _deepseek_allowed(self):
        model = self.config.model
        return model.provider == 'deepseek' and bool(model.cloud_consent)

    def _quota_route(self, images, primary):
        """The selection that may answer when the primary link has no quota left, or None."""
        model = self.config.model
        if model.cloud_consent:
            choice = workflow_models.active_limits(self.config, self.secrets_store)["fallback" if images else "primary"]
            if choice is not None and choice['connection'] in workflow_models.ANSWERS_CHAT:
                # The same model has no quota either, and all Codex models share one.
                if (choice['model'] == primary['model'] or choice['connection'] == 'app_server' == primary['connection']):
                    return None
                self._know(choice)
                return choice
            if model.name == workflow_models.FLASH:
                return choice if self._deepseek_allowed() else None
        # Preserve existing providers' text-only policy.
        return (dict(connection='deepseek', model=model.name, effort=None)
                if self._deepseek_allowed() and not images else None)

    def _legacy_links(self):
        """The two injected-transport links of the variants without an App Server contract (offline seam only)."""
        if self.chat is None:
            return ()
        for name in ('gemini', 'gpt'):
            self.breakers.setdefault(name, CircuitBreaker(name, clock=self.clock))
        return ('gemini', 'gpt')

    def _open_chat(self, *args, **options):
        """One decide turn's App Server chat: injected (tests), the offline transport seam, or the real adapter."""
        if self._bind is not None:
            return self._bind(*args, **options)
        if self.chat is not None:
            return nullcontext(self.chat)
        return assistant_app_server.bind_decide_chat(*args, **options)

    def _know(self, choice):
        if choice['connection'] == workflow_models.VENDOR:
            # Every model has its own breaker, so a new choice does not wait for the last one.
            self.breakers.setdefault(choice['model'], CircuitBreaker(choice['model'], clock=self.clock))

    def _primary(self):
        """Read the verified first choice once for each turn. Legacy staged pairs never change routing."""
        if self.secrets_store is not None:
            from .secrets_store import SecretError
            try:
                choice = self.secrets_store.active_assistant_choice()
            except (SecretError, OSError):
                pass
            else:
                if choice is not None:
                    self._know(choice)
                    return choice
        return dict(connection='app_server', model=self.app.model, effort=None)

    @staticmethod
    def _link_name(choice):
        """The key of a link in `breakers` and `_cap_until`."""
        return choice['model'] if choice['connection'] == workflow_models.VENDOR else choice['connection']

    def _quota_of(self, choice):
        if choice['connection'] == workflow_models.VENDOR:
            return self._vendor_quotas.setdefault(choice['model'], AppServerQuota())
        return self.quota

    def _app_usable(self, images, *, deciding, model=None):
        """The primary link needs consent and an explicit model for grouped-facts turns."""
        if model is None:
            model = self._primary()['model']
        return self._app_consent(images) and (deciding or bool(model))

    def _eligible(self, sources, *, grouped_image=False):
        """Links this batch may use, by consent and by variant; an empty result means it cannot be served."""
        images = grouped_image or any(m.has_image for m in sources)
        decides = self._decides(sources[0].chat_id if sources else None)
        primary = self._primary()
        first = self._link_name(primary)
        app = self._app_usable(images, deciding=decides and not grouped_image, model=primary['model'])
        names = []
        if app:
            names.append(first)
        if not decides and not app:
            names.extend(self._legacy_links())
        route = self._quota_route(images, primary) if not images or decides and app else None
        chosen = route is not None and route['connection'] != 'deepseek'
        if route is not None and (decides or not chosen):
            # An open breaker or a local daily cap is not a shared quota event.
            # Flash cannot wake this wait unless the primary link could itself run
            # or a genuine cooldown of its quota permits fallback.
            quota_only = chosen or self.config.model.name == workflow_models.FLASH and decides
            if not quota_only or (self.cap.has_room() and (
                    not self._down(first) or self._quota_of(primary).blocked(self.clock()))):
                names.append(self._link_name(route))
        return tuple(names)

    def _routes_down(self, fp, sources, status):
        names = self._eligible(sources, grouped_image=self._live_waiting.get(fp, False))
        if any(not self._down(name) for name in names):
            return False
        if status == 'WAIT_INFRA' and names[:1] == ('app_server',) and self.quota.blocked(self.clock()):
            # Keep priority over Code Repro while this batch needs the shared quota.
            self._note_app_wait(fp, any(m.has_image for m in sources), True)
        return True

    def _down(self, name):
        """The link cannot be tried now: breaker open, its daily cap spent, or its quota cooling."""
        if self.breakers[name].state == 'open' or self.clock() < self._cap_until.get(name, 0):
            return True
        quota = self.quota if name == 'app_server' else self._vendor_quotas.get(name)
        return quota is not None and quota.blocked(self.clock())

    # --- classification priority on the shared quota (Q2) ----------------------------------------

    def _sync_quota(self):
        self.quota.set_decide_waiting(bool(self._app_waiting or self._app_running))

    def _note_app_wait(self, fp, images, waiting):
        """Add or drop the shared-quota wait claim of ONE message; other messages' claims are untouched."""
        with self._pending_lock:
            if waiting:
                self._app_waiting[fp] = images
            else:
                self._app_waiting.pop(fp, None)
            self._sync_quota()

    def _begin_run(self, fp):
        with self._pending_lock:
            self._app_running.add(fp)
            self._sync_quota()

    def _end_run(self, fp):
        with self._pending_lock:
            self._app_running.discard(fp)
            self._sync_quota()

    def _settle_run(self, fp, images, waiting):
        """End this message's "running" claim and set its "waiting" claim in ONE critical section, so Code Repro
        never sees a moment with neither (a first `gate_busy` or rate limit turns running into waiting)."""
        with self._pending_lock:
            self._app_running.discard(fp)
            if waiting:
                self._app_waiting[fp] = images
            else:
                self._app_waiting.pop(fp, None)
            self._sync_quota()

    def _own_fault_breaker(self):
        """The App Server breaker is open for the link's own reason, not for the shared quota."""
        return (self.breakers['app_server'].state == 'open' and not self.quota.blocked(self.clock())
                and self._why_open.get('app_server') != 'rate_limited')

    def prune_pending(self):
        """Drop waiting messages that are done, expired (24 h) or no longer eligible, and release the quota
        priority when none is left. Code Repro calls this before each start check, so an expiry nobody else
        observes cannot hold the priority."""
        with self._pending_lock:
            items = list(self._app_waiting.items())
        if not items:
            return
        with self._queue_lock:
            # A message that now waits for a provider has no claim on the quota of Codex.
            own = self._own_fault_breaker() or self._primary()['connection'] == workflow_models.VENDOR
            stale = [fp for fp, images in items
                     if own or self.attempts.status(fp) not in ('WAIT_INFRA', 'IN_FLIGHT')
                     or not self._app_consent(images)]
        if stale:
            with self._pending_lock:
                for fp in stale:
                    self._app_waiting.pop(fp, None)
                self._sync_quota()

    def waiting(self, sources, *, admit=True, fingerprint=None):
        fp = fingerprint or batch_fingerprint(sources)
        if self.settings.mode != 'live':
            return self.attempts.status(fp), self.attempts.due(fp) and self.clock() >= self._blocked_until
        with self._queue_lock:
            # A successfully extracted reply can still be waiting for its topic
            # merge. Only the foreground peek follows the unfinished step.
            if not admit and fingerprint is None and (merge := self._pending_merges.get(fp)):
                fp = merge[0]
            now = self.clock()
            ready = self._live_ready
            if ready is not None:
                state = self.attempts.status(ready)
                discard = state in ('NEW', 'DONE', 'ESCALATED') or ready not in self._live_waiting
                expired = self._live_ready_at is None or now >= self._live_ready_at + LIVE_GRANT_LEASE_S
                if discard or expired:
                    self._live_ready = self._live_ready_at = None
                    if discard or not self.queue.push(ready):
                        self._live_waiting.pop(ready, None)
            # A pre-reservation peek can be blocked before ever joining the FIFO.
            # It still belongs to the same bounded infrastructure wait.
            if fp in self._live_waiting or self._outage or now < self._blocked_until:
                self.attempts.wait_infra(fp)
            status = self.attempts.status(fp)
            due = self.attempts.due(fp) and now >= self._blocked_until
            if not admit and due and status == 'WAIT_INFRA':
                # A sweep peeks before reserving and logging an extraction. Do not
                # rewrite the same HOLD while every eligible provider is down.
                return status, not self._routes_down(fp, sources, status)
            if not due or not admit:
                return status, due
            if fp in self._live_admitted:
                return status, True
            if not self._outage and not self._live_waiting:
                self._live_admitted.add(fp)
                return status, True
            if fp not in self._live_waiting:
                status = self.attempts.wait_infra(fp)
                if status == 'ESCALATED': return status, False
                if not self.queue.push(fp): return status, False
                self._live_waiting[fp] = False
            if self._routes_down(fp, sources, status):
                return status, False
            if self._outage:
                self.queue.mark_recovered()
                self._outage = False
            if self.clock() < self._live_grant_at:
                return status, False
            if self._live_ready is None:
                self._live_ready = self.queue.pop_ready()
                self._live_ready_at = now if self._live_ready is not None else None
                if self._live_ready is not None and not self.attempts.due(self._live_ready):
                    if self.attempts.status(self._live_ready) in ('DONE', 'ESCALATED'):
                        self._live_waiting.pop(self._live_ready, None)
                    else:
                        self.queue.push(self._live_ready)
                    self._live_ready = None
                    self._live_ready_at = None
            if self._live_ready != fp:
                return status, False
            self._live_ready = None
            self._live_ready_at = None
            self._live_waiting.pop(fp, None)
            self._live_grant_at = self.clock() + LIVE_DRAIN_S
            self._live_admitted.add(fp)
            return status, True

    def _queue_live(self, fp, outcome, *, grouped_image=False):
        if self.settings.mode == 'live' and outcome == 'infra':
            with self._queue_lock:
                self._outage = True
                self.attempts.wait_infra(fp)
                if fp not in self._live_waiting and self.queue.push(fp):
                    self._live_waiting[fp] = grouped_image

    def evaluate(self, evaluate, snapshot, provider, sources, *, topic_id=None, ref_sources=None,
                 retry_fingerprint=None, pending_reply=False, merge_parent=(), **kwargs):
        """Keep the caller's pure decision code and freeze reply context for shadow."""
        current = classification_log.CURRENT.get()
        topic_refs = ref_sources is not None or (current is not None and current.values.get('id_space') == 'topic_ref')
        if topic_refs and self.settings.mode != 'live':
            return evaluate(snapshot, provider, sources, **kwargs)
        fp = current.values['batch_fingerprint'] if current is not None else batch_fingerprint(sources)
        if topic_refs:
            keys = (tuple((ref, m.chat_id, m.message_id) for ref, m in ref_sources)
                    if ref_sources is not None else current.values.get('_source_keys', ()))
            fp = classification_log.topic_fingerprint(topic_id or (current and current.values.get('topic_id')), keys)
        proposal_fp = fp
        fp = retry_fingerprint or fp
        parent = batch_fingerprint(merge_parent) if merge_parent and topic_refs else None
        if self.settings.mode == 'live':
            if parent and parent in self._topic_proposals:
                # A surge of unrelated completed topics may evict the ordinary
                # cache entry while this topic is cooling. Pin the parsed facts,
                # never the raw input or image. Bound this wait list as well.
                self._pending_merges[parent] = (fp, self._topic_proposals[parent])
                if len(self._pending_merges) > TOPIC_PROPOSAL_CACHE_SIZE:
                    self._pending_merges.popitem(last=False)
            status = self.attempts.status(fp)
            if status == 'DONE' and not (topic_refs or pending_reply):
                # A valid proposal need not have passed foreground reconciliation.
                # Preserve dedupe; let the existing extractor spend later attempts.
                return evaluate(snapshot, provider, sources, **kwargs)
            if status == 'ESCALATED':
                return None  # No refund: foreground retries must reach escalation.
        targets = {}
        original = kwargs.get('reply_target_for')
        if original is not None:
            def target(members):
                value = original(members)
                for m in members:
                    targets[m.message_id] = value
                return value
            kwargs['reply_target_for'] = target
        jobs = []
        live_begun = False
        live_results = []
        accepted_proposal = None
        deadline = self.clock() + self.settings.turn_deadline_s

        def extract(p, snap, members, body, parse, **data):
            nonlocal live_begun, accepted_proposal
            job = dict(provider=p, snapshot=snap, sources=tuple(members),
                       body=copy.deepcopy(body), parse=parse, data=data)
            current = classification_log.CURRENT.get()
            if current is not None:
                job['fingerprint'] = current.values['batch_fingerprint']
                job['id_space'] = current.values['id_space']
                job['topic_id'] = current.values.get('topic_id')
            if topic_refs:
                if current is not None:
                    current.replaced = True
                job.update(id_space='topic_ref', topic_id=topic_id or job.get('topic_id'), source_keys=keys)
                if (len(keys) != len(members) or
                        {(ref, chat_id) for ref, chat_id, _ in keys} != {(m.message_id, m.chat_id) for m in members}):
                    return None
            if self.settings.mode == 'live' and status == 'DONE' and (topic_refs or pending_reply):
                # Retry only the unfinished step. The exact evidence packet must
                # match, including every pixel, before we reuse any parsed facts.
                cached = self._topic_proposals.get(proposal_fp)
                if cached is not None:
                    self._topic_proposals.move_to_end(proposal_fp)
                elif pending_reply and (merge := self._pending_merges.get(proposal_fp)):
                    cached = merge[1]
                if cached is None or cached[0] != _topic_evidence(body['messages'][1]):
                    return None
                if current is not None:
                    current.replaced = True
                return copy.deepcopy(cached[1])
            if self.settings.mode == 'shadow':
                if len(members) != len(sources):
                    job['fingerprint'] = hashlib.sha256((fp + batch_fingerprint(members)).encode()).hexdigest()
                result = p._ask(body, parse, attempts=1)
                jobs.append(job)
                return result
            if not live_begun:
                _, admitted = self.waiting(sources, fingerprint=fp)
                if not admitted:
                    self._refund()
                    return None
                with self._queue_lock:
                    self._live_admitted.discard(fp)
                if not self.attempts.begin(fp):
                    if self.attempts.status(fp) not in ('DONE', 'ESCALATED'):
                        self._refund()
                    return None
                live_begun = True
            job.update(fingerprint=proposal_fp, deadline=deadline, pending_reply=pending_reply)
            if retry_fingerprint is not None:
                job['retry_fingerprint'] = retry_fingerprint
            result = self.run(job, decision_kwargs=kwargs, track_attempt=False)
            live_results.append((job, result))
            if result is None:
                return None
            groups = parse(json.dumps(result.proposal)) if result.proposal else None
            if topic_refs and groups is not None:
                validate = getattr(type(p), 'accept_extraction', None)
                if validate is not None:
                    groups = validate(p, body, groups)
            if (topic_refs or pending_reply) and groups is not None and len(members) == len(sources):
                # Keep only a digest of the evidence packet alongside the parsed facts.
                evidence = _topic_evidence(body['messages'][1])
                accepted_proposal = (evidence, copy.deepcopy(groups))
            return groups

        try:
            result = evaluate(snapshot, provider, sources, extract=extract, **kwargs)
        except BaseException:
            if live_begun:
                outcome = _batch_outcome(None, [r for _, r in live_results] + [None])
                self.attempts.finish(fp, outcome)
                self._queue_live(fp, outcome, grouped_image=any(m.has_image for m in sources))
                if outcome == 'infra': self._refund()
            raise
        if live_begun:
            outcome = _batch_outcome(result, [r for _, r in live_results])
            if parent and outcome == 'ok':
                self._pending_merges.pop(parent, None)
            if outcome == 'ok' and accepted_proposal is not None:
                self._topic_proposals[proposal_fp] = accepted_proposal
                if len(self._topic_proposals) > TOPIC_PROPOSAL_CACHE_SIZE:
                    self._topic_proposals.popitem(last=False)
            self.attempts.finish(fp, outcome)
            self._queue_live(fp, outcome, grouped_image=any(m.has_image for m in sources))
            if outcome == 'infra': self._refund()
            retry = self.attempts.retry_at(fp)
            retry = (self.store.clock().timestamp() + max(0, max(retry, self._blocked_until) - self.clock())) if retry is not None else None
            with self.store._lock, self.store.connection:
                for job, _ in live_results:
                    if 'run_id' in job:
                        self.store.connection.execute('UPDATE classification_runs SET retry_at=? WHERE run_id=?',
                                                      (retry, job['run_id']))
        if self.settings.mode == 'shadow':
            frozen = dict(kwargs)
            if original is not None:
                frozen['reply_target_for'] = lambda members: next(
                    (targets[m.message_id] for m in members if m.message_id in targets), 'none')
            for job in jobs:
                self.enqueue(job, frozen, ready=False)
        return result

    def enqueue(self, job, decision_kwargs, *, ready=True):
        fp = job.get('fingerprint') or batch_fingerprint(job['sources'])
        with self._queue_lock:
            if fp in self._jobs or not self.attempts.due(fp) or not self.queue.push(fp):
                return False
            job['decision_kwargs'] = decision_kwargs
            job['ready'] = ready
            self._jobs[fp] = job
        return True

    def publish(self):
        """Called by the serialized foreground owner only after its commits."""
        with self._queue_lock:
            for job in self._jobs.values():
                job['ready'] = True

    def drain(self, *, background=True):
        """Start at most one worker; never wait for model I/O on the sweep thread."""
        if self._closing:
            return
        if background:
            with self._queue_lock:
                if self._worker is not None and self._worker.is_alive():
                    return
                if not self._jobs:
                    return
                self._worker = threading.Thread(target=self._drain_one, daemon=True,
                                                name='assistant-shadow')
                self._worker.start()
        else:
            self._drain_one()

    def close(self):
        """Leave time for audit flush/store close within systemd's stop budget."""
        self._closing = True
        self._cancel.set()
        with self._pending_lock:
            self._app_waiting.clear()
            self._app_running.clear()
            self._sync_quota()
        worker = self._worker
        if worker is not None:
            worker.join(timeout=SHUTDOWN_JOIN_S)
            if worker.is_alive():
                LOG.warning('Assistant shadow shutdown wait expired; continuing shutdown')

    def _drain_one(self):
        with self._queue_lock:
            if self._closing or self.clock() < self._blocked_until:
                return
            # Check the grouped-facts primary link and its existing fallbacks before queueing a turn.
            primary = self._primary()
            app = self._app_usable(False, deciding=False, model=primary['model'])
            active = (*((self._link_name(primary),) if app else self._legacy_links()),
                      *(('deepseek',) if self._deepseek_allowed() else ()))
            if all(self._down(name) for name in active):
                self._outage = True
                return
            if self._outage:
                self.queue.mark_recovered()
                self._outage = False
            fp = self.queue.pop_ready()
            if fp is None:
                return
            job = self._jobs.get(fp)
            if job is None:
                return
            if self.attempts.status(fp) in ('DONE', 'ESCALATED'):
                self._jobs.pop(fp, None)
                return
            if not job.get('ready', True) or not self.attempts.due(fp):
                self.queue.push(fp)
                return
        try:
            self.run(job, decision_kwargs=job['decision_kwargs'])
        except Exception as error:
            LOG.warning('Assistant shadow deferred exception=%s', type(error).__name__)
        finally:
            with self._queue_lock:
                if not self._closing and self.attempts.status(fp) in ('RETRY', 'WAIT_INFRA'):
                    self.queue.push(fp)
                else:
                    self._jobs.pop(fp, None)

    def _record_usage(self, provider, model, role, outcome, started, *, reply=None, usage=None):
        """One `model_usage` row for a call that really went to a provider. Never raises, never prints a payload.

        Only counts, timing, cost and a fixed outcome code are stored. DeepSeek is priced with its own table;
        the App Server runs on the bot's OAuth plan and has none, so its cost is 0. No effort is recorded."""
        if self._closing:
            return
        try:
            if reply is not None:
                tokens = (reply.prompt_tokens, reply.completion_tokens, reply.cached_tokens)
            elif usage:
                tokens = (usage.get('prompt_tokens', 0), usage.get('completion_tokens', 0),
                          usage.get('cache_hit_tokens', 0))
            else:
                tokens = (0, 0, 0)
            ts = self.store.clock().timestamp()
            pricing = getattr(self.config.model, 'pricing', None)
            cost = 0.0
            if provider == 'deepseek' and pricing is not None:
                from .usage import price
                cost = price(pricing, dict(prompt_tokens=tokens[0], completion_tokens=tokens[1],
                                           cache_hit_tokens=tokens[2]), ts)
            self.store.record_model_usage(ts, provider, model, role, outcome, *tokens,
                                          max(0, int((self.clock() - started) * 1000)), round(cost, 6))
        except Exception as error:
            LOG.warning('Assistant usage record failed exception=%s', type(error).__name__)

    def _acquire(self, link='legacy', cap=None):
        if not (link == 'app_server' and self.pace_app_server is not None) and not self.limiter.try_acquire():
            self._budget_reason = 'rate_limited'
            self._blocked_until = max(self._blocked_until, self.clock() + 20)
            self._budget_blocked = True
            raise router_transport.RouterError('rate_limited')
        cap = cap or (self.cap if link == 'app_server' else self.deepseek_cap)
        # Provider caps are charged at the transport's send boundary. The legacy injected
        # path treats invocation as the send.
        if not (cap.try_acquire() if link == 'legacy' else cap.has_room()):
            self._budget_reason = 'daily_cap'
            wall = self.wall_clock()
            midnight = ((wall + 7*3600) // 86400 + 1) * 86400 - 7*3600
            if link == 'legacy':
                # The injected-transport variants keep the old rule: one cap, and it blocks the turn.
                self._blocked_until = self.clock() + midnight - wall
            else:
                # The cap belongs to this link only: it neither blocks the other link nor touches the shared quota.
                self._cap_until[link] = self.clock() + midnight - wall
            self._budget_blocked = True
            raise router_transport.RouterError('rate_limited')

    def _charge_app_cap(self):
        """Count one App Server call against its daily cap: the turn was really sent."""
        self.cap.try_acquire()

    def _refund(self):
        """Infrastructure/admission waits must not use the foreground retry counter."""
        from .thinking import CURRENT
        turn = CURRENT.get()
        if turn is not None:
            topic = (turn.key.removeprefix('rules:followup:')
                     if turn.key.startswith('rules:followup:') else turn.root_key)
            with self.store._lock, self.store.connection:
                self.store.connection.execute('''UPDATE rules_topics SET attempts=max(0,attempts-1),
                    attempt_reserved=0 WHERE topic_id=? AND attempt_reserved=1''', (topic,))

    def _deepseek(self, job, deadline, usage, start_call):
        """Bind the zero-arg callback to ONE bounded hosted request; never Ollama."""
        c = self.config.model
        if c.provider != 'deepseek' or not c.cloud_consent:
            return None
        called = False

        def call():
            nonlocal called
            if self._closing:
                raise ConnectionError('Assistant is stopping')
            if called:
                raise ValueError('DeepSeek already called')
            called = True
            from .rules_extraction import partition_and_extract
            from .thinking import CLOUD_REQUEST_BUDGET_BYTES
            from .thinking_transport import complete
            bodies = []
            partition_and_extract(job['provider'], job['snapshot'], job['sources'],
                documents=job['data']['documents'], read_context=job['data']['read_context'],
                allow_mixed=len({m.chat_id for m in job['sources']}) > 1,
                limit=CLOUD_REQUEST_BUDGET_BYTES, body_out=bodies)
            if not bodies:
                raise router_transport.RouterError('too_large')
            body = bodies[0]
            from .provider import CloudProvider
            messages = CloudProvider._cloud_messages(job['provider'], body['messages'])
            try:
                key = read_key(c.key_file, c.provider + '|' + c.base_url, group_name='tglistener')
            except ProviderError:
                raise ConnectionError('DeepSeek credential unavailable') from None
            if not key:
                raise ConnectionError('DeepSeek credential unavailable')
            timeout = min(self.settings.deepseek_timeout_s, deadline - self.clock())
            if timeout <= 0:
                raise assistant.TurnBudgetExhausted()
            call_deadline = self.clock() + timeout
            self._acquire('deepseek')
            started = None

            def sent():
                nonlocal started
                if started is None:
                    started = self.clock()
                    self.deepseek_cap.try_acquire()
                    start_call(timeout)

            before = dict(usage)
            outcome = 'error'
            try:
                try:
                    value = complete('deepseek', c.base_url, c.name, messages, body['format'],
                        key=key, timeout=timeout, max_output=c.max_output, usage_sink=usage.update,
                        on_request_sent=sent)
                    sent()  # a completed reply also proves a send through an injected transport
                    outcome = 'ok'
                except ProviderError as error:
                    if getattr(error, 'send_status', None) == 'unknown':
                        LOG.warning('Assistant DeepSeek request send status=unknown')
                    kind = {'auth_failed': 'auth', 'invalid_json': 'schema',
                            'rate_limited': 'rate_limited', 'input_too_large': 'too_large',
                            'response_too_large': 'too_large'}.get(error.code, 'transient')
                    outcome = kind
                    if error.code == 'invalid_json':
                        usage['schema_error_kind'] = 'invalid_json'
                    raise router_transport.RouterError(kind) from None
            finally:
                if started is not None:
                    self._record_usage('deepseek', c.name, 'propose', outcome, started,
                                       usage={key: usage.get(key, 0) - before.get(key, 0)
                                              for key in ('prompt_tokens', 'completion_tokens', 'cache_hit_tokens')})
            if self.clock() >= deadline or self.clock() >= call_deadline:
                raise assistant.TurnBudgetExhausted()
            return value
        return call

    def run(self, job, *, decision_kwargs=None, track_attempt=True):
        return self._run(job, decision_kwargs=decision_kwargs, track_attempt=track_attempt)

    def decide(self, job) -> tuple[list[GroupDecision] | None, int | None, str]:
        """Admit one guarded decision turn and return only executable groups."""
        if (not self.settings.enabled or self.settings.mode != 'live'
                or self.settings.authority != 'decide'
                or (self.settings.decide_chat_ids and job['chat_id'] not in self.settings.decide_chat_ids)
                or job['id_space'] != 'message'):
            raise ValueError('assistant decide is not enabled for this batch')
        result = self._run(job, guard_ctx=job['guard_ctx'])
        if result is None:
            status = self.attempts.status(job['fingerprint'])
            return None, None, 'model_error' if status in ('DONE', 'ESCALATED') else 'infra'
        run_id = job['run_id']
        if result.outcome == 'ok':
            return [replace(group, run_id=run_id) for group in result.decisions], run_id, 'done'
        if result.outcome == 'guard':
            return None, run_id, 'guard'
        return None, run_id, 'infra' if _attempt_outcome(result) == 'infra' else 'model_error'

    def _run(self, job, *, decision_kwargs=None, track_attempt=True, guard_ctx=None):
        if self._closing:
            return None
        deciding = guard_ctx is not None
        run_fp = job.get('fingerprint') or batch_fingerprint(job['sources'])
        fp = job.get('retry_fingerprint', run_fp)
        if not self._turn_lock.acquire(blocking=False):
            if self.settings.mode == 'live':
                self._refund()
            return None
        local = None
        begun = False
        run_claimed = False  # this turn holds Q2's "running" claim until `_settle_run` (or the `finally`)
        try:
            if deciding:
                status, admitted = self.waiting(job['sources'], fingerprint=fp)
                if not admitted:
                    if status not in ('DONE', 'ESCALATED'):
                        self._refund()
                    return None
                with self._queue_lock:
                    self._live_admitted.discard(fp)
            if track_attempt and not self.attempts.begin(fp):
                if self.settings.mode == 'live' and self.attempts.status(fp) not in ('DONE', 'ESCALATED'):
                    self._refund()
                return None
            begun = track_attempt
            self._budget_blocked = False
            self._budget_reason = None
            started = self.clock()
            sources, snapshot = job['sources'], job['snapshot']
            values = dict(created_at=self.store.clock().timestamp(), turn_key='assistant:' + run_fp,
                phase='assistant_' + self.settings.mode, mode=self.settings.mode,
                batch_fingerprint=run_fp, chat_id=sources[0].chat_id,
                message_ids=classification_log._json([m.message_id for m in sources]),
                id_space=job.get('id_space', 'message'), topic_id=job.get('topic_id'),
                rules_fingerprint=snapshot.fingerprint,
                rules_version=getattr(self.store, 'assistant_pack_fingerprint', None),
                final_state='HOLD', error_class='infra')
            if values['id_space'] == 'message':
                values['_source_keys'] = classification_log.source_keys(sources)
            topic_refs = values['id_space'] == 'topic_ref'
            topic_sources = None
            if job.get('pending_reply') or topic_refs:
                values['image_ids'] = classification_log._json(sorted(job['data']['images'] or {}))
            if topic_refs:
                values['_source_keys'] = job['source_keys']
                topic_sources = {ref: (chat_id, mid) for ref, chat_id, mid in job['source_keys']}
            if deciding:
                upcoming_enabled = self.config.code_repro.enabled
                guard_ctx = replace(guard_ctx, upcoming_enabled=upcoming_enabled)
                values.update(phase=PHASE_DECIDE, rules_version=assistant.decide_prefix_hash(
                                  self.pack_text, core_pack=self.core_pack, upcoming=upcoming_enabled),
                              code_precheck_json=classification_log._json(job['code_precheck']),
                              log_thread_id=job['log_thread_id'], outcomes_json='[]')
            with self.store._lock:
                if self._closing: return None
                with self.store.connection:
                    run_id = classification_log._insert_run(self.store.connection, values)
            job['run_id'] = run_id
            if deciding:
                packet, pixels = _decide_payload(job['data'])
                local_images = job['data'].get('image_paths', job['data'].get('images', {}))
            else:
                packet = json.loads(job['body']['messages'][1]['content'])
                pixels = job['body']['messages'][1].get('images', [])
                local_images = job['data']['images']
                if topic_refs and len(sources) == 1:
                    packet['sources'][0]['reply_to_id'] = None
            local = LocalReader(self.config.db_path, sources[0].chat_id,
                batch_message_ids=[m.message_id for m in sources],
                images={str(k): v for k, v in local_images.items()} if isinstance(local_images, dict) else {},
                pack_text=self.pack_text, core_pack=self.core_pack if deciding else None,
                topic_sources=topic_sources)
            if deciding and not pixels:
                pixels = {}
                for image_id in packet.get('images_order', ()):
                    try:
                        pixels[image_id] = local.get_image(str(image_id))['bytes_base64']
                    except (ToolDenied, ToolUnavailable):
                        pass
                packet['images_order'] = list(pixels)
            toolbox = ToolBox(GitHubReader(self.settings.github_token, self.settings.github_repos),
                local, store=self.store, run_id=run_id, max_calls=self.settings.max_tool_calls,
                max_rule_lookups=self.settings.max_rule_lookups if deciding and self.core_pack is not None else None,
                clock=self.clock, wall_clock=self.wall_clock)
            usage = {'calls': 0}
            vendor_auth = {}

            def payment(link, model):
                if link == 'vendor':
                    return vendor_auth.get(model)
                return {'app_server': 'login', 'deepseek': 'key', 'gemini': 'key', 'gpt': 'key'}.get(link)

            primary = self._primary()
            app_model, primary_vendor = primary['model'], primary['connection'] == workflow_models.VENDOR
            call_timing = None

            def start_call(timeout):
                nonlocal call_timing
                usage['calls'] += 1
                job['_sent_calls'] = usage['calls']
                call_timing = (self.wall_clock(), self.clock(), timeout)

            def record_call(link, model, reply, *, error_class=None, schema_error_kind=None,
                            content_text=None, finish_reason=None, counts=None):
                nonlocal call_timing
                timing, call_timing = call_timing, None
                if timing is None or self._closing:
                    return  # Local admission failures do not make a provider call.
                started_at, started_monotonic, timeout = timing
                try:
                    details = dict(link=link, model=model, started_at=started_at, timeout_s=timeout,
                                   provider=model.split(':')[0] if link == 'vendor' else CALL_PROVIDERS.get(link),
                                   auth_kind=payment(link, model),
                                   latency_ms=max(0, int((self.clock() - started_monotonic) * 1000)),
                                   error_class=error_class, schema_error_kind=schema_error_kind,
                                   finish_reason=finish_reason)
                    if reply is not None:
                        content_text = reply.content
                        calls = [dict(id=classification_log.bounded_capture(c.id),
                                      name=classification_log.bounded_capture(c.name),
                                      arguments=classification_log.bounded_capture(c.arguments))
                                 for c in reply.tool_calls]
                        details.update(model=getattr(reply, 'model', None) or model,
                                       latency_ms=getattr(reply, 'latency_ms', details['latency_ms']),
                                       finish_reason=reply.finish_reason,
                                       prompt_tokens=getattr(reply, 'prompt_tokens', 0),
                                       completion_tokens=getattr(reply, 'completion_tokens', 0),
                                       reasoning_tokens=getattr(reply, 'reasoning_tokens', None),
                                       cached_tokens=getattr(reply, 'cached_tokens', 0),
                                       reasoning_text=classification_log.bounded_capture(getattr(reply, 'reasoning_text', None)),
                                       tool_calls_json=json.dumps(calls, ensure_ascii=False))
                    elif type(counts) is dict and counts:
                        # A turn that failed after the server had reported counts: keep them, never invent any.
                        details.update(prompt_tokens=counts.get('prompt_tokens', 0),
                                       completion_tokens=counts.get('completion_tokens', 0),
                                       reasoning_tokens=counts.get('reasoning_tokens'),
                                       cached_tokens=counts.get('cached_tokens', 0))
                    elif link == 'deepseek' and not deciding:
                        details.update(model=self.config.model.name,
                                       prompt_tokens=usage.get('prompt_tokens', 0),
                                       completion_tokens=usage.get('completion_tokens', 0),
                                       cached_tokens=usage.get('cache_hit_tokens', 0),
                                       schema_error_kind=schema_error_kind or usage.get('schema_error_kind'))
                    classification_log.record_model_call(self.store, run_id, usage['calls'],
                        content_text=classification_log.bounded_capture(content_text), **details)
                except Exception as error:
                    LOG.warning('Assistant capture failed exception=%s', type(error).__name__)

            def no_chat(model, messages, **kw):
                # Links without a transport (the retired router pair) cannot be reached from here.
                raise router_transport.RouterError('unsupported')

            def injected_chat(model, messages, **kw):
                """The offline transport seam for the variants without an App Server contract."""
                if self._closing:
                    raise ConnectionError('Assistant is stopping')
                self._acquire()
                arbiter = self.repro_arbiter
                with arbiter.foreground() if arbiter is not None else nullcontext():
                    start_call(kw['timeout'])
                    reply = self.chat(model, messages, **kw)
                if self._closing:
                    raise ConnectionError('Assistant is stopping')
                return reply

            role = 'decide' if deciding else 'propose'

            def app_server_chat(stack, choice, facts_schema=None):
                """One decide turn's App Server chat: local admission, then the bound connection.

                Oversize or unusable images are refused before the limiter, the cap and any connection, so a
                refusal that is not a call is not counted as one."""
                app, host = self.app, self.config.code_repro.app_server
                bound = broken = None
                extra = {} if facts_schema is None else {'facts_schema': facts_schema}
                if choice['effort'] is not None:
                    extra['effort'] = choice['effort']
                try:
                    bound = stack.enter_context(self._open_chat(
                        host.socket, workspace=host.workspace, model=choice['model'],
                        link_timeout_s=app.link_timeout_s, max_images=app.max_images,
                        upcoming=bool(deciding and guard_ctx.upcoming_enabled), quota=self.quota,
                        cancel=self._cancel, quota_clock=self.clock, **extra))
                except router_transport.RouterError as error:
                    broken = error

                def chat(model, messages, **kw):
                    if self._budget_blocked and choice is not primary:
                        # A local limiter can also raise rate_limited before a turn is sent.
                        raise router_transport.RouterError('rate_limited')
                    if self._closing:
                        raise ConnectionError('Assistant is stopping')
                    if broken is not None:
                        raise broken
                    call_deadline = min(deadline, self.clock() + kw['timeout'])
                    self._acquire('app_server')  # cap read only; the paced runner waits immediately before send
                    turn = {'sent': False, 'started': self.clock()}

                    def before_send(bound_deadline):
                        expires = min(call_deadline, bound_deadline)
                        if self.pace_app_server is not None:
                            self.pace_app_server(expires)
                        if self.clock() >= expires:
                            raise router_transport.RouterError('transient', host_deadline=True)

                    def turn_sent():
                        """The `turn/start` frame went out: only now is this a model call (cap, timing, usage, row)."""
                        if turn['sent']:
                            return
                        turn.update(sent=True, started=self.clock())
                        self._charge_app_cap()
                        start_call(max(0, call_deadline - self.clock()))

                    # The real adapter calls the hook at that moment. A bound chat without one (an offline
                    # seam) has no earlier stage to tell apart, so the call itself is the send.
                    hooked = hasattr(type(bound), 'on_turn_sent')
                    if hooked:
                        bound.on_turn_sent = turn_sent
                    outcome, reply, counts = 'error', None, None
                    try:
                        if hooked:
                            # Map the runtime's remaining budget to the socket adapter's monotonic clock.
                            remaining = call_deadline - self.clock()
                            bound.not_after = time.monotonic() + remaining
                            bound.before_turn_send = lambda end: before_send(self.clock() + end - time.monotonic())
                            reply = bound(model, messages, **dict(kw, timeout=remaining))
                        else:
                            before_send(call_deadline)
                            kw['timeout'] = call_deadline - self.clock()
                            turn_sent()
                            reply = bound(model, messages, **kw)
                        outcome = 'ok'
                    except router_transport.RouterError as error:
                        outcome = _usage_outcome(error)
                        counts = getattr(error, 'usage', None)
                        if choice is primary and (error.kind == 'rate_limited' or getattr(error, 'gate_busy', False)):
                            waits.add('quota')  # the shared quota or the session gate, not the link's own fault
                        raise
                    finally:
                        if hooked:
                            bound.on_turn_sent = None
                            bound.before_turn_send = None
                            bound.not_after = None
                        # Only a turn that was sent counts: a local refusal (no consent, quota, cap, oversize
                        # input) and a failed connection or `thread/start` are not model calls and leave no row.
                        if turn['sent']:
                            self._record_usage(
                                'app_server', model, role, outcome, turn['started'], reply=reply,
                                usage=None if not counts else dict(
                                    prompt_tokens=counts.get('prompt_tokens', 0),
                                    completion_tokens=counts.get('completion_tokens', 0),
                                    cache_hit_tokens=counts.get('cached_tokens', 0)))
                    if self._closing:
                        raise ConnectionError('Assistant is stopping')
                    return reply
                return chat

            def packed_deepseek(model, messages, **kw):
                if self._budget_blocked and model == workflow_models.FLASH:
                    # A local limiter can also raise rate_limited before a turn is sent.
                    raise router_transport.RouterError('rate_limited')
                if self._closing:
                    raise ConnectionError('Assistant is stopping')
                c = self.config.model
                call_deadline = min(deadline, self.clock() + kw['timeout'])
                try:
                    key = read_key(c.key_file, c.provider + '|' + c.base_url, group_name='tglistener')
                except ProviderError:
                    raise ConnectionError('DeepSeek credential unavailable') from None
                if not key:
                    raise ConnectionError('DeepSeek credential unavailable')
                self._acquire('deepseek')
                arbiter = self.repro_arbiter
                with arbiter.foreground(shared_router=False) if arbiter is not None else nullcontext():
                    timeout = call_deadline - self.clock()
                    if timeout <= 0:
                        raise router_transport.RouterError('transient', host_deadline=True)
                    started, outcome, reply = None, 'error', None

                    def sent():
                        nonlocal started
                        if started is None:
                            started = self.clock()
                            self.deepseek_cap.try_acquire()
                            start_call(timeout)

                    try:
                        reply = router_transport.deepseek_chat(c.base_url, key, model, messages,
                            max_output=c.max_output, on_request_sent=sent, **dict(kw, timeout=timeout))
                        sent()  # a completed reply also proves a send through an injected transport
                        outcome = 'ok'
                    except router_transport.RouterError as error:
                        if getattr(error, 'send_status', None) == 'unknown':
                            LOG.warning('Assistant DeepSeek request send status=unknown')
                        outcome = _usage_outcome(error)
                        raise
                    finally:
                        if started is not None:
                            self._record_usage('deepseek', model, role, outcome, started, reply=reply)
                if self._closing:
                    raise ConnectionError('Assistant is stopping')
                return reply

            def connected_vendor(stack, choice, facts_schema=None):
                """The same turn as on the App Server, answered by a connected provider. Its limits never touch the
                quota shared with Code Repro. As the primary link it counts against the cap of that link."""
                cap = self.cap if choice is primary else self.deepseek_cap
                bound = stack.enter_context(self._open_chat(
                    vendor_chat.SOCKET, workspace='/', model=choice['model'], link_timeout_s=vendor_chat.LINK_S,
                    max_images=self.app.max_images, upcoming=bool(deciding and guard_ctx.upcoming_enabled),
                    quota=self._quota_of(choice) if choice is primary else AppServerQuota(),
                    cancel=self._cancel, quota_clock=self.clock, connect=vendor_chat.connect,
                    effort=choice['effort'], **({} if facts_schema is None else {'facts_schema': facts_schema})))

                def chat(model, messages, **kw):
                    if self._budget_blocked:
                        # A local limiter can also raise rate_limited before a turn is sent.
                        raise router_transport.RouterError('rate_limited')
                    if self._closing:
                        raise ConnectionError('Assistant is stopping')
                    call_deadline = min(deadline, self.clock() + kw['timeout'])
                    self._acquire(model, cap)
                    arbiter = self.repro_arbiter
                    with arbiter.foreground(shared_router=False) if arbiter is not None else nullcontext():
                        timeout = call_deadline - self.clock()
                        if timeout <= 0:
                            raise router_transport.RouterError('transient', host_deadline=True)
                        started, outcome, reply, counts = None, 'error', None, None

                        def sent():
                            nonlocal started
                            if started is None:
                                started = self.clock()
                                cap.try_acquire()
                                start_call(timeout)

                        bound.on_turn_sent = sent
                        try:
                            reply = bound(model, messages, **dict(kw, timeout=timeout))
                            sent()  # a completed reply also proves a send through an injected transport
                            outcome = 'ok'
                        except router_transport.RouterError as error:
                            outcome, counts = _usage_outcome(error), getattr(error, 'usage', None)
                            raise
                        finally:
                            if started is not None:
                                auth = getattr(reply, 'auth_kind', None)
                                vendor_auth[model] = auth if auth in ('login', 'key') else None
                                self._record_usage(
                                    model.split(':')[0], model, role, outcome, started, reply=reply,
                                    usage=None if not counts else dict(
                                        prompt_tokens=counts.get('prompt_tokens', 0),
                                        completion_tokens=counts.get('completion_tokens', 0),
                                        cache_hit_tokens=counts.get('cached_tokens', 0)))
                    if self._closing:
                        raise ConnectionError('Assistant is stopping')
                    return reply
                return chat

            payload = list(packet['sources']) if deciding else packet['sources']
            if deciding:
                visible = frozenset(packet.get('images_order', ()))
                payload = [dict(row, pixels_available=row['message_id'] in visible) for row in payload]
                candidates = visible_recent_candidates(
                    guard_ctx.recent_targets, guard_ctx.upcoming_targets if guard_ctx.upcoming_enabled else None)
                visible_upcoming = {row['candidate_id']: guard_ctx.upcoming_targets[row['candidate_id']]
                                    for row in candidates if row.get('kind') == 'upcoming' and payload}
                guard_ctx = replace(guard_ctx, seen_image_ids=guard_ctx.seen_image_ids & visible,
                                    upcoming_targets=visible_upcoming)
                packet['decision_context'] = dict(
                    write_repo=guard_ctx.gh_repo, append_confidence=guard_ctx.append_confidence,
                    question_block_ids=sorted(guard_ctx.question_block_ids),
                    reply_targets=[dict(message_id=mid, number=number, state=state)
                                   for mid, (number, state) in sorted(guard_ctx.reply_targets.items())],
                    recent_ticket_candidates=candidates)
            # Documents and historical context remain explicitly untrusted source data.
            if payload:
                payload[0] = dict(payload[0], batch_context={k: v for k, v in packet.items()
                                  if k not in ('sources', 'source_ids', 'images_order')})
                if topic_refs:
                    payload[0]['batch_context']['id_space'] = 'topic_ref'
            from .provider import _image_mime
            image_pairs = (pixels.items() if isinstance(pixels, dict)
                           else zip(packet.get('images_order', ()), pixels))
            images = {str(mid): encoded if deciding and encoded.startswith('data:')
                      else 'data:' + (_image_mime(encoded) or 'image/png') + ';base64,' + encoded
                      for mid, encoded in image_pairs}
            # Images are judged by where the case came from, not by what was downloaded: the sources that carry
            # an image (in this turn's own id space: message ids, or topic refs) are the images the model must
            # see. A failed download shrinks `images` but must not shrink the consent that applies.
            required = {str(m.message_id) for m in sources if m.has_image}
            incomplete = required != set(images)
            over_cap = len(required) > min(assistant_app_server.MAX_IMAGES, self.app.max_images, VISION_MAX_IMAGES,
                                           getattr(self.config.attachments, 'max_per_case', VISION_MAX_IMAGES))
            unavailable = incomplete and not over_cap
            deadline = min(started + self.settings.turn_deadline_s, job.get('deadline', float('inf')))
            decide_kwargs = {}
            if deciding:
                decide_kwargs.update(batch=sources, guard_ctx=guard_ctx, core_pack=self.core_pack,
                                     decision_snapshot=snapshot)
            links = []
            waits = set()  # 'quota' when this turn waited on the shared quota or the session gate
            app_blocked = None
            app_eligible = self._app_usable(bool(required), deciding=deciding, model=app_model)
            primary_link = assistant.Link(primary['connection'], app_model,
                                          vendor_chat.LINK_S if primary_vendor else self.app.link_timeout_s)
            if app_eligible:
                if over_cap:
                    # Reject locally even during a shared cooldown. Never forward a partial case.
                    links = [primary_link]
                elif unavailable:
                    app_blocked = 'images'  # some of the case's images are missing: never send a part of them
                elif self.clock() < self._cap_until.get(self._link_name(primary), 0):
                    app_blocked = 'cap'  # this link's own daily cap is spent
                elif self._quota_of(primary).blocked(self.clock()):
                    app_blocked = 'quota'  # its quota is cooling down: do not even try the link
                    if not primary_vendor:
                        waits.add('quota')
                else:
                    links = [primary_link]
            elif deciding:
                app_blocked = 'consent'
            images_fit = not over_cap and (not images or assistant_app_server.pixels_fit(
                images, max_images=self.app.max_images))
            flash = self.config.model.name == workflow_models.FLASH
            # A reply to a pending question uses grouped facts twice (message, then
            # topic refs). It still belongs to the same live, opted-in decide chat.
            followup = (bool(required) and not deciding and self.settings.mode == 'live' and app_eligible
                        and (job.get('pending_reply') or topic_refs)
                        and all(self._decides(m.chat_id) for m in sources)
                        and all(self._decides(chat_id) for _, chat_id, _ in job.get('source_keys', ())))
            facts_schema = None if deciding else assistant._schema(assistant._snapshot())
            route = None
            if (deciding or topic_refs or followup) and not incomplete and images_fit:
                route = self._quota_route(bool(required), primary)
            if route is not None:
                chosen = route['connection'] != 'deepseek'
                limited = chosen or flash and (deciding or followup)
                if ((not required or limited and (deciding or followup))
                        and (not limited or self.cap.has_room() and (links or app_blocked == 'quota'))):
                    decide_kwargs.update(
                        deepseek_link=assistant.Link(route['connection'], route['model'], {
                            'vendor': vendor_chat.LINK_S, 'app_server': self.app.link_timeout_s}.get(
                                route['connection'], self.settings.deepseek_timeout_s)),
                        decide_deepseek=packed_deepseek, quota_fallback=limited)
            if not deciding and not app_eligible and not app_model and self._legacy_links():
                links = [assistant.Link(n, m, t) for n, m, t in zip(('gemini', 'gpt'), self.settings.models,
                             (self.settings.gemini_timeout_s, self.settings.gpt_timeout_s))]
                if topic_refs:
                    links.reverse()
            app_link = bool(links) and links[0] is primary_link
            claim = app_link and not primary_vendor and self.settings.mode == 'live'
            with ExitStack() as stack:
                if claim:
                    self._begin_run(fp)  # Q2: Code Repro does not start a case while this turn runs
                    run_claimed = True
                def refuse_images(*args, **kwargs):
                    raise router_transport.RouterError('too_large')

                if app_link:
                    ask = connected_vendor if primary_vendor else app_server_chat
                    chat = ask(stack, primary, facts_schema) if images_fit else refuse_images
                else:
                    chat = injected_chat if links else no_chat
                breakers = {n: _BreakerView(self, b) for n, b in self.breakers.items()}
                if 'deepseek_link' in decide_kwargs and route['connection'] != 'deepseek':
                    ask = app_server_chat if route['connection'] == 'app_server' else connected_vendor
                    decide_kwargs['decide_deepseek'] = ask(stack, route, facts_schema)
                plain = None if deciding or topic_refs or required else self._quota_route(False, primary)
                result = assistant.run_turn(sources_payload=payload, images=images, pack_text=self.pack_text,
                    links=links, chat=chat, toolbox=toolbox, breakers=breakers,
                    redact=redact_data, deepseek=(None if plain is None or plain['connection'] != 'deepseek'
                        else self._deepseek(job, deadline, usage, start_call)),
                    images_carry_data=any(m.has_image for m in sources),
                    deadline_s=max(0, deadline - self.clock()), clock=self.clock, record_call=record_call,
                    topic_refs=topic_refs, **decide_kwargs)
            if deciding and result.outcome == 'ok' and getattr(result, 'docs_context', None) is not None:
                bound, errors = bind_for_listener(result.decisions, sources, result.docs_context)
                result.requested_states = tuple(group.state for group in result.decisions)
                result.decisions = bound
                if errors:
                    result.outcome, result.error_class, result.violations = 'guard', errors[0].guard, errors
            result.model_calls = usage['calls']
            if self._closing:
                return None  # A late worker must not write after store.close().
            if self._budget_blocked and result.outcome != 'ok':
                result.outcome, result.error_class = 'infra', self._budget_reason
                result.infra = True
            elif (result.error_class is None and result.outcome != 'ok'
                  and (app_blocked == 'consent' and deciding or unavailable)):
                result.error_class = 'cloud_consent' if app_blocked == 'consent' else 'image_unavailable'
                if deciding and result.error_class == 'image_unavailable' and job.get('images_gone'):
                    # The image no longer exists on Telegram. Waiting cannot fix it, so this spends an attempt
                    # and the Owner hears about the case after the last one.
                    result.outcome, result.infra = 'failed', False
            if app_eligible and self.settings.mode == 'live':
                # Q2: hold the priority only while the wait is the shared quota's or the session gate's: never for a
                # local limit (rate limiter, daily cap), a missing consent, the link's own fault, or after another
                # provider answered. Only this message's claim changes.
                self._settle_run(fp, bool(required), 'quota' in waits and not self._budget_blocked
                                 and app_blocked != 'cap' and _attempt_outcome(result) == 'infra')
                run_claimed = False
            if track_attempt:
                self.attempts.finish(fp, 'ok' if result.outcome == 'guard' else _attempt_outcome(result))
                self._queue_live(fp, _attempt_outcome(result))
            begun = False
            if _attempt_outcome(result) == 'infra' and self.settings.mode == 'live':
                self._refund()
            projected = {}
            if deciding:
                states = result.decisions if result.outcome == 'ok' else []
                projected['outcomes_json'] = _decide_outcomes(
                    result, sources, guard_ctx.gh_repo, guard_ctx.recent_targets, guard_ctx.upcoming_targets)
                template = states[0].template if len(states) == 1 else None
                if template:
                    template += '.md'
            else:
                states, template, projected = self._evaluate_proposal(job, result, decision_kwargs)
            answered = next((row for row in (primary, route) if row and result.link in workflow_models.ANSWERS_CHAT
                             and row['model'] == result.model), None)
            values = dict(provider={'deepseek': 'deepseek', 'app_server': 'app_server', 'gemini': '9router', 'gpt': '9router',
                                    'vendor': (result.model or '').split(':')[0]}.get(result.link),
                model=result.model or (self.config.model.name if result.link == 'deepseek' else None),
                effort=answered and answered['effort'], auth_kind=payment(result.link, result.model),
                model_calls=result.model_calls, tokens_in=result.prompt_tokens + usage.get('prompt_tokens', 0),
                tokens_out=result.completion_tokens + usage.get('completion_tokens', 0),
                cache_hit_tokens=result.cached_tokens + usage.get('cache_hit_tokens', 0),
                reasoning_tokens=result.reasoning_tokens, finish_reason=result.finish_reason,
                fallback=int(result.fallback), fallback_reason=result.fallback_reason,
                error_class=result.error_class, latency_ms=result.latency_ms,
                circuit_state=','.join(n + ':' + b.state for n, b in self.breakers.items()),
                retry_at=(self.store.clock().timestamp() + max(0, max(self.attempts.retry_at(fp) or 0,
                    self._blocked_until) - self.clock())) if self.attempts.retry_at(fp) is not None else None,
                final_state=states[0].state if len(states) == 1 else 'MULTI' if states else
                    'ESCALATED' if self.attempts.status(fp) == 'ESCALATED' else 'HOLD',
                decision_rule=states[0].rule if len(states) == 1 else
                    result.error_class if deciding and result.outcome == 'guard' else None,
                template=template, **projected)
            with self.store._lock:
                if self._closing: return None
                with self.store.connection:
                    self.store.connection.execute('UPDATE classification_runs SET ' +
                        ','.join(k + '=?' for k in values) + ' WHERE run_id=?', (*values.values(), run_id))
            return result
        finally:
            if begun:
                self.attempts.finish(fp, 'infra')
                if self.settings.mode == 'live':
                    self._refund()
            if run_claimed:
                self._end_run(fp)  # an exception or an early return left the claim open
            if local is not None:
                local.close()
            self._turn_lock.release()

    def _evaluate_proposal(self, job, result, decision_kwargs):
        from .rules_evaluation import _evaluate_batch

        groups = job['parse'](json.dumps(result.proposal)) if result.proposal else None
        outcomes = None
        # Evaluate with the exact same grounding/partition/decision code, without review I/O.
        if groups is not None:
            class ProposalProvider:
                def __getattr__(self, name):
                    return getattr(job['provider'], name)
            outcomes = _evaluate_batch(job['snapshot'], ProposalProvider(), job['sources'],
                **(decision_kwargs or {}), proposal_groups=groups, review=False)
        projected = SimpleNamespace(values={})
        token = classification_log.CURRENT.set(projected)
        try:
            classification_log.note_proposal(groups, job['snapshot'])
        finally:
            classification_log.CURRENT.reset(token)
        states = [d for _, d in outcomes or ()]
        template = None
        if len(states) == 1 and states[0].state == 'READY' and states[0].intent in ('bug', 'task', 'feedback'):
            template = states[0].intent + '.md'
        return states, template, projected.values

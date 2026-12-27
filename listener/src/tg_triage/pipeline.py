"""Group messages into windows (cases), split each closed window into topics, one issue per topic.

Messages arrive one at a time and are attached to a window ("case") by the store (Assistant
definition 12.1). A window is analyzed when it is due: a command arrived, it is full, its
window expired, or aggregation is disabled. On close, the model splits the window into topic
groups (12.9); every group with a ticket or needs-human verdict becomes exactly one issue
holding only its own messages. The model only returns JSON; this module checks the partition
and decides every action. A classifier without `split_topics` (the single-message fakes) is
treated as one group per window.

Assistant definition 12.13 (replaces the "must be tagged" gate of 12.11): a group becomes an issue when
  - it has a /command with content, or a message that tags the listener (forced, whatever the model said:
    a model "chat" or "unsure" gives a needs-human issue), or
  - the model calls it bug, task or feedback (feature included) with enough confidence (automatic).
Uncertain work requests and model failures become needs-human issues and receive clarification replies
in the source group without requiring a tag or command. Chat (including pure information questions)
and noise stay in SQLite. A standalone photo without a request still waits as pending_review.

Assistant definition 12.12: the model (with reasoning) judges chat / bug / task / feedback, and no
keyword list decides it. Code keeps only the safety locks, in `_safety`: a structural block for groups
with no product content, the question rule, e-mail / phone redaction in the issue (issue_format), the
hourly issue limit and the full reconciliation. Every group logs a `reason` code (never any content).
"""

import logging
import os
import re
import threading
import time
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone

from . import group_notices, reactions, rules
from .attachments import AttachmentProcessor, AttachmentResult, creation_source_evidence_allowed
from .issue_format import format_issue
from .ticket_templates import active
from .models import (CaseAnalysis, Classification, Decision, ISSUE_TYPES, PRIORITIES, TICKET_CATEGORIES,
                     TICKET_TYPES, TopicGroup, VERDICTS, canonical_category)

LOG = logging.getLogger(__name__)
CREATION_WAIT_BOUNDARIES = 3
CREATION_WAIT_AGE = timedelta(seconds=60)


def _related_body(body, repo, number):
    return body+'\n\n'+active().render('comments.md','append.related',{'url':f'https://github.com/{repo}/issues/{number}'})+'\n'


CASE_STATUS = {"noise": "noise", "chat": "chat", "pending_review": "pending_review",
               "rate_limited": "error", "error": "error", "case_open": "open", "followup": "done"}
# Written by code (never by the model) into the "Cần làm rõ" section of a fallback ticket.
FALLBACK_NOTE = ("Em không tách được chủ đề cho các tin này. "
                 "Bạn muốn team xử lý gì, ở màn hình/chức năng nào và kết quả mong muốn là gì?")
VISION_NOTE = ("Em chưa đọc hoặc chưa xác định được ảnh thuộc yêu cầu nào. "
               "Bạn muốn team xử lý phần nào trong ảnh và kết quả mong muốn là gì?")
# When one window yields several outcomes, the most urgent one is reported as the window's.
_RANK = {"error": 0, "rate_limited": 1, "issue": 2, "dry_run_issue": 2,
         "needs_human": 3, "dry_run_needs_human": 3, "pending_review": 4, "chat": 5, "noise": 6}
# 12.11: groups kept in SQLite only; no GitHub call, no reaction.
NO_TICKET_ACTIONS = ("noise", "chat", "pending_review")
# Why a group did not become a ticket (stored per message, exported in the CSV `reason` column).
REASON_AUTO_NEEDS_HUMAN = "auto_needs_human"  # uncertain work request or model failure, no tag required
REASON_MODEL_CHAT = "model_chat"              # model: plain talk, nothing for the team
REASON_FORCED_COMMAND = "forced_command"      # a /command with content: always an issue (12.13)
REASON_FORCED_MENTION = "forced_mention"      # a message tags the listener: always an issue (12.13)
REASON_AUTO_PREFIX = "auto_"                  # auto_bug | auto_task | auto_feedback: confident model verdict
REASON_QUESTION = "question_no_ticket"        # a question (model or /question) is chat, never a ticket
REASON_SAFETY_BLOCK = "safety_block"          # only contact data / acknowledgement / empty command
REASON_MODEL_NOISE = "model_noise"
# A group the model called chat is an acknowledgement when its own words (command, e-mail, phone and
# @handle removed) number at most this many; a few more are allowed when contact data is shared.
MAX_ACK_WORDS = 3
MAX_CONTACT_WORDS = 5

_EMAIL = re.compile(r"[\w.+%\-]+@[\w\-]+(?:\.[\w\-]+)+")
_PHONE = re.compile(r"\+?\d[\d .\-]{6,}\d")
_HANDLE = re.compile(r"@\w+")
_WORD = re.compile(r"\w*[^\W\d_]\w*")


@dataclass
class Plan:
    """What to do with one group of messages, fully decided before anything is sent."""

    key: str                       # unique per group: <chat_id>:<smallest message id>
    messages: list                 # time order
    first: object                  # message that carries the marker and the OK-hand reaction
    tier: str
    action: str                    # issue | needs_human | noise | chat | pending_review
    classification: Classification | None = None
    typed: bool = False            # type label is trusted even though the issue needs a human
    clarify: tuple | None = None   # missing_info; None = single-case (legacy) rendering
    text: tuple | None = None      # model (title, summary) shown on a needs-human issue
    reason: str | None = None      # why a group was set aside (noise / chat / pending_review)
    key_ids: tuple = ()
    chat_hint: bool = False        # a command group the model called chat (12.11 point 7)
    fallback: bool = False         # no usable model judgment at all (model down, partition or JSON unusable)
    model_reason: str | None = None   # 12.12: the model's short why; stored for the reviewer only
    details: object = None          # 12.15: optional model fields, only passed to the renderer
    document_reads: tuple = ()       # host read proofs, never model content or authority
    related_issue_number: int | None = None  # host-proven replied ticket; never a model target
    evidence_messages: tuple | None = None  # original composite provenance, not managed source membership
    rule_id: str | None = None      # readiness row (e.g. R10) for the footer of a markdown-rule ticket


def _order(item):
    when = item.received_at
    return (when if when.tzinfo is not None else when.replace(tzinfo=timezone.utc), item.message_id)


def validate_partition(groups, expected_ids):
    """Return the groups when they cover `expected_ids` exactly once each, else None (12.9)."""
    if not isinstance(groups, (tuple, list)) or not groups:
        return None
    seen = set()
    for group in groups:
        if not isinstance(group, TopicGroup) or not group.message_ids:
            return None
        for value in group.message_ids:
            if type(value) is not int or value not in expected_ids or value in seen:
                return None
            seen.add(value)
    return tuple(groups) if seen == set(expected_ids) else None


def decide(classification, tier, threshold) -> str:
    if not isinstance(classification, Classification) or not classification.is_valid():
        return "needs_human"
    if tier != "rule" and classification.confidence < threshold:
        return "needs_human"
    return "noise" if classification.type == "noise" else "issue"


def decide_case(analysis, tier, threshold):
    """Return (action, classification) for a model verdict; anything doubtful is needs_human."""
    if not isinstance(analysis, CaseAnalysis) or analysis.verdict not in VERDICTS:
        return "needs_human", None
    if analysis.verdict == "needs_human" or (analysis.verdict == "ticket" and analysis.actionable is False):
        return "needs_human", None
    value = analysis.classification
    if not isinstance(value, Classification) or not value.is_valid():
        return "needs_human", None
    if analysis.verdict == "ticket" and value.type not in TICKET_TYPES:
        return "needs_human", None
    if analysis.verdict == "noise" and value.type != "noise":
        value = replace(value, type="noise")
    return decide(value, tier, threshold), value


def decide_group(group, threshold):
    """Return (action, classification) for a model group; anything doubtful is needs_human."""
    if not isinstance(group, TopicGroup) or group.verdict not in VERDICTS:
        return "needs_human", None
    if group.verdict == "needs_human" or (group.verdict == "ticket" and group.actionable is False):
        return "needs_human", None
    value = group.classification()
    if group.verdict == "noise":
        # Nothing is posted for noise, so empty wording must not turn a courtesy into a ticket.
        value = replace(
            value, type="noise", title=(value.title or "").strip() or "Không cần xử lý",
            summary=(value.summary or "").strip() or "Tin không cần tạo issue",
            priority=value.priority if value.priority in PRIORITIES else "low")
    if not value.is_valid():
        return "needs_human", None
    if group.verdict == "ticket" and value.type not in TICKET_TYPES:
        return "needs_human", None
    return decide(value, "model", threshold), value


def _chat_value(wording):
    """What is stored for a chat group: its model wording, with defaults when it is unusable."""
    confidence = wording.confidence
    return Classification(
        "chat", confidence if type(confidence) in (int, float) and 0 <= confidence <= 1 else 1.0,
        (wording.title or "").strip() or "Trao đổi thường",
        (wording.summary or "").strip() or "Trao đổi giữa thành viên, không có việc cho team", "low")


def _has_content_command(messages) -> bool:
    """12.13: a /command that carries content. An empty command has nothing to ticket."""
    for item in messages:
        if rules.is_command(item.text):
            rule = rules.evaluate(item.text)
            if rule is not None and rule.type != "noise":
                return True
    return False


def _tagged(messages) -> bool:
    """12.13: Telegram's own `mentioned` flag only. An "@" inside an e-mail or in the text is never a tag."""
    return any(item.mentions_listener for item in messages)


def _own_words(text) -> int:
    """Words of a message that are not a command prefix, e-mail, phone number or @handle (structure only)."""
    text = text or ""
    match = rules.COMMAND.match(text)
    if match:
        text = text[match.end():]
    for pattern in (_EMAIL, _PHONE, _HANDLE):
        text = pattern.sub(" ", text)
    return len(_WORD.findall(text))


def _contentless(messages, model_chat) -> bool:
    """12.13 safety block: no product content. Only contact data (no word left once e-mail, phone and
    @handle are removed), or, when the model itself called the group chat, a few words of acknowledgement.
    A photo is content. No keyword list is involved."""
    if any(item.has_attachment for item in messages):
        return False
    total = sum(_own_words(item.text) for item in messages)
    shares_contact = any(_EMAIL.search(item.text or "") or _PHONE.search(item.text or "") for item in messages)
    return total == 0 or (model_chat and total <= (MAX_CONTACT_WORDS if shares_contact else MAX_ACK_WORDS))


def _legacy_analysis(value, messages):
    """Adapt a classifier that only offers `classify(text)` to a case verdict."""
    if not isinstance(value, Classification) or not value.is_valid():
        return None
    verdict = "noise" if value.type == "noise" else "ticket"
    return CaseAnalysis(verdict, value, tuple(item.message_id for item in messages))


class Pipeline:
    @property
    def creation_source_evidence_allowed(self) -> bool:
        main = getattr(self.config, "main_project", None)
        return creation_source_evidence_allowed(self.config.gh_repo) and not (main and main["choice"]["public"])

    @property
    def private_creation_chat_allowed(self) -> bool:
        if not self._private_chat_allowed:
            return False
        from .github_issues import GitHubError

        try:
            return self.github.private_creation_destination_verified() is True
        except GitHubError:
            return False

    @property
    def notice_sender(self):
        return self._notice_sender

    @notice_sender.setter
    def notice_sender(self, sender):
        if sender is None or not self.config.decision_rules_enabled:
            self._notice_sender = sender
            return
        if getattr(sender, '_rules_sender_owner', None) is self:
            self._notice_sender = sender
            return
        if isinstance(getattr(sender, '_rules_sender_owner', None), Pipeline):
            sender = sender._rules_sender_raw

        def guarded(chat_id, message_id, text):
            if not group_notices.is_ops_target(self.config.telegram, chat_id):
                from .rules_pending_store import RulesHalt
                LOG.error('H7: rules text send refused for non-ops chat_id=%s', chat_id)
                raise RulesHalt('H7: rules text send to non-ops chat refused')
            return sender(chat_id, message_id, text)

        guarded._rules_sender_owner = self
        guarded._rules_sender_raw = sender
        self._notice_sender = guarded

    def scenario_session(self, topic_id, **host):
        """Open a versioned, preview-only assistant session from trusted host capabilities."""
        if self.rules_pending is None or not self.rules_pending.scenario_plans:
            return None
        from .scenario_enrichment import ScenarioSession
        return ScenarioSession(self, topic_id, **host)

    def scenario_context(self, topic_id, *, readers=None, pins=None, cancel=None):
        """Return the optional plan after the GĐ1 transaction has completed."""
        if self.rules_pending is None or not self.rules_pending.scenario_plans:
            return None
        from .scenario_plans import ScenarioContext, latest_plan
        with self.store._lock:
            if latest_plan(self.store.connection, topic_id) is None:
                return None
            view = ScenarioContext(self.store, topic_id)
        if readers is None and pins is None:
            return view
        if readers is None or pins is None:
            raise ValueError("Both source readers and pins are required")
        view.load_tools(settings=self.config.code_repro, repo=self.config.gh_repo,
                        readers=readers, pins=pins, cancel=cancel)
        return view

    def __init__(self, config, store, classifier, github=None, *, timer=time.monotonic,
                 uploader=None, downloader=None, reactor=None, notice_sender=None, notice_editor=None,
                 rules_snapshot=None, assistant_pack=None, private_chat_allowed=False, scenario_plans=False, editor=None,
                 bug_trial=None, bug_live=None):
        self.config = config
        self.reactor = reactor
        self.notice_sender = notice_sender
        self.notice_editor = notice_editor
        self.rules_snapshot = rules_snapshot
        self.assistant_pack = assistant_pack
        self.rules_pending = None
        self.bug_live = bug_live
        if bug_live is not None:
            from .bug_live import LiveBug
            from .editor_live import LiveEditor, ReadOnlyGitHub
            if not (type(bug_live) is LiveBug and bug_trial is None and scenario_plans is True
                    and config is bug_live.config and type(editor) is LiveEditor and editor is bug_live.editor
                    and store is bug_live.store and type(github) is ReadOnlyGitHub and bug_live.current()):
                raise ValueError("Bug canary needs a scoped live host")
        self.bug_trial = bug_trial
        if bug_trial is not None:
            from .bug_trial import BugTrial, EditorHost
            if not (type(bug_trial) is BugTrial and isinstance(editor, EditorHost) and editor.rehearsal is True
                    and config.decision_rules_enabled and scenario_plans is True and not config.code_repro.enabled):
                raise ValueError("Bug trial requires a rehearsal editor and isolated rules")
        if config.decision_rules_enabled:
            if rules_snapshot is None:
                raise ValueError('rules snapshot required')
            from .rules_pending_store import RulesHalt, RulesPendingStore
            from . import gd2_toolbox
            # Record the existing decision in the scenario journal, never reclassify it.
            # A recording flag does not authorize a capture, upload or ticket edit.
            record_plans = (config.mode == "live" and config.code_repro.enabled
                            and getattr(config, "gd2_raw", {}).get("enabled") is True)
            self.rules_pending = RulesPendingStore(store, scenario_plans=scenario_plans or record_plans)
            # Only this live, all-intent backend owns new source checks. The legacy worker
            # remains available to settle previously claimed creates and follow-ups.
            self.rules_pending.gd2_repro = (record_plans and gd2_toolbox.configured()
                                            and bug_trial is None and bug_live is None)
            self.rules_pending.bug_only = (bug_trial is not None or bug_live is not None
                                           or (record_plans and not gd2_toolbox.configured()))
            if self.rules_pending.unresolved_ambiguity():
                raise RulesHalt('unresolved ambiguous operation; Owner inspection required')
        self.store = store
        self.classifier = classifier
        self.github = github
        self._private_chat_allowed = (private_chat_allowed is True
                                      and config.code_repro.enabled and config.mode == 'live'
                                      and self.creation_source_evidence_allowed)
        self.timer = timer
        self.assistant_runtime = None
        if config.decision_rules_enabled and config.assistant.enabled:
            from .assistant_extractor import AssistantExtractor
            from .secrets_store import SecretsStore
            def ops_notice(text):
                if self.notice_sender is not None and config.telegram.ops_chat_id is not None:
                    self.notice_sender(config.telegram.ops_chat_id, None, text)
            secret_paths = getattr(config, 'secrets', None)
            self.assistant_runtime = AssistantExtractor(config, store,
                assistant_pack.text if assistant_pack is not None else '', ops_notice=ops_notice,
                core_pack=getattr(assistant_pack, 'core', None),
                secrets_store=SecretsStore(secret_paths) if secret_paths is not None else None)
            store.assistant_runtime = self.assistant_runtime
        self._lock = threading.RLock()
        self._turn_images = threading.local()
        self.editor = editor
        self._prepared_images = None
        self._creation_busy_skips = {}
        if config.autonomous_enabled:
            self.store.enable_topic_registry()
            self.store.enable_autonomy()
        self.attachments = AttachmentProcessor(
            config.attachments, store, repo=config.gh_repo,
            downloader=downloader, uploader=uploader, editor=editor, strict_uploads=config.decision_rules_enabled)

    @property
    def _prepared_images(self):
        return getattr(self._turn_images, "images", None)

    @_prepared_images.setter
    def _prepared_images(self, value):
        self._turn_images.images = value

    @property
    def _followup_prepared_images(self):
        return getattr(self._turn_images, "followup", None)

    @_followup_prepared_images.setter
    def _followup_prepared_images(self, value):
        self._turn_images.followup = value

    def set_notice_editor(self, editor):
        """Bounded edit of an explicitly recovered analysis notice; never a new send."""
        self.notice_editor = editor

    def set_notice_sender(self, sender):
        """Existing Telegram loop supplies a bounded blocking plain-text sender."""
        self.notice_sender = sender

    def set_media_downloader(self, downloader):
        """Telegram transport hands over its image downloader once the client exists."""
        self.attachments.downloader = downloader

    def set_reactor(self, reactor):
        """Telegram transport hands over `reactor(chat_id, message_id, emoji) -> bool`, a blocking
        call that places the reaction on the event loop (12.10). None disables the heart."""
        self.reactor = reactor

    def _acknowledge(self, plan):
        """Heart on the first message of a ticket / needs-human group, before its issue (12.10).

        Placed once per message: a command already got its heart on receipt, and the stored
        flag (not Telegram) is what says so. Never raises and never retries.
        """
        if self.reactor is None:
            return
        first = plan.first
        try:
            if self.store.reaction_done(first.chat_id, first.message_id, "received"):
                return
            if self.reactor(first.chat_id, first.message_id, reactions.RECEIVED):
                self.store.mark_reaction(first.chat_id, first.message_id, "received")
        except Exception as error:
            LOG.warning("Acknowledge failed chat_id=%s message_id=%s exception=%s",
                        first.chat_id, first.message_id, type(error).__name__)

    def process(self, message) -> Decision | None:
        # Keep the quota check and the HTTP side effect sequential even for callers
        # other than the single Telegram worker.
        with self._lock:
            if self.rules_pending is not None and self.rules_pending.unresolved_ambiguity():
                from .rules_pending_store import RulesHalt
                raise RulesHalt('unresolved ambiguous operation; Owner inspection required')
            result = self._process(message)
            if self.assistant_runtime is not None:
                self.assistant_runtime.publish()
            return result

    def close_due_cases(self,exclude_chat_ids=()) -> list:
        """Analyze every case whose window expired; returns the decisions made."""
        results = []
        exclude_chat_ids=frozenset(exclude_chat_ids)
        aggregation = self.config.aggregation
        with self._lock:
            if self.config.decision_rules_enabled:
                if self.rules_pending.unresolved_ambiguity():
                    from .rules_pending_store import RulesHalt
                    raise RulesHalt('unresolved ambiguous operation; Owner inspection required')
                from .rules_intake import sweep
                self._observe_creation_wait(exclude_chat_ids)
                return sweep(self, exclude_chat_ids=exclude_chat_ids)
            from .followups import sweep
            sweep(self,exclude_chat_ids=exclude_chat_ids) if exclude_chat_ids else sweep(self)
            if self.config.autonomous_enabled:
                from .autonomous import resume_case
                for row in self.store.connection.execute("SELECT case_key,chat_id FROM cases WHERE status='open' ORDER BY id").fetchall():
                    if row['chat_id'] in exclude_chat_ids:
                        continue
                    result=resume_case(self,row['case_key'])
                    if result is not None:
                        results.append(result)
                return results
            due = self.store.due_cases(self.store.clock(), aggregation.window_minutes,
                                       aggregation.max_messages_per_case)
            for case_key in due:
                if self.store.get_case(case_key)['chat_id'] in exclude_chat_ids:
                    continue
                start = self.timer()
                try:
                    result = self._analyze_case(case_key, start)
                except Exception as error:
                    LOG.error("Case processing failed case_key=%s exception=%s",
                              case_key, type(error).__name__)
                    try:
                        self.store.fail_case(case_key, type(error).__name__)
                    except Exception as storage_error:
                        LOG.error("Case quarantine failed exception=%s", type(storage_error).__name__)
                    continue
                if result is not None:
                    results.append(result)
        return results

    def _process(self, message):
        start = self.timer()
        if not self.store.start_classifying(message):
            LOG.info("chat_id=%s message_id=%s tier=none type=None confidence=None "
                     "decision=duplicate issue_number=None latency_ms=0",
                     message.chat_id, message.message_id)
            return None
        if self.config.decision_rules_enabled:
            from .rules_intake import process
            return process(self, message, start)
        if self.config.autonomous_enabled:
            from .autonomous import process
            return process(self, message, start)
        pending_context=self.store.pending_context_source(message)
        source = self.store.followup_source(message) if pending_context is None else None
        if source is not None:
            from .followups import sweep
            self.store.enqueue_followup(message, source)
            sweep(self)
            return Decision("followup", "model", case_key=source["case_key"])
        # One rule evaluation per message; the result is reused by the case analysis.
        rule_cache = {message.message_id: rules.evaluate(message.text)}
        rule = rule_cache[message.message_id]
        is_command = rules.is_command(message.text)
        aggregation = self.config.aggregation
        assignment = self.store.assign_case(
            message, window_minutes=aggregation.window_minutes,
            max_messages=aggregation.max_messages_per_case, is_command=is_command,
            fresh=pending_context is not None)
        if assignment.followup:
            # Late message of a finished case: recorded on the case, never a second issue.
            return self._waiting(message, assignment, "followup", start)
        # A lone courtesy closes at once; a lone photo/caption waits, since the explanation
        # usually follows in the next message (12.8: the image must reach the issue).
        lone_noise = (assignment.created and rule is not None and rule.type == "noise"
                      and not message.has_attachment)
        due = (is_command or lone_noise or pending_context is not None or aggregation.window_minutes == 0
               or assignment.message_count >= aggregation.max_messages_per_case)
        if not due:
            return self._waiting(message, assignment, "case_open", start)
        return self._analyze_case(assignment.case_key, start, trigger=message, rule_cache=rule_cache)

    def _waiting(self, message, assignment, decision, start):
        result = Decision(decision, "none", case_key=assignment.case_key,
                          latency_ms=max(0, int((self.timer() - start) * 1000)))
        self._log(message.chat_id, message.message_id, result)
        return result

    def _rule(self, message, cache):
        if message.message_id not in cache:
            cache[message.message_id] = rules.evaluate(message.text)
        return cache[message.message_id]

    def _model(self, messages, forced_type):
        try:
            analyze = getattr(self.classifier, "analyze_case", None)
            if analyze is not None:
                options = self._vision_options(messages)
                value = analyze(messages, forced_type=forced_type, **options)
            else:
                value = _legacy_analysis(
                    self.classifier.classify("\n".join(item.text for item in messages)), messages)
        except Exception as error:
            # An injected client must not be able to leak content via errors.
            LOG.warning("Classifier failed exception=%s", type(error).__name__)
            return None
        return value if isinstance(value, CaseAnalysis) else None

    def _judge(self, messages, cache):
        """Return (tier, action, classification, analysis) for a whole case."""
        threshold = self.config.ollama.confidence_threshold
        command = next((item for item in messages if rules.is_command(item.text)), None)
        if command is not None:
            rule = self._rule(command, cache)
            if len(messages) == 1 and not command.has_image:
                action = "noise" if rule.type == "noise" else "issue"
                return "rule", action, rule, None
            forced = rules.COMMAND.match(command.text)[1].lower()
            analysis = self._model(messages, forced)
            usable = (analysis is not None and analysis.verdict != "needs_human"
                      and isinstance(analysis.classification, Classification)
                      and analysis.classification.is_valid())
            if rule.type != "noise":
                # Explicit command: the type is the sender's, the model only words it.
                text = analysis.classification if usable else rule
                value = Classification(rule.type, 1.0, text.title, text.summary,
                                       text.priority if usable else rule.priority)
                return "rule", "issue", value, analysis
            if usable and analysis.verdict == "ticket":
                typed = replace(analysis.classification, type=forced)
                action, value = decide_case(replace(analysis, classification=typed), "model", threshold)
                return "rule", action, value, analysis
            action, value = decide_case(analysis, "model", threshold)
            return "rule", action, value, analysis
        rule_of_each = []
        for item in messages:
            rule = self._rule(item, cache)
            rule_of_each.append(rule)
            if (rule is None or rule.type != "noise" or
                    (item.has_image and getattr(self.classifier, "supports_vision", False))):
                break
        else:
            return "rule", "noise", rule_of_each[0], None
        analysis = self._model(messages, None)
        action, value = decide_case(analysis, "model", threshold)
        return "model", action, value, analysis

    @staticmethod
    def _key_ids(analysis, messages):
        """Key ids the model chose, restricted to this case. Only a display marker:
        every message of the case is rendered regardless (empty when there is no model verdict)."""
        if analysis is None:
            return ()
        present = {item.message_id for item in messages}
        return tuple(dict.fromkeys(
            value for value in analysis.key_message_ids if type(value) is int and value in present))

    def _images(self, case_key, messages, *, live, document_reads=(), asset_proofs=None, intent_id=None):
        try:
            options=dict(prepared=self._prepared_images if intent_id is None else None,
                         document_reads=document_reads)
            if live and self.rules_pending and self.rules_pending.gd2_repro and os.getenv("TG_GD2_FOLDER_SINCE"):
                options["private_images"] = True
            if asset_proofs is not None: options['asset_proofs']=asset_proofs
            if intent_id is not None: options['intent_id']=intent_id
            result=self.attachments.process(case_key,messages,live=live,**options)
            if asset_proofs is not None and not isinstance(result,AttachmentResult):
                from .rules_pending_store import RulesHalt
                raise RulesHalt('required attachment processor result invalid; write refused')
            return result
        except Exception as error:
            from .attachments import AttachmentAmbiguous
            if isinstance(error,AttachmentAmbiguous):
                from .rules_ops import attachment_halt_warning
                attachment_halt_warning(self,messages)
                raise
            from .rules_pending_store import RulesHalt
            if isinstance(error,RulesHalt): raise
            if intent_id is not None:
                raise RulesHalt('creation attachment state could not be verified') from None
            if asset_proofs is not None:
                raise RulesHalt('required attachment processing or proof unavailable; write refused') from None
            LOG.warning("Attachments failed exception=%s", type(error).__name__)
            return AttachmentResult(notes=[f"Ảnh đính kèm không tải được: {type(error).__name__}"])

    def _observe_creation_wait(self, busy_chat_ids):
        """Count only eligible work skipped at a tick or an intake boundary."""
        if self.config.mode != 'live' or not self.config.code_repro.enabled or not busy_chat_ids:
            return None
        from .code_repro_store import V1_READY
        from .rules_creation_store import utc_timestamp

        store = self.store
        now = store.clock()
        stamp = utc_timestamp(now)
        with store.transaction() as db:
            can_create = (self.github is not None and self.notice_sender is not None
                          and store.count_recent_issues() < self.config.max_issues_per_hour)
            if not can_create:
                db.execute("""UPDATE rules_creation_intents SET eligible_since=NULL
                    WHERE state IN ('parked','posting') AND write_kind IS NOT 'escalation'
                    AND eligible_since IS NOT NULL""")
            ready = db.execute(f"""SELECT i.intent_id,i.source_chat_id,i.eligible_since
                FROM rules_creation_intents i JOIN code_repro_jobs j ON j.intent_id=i.intent_id
                WHERE j.kind='create' AND j.status='done' AND {V1_READY}
                AND i.state IN ('parked','posting','issue_proven')
                AND (i.next_at IS NULL OR i.next_at<=?)
                AND (? OR i.state='issue_proven' OR i.write_kind='escalation')
                ORDER BY COALESCE(i.eligible_since,?), i.created_at, i.intent_id""",
                (stamp, can_create, stamp)).fetchall()
            busy = [row for row in ready if row['source_chat_id'] in busy_chat_ids]
            db.executemany("""UPDATE rules_creation_intents SET eligible_since=?
                WHERE intent_id=? AND eligible_since IS NULL""",
                ((stamp, row['intent_id']) for row in busy))
        old = self._creation_busy_skips
        self._creation_busy_skips = {row['intent_id']: old[row['intent_id']]
                                     for row in ready if row['intent_id'] in old}
        aged = None
        for row in busy:
            intent_id = row['intent_id']
            skips = self._creation_busy_skips.get(intent_id, 0) + 1
            self._creation_busy_skips[intent_id] = skips
            age = now - datetime.fromisoformat(row['eligible_since'] or stamp)
            if aged is None and (skips >= CREATION_WAIT_BOUNDARIES or age >= CREATION_WAIT_AGE):
                aged = intent_id
        return aged

    def resume_aged_creation(self, busy_chat_ids):
        """Allow at most one specific aged intent after an intake batch."""
        if (self.rules_pending is None or self.config.mode != 'live'
                or not self.config.code_repro.enabled or not busy_chat_ids):
            return None
        from .rules_intake import sweep
        from .rules_pending_store import RulesHalt

        with self._lock:
            if self.rules_pending.unresolved_ambiguity():
                raise RulesHalt('unresolved ambiguous operation; Owner inspection required')
            intent_id = self._observe_creation_wait(busy_chat_ids)
            if intent_id is None:
                from .rules_creation_flow import resume_creation

                return resume_creation(self, exclude_chat_ids=busy_chat_ids)
            self._creation_busy_skips.pop(intent_id, None)
            return next(iter(sweep(self, exclude_chat_ids=busy_chat_ids, aged_intent_id=intent_id)), None)

    # ---- planning: split a closed window into groups (12.9) ----------------------------

    def _topics_call(self):
        """The classifier's topic-splitting entry point: `classify_topics` (provider interface,
        12.12) or the older `split_topics`; None when it cannot split topics at all."""
        return (getattr(self.classifier, "classify_topics", None)
                or getattr(self.classifier, "split_topics", None))

    def _split(self, chunk):
        """Ask the model for topic groups; one retry when the answer is not an exact partition."""
        expected = {item.message_id for item in chunk}
        ask = self._topics_call()
        for attempt in (1, 2):
            try:
                answer = ask(chunk, **self._vision_options(chunk))
            except Exception as error:
                # An injected client must not be able to leak content via errors.
                LOG.warning("Topic split failed exception=%s", type(error).__name__)
                answer = None
            groups = validate_partition(answer, expected)
            if groups is not None:
                return groups
            LOG.warning("Topic split rejected chunk_messages=%s attempt=%s", len(chunk), attempt)
        return None

    def _vision_options(self, messages):
        if getattr(self.classifier, "supports_vision", False) and self._prepared_images is not None:
            return {"images": self._prepared_images.for_messages(messages)}
        return {}

    def _vision_unavailable(self, messages):
        if getattr(self.classifier, "rejects_images", False):
            return any(m.has_image for m in messages)
        # Legacy/injected models retain their established offline behavior. Real providers
        # explicitly opt in and must never judge images they did not receive.
        if not getattr(self.classifier, "supports_vision", False):
            return False
        expected = {m.message_id for m in messages if m.has_image}
        available = (set(self._prepared_images.for_messages(messages))
                     if self._prepared_images is not None else set())
        return bool(expected - available)

    def _unseen_tolerated(self, messages):
        from .attachments import ALLOWED_MIME, VISION_BUDGET
        if (not getattr(self.classifier, "supports_vision", False)
                or getattr(self.classifier, "rejects_images", False)
                or self._prepared_images is None):
            return False
        images = {(m.chat_id, m.message_id) for m in messages if m.has_image}
        seen = {(m.chat_id, m.message_id) for m, _ in self._prepared_images.accepted}
        budget = {item[:2] for item in self._prepared_images.result.image_skips
                  if item[2] == VISION_BUDGET}
        group_ids = {(m.chat_id, m.message_id) for m in messages}
        grounded = all(
            _own_words(m.text) or (m.reply_to_id != m.message_id
                                   and (m.chat_id, m.reply_to_id) in group_ids)
            for m in messages if (m.chat_id, m.message_id) in images - seen)
        invalid_metadata = any(
            (m.chat_id, m.message_id) in images - seen and
            ((m.image_size is not None and m.image_size > self.config.attachments.max_bytes)
             or (m.image_mime is not None and m.image_mime not in ALLOWED_MIME))
            for m in messages)
        return (bool(images & seen) and len(images) <= self.config.attachments.max_per_case
                and any(_own_words(m.text) for m in messages)
                and not invalid_metadata and grounded and bool(images - seen) and (images - seen) <= budget)

    def _vision_fallback(self, messages, group=None):
        first = min(messages, key=lambda m: m.message_id)
        # A lone photo is not an explicit request and must not manufacture an issue.
        has_request = any(m.text.strip() for m in messages)
        question = any(rules.COMMAND.match(m.text) and
                       rules.COMMAND.match(m.text)[1].lower() == "question" for m in messages)
        question = question or (group is not None and group.type == "question"
                                and group.category in (None, "feedback"))
        return Plan(f"{first.chat_id}:{first.message_id}", messages, first, "model",
                    "chat" if question else "needs_human" if has_request else "pending_review",
                    clarify=(group.missing_info or (VISION_NOTE,)) if group is not None else (VISION_NOTE,),
                    text=(group.title, group.summary) if group is not None else None,
                    reason=REASON_QUESTION if question else (
                        "vision_needs_human" if group is not None else "vision_context_missing"),
                    fallback=group is None, model_reason=group.reason if group is not None else None)

    def _vision_failure_plans(self, messages, reason):
        """Only explicit reply-connected components share failure scope, never adjacency."""
        by_id={m.message_id:m for m in messages}; parents={i:i for i in by_id}
        def find(i):
            while parents[i]!=i:
                i=parents[i]
            return i
        for m in messages:
            if m.reply_to_id in by_id:
                parents[find(m.message_id)]=find(m.reply_to_id)
        components={}
        for m in messages:
            components.setdefault(find(m.message_id),[]).append(m)
        plans=[]
        for members in components.values():
            first=min(members,key=lambda m:m.message_id)
            explicit=next((m for m in members if rules.is_command(m.text)
                           and rules.evaluate(m.text).type!='noise'),None)
            if explicit is not None:
                visual=any(m.has_image for m in members)
                questions=((VISION_NOTE,) if reason=='vision_pixels_unavailable' else
                    ('Em chưa nhận được phân tích hợp lệ cho ảnh/nhóm tin này. Anh/Chị xác nhận phần cần xử lý giúp Em nhé?',)) if visual else ()
                plans.append(self._safety(Plan(f'{first.chat_id}:{first.message_id}',members,first,'rule',
                    'needs_human' if visual else 'issue',rules.evaluate(explicit.text),typed=True,clarify=questions)))
                continue
            if any(m.has_image for m in members):
                plan=self._vision_fallback(members)
                if reason!='vision_pixels_unavailable':
                    plan=replace(plan,clarify=('Em chưa nhận được phân tích hợp lệ cho nhóm tin này. '
                        'Anh/Chị xác nhận yêu cầu cần xử lý và các tin/ảnh thuộc cùng yêu cầu giúp Em nhé?',))
                plans.append(replace(plan,reason=reason))
            else:
                plans.append(Plan(f'{first.chat_id}:{first.message_id}',members,first,'model','pending_review',
                    reason='vision_partition_unresolved',clarify=(),fallback=True))
        return plans

    def _noise_plan(self, item, value, reason, tier="rule"):
        return Plan(f"{item.chat_id}:{item.message_id}", [item], item, tier, "noise", value,
                    clarify=(), reason=reason)

    @staticmethod
    def _set_aside(plan, action, reason, value=None):
        """The same group, kept in SQLite only (no issue, no reaction) under `action` / `reason`."""
        return replace(plan, action=action, classification=value, typed=False, text=None,
                       reason=reason, key_ids=(), chat_hint=False, clarify=())

    def _auto_reason(self, plan):
        """`auto_<type>` when the model itself is sure enough that the group is a bug, task or feedback."""
        value = plan.classification
        if (plan.action == "issue" or (plan.action == "needs_human" and plan.typed)) and (
                isinstance(value, Classification) and value.is_valid() and value.type in TICKET_CATEGORIES
                and value.confidence >= self.config.ollama.confidence_threshold):
            return REASON_AUTO_PREFIX + value.type
        return None

    def _safety(self, plan):
        """12.13: the decision after the model, whatever it said. No keyword decides.

        1. Tier-1 noise (no letter, empty command) stays noise.
        2. A question (model type `question`, or /question) is `chat`: never a ticket, even tagged.
        3. A /command with content, or a tag from Telegram, FORCES an issue (`forced_command`,
           `forced_mention`): a model "chat" / "unsure" gives a `needs-human` issue, never a drop.
        4. Otherwise the model decides: bug / task / feedback with enough confidence is an issue
           (`auto_*`); chat is `chat`; uncertain requests need clarification (`auto_needs_human`).
        5. Safety block: a group with no product content (only contact data or an acknowledgement) is
           never an issue, even forced, unless it holds an explicit command with content.
        Every outcome except an issue keeps all messages in SQLite and is reconciled.
        """
        value = plan.classification
        if isinstance(value, Classification) and value.type == "feature":
            # 12.11: feature is feedback; the label and the stored type say so.
            value = replace(value, type="feedback")
            plan = replace(plan, classification=value)
        explicit = _has_content_command(plan.messages)
        forced = REASON_FORCED_COMMAND if explicit else (
            REASON_FORCED_MENTION if _tagged(plan.messages) else None)
        if plan.action == "noise":
            return plan
        if plan.action == "chat" and plan.reason == REASON_QUESTION:
            return plan
        if (isinstance(value, Classification) and value.type == "question"
                and plan.action in ("issue", "needs_human")):
            return self._set_aside(plan, "chat", REASON_QUESTION, replace(value, type="chat"))
        model_chat = plan.action == "chat" or plan.chat_hint
        if forced is None:
            if model_chat:
                return self._set_aside(plan, "chat", REASON_MODEL_CHAT, plan.classification)
            reason = self._auto_reason(plan)
            if reason is None:
                candidate = replace(plan, action="needs_human", reason=REASON_AUTO_NEEDS_HUMAN)
            else:
                candidate = replace(plan, reason=reason)
        elif plan.action in ("issue", "needs_human") and (not model_chat or explicit):
            # An explicit command keeps its own type even when the model said chat.
            candidate = replace(plan, reason=forced, chat_hint=False)
        else:
            # Forced, but the model said chat: the type is untrusted, a human decides.
            candidate = replace(plan, action="needs_human", classification=None, typed=False, text=None,
                                clarify=(), key_ids=(), chat_hint=False, fallback=False, reason=forced)
        if not explicit and _contentless(plan.messages, model_chat):
            LOG.info("Safety block key=%s messages=%s", plan.key, len(plan.messages))
            return self._set_aside(plan, "noise", REASON_SAFETY_BLOCK, Classification(
                "noise", 1.0, "Không cần xử lý", "Tin không cần tạo issue", "low"))
        return candidate

    def _plan(self, case_key, messages, first, cache):
        ordered = sorted(messages, key=_order)
        from .thinking import CURRENT
        explicit_vision = (getattr(self.classifier, 'supports_vision', False)
                           or (CURRENT.get() and getattr(self.classifier, 'rejects_images', False)))
        if CURRENT.get() and explicit_vision and all(m.has_image for m in ordered) and not any(m.text.strip() for m in ordered):
            return self._vision_failure_plans(ordered,'image_without_request')
        if self._vision_unavailable(ordered) and CURRENT.get() is None:
            return [self._vision_fallback(ordered)]
        if self._topics_call() is None:
            plan = self._plan_single(case_key, ordered, first, cache)
            if any(m.has_image for m in ordered) and getattr(self.classifier, "supports_vision", False):
                if plan.fallback:
                    return [self._vision_fallback(ordered)]
                if not any(m.text.strip() for m in ordered):
                    return [replace(plan, action="pending_review", reason="image_without_request")]
            return [self._safety(plan)]
        plans, rest = [], []
        for item in ordered:
            rule = self._rule(item, cache)
            # Only a message with no letter at all (tier 1) is set aside by code; greetings and short
            # replies go to the model with the rest of the window (12.12).
            # A photo or a command stays in: its image or explicit type must reach an issue.
            if (rule is not None and rule.type == "noise" and not item.has_attachment
                    and not rules.is_command(item.text)):
                plans.append(self._noise_plan(item, rule, "rule_noise"))
            else:
                rest.append(item)
        size = max(1, self.config.aggregation.max_messages_per_window)
        if (len(rest) > size and any(m.has_image for m in rest)
                and getattr(self.classifier, "supports_vision", False)):
            # Do not sever an image/request pair at an arbitrary model chunk boundary.
            return plans + (self._vision_failure_plans(rest,'vision_window_exceeded') if CURRENT.get()
                            else [self._vision_fallback(rest)])
        for start in range(0, len(rest), size):
            plans.extend(self._plan_chunk(rest[start:start + size], cache))
        plans.sort(key=lambda plan: plan.first.message_id)
        return plans

    def _plan_chunk(self, chunk, cache):
        from .thinking import CURRENT
        thinking=CURRENT.get() is not None
        has_images = any(m.has_image for m in chunk)
        vision = has_images and (getattr(self.classifier, "supports_vision", False)
                                or (thinking and getattr(self.classifier,'rejects_images',False)))
        if vision and not any(m.text.strip() for m in chunk):
            return [self._vision_fallback(chunk)]
        if len(chunk) == 1:
            item = chunk[0]
            rule = self._rule(item, cache)
            if rule is not None and not item.has_attachment:
                if rule.type == "noise":   # an empty command on its own: nothing to ticket
                    return [self._noise_plan(item, rule, REASON_SAFETY_BLOCK if rules.is_command(item.text)
                                             else "rule_noise")]
                if rules.is_command(item.text):   # lone explicit command: no model needed
                    return [self._safety(Plan(f"{item.chat_id}:{item.message_id}", [item], item, "rule",
                                              "issue", rule, typed=True, clarify=()))]
        by_id = {item.message_id: item for item in chunk}
        groups = self._split(chunk)
        if vision and thinking:
            if groups is None:
                reason=CURRENT.get().reason or ('vision_pixels_unavailable' if self._vision_unavailable(chunk)
                                               else 'vision_analysis_unavailable')
                return self._vision_failure_plans(chunk,reason)
            # Valid partition is semantic evidence. Uncertainty remains scoped to each
            # affected group, preserving independent chat/task groups and their wording.
            plans=[]
            ownership={mid:i for i,g in enumerate(groups) for mid in g.message_ids}
            affected=set()
            for m in chunk:
                if (m.reply_to_id in by_id and ownership[m.message_id]!=ownership[m.reply_to_id]
                        and (m.has_image or by_id[m.reply_to_id].has_image)
                        and any(groups[ownership[i]].verdict in ('ticket','needs_human')
                                for i in (m.message_id,m.reply_to_id))):
                    affected.update((ownership[m.message_id],ownership[m.reply_to_id]))
            if affected:
                selected=[m for m in chunk if ownership[m.message_id] in affected]
                plans.extend(self._vision_failure_plans(selected,'vision_reply_scope_conflict'))
            for index,group in enumerate(groups):
                if index in affected:
                    continue
                selected=[by_id[i] for i in group.message_ids]
                if any(m.has_image for m in selected) and not any(m.text.strip() for m in selected):
                    plans.append(replace(self._vision_fallback(selected),reason='image_without_request'))
                elif any(m.has_image for m in selected) and self._vision_unavailable(selected):
                    # Provider received explicit unavailable-pixel markers; retain caption
                    # semantics/known facts and pure-question intent, never invent a pixel read.
                    plan=self._safety(self._plan_group(by_id,group,cache))
                    plans.append(replace(plan,reason='vision_caption_only') if plan.action!='chat' else plan)
                else:
                    plan=self._safety(self._plan_group(by_id,group,cache))
                    plans.append(replace(plan,reason='vision_needs_human') if plan.action=='needs_human'
                                 and any(m.has_image for m in selected) else plan)
            return plans
        if vision and groups is not None and len(groups) == 1 and groups[0].verdict == "needs_human":
            # A valid whole-case visual judgment is uncertainty, not a transport/partition
            # failure. Preserve its questions and wording, with normal output sanitization.
            return [self._vision_fallback(chunk, groups[0])]
        # Explicit reply edges involving an image are stronger than a model partition.
        # Also do not silently drop a captioned image as chat/noise beside a ticket:
        # the caption does not establish that the image is unrelated to the request.
        split_image_reply = False
        dropped_image_beside_ticket = False
        if vision and groups is not None:
            ownership = {mid: n for n, group in enumerate(groups) for mid in group.message_ids}
            split_image_reply = any(
                m.reply_to_id in by_id and ownership[m.message_id] != ownership[m.reply_to_id]
                and (m.has_image or by_id[m.reply_to_id].has_image)
                and any(groups[ownership[mid]].verdict in ("ticket", "needs_human")
                        for mid in (m.message_id, m.reply_to_id)) for m in chunk)
            dropped_image_beside_ticket = any(
                (g.verdict == "noise" or g.category == "chat")
                and any(by_id[i].has_image for i in g.message_ids)
                for g in groups) and any(g.verdict in ("ticket", "needs_human") for g in groups)
        if vision and (groups is None or any(
                any(by_id[i].has_image for i in g.message_ids)
                and not (g.type == "question" and g.category in (None, "feedback"))
                and (g.verdict == "needs_human" or not any(by_id[i].text.strip() for i in g.message_ids))
                for g in groups) or split_image_reply or dropped_image_beside_ticket):
            return [self._vision_fallback(chunk)]
        fallback_group = groups is None
        if groups is None:
            # Never lose a message: the whole chunk becomes one ticket for a human.
            groups = (TopicGroup("", tuple(by_id), "needs_human", missing_info=(FALLBACK_NOTE,)),)
        fallback = fallback_group
        return [self._safety(self._plan_group(by_id, group, cache, fallback=fallback))
                for group in groups]

    def _plan_group(self, by_id, group, cache, fallback=False):
        messages = sorted((by_id[value] for value in group.message_ids), key=_order)
        first = min(messages, key=lambda item: item.message_id)
        key = f"{first.chat_id}:{first.message_id}"
        if group.actionable is False and group.verdict == "ticket":
            group = replace(group, verdict="needs_human")   # 12.12: an unclear request is never a sure ticket
        missing = group.missing_info
        wording = group.classification()
        command = next((item for item in messages if rules.is_command(item.text)), None)
        if command is not None:
            rule = self._rule(command, cache)
            if rule.type != "noise":
                # Explicit command: the type is the sender's, the model only words it.
                usable = group.verdict == "ticket" and wording.is_valid() and wording.type in TICKET_TYPES
                source = wording if usable else rule
                value = Classification(rule.type, 1.0, source.title, source.summary,
                                       source.priority if usable else rule.priority)
                needs = group.verdict == "needs_human" or bool(missing)
                # Explicit commands preserve their type; missing context needs clarification.
                return Plan(key, messages, first, "rule", "needs_human" if needs else "issue", value,
                            typed=True, clarify=missing, text=(value.title, value.summary),
                            chat_hint=group.category == "chat", fallback=fallback,
                            model_reason=group.reason, details=group.details)
            if group.verdict == "ticket" and wording.is_valid():
                # An empty command still fixes the type when the rest of the group is a ticket.
                group = replace(group, type=rules.COMMAND.match(command.text)[1].lower())
        category = group.category
        # 12.13: a question (type `question` under feedback) is kept as such; `_safety` makes it chat.
        question = group.type == "question" and category in (None, "feedback")
        if category in TICKET_CATEGORIES and not question:
            group = replace(group, type=category)   # the category is authoritative over `type`
        elif category is None and group.type in TICKET_TYPES and not question:
            group = replace(group, type=canonical_category(group.type))   # legacy answer: fold feature
        action, value = decide_group(group, self.config.ollama.confidence_threshold)
        if question:
            return Plan(key, messages, first, "model", "chat", _chat_value(wording),
                        clarify=(), reason=REASON_QUESTION, model_reason=group.reason)
        if category == "chat" and group.verdict != "needs_human":
            # Plain talk with nothing for the team (12.11); a tag is judged later, by `_safety`.
            return Plan(key, messages, first, "model", "chat", _chat_value(wording), clarify=(),
                        reason=REASON_MODEL_CHAT, model_reason=group.reason, details=group.details)
        typed = False
        if action == "issue" and missing:
            action, typed = "needs_human", True
        # `value` is None for a needs-human group in two cases: the model said needs_human (a
        # judgment: "not sure") or its wording was unusable (no judgment at all, like a failure).
        unusable = action == "needs_human" and value is None and group.verdict != "needs_human"
        return Plan(key, messages, first, "model", action, value, typed=typed, clarify=missing,
                    text=(group.title, group.summary) if action == "needs_human" else None,
                    reason=REASON_MODEL_NOISE if action == "noise" else None, fallback=fallback or unusable,
                    model_reason=group.reason, details=group.details)

    def _plan_single(self, case_key, ordered, first, cache):
        """One group for the whole window, for classifiers that cannot split topics."""
        tier, action, classification, analysis = self._judge(ordered, cache)
        reason = (("rule_noise" if tier == "rule" else REASON_MODEL_NOISE) if action == "noise" else None)
        if reason == "rule_noise" and any(rules.is_command(item.text) for item in ordered):
            reason = REASON_SAFETY_BLOCK   # an empty command
        category = analysis.category if analysis is not None else None
        wording = analysis.classification if analysis is not None else None
        if (tier == "model" and isinstance(wording, Classification)
                and wording.type == "question" and category in (None, "feedback")):
            return Plan(case_key, ordered, first, tier, "chat", _chat_value(wording),
                        clarify=(), reason=REASON_QUESTION, model_reason=analysis.reason)
        chat = category == "chat" and tier == "model"
        if chat and action == "noise":
            action, reason = "chat", REASON_MODEL_CHAT
        elif (category in TICKET_CATEGORIES and tier == "model" and action == "issue"
              and not (category == "feedback" and classification.type == "question")):
            classification = replace(classification, type=category)   # category over `type`
        unsure = analysis is not None and (analysis.verdict == "needs_human" or (
            analysis.verdict == "ticket" and analysis.actionable is False))   # a judgment: "not sure"
        unusable = action == "needs_human" and classification is None and not unsure
        missing = analysis.missing_info if analysis is not None and tier == "model" else ()
        clarify, typed, text = (missing if missing else None), False, None
        if action == "needs_human" and isinstance(wording, Classification):
            text = (wording.title, wording.summary)
        if missing and action == "issue":
            # 12.9: a confident ticket that still lacks information is a needs-human ticket with questions.
            action, typed, clarify = "needs_human", True, missing
            text = (classification.title, classification.summary)
        return Plan(case_key, ordered, first, tier, action, classification, typed=typed, clarify=clarify,
                    text=text, key_ids=self._key_ids(analysis, ordered), reason=reason, fallback=unusable,
                    chat_hint=(category == "chat" and action in ("issue", "needs_human")),
                    model_reason=analysis.reason if analysis is not None else None,
                    details=analysis.details if analysis is not None else {})

    # ---- execution: one issue per group ------------------------------------------------

    def _run(self, plan, case_key):
        result = Decision(plan.action, plan.tier, plan.classification, case_key=case_key,
                          reason=plan.reason, model_reason=plan.model_reason)
        first = plan.first
        LOG.info("Group decision key=%s action=%s reason=%s messages=%s",
                 plan.key, plan.action, plan.reason, len(plan.messages))
        if plan.action in NO_TICKET_ACTIONS:
            # noise / chat / pending_review: stored and reconciled, never sent, never reacted to.
            self.store.finish(first, result)
            if plan.reason=='vision_partition_unresolved' and self.config.mode!='dry-run':
                group_notices.notify(self.store,self.notice_sender,first,
                    replace(result,decision='context_pending'),(),self.config.gh_repo)
            return result
        self._acknowledge(plan)   # ticket / needs_human, live or dry-run, before any issue
        if self.config.mode == "dry-run":
            found = self._images(plan.key, plan.evidence_messages or plan.messages, live=False,document_reads=plan.document_reads)
            result = replace(result, decision="dry_run_" + plan.action, images=found.dry_run_count,
                             documents=found.documents_dry_run)
            self.store.finish(first, result)
            return result
        self.store.finish(first, replace(result, decision="classifying"))
        try:
            found = AttachmentResult()
            # Direct Bug/Task creation inherits the same original-media grant as the
            # parked path. Moving the analysis must never add a new attachment destination.
            restricted = (self.rules_pending is not None and self.rules_pending.gd2_repro
                          and plan.rule_id in ("R9", "R10") and not self.creation_source_evidence_allowed)
            if not restricted and self.store.count_recent_issues() < self.config.max_issues_per_hour:
                # Images go first so the issue can embed their URLs (12.8).
                found = self._images(plan.key, plan.evidence_messages or plan.messages, live=True,document_reads=plan.document_reads)
            trusted = (plan.clarify is None or plan.action != "needs_human" or plan.typed)
            private_chat = self.private_creation_chat_allowed
            issue = format_issue(
                first, plan.classification if trusted else None, plan.tier,
                plan.action == "needs_human", self.config.ollama.model,
                case_messages=plan.evidence_messages or plan.messages, key_message_ids=plan.key_ids, images=found.images,
                documents=found.documents, notes=found.notes, clarify=plan.clarify, text=plan.text,
                max_quoted=len(plan.evidence_messages or plan.messages), details=plan.details if plan.details is not None else {},
                rule_id=plan.rule_id, private_chat=private_chat,
                public_repro=self.config.code_repro.enabled and not private_chat)
            if type(plan.related_issue_number) is int and plan.related_issue_number>0:
                issue=replace(issue,body=_related_body(issue.body,self.config.gh_repo,plan.related_issue_number))
            from .evidence_format import BODY_MAX_CHARS
            if private_chat and len(issue.body) > BODY_MAX_CHARS:
                result = replace(result, decision="pending_review", reason="rules_issue_body_too_large")
            elif not self.store.reserve_github_call(first, self.config.max_issues_per_hour):
                result = replace(result, decision="rate_limited")
                LOG.warning("Rate limit chat_id=%s message_id=%s", first.chat_id, first.message_id)
            else:
                from .editor_publish import create
                route = "feedback" if "feedback" in issue.labels else "issue"
                trial = getattr(self, "_trial_evidence", None)
                if trial is None:
                    number, url, issue = create(self, found, issue, getattr(self, "_editor_topic", plan.key), route=route)
                else:
                    marker = issue.body.partition("\n")[0]
                    receipt = trial.publish(self, issue.title, issue.body, topic=self._editor_topic,
                                            marker=marker, key=marker, labels=tuple(issue.labels))
                    number, url, issue = receipt.issue, receipt.url, replace(issue, body=receipt.body)
                if type(number) is not int or number<=0:
                    raise ValueError('Unverified created issue result')
                url=f'https://github.com/{self.config.gh_repo}/issues/{number}'
                result = replace(result, issue_number=number, issue_url=url,
                                 reaction_message_id=first.message_id,
                                 reaction_message_ids=(first.message_id,), images=len(found.images),
                                 documents=len(found.documents))
        except Exception as error:
            from .attachments import AttachmentAmbiguous
            if isinstance(error,AttachmentAmbiguous): raise
            LOG.error("Message processing failed chat_id=%s message_id=%s exception=%s",
                      first.chat_id, first.message_id, type(error).__name__)
            diagnostic = self.store.fail_message(first, type(error).__name__)
            result = replace(result, decision="error", classification=None, error=diagnostic,
                             reaction_message_id=None, reaction_message_ids=())
        self.store.finish(first, result)
        if result.issue_number is not None:
            projection=None
            if plan.classification is not None and plan.classification.is_valid():
                c=plan.classification
                projection=dict(type=c.type,confidence=c.confidence,title=c.title,summary=c.summary,priority=c.priority,
                    category=c.type,actionable=plan.action=='issue',verdict='ticket' if plan.action=='issue' else 'needs_human',
                    key_message_ids=list(plan.key_ids),missing_info=list(plan.clarify or ()),details=dict(plan.details or ()))
            self.store.register_managed_issue(first,plan.key,case_key,result.issue_number,self.config.gh_repo,
                                             issue,projection,[m.message_id for m in plan.messages],found.images,found.documents)
        group_notices.notify(self.store, self.notice_sender, first, result, plan.clarify,
                             self.config.gh_repo)
        return result

    @staticmethod
    def _combine(case_key, results):
        """The window's own Decision: the most urgent group outcome plus every issue and reaction."""
        base = min(results, key=lambda item: _RANK.get(item.decision, 9))
        created = next((item for item in results if item.issue_number is not None), None)
        targets = tuple(value for item in results for value in item.reaction_message_ids)
        composite_targets = tuple(value for item in results for value in getattr(item, 'reaction_targets', ()))
        return replace(
            base, case_key=case_key,
            issue_number=created.issue_number if created else None,
            issue_url=created.issue_url if created else None,
            error=next((item.error for item in results if item.error), None),
            images=sum(item.images or 0 for item in results),
            documents=sum(item.documents or 0 for item in results),
            reaction_message_id=targets[0] if targets else None, reaction_message_ids=targets,
            reaction_targets=composite_targets)

    def _analyze_case(self, case_key, start, trigger=None, rule_cache=None):
        from .thinking import decision_turn
        with decision_turn(self, 'case:'+case_key, case_key,
                           trigger.message_id if trigger else int(case_key.rsplit(':',1)[-1])):
            return self._analyze_case_inner(case_key,start,trigger,rule_cache)

    def _analyze_case_inner(self, case_key, start, trigger=None, rule_cache=None):
        if not self.store.begin_analysis(case_key):
            return None  # another caller owns this case; one case is analyzed once
        messages = self.store.case_messages(case_key)
        if not messages:
            error = self.store.fail_case(case_key, "EmptyCase")
            return Decision("error", "none", error=error, case_key=case_key)
        if trigger is not None:
            messages = [trigger if item.message_id == trigger.message_id else item for item in messages]
        case = self.store.get_case(case_key)
        first = next((item for item in messages if item.message_id == case["first_message_id"]),
                     messages[0])
        try:
            if (any(m.has_image for m in messages)
                    and getattr(self.classifier, "supports_vision", False)):
                self._prepared_images = self.attachments.prepare_images(case_key, messages)
            plans = self._plan(case_key, messages, first, rule_cache if rule_cache is not None else {})
            from .thinking import CURRENT, preflight_initial
            turn = CURRENT.get()
            if turn:
                preflight_initial(plans,messages)
                turn.record('initial_partition',dict(source_ids=[m.message_id for m in messages],
                    reply_edges=[dict(source_id=m.message_id,reply_to_id=m.reply_to_id,sender_id=m.sender_id) for m in messages]),
                    proposed_plan=[dict(ids=[m.message_id for m in p.messages],reply_to=p.first.message_id,action=p.action) for p in plans],
                    hypotheses=[dict(type=p.classification.type,confidence=p.classification.confidence) for p in plans if p.classification])
            # The whole partition is stored before anything is sent: a message belongs to one group.
            self.store.plan_groups(case_key, [(plan.key, [item.message_id for item in plan.messages])
                                              for plan in plans])
            results = [self._run(plan, case_key) for plan in plans]
            result = self._combine(case_key, results)
            result = replace(result, latency_ms=max(0, int((self.timer() - start) * 1000)))
            tally = self.store.close_case(case_key, result, result.latency_ms)
            if turn:
                turn.record('initial_result',dict(source_ids=[m.message_id for m in messages],
                    results=[dict(reply_to=p.first.message_id,issue_number=r.issue_number,decision=r.decision) for p,r in zip(plans,results)]),
                    status=('verified' if tally.balanced and all(r.decision not in ('error','rate_limited') for r in results)
                            else 'accounting_verified' if tally.balanced else 'unbalanced'))
        except Exception as error:
            # An unexpected failure must not leave the window `analyzing` with groups half done.
            try:
                self.store.fail_case(case_key, type(error).__name__)
            except Exception as storage_error:
                LOG.error("Case quarantine failed exception=%s", type(storage_error).__name__)
            raise
        finally:
            if self._prepared_images is not None:
                self._prepared_images.close()
                self._prepared_images = None
        self._log_split(case_key, plans, tally)
        self._log(first.chat_id, first.message_id, result, tally.status)
        return result

    def _log_split(self, case_key, plans, tally):
        """Counts only: groups, messages per group, issues, reconciliation. Never any content."""
        LOG.info("Case split case_key=%s groups=%s group_sizes=%s noise_groups=%s chat_groups=%s "
                 "pending_review_groups=%s issues=%s received=%s accounted=%s failed=%s "
                 "reconciliation=%s",
                 case_key, len(plans), ",".join(str(len(plan.messages)) for plan in plans),
                 sum(1 for plan in plans if plan.action == "noise"),
                 sum(1 for plan in plans if plan.action == "chat"),
                 sum(1 for plan in plans if plan.action == "pending_review"), tally.issues_created,
                 tally.received, tally.accounted, tally.failed,
                 "balanced" if tally.balanced else "mismatch")
        if not tally.balanced:
            LOG.warning("Reconciliation mismatch case_key=%s received=%s accounted=%s failed=%s "
                        "case_status=%s", case_key, tally.received, tally.accounted, tally.failed,
                        tally.status)

    def _log(self, chat_id, message_id, result, case_status=None):
        value = result.classification
        dry = result.decision.startswith("dry_run_")
        LOG.info("chat_id=%s message_id=%s tier=%s type=%s confidence=%s "
                 "decision=%s issue_number=%s latency_ms=%s case_status=%s images=%s "
                 "attachments_dry_run=%s documents=%s documents_dry_run=%s",
                 chat_id, message_id, result.tier,
                 value.type if value else None, value.confidence if value else None,
                 result.decision, result.issue_number, result.latency_ms,
                 case_status or CASE_STATUS.get(result.decision, "done"),
                 0 if dry else (result.images or 0), (result.images or 0) if dry else 0,
                 0 if dry else (result.documents or 0), (result.documents or 0) if dry else 0)

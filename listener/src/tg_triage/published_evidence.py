"""Exact-byte receipts for Evidence already published in a managed issue."""

from dataclasses import asdict, dataclass
import hashlib
import json
import re

from . import evidence_v2

from .evidence_format import (EVIDENCE_MAX_BYTES, EvidenceTooLarge, compose_body, evidence_marker,
                              is_creation_summary)


_SCHEMA = "telegram-published-evidence/v1"
_REPO = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
_SOURCE = re.compile(r"<!-- tg:-?[1-9][0-9]*:[1-9][0-9]* -->")
_MARKER = re.compile(r"<!--\s*tg-evidence(?:\b|:)", flags=re.IGNORECASE)
_SHA = re.compile(r"[0-9a-f]{64}")
_TITLE = "## 🔎 Evidence từ source code (bot)"
_FLOW = "### Luồng liên quan"
_CHANGES = "### Vùng code cần sửa"
_FOOTER = "> Kết luận dựa trên đọc code, chưa chạy app."
_OPTIONAL = ("### Trích dẫn", "### Ảnh hưởng", "### Nguyên nhân khả dĩ")
_HEADINGS = (*_OPTIONAL, _FLOW, _CHANGES, "### Còn thiếu / cần kiểm")
_POSITIVE_CONCLUSION = ("**Kết luận:** Khớp code · ", "**Kết luận:** Đã định vị · ")
_FENCE = re.compile(r"`{3,}")
_OTHER_LAYOUT = re.compile(r" {0,3}(?:#{1,6}(?:[ \t]|$)|(?:=+|-{2,})[ \t]*$|(?:`{3,}|~{3,})|<h[1-6]\b)", re.I)


class PublishedEvidenceError(ValueError):
    """A body or receipt could not be verified without altering Evidence."""


def valid_target(repo, number):
    return (type(repo) is str and _REPO.fullmatch(repo) is not None
            and all(part not in (".", "..") for part in repo.split("/"))
            and type(number) is int and number > 0)


def digest(text):
    if type(text) is not str:
        raise PublishedEvidenceError("Invalid issue or Evidence text")
    try:
        return hashlib.sha256(text.encode("utf-8")).hexdigest()
    except UnicodeError:
        raise PublishedEvidenceError("Invalid issue or Evidence text") from None


def has_marker(body):
    if type(body) is not str:
        raise PublishedEvidenceError("Invalid issue body")
    return _MARKER.search(body) is not None


def validate_block(block, run_id):
    if type(block) is not str:
        raise PublishedEvidenceError("Missing published Evidence block")
    try:
        marker = evidence_marker(run_id)
        if (len(block.encode("utf-8")) > EVIDENCE_MAX_BYTES or not (
                block.endswith("\n" + marker) or evidence_v2.verify(block, run_id))
                or len(_MARKER.findall(block)) != 1):
            raise PublishedEvidenceError("Invalid published Evidence block")
    except (TypeError, ValueError):
        raise PublishedEvidenceError("Invalid published Evidence block") from None
    return digest(block)


def checked_suffix(body, block=None):
    """Verify the exact terminal suffix, or prove that a legacy body has no marker."""
    if block is None:
        if has_marker(body):
            raise PublishedEvidenceError("Published Evidence receipt is missing")
        return
    if type(body) is not str or not body.endswith("\n\n" + block) or len(_MARKER.findall(body)) != 1:
        raise PublishedEvidenceError("Issue body does not match the published Evidence receipt")


def _compact_create_block(block, run_id, budget):
    """Remove whole rendered sections, keeping the pin and first proven links."""
    validate_block(block, run_id)
    if evidence_v2.verify(block, run_id):
        raise EvidenceTooLarge("evidence_too_large")
    lines = block.split("\n")
    starts = {}
    fence = None
    for index, line in enumerate(lines):
        if fence is not None:
            if line == fence:
                fence = None
        elif _FENCE.fullmatch(line):
            fence = line
        elif line.startswith(("### ", _FOOTER)):
            section = _FOOTER if line.startswith(_FOOTER) else line
            if section in starts or section not in (*_HEADINGS, _FOOTER) or not index or lines[index - 1]:
                raise EvidenceTooLarge("unrecognized_evidence_layout")
            starts[section] = index
        elif index and _OTHER_LAYOUT.match(line):
            raise EvidenceTooLarge("unrecognized_evidence_layout")
    if (lines[0] != _TITLE or fence is not None or not starts or next(reversed(starts)) != _FOOTER
            or (lines[2].startswith(_POSITIVE_CONCLUSION) and _FLOW not in starts and _CHANGES not in starts)):
        raise EvidenceTooLarge("unrecognized_evidence_layout")

    positions = [*starts.values(), len(lines)]
    sections = {section: lines[begin:end] for section, begin, end in
                zip(starts, positions, positions[1:])}
    header = lines[:positions[0]]

    def render():
        return "\n".join(header + [line for section in sections.values() for line in section])

    for section in _OPTIONAL:
        if sections.pop(section, None) is not None:
            candidate = render()
            if len(candidate) <= budget:
                return candidate
    for section, row in ((_FLOW, r"[1-9][0-9]*\. .+"), (_CHANGES, r"- .+")):
        entries = sections.get(section)
        if not entries or entries[-1] != "" or not all(re.fullmatch(row, line) for line in entries[1:-1]):
            continue
        while len(entries) > 3:
            del entries[-2]
            candidate = render()
            if len(candidate) <= budget:
                return candidate
    raise EvidenceTooLarge("evidence_too_large")


def compose_creation_body(base, block, run_id, *, minimal_base=None):
    """Compose before T2 and return the exact selected suffix for the receipt."""
    selected = block

    def compact(budget):
        nonlocal selected
        selected = _compact_create_block(block, run_id, budget)
        return selected

    try:
        body = compose_body(base, block, render_smaller_evidence=compact)
    except EvidenceTooLarge:
        if minimal_base is None:
            raise
        fallback = minimal_base()
        if fallback.partition("\n")[0] != base.partition("\n")[0]:
            raise PublishedEvidenceError("Rendered base body has a different source marker")
        body = compose_body(fallback, block, render_smaller_evidence=compact)
    return body, snapshot_fields(body, run_id, selected)


@dataclass(frozen=True)
class PublishedEvidence:
    schema: str
    repo: str
    issue_number: int
    source_marker: str
    body_sha: str
    evidence_run_id: str
    evidence_sha: str
    evidence_block: str

    def __post_init__(self):
        if (self.schema != _SCHEMA or not valid_target(self.repo,self.issue_number)
                or type(self.source_marker) is not str or not _SOURCE.fullmatch(self.source_marker)
                or type(self.body_sha) is not str or not _SHA.fullmatch(self.body_sha)
                or validate_block(self.evidence_block, self.evidence_run_id) != self.evidence_sha):
            raise PublishedEvidenceError("Invalid published Evidence receipt")

    def to_record(self):
        return asdict(self)

    @classmethod
    def from_record(cls, value):
        if type(value) is not dict:
            raise PublishedEvidenceError("Invalid published Evidence receipt")
        try:
            return cls(**value)
        except TypeError:
            raise PublishedEvidenceError("Invalid published Evidence receipt") from None

    @classmethod
    def from_snapshot(cls, snapshot):
        fields = ("evidence_run_id", "evidence_sha", "evidence_block", "source_marker")
        if not any(key in snapshot for key in fields):
            return None
        try:
            return cls(_SCHEMA, snapshot["repo"], snapshot["issue_number"], snapshot["source_marker"],
                       snapshot["body_sha"], snapshot["evidence_run_id"], snapshot["evidence_sha"],
                       snapshot["evidence_block"])
        except KeyError:
            raise PublishedEvidenceError("Incomplete published Evidence receipt") from None

    def binding(self, repo, number, marker):
        if (type(repo) is not str or repo.casefold() != self.repo.casefold()
                or type(number) is not int or number != self.issue_number or marker != self.source_marker):
            raise PublishedEvidenceError("Published Evidence target does not match the issue")

    def verify_body(self, body, *, current=True):
        if (type(body) is not str or body.partition("\n")[0] != self.source_marker
                or (current and digest(body) != self.body_sha)):
            raise PublishedEvidenceError("Managed issue source or body digest does not match")
        checked_suffix(body, self.evidence_block)

    def require_summary_for_write(self):
        if not (is_creation_summary(self.evidence_block, run_id=self.evidence_run_id)
                or evidence_v2.verify(self.evidence_block, self.evidence_run_id)):
            raise PublishedEvidenceError("Historical Evidence cannot be copied to GitHub")

    def append_to(self, base_body):
        checked_suffix(base_body)
        if base_body.partition("\n")[0] != self.source_marker:
            raise PublishedEvidenceError("Rendered base body has a different source marker")
        return compose_body(base_body, self.evidence_block)


def snapshot_fields(body, run_id, block):
    checked_suffix(body, block)
    if block is None:
        return {}
    return dict(evidence_run_id=run_id, evidence_sha=validate_block(block, run_id),
                evidence_block=block, source_marker=body.partition("\n")[0])


def prove_snapshot(connection, root, snapshot):
    """Prove the exact block against the immutable create identity and receipts."""
    proof = PublishedEvidence.from_snapshot(snapshot)
    if proof is None:
        return None
    marker = f"<!-- tg:{root['chat_id']}:{root['source_message_id']} -->"
    proof.binding(snapshot["repo"], root["issue_number"], marker)
    rows = connection.execute("""SELECT i.body_receipt,i.issue_receipt,r.run_id,r.issue_number
        FROM rules_creation_intents i JOIN code_repro_jobs j ON j.intent_id=i.intent_id AND j.kind='create'
        JOIN code_repro_runs r ON r.job_id=j.job_id AND r.repo=i.repo COLLATE NOCASE
        JOIN messages m ON m.chat_id=i.source_chat_id AND m.message_id=i.anchor_message_id
        WHERE i.state='done' AND i.write_kind='create' AND i.repo=? COLLATE NOCASE
          AND i.source_chat_id=? AND i.anchor_message_id=? AND i.case_key=? AND i.group_key=?
          AND j.status='done' AND m.case_key=i.case_key AND m.group_key=i.group_key
          AND m.issue_number=? AND m.issue_url=? COLLATE NOCASE
          AND m.decision='issue' AND m.github_called_at IS NOT NULL""",
        (proof.repo, root["chat_id"], root["source_message_id"], root["case_key"], root["group_key"],
         proof.issue_number, f"https://github.com/{proof.repo}/issues/{proof.issue_number}")).fetchall()
    if len(rows) != 1:
        raise PublishedEvidenceError("Published Evidence has no proven creation receipt")
    body_receipt, issue_receipt, run_id, run_issue = rows[0]
    try:
        body = json.loads(body_receipt)
        issue = json.loads(issue_receipt)
        matched = (run_id == proof.evidence_run_id and run_issue in (None, proof.issue_number)
                   and body["marker"] == marker and type(body["sha"]) is str and _SHA.fullmatch(body["sha"])
                   and issue["number"] == proof.issue_number
                   and issue["url"].casefold() == f"https://github.com/{proof.repo}/issues/{proof.issue_number}".casefold()
                   and all(row.get("evidence_run_id") == run_id and row.get("evidence_sha") == proof.evidence_sha
                           for row in (body, issue)))
    except (AttributeError, KeyError, TypeError, ValueError):
        matched = False
    if not matched:
        raise PublishedEvidenceError("Published Evidence differs from the reserved and completed receipt")
    return proof

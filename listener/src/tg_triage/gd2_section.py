"""Byte-preserving GĐ2 issue layout shared by the Listener and the publisher."""
from .published_evidence import PublishedEvidenceError, checked_suffix

START = "<!-- tg-gd2:start -->"
END = "<!-- tg-gd2:end -->"
_GAP = "\n\n"


def split_section(body):
    """Return the Listener body, marker-inclusive section and original marker offset.

    Insertion contributes exactly two LFs before START. Never trim other whitespace
    or consume the separator belonging to the terminal Evidence block.
    """
    start, end = body.find(START), body.find(END)
    if start == end == -1:
        return body, None, None
    if not 0 <= start < end or body.count(START) != 1 or body.count(END) != 1:
        raise PublishedEvidenceError("Ambiguous GĐ2 section")
    stop = end + len(END)
    return body[:start].removesuffix(_GAP) + body[stop:], body[start:stop], start


def insert_section(body, section, evidence=None):
    """Insert into a clean draft immediately before its proven Evidence suffix."""
    checked_suffix(body, evidence)
    if START in body or END in body:
        raise PublishedEvidenceError("GĐ2 marker in Listener draft")
    suffix = _GAP + evidence if evidence is not None else ""
    return body.removesuffix(suffix) + _GAP + section + suffix

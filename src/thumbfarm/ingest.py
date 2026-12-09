"""Intake for raw asset lines.

A line is accepted only when it matches the documented shape exactly: six
``|`` separated segments, a lowercase key, a known codec and four integers
inside their bounds.  Anything else is rejected with a short reason code and
never reaches the asset table.  Rejecting early is what keeps downstream
statistics and the serialised structure untouched by junk.

One unit is charged per line examined.  Accepted lines are not charged again:
the budget is for reading the collector feed, not for the size of a record.
"""

from __future__ import annotations

import re

from . import Meter

KINDS = ("jpeg", "webp", "avif", "heic")

RULES = {
    "w": (160, 7680),
    "h": (90, 4320),
    "kbps": (100, 80000),
    "tiles": (1, 999),
}

INT_FIELDS = ("w", "h", "kbps", "tiles")

NFIELDS = 6

_KEY_RE = re.compile(r"[a-z][a-z0-9_-]{1,15}\Z")
_DIGITS = re.compile(r"[0-9]{1,7}\Z")


def clean_kind(kind):
    """Normalise an image codec spelling; upper case is the same codec."""
    return kind.strip().lower()


def _bump(reasons, code):
    reasons[code] = reasons.get(code, 0) + 1


def parse_lines(lines, meter=None):
    """Split raw lines into records.

    Returns ``(records, reasons)``.  ``reasons`` maps a short code to the number
    of lines dropped for it; ids are assigned in acceptance order starting at 0.
    """
    meter = meter if meter is not None else Meter()
    records = []
    reasons = {}
    for line in lines:
        meter.charge(1)
        parts = line.strip().split("|")
        if len(parts) != NFIELDS:
            _bump(reasons, "bad_fields")
            continue
        key = parts[0]
        if not _KEY_RE.match(key):
            _bump(reasons, "bad_key")
            continue
        kind = clean_kind(parts[1])
        if kind not in KINDS:
            _bump(reasons, "bad_kind")
            continue
        values = {}
        reason = None
        for name, text in zip(INT_FIELDS, parts[2:]):
            if not _DIGITS.match(text):
                reason = "bad_" + name
                break
            value = int(text)
            low, high = RULES[name]
            if not (low <= value <= high):
                reason = "bad_" + name
                break
            values[name] = value
        if reason is not None:
            _bump(reasons, reason)
            continue
        record = {"id": len(records), "asset": key, "codec": kind}
        record.update(values)
        records.append(record)
    return records, reasons

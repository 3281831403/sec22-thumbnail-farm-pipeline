"""Intake for raw asset lines.

The collector hands over untrusted text, so every line is checked field by
field before it can reach the index.  A line that does not split into the six
documented segments, carries a key outside the documented shape, names an
unknown image codec, or carries a number outside its accepted bounds is
dropped and tallied under a short reason code.  Nothing downstream ever sees a
half-formed record.

A line is charged one unit for the split.  Normalising the segments is part of
split handling and is not charged again, which keeps intake proportional to the
number of raw lines rather than to the width of the record.
"""

from __future__ import annotations

import re

from . import Meter

KINDS = ("jpeg", "webp", "avif", "heic")

# id shape: a leading lower-case letter, then 1-15 lower-case letters, digits,
# underscores or dashes.  The same expression the reference reader uses.
_KEY_RE = re.compile(r"[a-z][a-z0-9_-]{1,15}\Z")

# Numeric segments are plain decimal text: 1-7 digits, no sign, no padding
# tricks.  ``int`` accepts a good deal more than that, so the shape is checked
# before conversion.
_DIGITS_RE = re.compile(r"[0-9]{1,7}\Z")

INT_FIELDS = ("w", "h", "kbps", "tiles")

# Accepted inclusive bounds for each numeric field.
RULES = {
    "w": (160, 7680),
    "h": (90, 4320),
    "kbps": (100, 80000),
    "tiles": (1, 999),
}

NFIELDS = 6


def clean_kind(kind):
    """Normalise an image codec spelling: surrounding space and case."""
    return kind.strip().lower()


def _bump(reasons, code):
    reasons[code] = reasons.get(code, 0) + 1


def parse_lines(lines, meter=None):
    """Split raw lines into records.

    Returns ``(records, reasons)``.  ``reasons`` maps a short code to the
    number of lines dropped for it; ids are assigned in acceptance order
    starting at 0.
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
        bad = None
        for name, text in zip(INT_FIELDS, parts[2:]):
            if not _DIGITS_RE.match(text):
                bad = "bad_" + name
                break
            value = int(text)
            low, high = RULES[name]
            if not (low <= value <= high):
                bad = "bad_" + name
                break
            values[name] = value
        if bad is not None:
            _bump(reasons, bad)
            continue

        record = {"id": len(records), "asset": key, "codec": kind}
        record.update(values)
        records.append(record)
    return records, reasons

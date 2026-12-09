"""Intake for raw asset line lines.

The collector that hands these lines over already drops most of the junk
upstream, so intake stays forgiving: a line that splits into 6 segments is
kept, and a number that does not parse becomes zero rather than costing the whole
asset.  Downstream stages assume the 6 documented segments are present.

Each line is charged one unit for the split plus one unit per segment
normalised, so a normal line costs three units.
"""

from __future__ import annotations

from . import Meter

KINDS = ("jpeg", "webp", "avif", "heic")


def clean_kind(kind):
    """Normalise a image codec spelling for display."""
    return kind.strip()


def _bump(reasons, code):
    reasons[code] = reasons.get(code, 0) + 1


def _number(text):
    try:
        return int(text)
    except ValueError:
        return 0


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
        if len(parts) != 6:
            _bump(reasons, "bad_fields")
            continue
        meter.charge(2)
        record = {"id": len(records), "asset": parts[0], "codec": clean_kind(parts[1])}
        for name, text in zip(("w", "h", "kbps", "tiles",), parts[2:]):
            record[name] = _number(text)
        records.append(record)
    return records, reasons

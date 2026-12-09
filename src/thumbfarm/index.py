"""Scores and per level postings for the thumbnail tile farm.

Every accepted asset is filed under each target tile scale, so a plan can
walk the short list for its level instead of the whole library.  The score is
worked out from the budget the level receives.

Serialisation writes the whole structure out as JSON with one space of
indentation: easy to inspect by hand, which matters while the level table is
still moving.

One unit is charged per asset and tile scale placement.
"""

from __future__ import annotations

import json
import time

from . import Meter

LEVELS = (
    {"name": "s160", "w": 160, "h": 90, "kbps": 300},
    {"name": "s240", "w": 240, "h": 136, "kbps": 600},
    {"name": "s320", "w": 320, "h": 180, "kbps": 900},
    {"name": "s480", "w": 480, "h": 270, "kbps": 1400},
    {"name": "s640", "w": 640, "h": 360, "kbps": 2200},
)

LEVEL_BY_NAME = {level["name"]: level for level in LEVELS}

SCORE_MAX = 1000

_MAGIC = "THB1"


def score_of(record, level):
    """Predicted score for one asset at one tile scale."""
    return round(200 + 800 * record["kbps"] / level["kbps"], 3)


def _structure(records, postings):
    return {
        "records": list(records),
        "levels": [dict(level) for level in LEVELS],
        "postings": postings,
        "indexed": sum(len(ids) for ids in postings.values()),
    }


def build(records, meter=None):
    """File every asset under every tile scale; one unit per placement."""
    meter = meter if meter is not None else Meter()
    postings = {level["name"]: [] for level in LEVELS}
    for record in records:
        for level in LEVELS:
            meter.charge(1)
            postings[level["name"]].append(record["id"])
    return _structure(records, postings)


def serialize(index):
    """Write the index out as bytes."""
    payload = {
        "magic": _MAGIC,
        "written_at": round(time.time(), 6),
        "records": index["records"],
        "postings": index["postings"],
    }
    return json.dumps(payload, indent=1).encode("utf-8")


def deserialize(data):
    """Rebuild an index from :func:`serialize` output."""
    payload = json.loads(data.decode("utf-8"))
    if payload.get("magic") != _MAGIC:
        raise ValueError("unknown index payload")
    postings = {name: list(ids) for name, ids in payload["postings"].items()}
    return _structure(payload["records"], postings)

"""Scores and per level postings for the thumbnail tile farm.

Every accepted asset is filed only under the tile scales it can actually fill:
an asset narrower or shorter than a level never counts as a candidate for that
level.  Besides the postings the index keeps, for each level, the short list
already ordered by score (best first, key breaking ties), so a plan can walk a
level's ranked list and stop as soon as it has enough answers instead of
sorting the whole library on every request.

The score is integer arithmetic over the level's bitrate budget with a penalty
when the source cannot comfortably feed the target, clamped to ``SCORE_MAX``.

Serialisation is deterministic: the payload carries no wall clock and is
compressed, so the same index always produces the same bytes and a round trip
reproduces them exactly.

Intake charges one unit per asset that can be placed; a plan charges one unit
per ranked entry it examines.
"""

from __future__ import annotations

import json
import zlib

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
_SERIAL_VERSION = 2


def fits(record, level):
    """Whether an asset is large enough to fill a tile scale."""
    return record["w"] >= level["w"] and record["h"] >= level["h"]


def score_of(record, level):
    """Predicted score for one asset at one tile scale."""
    budget = level["kbps"]
    score = 200 + (800 * min(record["kbps"], budget)) // budget
    if record["w"] * record["h"] < level["w"] * level["h"] * 4:
        score -= 60
    return max(0, min(SCORE_MAX, int(score)))


def _structure(records, postings, ranked):
    return {
        "records": list(records),
        "levels": [dict(level) for level in LEVELS],
        "postings": postings,
        "ranked": ranked,
        "indexed": sum(len(ids) for ids in postings.values()),
    }


def build(records, meter=None):
    """File each asset under the tile scales it can fill.

    One unit is charged per asset that lands under at least one scale.
    """
    meter = meter if meter is not None else Meter()
    postings = {level["name"]: [] for level in LEVELS}
    for record in records:
        placed = False
        for level in LEVELS:
            if not fits(record, level):
                continue
            postings[level["name"]].append(record["id"])
            placed = True
        if placed:
            meter.charge(1)

    ranked = {}
    for level in LEVELS:
        name = level["name"]
        order = sorted(
            postings[name],
            key=lambda rid, lvl=level: (-score_of(records[rid], lvl), records[rid]["asset"]),
        )
        ranked[name] = order
    return _structure(records, postings, ranked)


def serialize(index):
    """Write the index out as deterministic, compressed bytes."""
    records = index["records"]
    compact = [
        [
            record["id"],
            record["asset"],
            record["codec"],
            record["w"],
            record["h"],
            record["kbps"],
            record["tiles"],
        ]
        for record in records
    ]
    payload = {
        "magic": _MAGIC,
        "version": _SERIAL_VERSION,
        "records": compact,
        "ranked": {name: list(ids) for name, ids in index["ranked"].items()},
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return zlib.compress(raw, 9)


def deserialize(data):
    """Rebuild an index from :func:`serialize` output."""
    raw = zlib.decompress(data).decode("utf-8")
    payload = json.loads(raw)
    if payload.get("magic") != _MAGIC:
        raise ValueError("unknown index payload")
    records = [
        {
            "id": row[0],
            "asset": row[1],
            "codec": row[2],
            "w": row[3],
            "h": row[4],
            "kbps": row[5],
            "tiles": row[6],
        }
        for row in payload["records"]
    ]
    ranked = {name: list(ids) for name, ids in payload["ranked"].items()}
    postings = _postings_of(records)
    return _structure(records, postings, ranked)


def _postings_of(records):
    postings = {level["name"]: [] for level in LEVELS}
    for record in records:
        for level in LEVELS:
            if fits(record, level):
                postings[level["name"]].append(record["id"])
    return postings

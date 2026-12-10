"""Scores and per level postings for the thumbnail tile farm.

Every accepted asset is filed under each tile scale its own pixels can feed:
an asset is only usable at a target scale when both of its sides reach that
scale's tile box, so a 240-wide asset never lands in the s320 short list and a
3840-wide asset never has to be coerced into the s160 tier.  A plan therefore
walks a short list that already respects the size drop instead of the whole
library, and the structure stays proportional to the assets that genuinely
qualify.

The posting lists are a pure function of the record table, so they are never
written to disk; they are rebuilt on load by the same rule that built them.
The payload is a compact binary layout -- a magic tag, the record count, then
each record as length-prefixed key bytes plus zig-zag free varints for the
codec index and the four numeric fields.  There is no clock, no whitespace and
no dict ordering in it, so two runs over the same records produce
byte-identical output and a write/read/write cycle reproduces the original
bytes exactly.

One unit is charged per accepted asset filed; the individual postings it lands
in are part of filing it and are not charged again.
"""

from __future__ import annotations

import json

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

_MAGIC = b"THB1"
_VERSION = 1

# Codec spellings are stored as a small index rather than text.
_CODECS = ("jpeg", "webp", "avif", "heic")
_CODEC_INDEX = {name: position for position, name in enumerate(_CODECS)}


def fits(record, level):
    """True when an asset has at least as many pixels as the level box."""
    return record["w"] >= level["w"] and record["h"] >= level["h"]


def score_of(record, level):
    """Integer score for one asset at one tile scale.

    Quoted from the same reading the reference uses: the bitrate term is capped
    at the level budget, scaled to 800 and offset by 200, then a 60 point
    penalty is applied when the asset is more than four times the level box.
    The result is clamped to ``[0, SCORE_MAX]``.
    """
    budget = level["kbps"]
    rate = record["kbps"]
    if rate > budget:
        rate = budget
    raw = 200 + (800 * rate) // budget
    if record["w"] * record["h"] < level["w"] * level["h"] * 4:
        raw -= 60
    if raw < 0:
        return 0
    if raw > SCORE_MAX:
        return SCORE_MAX
    return raw


def _postings_for(records):
    postings = {level["name"]: [] for level in LEVELS}
    for record in records:
        for level in LEVELS:
            if fits(record, level):
                postings[level["name"]].append(record["id"])
    return postings


def _structure(records, postings):
    return {
        "records": list(records),
        "postings": postings,
        "indexed": sum(len(ids) for ids in postings.values()),
    }


def build(records, meter=None):
    """File every asset under every tile scale it can actually feed."""
    meter = meter if meter is not None else Meter()
    for _ in records:
        meter.charge(1)
    return _structure(records, _postings_for(records))


def _write_varint(out, value):
    while True:
        chunk = value & 0x7F
        value >>= 7
        if value:
            out.append(chunk | 0x80)
        else:
            out.append(chunk)
            return


def _read_varint(data, position):
    value = 0
    shift = 0
    while True:
        byte = data[position]
        position += 1
        value |= (byte & 0x7F) << shift
        if not (byte & 0x80):
            return value, position
        shift += 7


def serialize(index):
    """Write the index out as compact bytes."""
    out = bytearray(_MAGIC)
    out.append(_VERSION)
    records = index["records"]
    _write_varint(out, len(records))
    for record in records:
        key = record["asset"].encode("utf-8")
        _write_varint(out, len(key))
        out.extend(key)
        out.append(_CODEC_INDEX[record["codec"]])
        _write_varint(out, int(record["w"]))
        _write_varint(out, int(record["h"]))
        _write_varint(out, int(record["kbps"]))
        _write_varint(out, int(record["tiles"]))
    return bytes(out)


def deserialize(data):
    """Rebuild an index from :func:`serialize` output."""
    data = bytes(data)
    if not data.startswith(_MAGIC):
        raise ValueError("unknown index payload")
    position = len(_MAGIC)
    if position >= len(data) or data[position] != _VERSION:
        raise ValueError("unknown index version")
    position += 1
    count, position = _read_varint(data, position)
    records = []
    for _ in range(count):
        key_len, position = _read_varint(data, position)
        key = data[position:position + key_len].decode("utf-8")
        position += key_len
        codec = _CODECS[data[position]]
        position += 1
        values = {}
        for name in ("w", "h", "kbps", "tiles"):
            values[name], position = _read_varint(data, position)
        record = {"id": len(records), "asset": key, "codec": codec}
        record.update(values)
        records.append(record)
    if position != len(data):
        raise ValueError("trailing bytes in index payload")
    return _structure(records, _postings_for(records))

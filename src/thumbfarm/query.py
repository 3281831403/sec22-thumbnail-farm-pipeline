"""Request validation and result assembly.

Validation is strict: a request must be a dict with exactly the three known
keys, a level name from the level table, an integer floor inside
``[0, SCORE_MAX]`` and an integer limit inside ``[0, LIMIT_MAX]``.  A rejected
request never reaches a stage and so never moves a counter or the structure.

Assembly walks the level's pre-ranked short list, which the index ordered
best first (key breaking ties) and which only holds assets that fit the level.
It keeps the entries at or above the score floor and stops as soon as the
limit is filled, charging one unit per entry examined.

The answer is an immutable tuple, so a cached answer can never be mutated by a
later request and a cache miss can never change an earlier result either.
"""

from __future__ import annotations

from . import Meter
from . import index as index_mod

SCORE_MAX = 1000
LIMIT_MAX = 50

_FIELDS = ("scale", "min_score", "limit")


def validate(spec):
    """Return ``(ok, reason)`` for a request."""
    if not isinstance(spec, dict):
        return False, "bad_spec"
    if set(spec) != set(_FIELDS):
        return False, "bad_keys"
    level = spec["scale"]
    if not isinstance(level, str) or level not in index_mod.LEVEL_BY_NAME:
        return False, "bad_level"
    floor = spec["min_score"]
    if not isinstance(floor, int) or isinstance(floor, bool):
        return False, "bad_floor"
    if not (0 <= floor <= SCORE_MAX):
        return False, "bad_floor"
    limit = spec["limit"]
    if not isinstance(limit, int) or isinstance(limit, bool):
        return False, "bad_limit"
    if not (1 <= limit <= LIMIT_MAX):
        return False, "bad_limit"
    return True, ""


def _hit(record, name, score):
    return {
        "id": record["asset"],
        "scale": name,
        "score": score,
        "kbps": record["kbps"],
    }


def run(index, cache, spec, meter=None):
    """Assemble the hits for a request; returns a tuple of hit dicts, best first."""
    meter = meter if meter is not None else Meter()
    name = spec["scale"]
    limit = spec["limit"]
    floor = spec["min_score"]

    cached = cache.get(spec) if cache is not None else None
    if cached is not None:
        return list(cached)

    hits = _assemble(index, name, floor, limit, meter)
    if cache is not None:
        cache.put(spec, hits)
    return list(hits)


def _assemble(index, name, floor, limit, meter):
    if limit <= 0:
        return ()
    level = index_mod.LEVEL_BY_NAME[name]
    records = index["records"]
    order = index["ranked"][name]

    picked = []
    for record_id in order:
        meter.charge(1)
        record = records[record_id]
        score = index_mod.score_of(record, level)
        if score >= floor:
            picked.append(_hit(record, name, score))
            if len(picked) >= limit:
                break
    return tuple(picked)

"""Request validation and result assembly.

Validation is strict because a request comes straight from the planning entry
point and nothing downstream should have to re-check it: a request must be a
dict with exactly the three documented keys, a known scale name, an integer
score floor in ``[0, SCORE_MAX]`` and an integer limit in ``[1, LIMIT_MAX]``.
Boolean values are not integers here even though ``bool`` subclasses ``int``.

Assembly walks the level's posting list, which already holds only assets that
meet the scale box, orders the result best first (ties broken by the asset key
so the order is total) and only then trims to the limit.  The score floor can
therefore remove entries that would otherwise have filled the tail, and the
result matches a full independent scan of the library.

Work is charged once per request assembled plus once per emitted hit; a cache
hit is free because nothing is recomputed.  A trimmed list is never stored, and
callers always receive their own copy, so one request can never corrupt the
answer another will see.
"""

from __future__ import annotations

from . import Meter
from . import index as index_mod

SCORE_MAX = index_mod.SCORE_MAX
LIMIT_MAX = 50

_FIELDS = ("scale", "min_score", "limit")


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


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
    if not _is_int(floor) or not (0 <= floor <= SCORE_MAX):
        return False, "bad_floor"
    limit = spec["limit"]
    if not _is_int(limit) or not (1 <= limit <= LIMIT_MAX):
        return False, "bad_limit"
    return True, ""


def _hit(record, name, score):
    return {
        "id": record["asset"],
        "scale": name,
        "score": score,
        "kbps": record["kbps"],
    }


def _assemble(index, name, floor, limit, meter):
    level = index_mod.LEVEL_BY_NAME[name]
    records = index["records"]
    picked = []
    for rid in index["postings"][name]:
        record = records[rid]
        score = index_mod.score_of(record, level)
        if score < floor:
            continue
        picked.append((score, record["asset"], record))
    picked.sort(key=lambda entry: (-entry[0], entry[1]))

    meter.charge(1)
    hits = []
    for score, _asset, record in picked[:limit]:
        meter.charge(1)
        hits.append(_hit(record, name, score))
    return hits


def run(index, cache, spec, meter=None):
    """Assemble the hits for a request."""
    meter = meter if meter is not None else Meter()
    name = spec["scale"]
    limit = spec["limit"]
    floor = spec["min_score"]

    hits = cache.get(spec)
    if hits is not None:
        return [dict(hit) for hit in hits]

    hits = _assemble(index, name, floor, limit, meter)
    cache.put(spec, hits)
    return [dict(hit) for hit in hits]

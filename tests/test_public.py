"""Checks for the thumbnail tile farm planner.

The batch below is generated deterministically so a failure is reproducible.
Ground truth lives in this file as well: a second, independent reading of the
same batch decides what a target request should return, which is what makes a
"fast but wrong" answer fail.
"""

from __future__ import annotations

import json
import random
import re
import sys
from pathlib import Path

NAME = "sec22-thumbnail-farm-pipeline"
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / NAME / "src"))

from thumbfarm import Meter, cache, index, pipeline, query  # noqa: E402

LEVELS = index.LEVELS
LEVEL_BY_NAME = index.LEVEL_BY_NAME
SCORE_MAX = index.SCORE_MAX

LEVEL = "scale"
FLOOR = "min_score"
LIMIT = "limit"

KEY_FIELD = "asset"
KIND_FIELD = "codec"
RATE_FIELD = "kbps"
DOMAIN_FIELD = "tiles"

KINDS = ("jpeg", "webp", "avif", "heic")
INT_FIELDS = ("w", "h", "kbps", "tiles",)
RULES = {"w": (160, 7680, 1), "h": (90, 4320, 1), "kbps": (100, 80000, 1), "tiles": (1, 999, 1)}
NFIELDS = 6
KEY_PREFIX = "a"

CORPUS = 200
BAD = 20
PLANS = 36
CAPACITY = 8

SCALE_CORPUS = 2000
SCALE_BAD = 200

ACC_MIN = 0.95
PLAN_OPS_MAX = 521
TIGHT_OPS_MAX = 76
WARM_RATIO_MAX = 0.05
INDEX_BYTES_MAX = 3597
BUILD_OPS_MAX = 399
SCALE_BUILD_OPS_MAX = 3990
SCALE_PLAN_OPS_MAX = 525
SCALE_TIGHT_OPS_MAX = 76
SCALE_BYTES_MAX = 35001
ACCEPTED_EXPECT = CORPUS - BAD
SCALE_ACCEPTED_EXPECT = SCALE_CORPUS - SCALE_BAD

EXPECTED_FIELDS = {
    "assets",
    "rejected",
    "reject_reasons",
    "total",
    "indexed",
    "plans",
    "candidates",
    "cache_hits",
    "cache_misses",
    "top_codecs",
    "tiles",
    "version",
}
REASON_CODES = {"bad_fields", "bad_key", "bad_kind", "bad_w", "bad_h", "bad_kbps", "bad_tiles"}

_KEY_RE = re.compile(r"[a-z][a-z0-9_-]{1,15}\Z")
_DIGITS = re.compile(r"[0-9]{1,7}\Z")

SHAPES = ((3840, 2160), (1920, 1080), (1280, 720), (960, 540), (640, 360), (480, 270), (320, 180), (240, 136))
POOLS = {
    "w": (),
    "h": (),
    "kbps": (100, 300, 600, 900, 1400, 2200, 4500, 9000),
    "tiles": (1, 4, 9, 16, 36, 64, 144, 400),
}
FLOORS = (250, 400, 550, 700)
TIGHT_FLOORS = (200, 300, 400, 500, 600, 700, 800, 900)
LIMITS = (3, 5, 8, 12)
PROBE_FLOORS = (0,) + tuple(FLOORS) + (SCORE_MAX,)


def make_lines(seed, n):
    """Deterministic batch of well formed asset lines."""
    rng = random.Random(seed)
    lines = []
    for position in range(n):
        kind = rng.choice(KINDS)
        if rng.random() < 0.15:
            kind = kind.upper()
        shape = rng.choice(SHAPES) if SHAPES else None
        values = []
        for name in INT_FIELDS:
            if SHAPES and name == "w":
                values.append(shape[0])
            elif SHAPES and name == "h":
                values.append(shape[1])
            else:
                values.append(rng.choice(POOLS[name]))
        lines.append(
            "%s%04d|%s|%s" % (KEY_PREFIX, position + 1, kind, "|".join(str(v) for v in values))
        )
    return lines


def bad_lines():
    """Twenty malformed asset lines, covering every rejection reason."""
    return [
    'not-a-asset-line-line',
    'a0001|jpeg|480|270|1400',
    'a0001|jpeg|480|270|1400|36|extra',
    '',
    'A0001|jpeg|480|270|1400|36',
    '00001|jpeg|480|270|1400|36',
    'a|jpeg|480|270|1400|36',
    'a0001|zzz|480|270|1400|36',
    'a0001||480|270|1400|36',
    'a0001|jpegx|480|270|1400|36',
    'a0001|jpeg|abc|270|1400|36',
    'a0001|jpeg|159|270|1400|36',
    'a0001|jpeg|7681|270|1400|36',
    'a0001|jpeg|480|89|1400|36',
    'a0001|jpeg|480|4321|1400|36',
    'a0001|jpeg|480|270|1x|36',
    'a0001|jpeg|480|270|80001|36',
    'a0001|jpeg|480|270|1400|0',
    'a0001|jpeg|480|270|1400|1000',
    'a0001|jpeg|480|abc|1400|36',
    ]


def malformed_one_each():
    """One malformed line per rejection reason."""
    return [
    'not-a-asset-line-line',
    'A0001|jpeg|480|270|1400|36',
    'a0001|zzz|480|270|1400|36',
    'a0001|jpeg|abc|270|1400|36',
    'a0001|jpeg|480|89|1400|36',
    'a0001|jpeg|480|270|1x|36',
    'a0001|jpeg|480|270|1400|0',
    ]


def boundary_lines():
    """Well formed lines sitting on the accepted bounds."""
    return [
    'a001|webp|160|90|100|1',
    'a001|webp|7680|4320|80000|999',
    'a002|avif|480|270|1400|36',
    ]


def edge_lines():
    """Duplicate keys, maximum values and values just outside the bounds."""
    return [
    'adup01|jpeg|480|270|1400|36',
    'adup01|jpeg|480|270|1400|36',
    'adup01|webp|480|270|100|36',
    'aedge01|avif|7680|4320|80000|999',
    'alow01|jpeg|159|270|1400|36',
    'abig01|jpeg|480|4321|1400|36',
    'ADUP01|jpeg|480|270|1400|36',
    'atxt01|jpeg|480|270|abc|36',
    ]


def checked_build(lines, capacity=CAPACITY, meter=None):
    """Build a state and pin the intake tallies against ground truth."""
    state = pipeline.build(lines, capacity=capacity, meter=meter)
    assert len(state["records"]) == len(parse_reference(lines))
    return state


def batch_with_rejects(seed, total, bad):
    """A batch of ``total`` lines that carries ``bad`` malformed lines."""
    good = make_lines(seed, total - bad)
    half = len(good) // 2
    noisy = bad_lines() * (bad // len(bad_lines()))
    return good[:half] + noisy + good[half:]


def parse_reference(lines):
    """Independent reading of a batch, used as ground truth."""
    rows = []
    for line in lines:
        parts = line.strip().split("|")
        if len(parts) != NFIELDS:
            continue
        key, kind = parts[0], parts[1]
        if not _KEY_RE.match(key):
            continue
        kind = kind.lower()
        if kind not in KINDS:
            continue
        values = {}
        ok = True
        for name, text in zip(INT_FIELDS, parts[2:]):
            if not _DIGITS.match(text):
                ok = False
                break
            value = int(text)
            low, high, step = RULES[name]
            if step > 1 and value % step:
                ok = False
                break
            if not (low <= value <= high):
                ok = False
                break
            values[name] = value
        if not ok:
            continue
        row = {"id": len(rows), KEY_FIELD: key, KIND_FIELD: kind}
        row.update(values)
        rows.append(row)
    return rows


def reference_score(r, t):
    return max(0, min(1000, 200 + (800 * min(r["kbps"], t["kbps"])) // t["kbps"] - (0 if r["w"] * r["h"] >= t["w"] * t["h"] * 4 else 60)))


def reference_hits(rows, spec):
    t = LEVEL_BY_NAME[spec[LEVEL]]
    picked = []
    for r in rows:
        if not (r["w"] >= t["w"] and r["h"] >= t["h"]):
            continue
        score = reference_score(r, t)
        if score < spec[FLOOR]:
            continue
        picked.append((score, r))
    picked.sort(key=lambda pair: (-pair[0], pair[1][KEY_FIELD]))
    return [
        {"id": r[KEY_FIELD], LEVEL: t["name"], "score": score, RATE_FIELD: r[RATE_FIELD]}
        for score, r in picked[: spec[LIMIT]]
    ]


def expected_indexed(rows):
    total = 0
    for r in rows:
        for t in LEVELS:
            if r["w"] >= t["w"] and r["h"] >= t["h"]:
                total += 1
    return total


def top_kinds(rows, top=3):
    counts = {}
    for r in rows:
        counts[r[KIND_FIELD]] = counts.get(r[KIND_FIELD], 0) + 1
    ranked = sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))[:top]
    return [[name, count] for name, count in ranked]


def domain_total(rows):
    return sum(int(r[DOMAIN_FIELD]) for r in rows)


def make_specs(seed, n, limit=None):
    rng = random.Random(seed)
    floors = FLOORS if limit is None else TIGHT_FLOORS
    specs = []
    seen = set()
    attempts = 0
    while len(specs) < n:
        attempts += 1
        if attempts > 20000:
            raise ValueError("cannot build %d distinct requests" % n)
        spec = {
            LEVEL: rng.choice([level["name"] for level in LEVELS]),
            FLOOR: rng.choice(floors),
            LIMIT: limit if limit is not None else rng.choice(LIMITS),
        }
        key = (spec[LEVEL], spec[FLOOR], spec[LIMIT])
        if key in seen:
            continue
        seen.add(key)
        specs.append(spec)
    return specs


def f1(got, want):
    got_ids = {hit["id"] for hit in got}
    want_ids = {hit["id"] for hit in want}
    if not want_ids:
        return 1.0 if not got_ids else 0.0
    if not got_ids:
        return 0.0
    common = len(got_ids & want_ids)
    if not common:
        return 0.0
    precision = common / len(got_ids)
    recall = common / len(want_ids)
    return 2 * precision * recall / (precision + recall)


def ids(hits):
    return [hit["id"] for hit in hits]


def row_of(hit):
    return (hit["id"], hit[LEVEL], hit["score"], hit[RATE_FIELD])


# --------------------------------------------------------------------------- #
# public checks
# --------------------------------------------------------------------------- #
def test_batch_counts_clean_and_malformed():
    lines = make_lines(11, 40) + bad_lines()
    state = checked_build(lines)
    report = pipeline.summarize(state)
    assert report["assets"] == 40
    assert report["rejected"] == len(bad_lines())
    assert report["total"] == len(lines)
    assert sum(report["reject_reasons"].values()) == len(bad_lines())


def test_spec_shape_and_order():
    lines = make_lines(12, 60)
    state = checked_build(lines)
    spec = {LEVEL: LEVELS[0]["name"], FLOOR: 0, LIMIT: 5}
    answer = pipeline.plan(state, spec)
    assert answer["ok"] is True
    hits = answer["hits"]
    assert isinstance(hits, list) and len(hits) == 5
    for hit in hits:
        assert set(hit) == {"id", LEVEL, "score", RATE_FIELD}
        assert isinstance(hit["id"], str)
        assert hit[LEVEL] == spec[LEVEL]
        assert isinstance(hit["score"], int) and not isinstance(hit["score"], bool)
        assert isinstance(hit[RATE_FIELD], int) and not isinstance(hit[RATE_FIELD], bool)
    order = [(-hit["score"], hit["id"]) for hit in hits]
    assert order == sorted(order)


def test_score_floor_narrows_result():
    lines = make_lines(13, 80)
    rows = parse_reference(lines)
    state = checked_build(lines)
    for spec in (
        {LEVEL: LEVELS[2]["name"], FLOOR: FLOORS[1], LIMIT: 4},
        {LEVEL: LEVELS[4]["name"], FLOOR: FLOORS[0], LIMIT: 3},
        {LEVEL: LEVELS[0]["name"], FLOOR: FLOORS[1], LIMIT: 6},
    ):
        got = ids(pipeline.plan(state, spec)["hits"])
        want = ids(reference_hits(rows, spec))
        assert got == want, spec


def test_serialized_payload_roundtrips():
    lines = make_lines(14, 60) + bad_lines()
    rows = parse_reference(lines)
    state = checked_build(lines)
    data = index.serialize(state["index"])
    assert isinstance(data, bytes) and data
    restored = index.deserialize(data)
    assert index.serialize(restored) == data
    for spec in (
        {LEVEL: LEVELS[1]["name"], FLOOR: FLOORS[0], LIMIT: 4},
        {LEVEL: LEVELS[3]["name"], FLOOR: FLOORS[2], LIMIT: 2},
        {LEVEL: LEVELS[4]["name"], FLOOR: FLOORS[1], LIMIT: 6},
    ):
        from_copy = query.run(restored, cache.Cache(8), spec)
        assert ids(from_copy) == ids(reference_hits(rows, spec)), spec


def test_summary_schema_and_rendered_text():
    lines = make_lines(15, 50)
    rows = parse_reference(lines)
    state = checked_build(lines)
    assert pipeline.plan(state, {LEVEL: LEVELS[0]["name"], FLOOR: 0, LIMIT: 3})["ok"] is True
    report = pipeline.summarize(state)
    assert set(report) == EXPECTED_FIELDS
    assert report["version"] == "1"
    assert report["plans"] == 1
    assert report["assets"] == 50
    rendered = pipeline.text(state)
    parsed = json.loads(rendered)
    assert parsed == report
    assert parsed["top_codecs"]
    for entry in parsed["top_codecs"]:
        assert isinstance(entry, list) and len(entry) == 2
        assert isinstance(entry[0], str) and isinstance(entry[1], int)
    assert parsed["tiles"] == domain_total(rows)

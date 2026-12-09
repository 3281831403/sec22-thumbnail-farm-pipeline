"""Print the current value of every counted target next to its threshold.

Run from the repository root::

    python tools/bench.py

The batch is generated here, so the numbers move only when the implementation
moves.  Every line is one target: current value, comparison, threshold, verdict.
Pass ``--json`` to print the measured values as one JSON object.
"""

from __future__ import annotations

import json
import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from thumbfarm import Meter, cache, index, pipeline  # noqa: E402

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


def rows():
    out = []
    lines = batch_with_rejects(49, CORPUS, BAD)

    build_meter = Meter()
    state = pipeline.build(lines, capacity=CAPACITY, meter=build_meter)
    out.append(("intake ops", build_meter.ops, "<=", BUILD_OPS_MAX))

    report = pipeline.summarize(state)
    out.append(("assets accepted", report.get("assets"), "==", ACCEPTED_EXPECT))
    out.append(("lines rejected", report.get("rejected"), "==", BAD))
    out.append(("segments total", report.get("tiles"), "==", None))

    payload_state = pipeline.build(batch_with_rejects(47, CORPUS, BAD), capacity=CAPACITY)
    out.append(("serialized bytes", len(index.serialize(payload_state["index"])), "<=", INDEX_BYTES_MAX))

    plan_lines = batch_with_rejects(44, CORPUS, BAD)
    plan_reference = parse_reference(plan_lines)
    plan_state = pipeline.build(plan_lines, capacity=CAPACITY)
    specs = make_specs(103, PLANS)
    scores = []
    for spec in specs:
        got = pipeline.plan(plan_state, spec)["hits"]
        scores.append(f1(got, reference_hits(plan_reference, spec)))
    out.append(("mean score f1", round(sum(scores) / len(scores), 4), ">=", ACC_MIN))
    out.append(("plan ops (36)", plan_state["meter"].ops, "<=", PLAN_OPS_MAX))

    tight_state = pipeline.build(batch_with_rejects(45, CORPUS, BAD), capacity=CAPACITY)
    for spec in make_specs(111, PLANS, limit=1):
        pipeline.plan(tight_state, spec)
    out.append(("plan ops (limit 1)", tight_state["meter"].ops, "<=", TIGHT_OPS_MAX))

    warm_lines = batch_with_rejects(46, CORPUS, BAD)
    warm_reference = parse_reference(warm_lines)
    warm_state = pipeline.build(warm_lines, capacity=CAPACITY)
    warm_specs = [
        {LEVEL: LEVELS[position % 5]["name"], FLOOR: FLOORS[position % 4], LIMIT: 5}
        for position in range(8)
    ]
    before = warm_state["meter"].ops
    first = [pipeline.plan(warm_state, spec)["hits"] for spec in warm_specs]
    first_cost = warm_state["meter"].ops - before
    before = warm_state["meter"].ops
    second = [pipeline.plan(warm_state, spec)["hits"] for spec in warm_specs]
    second_cost = warm_state["meter"].ops - before
    ratio = 1.0 if not first_cost else second_cost / first_cost
    out.append(("warm/cold ops ratio", round(ratio, 3), "<=", WARM_RATIO_MAX))
    warm_wrong = sum(
        1
        for spec, hits in zip(warm_specs, second)
        if f1(hits, reference_hits(warm_reference, spec)) < 1.0
    )
    out.append(("warm requests wrong", warm_wrong, "==", 0))

    cold = pipeline.build(plan_lines, capacity=CAPACITY)
    mismatches = 0
    for spec in specs[:12]:
        want = reference_hits(plan_reference, spec)
        a = pipeline.plan(cold, spec)["hits"]
        b = pipeline.plan(cold, spec)["hits"]
        if a != b or f1(a, want) < 1.0:
            mismatches += 1
    out.append(("consistency mismatches", mismatches, "==", 0))

    capacity_wrong = 0
    for capacity in (0, 1, 3, 8):
        probe = pipeline.build(plan_lines, capacity=capacity)
        for spec in specs[:8]:
            if pipeline.plan(probe, spec)["hits"] != reference_hits(plan_reference, spec):
                capacity_wrong += 1
    out.append(("answers vs capacity", capacity_wrong, "==", 0))

    store = pipeline.build(plan_lines, capacity=4)
    for spec in make_specs(33, 20):
        pipeline.plan(store, spec)
    out.append(("store size at cap 4", store["cache"].stats()["size"], "<=", 4))

    probe = pipeline.build(plan_lines, capacity=CAPACITY)
    before_text = pipeline.text(probe)
    before_bytes = index.serialize(probe["index"])
    leaked = 0
    for spec in (
        {LEVEL: LEVELS[3]["name"], FLOOR: FLOORS[1], LIMIT: 5, "extra": 1},
        {LEVEL: "nope", FLOOR: FLOORS[1], LIMIT: 5},
        {LEVEL: LEVELS[3]["name"], FLOOR: -1, LIMIT: 5},
        {LEVEL: LEVELS[3]["name"], FLOOR: FLOORS[1], LIMIT: 0},
        {LEVEL: LEVELS[3]["name"], FLOOR: FLOORS[1], LIMIT: 99},
        {LEVEL: LEVELS[3]["name"], FLOOR: True, LIMIT: 5},
        {LEVEL: LEVELS[3]["name"], FLOOR: FLOORS[1], LIMIT: "5"},
        {LEVEL: 7, FLOOR: FLOORS[1], LIMIT: 5},
        {LEVEL: LEVELS[3]["name"], FLOOR: FLOORS[1]},
        "not a request",
    ):
        try:
            answer = pipeline.plan(probe, spec)
            if answer.get("ok"):
                leaked += 1
        except Exception:
            leaked += 1
    if pipeline.text(probe) != before_text or index.serialize(probe["index"]) != before_bytes:
        leaked += 1
    out.append(("bad requests accepted", leaked, "==", 0))

    malformed_state = pipeline.build(bad_lines(), capacity=CAPACITY)
    malformed_report = pipeline.summarize(malformed_state)
    out.append(("malformed rejected", malformed_report.get("rejected"), "==", len(bad_lines())))

    one = pipeline.build(plan_lines, capacity=CAPACITY)
    two = pipeline.build(plan_lines, capacity=CAPACITY)
    same_bytes = index.serialize(one["index"]) == index.serialize(two["index"])
    out.append(("identical bytes", 1 if same_bytes else 0, "==", 1))
    same_text = pipeline.text(one) == pipeline.text(two)
    out.append(("identical summary", 1 if same_text else 0, "==", 1))

    scale_lines = batch_with_rejects(71, SCALE_CORPUS, SCALE_BAD)
    scale_meter = Meter()
    scale_state = pipeline.build(scale_lines, capacity=CAPACITY, meter=scale_meter)
    out.append(("intake ops (2000)", scale_meter.ops, "<=", SCALE_BUILD_OPS_MAX))
    scale_report = pipeline.summarize(scale_state)
    out.append(("assets accepted (2000)", scale_report.get("assets"), "==", SCALE_ACCEPTED_EXPECT))
    out.append(("serialized bytes (2000)", len(index.serialize(scale_state["index"])), "<=", SCALE_BYTES_MAX))
    for spec in make_specs(72, PLANS):
        pipeline.plan(scale_state, spec)
    out.append(("plan ops (2000, 36)", scale_state["meter"].ops, "<=", SCALE_PLAN_OPS_MAX))
    scale_tight = pipeline.build(scale_lines, capacity=CAPACITY)
    for spec in make_specs(73, PLANS, limit=1):
        pipeline.plan(scale_tight, spec)
    out.append(("plan ops (2000, limit 1)", scale_tight["meter"].ops, "<=", SCALE_TIGHT_OPS_MAX))
    return out


def main(argv):
    try:
        measured = rows()
    except Exception as exc:  # pragma: no cover - the shipped build can raise
        print("measurement failed: %r" % (exc,))
        return 1
    if "--json" in argv:
        print(json.dumps({name: value for name, value, op, threshold in measured}, default=repr))
        return 0
    print("%-28s %14s %5s %-10s %s" % ("target", "value", "", "threshold", "verdict"))
    failures = 0
    for name, value, op, limit in measured:
        if limit is None:
            verdict = "INFO"
            shown = "-"
        else:
            if op == "<=":
                ok = value is not None and value <= limit
            elif op == ">=":
                ok = value is not None and value >= limit
            else:
                ok = value == limit
            failures += 0 if ok else 1
            verdict = "PASS" if ok else "FAIL"
            shown = op + " " + str(limit)
        print("%-28s %14s %5s %-10s %s" % (name, value, "", shown, verdict))
    print("\n%d/%d targets met" % (len(measured) - failures, len(measured)))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

"""Run summary.

The summary is the only thing most operators look at, so it stays small and
flat: counters plus the busiest image codecs.  It is rendered with a readable
layout because it is pasted into hand-over tickets.

The summary contains no wall clock reading: the same run must hand back the
same summary every time it is asked, and the rendered text is compared byte
for byte across repeated runs.
"""

from __future__ import annotations

import json


def build(state):
    """Collect the counters for a run."""
    stats = state["stats"]

    per_kind = {}
    for record in state["records"]:
        name = record["codec"]
        per_kind[name] = per_kind.get(name, 0) + 1
    ranked = sorted(per_kind.items(), key=lambda pair: (-pair[1], pair[0]))
    busiest = [[name, count] for name, count in ranked[:3]]

    cache_stats = state["cache"].stats()

    return {
        "assets": int(stats.get("accepted", 0)),
        "rejected": int(stats.get("rejected", 0)),
        "reject_reasons": dict(stats.get("reject_reasons", {})),
        "total": int(stats.get("accepted", 0)) + int(stats.get("rejected", 0)),
        "indexed": int(state["index"].get("indexed", 0)),
        "plans": int(stats.get("plans", 0)),
        "candidates": int(stats.get("candidates", 0)),
        "cache_hits": int(cache_stats.get("hits", 0)),
        "cache_misses": int(cache_stats.get("misses", 0)),
        "top_codecs": busiest,
        "tiles": sum(int(record["tiles"]) for record in state["records"]),
        "version": "1",
    }


def render(report):
    """Render a summary as text."""
    return json.dumps(report, indent=1, sort_keys=True)

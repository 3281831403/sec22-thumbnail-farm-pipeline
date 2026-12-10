"""Bounded store for assembled plan results.

The key of an entry covers every input that decides the answer: the tile
scale, the score floor and the limit.  Leaving the floor out would let two
different requests share one answer, which is exactly the kind of silent
mismatch the store is supposed to prevent.

When the store is full the lowest key is dropped, deterministically, so a
burst of distinct requests cannot grow it without bound and two identical runs
evict the same way.  A capacity of zero means the store admits nothing and
every request is assembled afresh.

Values are handed back as copies; a caller that trims or reorders its result
cannot corrupt what another caller will read.
"""

from __future__ import annotations


class Cache:
    """A small key/value store with a bounded resident count."""

    def __init__(self, capacity=8):
        self.capacity = int(capacity)
        self._data = {}
        self.hits = 0
        self.misses = 0

    @staticmethod
    def key_of(spec):
        return (spec.get("scale"), spec.get("min_score"), spec.get("limit"))

    def get(self, spec):
        key = self.key_of(spec)
        if key in self._data:
            self.hits += 1
            return [dict(value) for value in self._data[key]]
        self.misses += 1
        return None

    def put(self, spec, value):
        if self.capacity <= 0:
            return
        key = self.key_of(spec)
        if key not in self._data and len(self._data) >= self.capacity:
            self._data.pop(min(self._data))
        self._data[key] = [dict(item) for item in value]

    def stats(self):
        return {"hits": self.hits, "misses": self.misses, "size": len(self._data)}

    def keys(self):
        return sorted(self._data, key=repr)

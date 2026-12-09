"""Bounded store for assembled plan results.

The key of an entry is the tile scale, the floor and the limit: everything that
decides the contents of a result list.  A key that carries anything else (for
example a stray field on the request) would let two different requests share an
entry, so the key is built only from the three canonical fields.

When the store is full a resident is dropped.  Eviction is deterministic: the
least recently used entry goes first, with the key order breaking ties, so the
same request sequence always leaves the same residents.

Values are handed back exactly as they were stored.
"""

from __future__ import annotations


class Cache:
    """A small key/value store with a bounded resident count."""

    def __init__(self, capacity=8):
        self.capacity = max(0, int(capacity))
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
            # Mark most recently used.
            value = self._data.pop(key)
            self._data[key] = value
            return value
        self.misses += 1
        return None

    def put(self, spec, value):
        if self.capacity <= 0:
            return
        key = self.key_of(spec)
        if key in self._data:
            self._data.pop(key)
        elif len(self._data) >= self.capacity:
            self._data.pop(next(iter(self._data)))
        self._data[key] = value

    def stats(self):
        return {"hits": self.hits, "misses": self.misses, "size": len(self._data)}

    def keys(self):
        return sorted(self._data, key=repr)

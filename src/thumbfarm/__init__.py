"""thumbnail tile farm planner.

Stages talk to each other through plain dicts.  The shapes below are part of the
public contract and must stay stable:

    Record = {"id": int, "asset": str, "codec": str, "w": int, "h": int, "kbps": int, "tiles": int}
    Hit    = {"id": str, "scale": str, "score": int, "kbps": int}
    Spec   = {"scale": str, "min_score": int, "limit": int}
    State  = see :mod:`thumbfarm.pipeline`

Target tile scales are "s160", "s240", "s320", "s480", "s640".  The level table lives in
:mod:`thumbfarm.index`.

Work is accounted in abstract units.  Every stage charges a unit for each item
it touches (a asset line, a filed asset, a posting entry, an emitted hit).
When a caller supplies a meter the stage charges that one, otherwise it charges
a throw-away meter; that keeps the accounting free of module level state and
reproducible from run to run.
"""

__all__ = ["Meter", "__version__"]

__version__ = "1"


class Meter:
    """Accumulates abstract work units."""

    __slots__ = ("ops",)

    def __init__(self):
        self.ops = 0

    def charge(self, units=1):
        units = int(units)
        if units > 0:
            self.ops += units

    def reset(self):
        self.ops = 0

    def __repr__(self):  # pragma: no cover - debugging aid
        return "Meter(ops=%d)" % self.ops

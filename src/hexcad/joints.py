"""Joints: parts that turn or slide in the viewer. Only metadata and transform math (stdlib only: the server uses it
too); a joint never touches shapes, so builds, cache keys and exports don't change. Value 0 = the modelled pose."""
import math
from dataclasses import dataclass
from fnmatch import fnmatchcase


def _vec(v, what):
    try:
        x, y, z = (float(c) for c in v)
    except (TypeError, ValueError):
        raise ValueError(f"{what} must be three numbers, got {v!r}") from None
    return x, y, z


@dataclass(frozen=True)
class Joint:
    name: str
    parts: tuple            # globs on part names
    kind: str               # "revolve" (degrees) or "slide" (mm)
    origin: tuple           # a point on the axis (revolve only)
    axis: tuple             # unit vector: rotation axis or slide direction
    lo: float
    hi: float
    default: float = 0.0    # where the viewer starts

    @classmethod
    def make(cls, name, parts, revolve, slide, range, default):  # noqa: A002 - the project API's word
        if (revolve is None) == (slide is None):
            raise ValueError(f"joint {name!r}: give either revolve=(point, axis) or slide=(direction,)")
        origin = (0.0, 0.0, 0.0)
        if revolve is not None:
            if len(revolve) != 2:
                raise ValueError(f"joint {name!r}: revolve must be (point, axis)")
            kind, origin, d = "revolve", _vec(revolve[0], f"joint {name!r}: the pivot point"), revolve[1]
        else:
            kind, d = "slide", slide[0] if len(slide) == 1 else slide       # ((0, 0, 1),) or just (0, 0, 1)
        d = _vec(d, f"joint {name!r}: the {'axis' if revolve is not None else 'direction'}")
        n = math.hypot(*d)
        if n < 1e-9:
            raise ValueError(f"joint {name!r}: the axis / direction is zero")
        lo, hi = map(float, range)
        if not lo < hi:
            raise ValueError(f"joint {name!r}: range must be (low, high), got {range!r}")
        if not lo <= default <= hi:
            raise ValueError(f"joint {name!r}: default {default:g} is outside its range {lo:g} to {hi:g}")
        globs = (parts,) if isinstance(parts, str) else tuple(parts)
        return cls(name, globs, kind, origin, tuple(c / n for c in d), lo, hi, float(default))

    @property
    def unit(self):
        return "°" if self.kind == "revolve" else " mm"

    def clamp(self, value):
        return min(max(float(value), self.lo), self.hi)

    def matrix(self, value):
        """3 rows [r r r t]: the modelled place of a point -> its place at this value."""
        x, y, z = self.axis
        if self.kind == "slide":
            return [[1.0, 0.0, 0.0, x * value], [0.0, 1.0, 0.0, y * value], [0.0, 0.0, 1.0, z * value]]
        a = math.radians(value)
        c, s = math.cos(a), math.sin(a)
        k = 1 - c
        r = [[c + x * x * k, x * y * k - z * s, x * z * k + y * s],
             [y * x * k + z * s, c + y * y * k, y * z * k - x * s],
             [z * x * k - y * s, z * y * k + x * s, c + z * z * k]]
        o = self.origin                                     # p' = R (p - o) + o
        return [[*row, o[i] - sum(row[j] * o[j] for j in (0, 1, 2))] for i, row in enumerate(r)]

    def apply(self, value, p):
        return tuple(row[0] * p[0] + row[1] * p[1] + row[2] * p[2] + row[3] for row in self.matrix(value))

    def box(self, value, bbox):
        """Axis-aligned box around the moved box (a bit bigger than the moved part's own box)."""
        pts = [self.apply(value, (x, y, z)) for x in (bbox[0][0], bbox[1][0]) for y in (bbox[0][1], bbox[1][1])
               for z in (bbox[0][2], bbox[1][2])]
        return tuple(map(min, zip(*pts))), tuple(map(max, zip(*pts)))

    def to_dict(self):
        """For the project manifest (the phone app)."""
        return {"name": self.name, "parts": list(self.parts), "kind": self.kind, "origin": list(self.origin),
                "axis": list(self.axis), "range": [self.lo, self.hi], "default": self.default}


def matches(globs, name):
    return any(fnmatchcase(name, g) for g in globs)


def assign(joints, names):
    """(the joint of each part name or None, warnings). A part follows one joint: the first one that matches."""
    owners, warnings = [], []
    for n in names:
        hit = [j for j in joints if matches(j.parts, n)]
        owners.append(hit[0] if hit else None)
        if len(hit) > 1:
            warnings.append(f"part {n!r} is on several joints ({', '.join(j.name for j in hit)}); "
                            f"only {hit[0].name!r} moves it")
    for j in joints:
        warnings += [f"joint {j.name!r}: {g!r} matches no part" for g in j.parts
                     if not any(fnmatchcase(n, g) for n in names)]
    return owners, warnings

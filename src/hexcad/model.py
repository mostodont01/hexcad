"""Projects: a Python file whose functions decorated with @feature build named parts."""
import hashlib
import importlib
import itertools
import linecache
import re
import sys
import sysconfig
import tempfile
import time
import types
from dataclasses import dataclass, field
from pathlib import Path

from .joints import Joint, assign

FEATURES: dict = {}
JOINTS: dict = {}
_parts: list | None = None
_feature: str = ""
_hidden: bool = False


@dataclass
class Part:
    name: str
    feature: str
    body: object                     # Body while building; None when loaded from the cache (shape comes from brep)
    color: tuple = (0.6, 0.6, 0.6, 1.0)
    hidden: bool = False
    brep: bytes | None = field(default=None, repr=False)
    mesh: tuple | None = field(default=None, repr=False)       # (data, lo, hi) for the viewer
    _clean: object = field(default=None, repr=False)
    _volume: float | None = field(default=None, repr=False)
    _bbox: tuple | None = field(default=None, repr=False)

    @property
    def shape(self):
        if self._clean is None:
            if self.body is None:
                from build123d import import_brep
                with tempfile.NamedTemporaryFile(suffix=".brep") as f:
                    f.write(self.brep)
                    f.flush()
                    self._clean = import_brep(f.name)
            else:
                s = self.body.s
                try:
                    s = s.clean()
                except Exception:  # noqa: BLE001 - clean is cosmetic
                    pass
                self._clean = s
        return self._clean

    @property
    def volume(self):
        if self._volume is None:
            self._volume = self.shape.volume
        return self._volume

    @property
    def bbox(self):
        if self._bbox is None:
            b = self.shape.bounding_box()
            self._bbox = (b.min.X, b.min.Y, b.min.Z), (b.max.X, b.max.Y, b.max.Z)
        return self._bbox


def feature(fn=None, *, name=None, hidden=False):
    """Mark a function as a feature (a group of parts built together). hidden: not shown by default in the viewer
    (reference geometry, test prints, alternative versions)."""
    def deco(f):
        f.hexcad_hidden = hidden
        FEATURES[name or f.__name__] = f
        return f
    return deco(fn) if fn else deco


def joint(name, parts, *, revolve=None, slide=None, range, default=0):  # noqa: A002
    """Parts that move in the viewer (call it at module level, next to the features).
    parts: globs on part names. revolve=(point, axis) turns them, range in degrees; slide=(direction,) moves them,
    range in mm. Value 0 is the modelled pose, the one that gets exported; default is where the viewer starts."""
    if name in JOINTS:
        raise ValueError(f"two joints are called {name!r}")
    JOINTS[name] = Joint.make(name, parts, revolve, slide, range, default)
    return JOINTS[name]


def register(body, name, color):
    if _parts is None:
        raise RuntimeError("parts can only be named inside a feature build")
    _parts.append(Part(name, _feature, body, tuple(color), _hidden))


_counter = itertools.count()
_imported: set = set()       # your own modules that the last loaded project imported
_STDLIB = Path(sysconfig.get_path("stdlib")).resolve()


def _own_file(mod):
    """The file of a module you wrote; None for HexCAD, Python itself and installed packages."""
    f = getattr(mod, "__file__", None)
    if not f or not f.endswith(".py") or getattr(mod, "__name__", "").split(".")[0] in ("hexcad", "__main__", ""):
        return None
    f = Path(f).resolve()
    installed = f.is_relative_to(_STDLIB) or {"site-packages", "dist-packages"} & set(f.parts)
    return None if installed else f


def file_names(parts, base):
    """One file name per part: base(name without its bracket text), or with it where two parts would share a file."""
    short = [base(re.sub(r"\(.*?\)", "", p.name)) for p in parts]
    out = []
    for p, s in zip(parts, short):
        n = (s if s and short.count(s) == 1 else base(p.name)) or "part"
        free, i = n, 2
        while free.lower() in {o.lower() for o in out}:
            free, i = f"{n}-{i}", i + 1
        out.append(free)
    return out


class Features(dict):
    """{name: function} of one project file; .path is the file (names the project on the build store), .joints are
    its joints {name: Joint}, .imports the files of your own that it imports."""
    path: Path | None = None
    imports: tuple = ()

    def __init__(self, *a):
        super().__init__(*a)
        self.joints = {}


def load(path):
    """Import a project file and return its features {name: function} (a Features dict with .path)."""
    path = Path(path).resolve()
    FEATURES.clear()
    JOINTS.clear()
    modname = f"hexcad_project_{next(_counter)}"
    # compiled from the source every time: the import system's .pyc cache is keyed on mtime + size and can miss
    # quick same-size edits
    mod = types.ModuleType(modname)
    mod.__file__ = str(path)
    sys.modules[modname] = mod                     # inspect.getsource needs it (cache keys)
    # the files it imports are loaded again too, so edits there count
    for n, m in list(sys.modules.items()):
        f = _own_file(m)
        if n in _imported or (f and f.parent == path.parent):
            del sys.modules[n]
    importlib.invalidate_caches()
    linecache.checkcache()
    before, bytecode = set(sys.modules), sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(path.parent))
    try:
        exec(compile(path.read_text(), str(path), "exec"), mod.__dict__)
    finally:
        sys.path.remove(str(path.parent))
        sys.dont_write_bytecode = bytecode
        own = {n: sys.modules[n] for n in set(sys.modules) - before if _own_file(sys.modules[n])}
        _imported.clear()
        _imported.update(own)
    files = sorted({_own_file(m) for m in own.values()})
    if files:
        digest = hashlib.sha256(b"".join(hashlib.sha256(f.read_bytes()).digest() for f in files)).hexdigest()
        for m in (mod, *own.values()):
            m.__dict__["__hexcad_imports__"] = digest      # part of every cache key
    out = Features(FEATURES)
    out.path = path
    out.imports = tuple(files)
    out.joints = dict(JOINTS)
    return out


def _run(features, n):
    global _parts, _feature, _hidden
    _parts, _feature, _hidden = [], n, getattr(features[n], "hexcad_hidden", False)
    try:
        features[n]()
        for p in _parts:
            if not p.volume > 0:
                raise RuntimeError(f"{n}: part {p.name!r} came out empty (a boolean failed); not cached")
        return _parts
    finally:
        _parts = None


def build(features, names=None, log=None, cache=True, local=None, remote=None):
    """Parts of the features (all by default). With cache: load from the local cache, else from the server, else
    build (and store locally + push to the server). Offline just means local only; entries sync later."""
    from . import cache as C
    from .mesh import tessellate
    from .server import Remote
    local = local or C.Local()
    remote = remote if remote is not None else Remote()
    out = []
    for n in names or list(features):
        if n not in features:
            raise KeyError(f"no feature {n!r}; have {', '.join(features)}")
        t = time.time()
        if not cache:
            out += _run(features, n)
            continue
        key = C.feature_key(features[n])
        blob, src = local.get(key), "cache"
        if blob is None:
            blob, src = remote.get(key), "server"
            if blob is not None:
                local.put(key, blob)
                local.mark_synced(key)
        if blob is None:
            parts, src = _run(features, n), "built"
            blob = C.pack(parts, tessellate)
            local.put(key, blob)
            out += parts
        else:
            out += C.unpack(blob, n)
        if log:
            log(f"{n}: {src} in {time.time() - t:.1f} s")
    if cache and names is None and getattr(features, "path", None):
        _record_project(local, features)
    if cache:
        pushed = remote.sync(local)
        if log and pushed:
            log(f"pushed {pushed} new builds to the server")
    return out


def _record_project(local, features):
    """Save which build each feature of the project uses now (for the phone app); untouched if nothing changed,
    so `updated` means "the model last changed" and unchanged rebuilds don't re-upload it."""
    import json
    from . import cache as C
    name = C.project_name(features.path)
    new = C.project_manifest(features.path, features)
    old = local.get_project(name)
    if old is not None:
        o, n = json.loads(old), json.loads(new)
        if (o["features"], o["file"], o.get("joints", [])) == (n["features"], n["file"], n["joints"]):
            return
    local.put_project(name, new)


def _boxes_meet(a, b):
    return all(a[1][k] >= b[0][k] and b[1][k] >= a[0][k] for k in range(3))


def _overlap(a, b):
    """Shared volume of two shapes (mm3)."""
    v = a.intersect(b)
    return 0 if v is None else (sum(x.volume for x in v) if isinstance(v, list) else v.volume)


def clashes(parts, min_volume=1.0):
    """Pairs of parts that overlap by more than min_volume mm3: [(a, b, volume)]."""
    res = []
    for a, b in itertools.combinations(parts, 2):
        if _boxes_meet(a.bbox, b.bbox) and (v := _overlap(a.shape, b.shape)) > min_volume:
            res.append((a, b, v))
    return res


# ---------------------------------------------------------------- joints: parts at another pose

def _moved(shape, jnt, value):
    """The shape at the joint's value (the same geometry at another location, so it's quick)."""
    from build123d import Location
    from OCP.gp import gp_Trsf
    t = gp_Trsf()
    t.SetValues(*(x for row in jnt.matrix(value) for x in row))
    return shape.moved(Location(t))


def posed(parts, joints, values):
    """Copies of the parts with the joints at values {joint name: value} (joints not named stay as modelled)."""
    owners, _ = assign(list(joints.values()), [p.name for p in parts])
    out = []
    for p, j in zip(parts, owners):
        v = values.get(j.name, 0) if j else 0
        if v:
            q = Part(p.name, p.feature, None, p.color, p.hidden)
            q._clean, q._volume = _moved(p.shape, j, v), p.volume
            p = q
        out.append(p)
    return out


def sweep(parts, joints, name, poses=12, min_volume=1.0):
    """Clash check of one joint over its range: [(value, [(moving part, other part, volume)])] for evenly spaced
    values from its low to its high end. Other joints stay as modelled."""
    if name not in joints:
        raise KeyError(f"no joint {name!r}; have {', '.join(joints) or 'none'}")
    if poses < 2:
        raise ValueError("a sweep needs at least 2 poses")
    jnt = joints[name]
    owners, _ = assign(list(joints.values()), [p.name for p in parts])
    moving = [p for p, o in zip(parts, owners) if o is jnt]
    still = [p for p, o in zip(parts, owners) if o is not jnt]
    if not moving:
        raise ValueError(f"joint {name!r} moves none of these parts")
    out = []
    for i in range(poses):
        value = jnt.lo + (jnt.hi - jnt.lo) * i / (poses - 1)
        found = []
        for m in moving:
            box = jnt.box(value, m.bbox)
            near = [s for s in still if _boxes_meet(box, s.bbox)]
            shape = _moved(m.shape, jnt, value) if near else None
            found += [(m, s, v) for s in near if (v := _overlap(shape, s.shape)) > min_volume]
        out.append((value, found))
    return out

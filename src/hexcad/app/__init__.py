"""HexCAD viewer: live 3D view of a project file, rebuilt on every save."""
import json
import os
import sys
import traceback
from pathlib import Path

import numpy as np
from PySide6.QtCore import (Property, QAbstractListModel, QByteArray, QFileSystemWatcher, QModelIndex, QObject, Qt,
                            QThread, QTimer, QUrl, Signal, Slot)
from PySide6.QtGui import QColor, QGuiApplication, QQuaternion, QVector3D
from PySide6.QtQml import QmlElement, QQmlApplicationEngine
from PySide6.QtQuick3D import QQuick3DGeometry

from .. import meshfile, model
from ..joints import assign
from ..mesh import tessellate  # noqa: F401 (re-export)
from .. import workbench

QML_IMPORT_NAME = "HexCAD"
QML_IMPORT_MAJOR_VERSION = 1


@QmlElement
class MeshGeometry(QQuick3DGeometry):
    def set_mesh(self, data, lo, hi):
        self.clear()
        self.setStride(24)
        self.setPrimitiveType(QQuick3DGeometry.PrimitiveType.Triangles)
        self.addAttribute(QQuick3DGeometry.Attribute.PositionSemantic, 0, QQuick3DGeometry.Attribute.F32Type)
        self.addAttribute(QQuick3DGeometry.Attribute.NormalSemantic, 12, QQuick3DGeometry.Attribute.F32Type)
        self.setVertexData(QByteArray(data.tobytes()))
        self.setBounds(QVector3D(*map(float, lo)), QVector3D(*map(float, hi)))
        self.update()


class Builder(QThread):
    done = Signal(object, str)
    files = Signal(list)                     # files the project imports
    log = Signal(str)

    def __init__(self, path, features):
        super().__init__()
        self.path, self.features = path, features

    def run(self):
        try:
            if self.path.lower().endswith(meshfile.EXTS):          # plain STL: just show it
                feats, parts = [], [meshfile.stl_part(self.path)]
                self.log.emit(f"{len(parts[0].mesh[0]) // 3} triangles")
            else:
                feats = model.load(self.path)
                self.files.emit([str(f) for f in feats.imports])
                parts = model.build(feats, self.features or None, log=self.log.emit)
            meshes = [p.mesh if p.mesh is not None else tessellate(p.shape) for p in parts]
            self.done.emit((list(feats), parts, meshes, dict(getattr(feats, "joints", {}))), "")
        except Exception:  # noqa: BLE001 - show any project error in the UI
            self.done.emit(None, traceback.format_exc(limit=6))


class PartsModel(QAbstractListModel):
    ROLES = [b"name", b"feature", b"color", b"shown", b"info", b"geometry", b"selected", b"opacity",
             b"jointPos", b"jointRot"]

    def __init__(self):
        super().__init__()
        self.rows = []

    def roleNames(self):
        return {Qt.UserRole + i: r for i, r in enumerate(self.ROLES)}

    def rowCount(self, parent=QModelIndex()):
        return len(self.rows)

    def data(self, index, role):
        return self.rows[index.row()].get(self.ROLES[role - Qt.UserRole].decode())

    def set_rows(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()

    def set(self, row, key, value):
        self.rows[row][key] = value
        i = self.index(row)
        self.dataChanged.emit(i, i, [Qt.UserRole + self.ROLES.index(key.encode())])


class JointsModel(PartsModel):
    ROLES = [b"name", b"lo", b"hi", b"value", b"unit"]


def _place(joint, value):
    """Position and rotation of a part's node in the model frame, with its joint at value."""
    if joint is None:
        return QVector3D(), QQuaternion()
    pos = QVector3D(*(row[3] for row in joint.matrix(value)))
    return pos, (QQuaternion.fromAxisAndAngle(QVector3D(*joint.axis), value) if joint.kind == "revolve" else QQuaternion())


class Studio(QObject):
    changed = Signal()

    def __init__(self, path):
        super().__init__()
        self._path = str(Path(path).resolve())
        self._status, self._busy, self._features, self._feature = "", False, [], ""
        self._clashes, self._radius, self._center = "", 300.0, QVector3D()
        self.parts = PartsModel()
        self.joints = JointsModel()
        self._parts = []
        self._joints, self._owners = {}, []      # joints that move something shown here; each part's joint or None
        self._values = {}                        # joint values the user set, by name (they survive rebuilds)
        self._geoms = []
        self._builder = None
        self._again = False
        self.watch = QFileSystemWatcher([self._path])
        self.watch.fileChanged.connect(self._on_file)
        self._debounce = QTimer(singleShot=True, interval=300, timeout=self._changed)
        self._lost = set()                       # watched files that changed and may need watching again

    def _on_file(self, p):
        self._lost.add(p)
        self._debounce.start()

    def _changed(self):
        # editors replace the file on save, so it has to be watched again; wait while it is missing (git checkout)
        for p in list(self._lost):
            if Path(p).exists():
                self._lost.discard(p)
                if p not in self.watch.files():
                    self.watch.addPath(p)
        if self._path in self._lost:
            self._debounce.start()
        else:
            self.rebuild()

    def _watch_imports(self, files):
        new = [f for f in files if f not in self.watch.files()]
        if new:
            self.watch.addPaths(new)

    def _prop(name, kind=str, changed=changed):
        return Property(kind, lambda s: getattr(s, "_" + name), notify=changed)

    path = _prop("path")
    status = _prop("status")
    busy = _prop("busy", bool)
    features = _prop("features", list)
    feature = _prop("feature")
    clashes = _prop("clashes")
    radius = _prop("radius", float)
    center = _prop("center", QVector3D)
    recent = Property(list, lambda s: recent_projects(), notify=changed)

    @Property(QObject, constant=True)
    def partsModel(self):
        return self.parts

    @Property(QObject, constant=True)
    def jointsModel(self):
        return self.joints

    def _set(self, **kw):
        for k, v in kw.items():
            setattr(self, "_" + k, v)
        self.changed.emit()

    @Slot(str)
    def open(self, url):
        path = QUrl(url).toLocalFile() or url
        self.watch.removePaths(self.watch.files())
        self._lost.clear()
        self._path = str(Path(path).resolve())
        self.watch.addPath(self._path)
        self.parts.set_rows([])
        self.joints.set_rows([])
        self._values = {}
        remember(self._path)
        self._set(feature="", clashes="")
        self.rebuild()

    @Slot()
    def rebuild(self):
        if self._builder and self._builder.isRunning():
            if self._busy:
                self._again = True
                return
            self._builder.wait()             # its result is in already, the thread is just ending
        self._set(busy=True, status="building…")
        self._builder = Builder(self._path, [self._feature] if self._feature else None)
        self._builder.done.connect(self._built)
        self._builder.files.connect(self._watch_imports)
        self._log = []
        self._builder.log.connect(lambda m: (self._log.append(m), self._set(status="\n".join(self._log))))
        self._builder.start()

    @Slot(str)
    def showFeature(self, f):
        self._set(feature="" if f == "All" else f)
        self.rebuild()

    def _built(self, res, err):
        if err:
            self._set(busy=False, status=err)
        else:
            feats, parts, meshes, joints = res
            self._owners, warnings = assign(list(joints.values()), [p.name for p in parts])
            if not self._feature:                  # one feature alone rarely has every joint's parts
                self._log += [f"warning: {w}" for w in warnings]
            self._joints = {n: j for n, j in joints.items() if j in self._owners}
            shown = {r["name"]: r["shown"] for r in self.parts.rows}
            rows, self._geoms = [], []
            lo, hi = np.full(3, 1e9), np.full(3, -1e9)
            for p, (data, a, b), j in zip(parts, meshes, self._owners):
                g = MeshGeometry()
                g.set_mesh(data, a, b)
                self._geoms.append(g)
                if len(data) and (not p.hidden or self._feature):
                    lo, hi = np.minimum(lo, a), np.maximum(hi, b)
                (pl, ph) = p.bbox
                pos, rot = _place(j, self._value(j) if j else 0)
                size = " × ".join(f"{ph[i] - pl[i]:.1f}" for i in range(3))
                rows.append({"name": p.name, "feature": p.feature, "color": QColor.fromRgbF(*p.color[:3]), "opacity": float(p.color[3]),
                             "shown": shown.get(p.name, not p.hidden or bool(self._feature)),
                             "info": f"{size} mm · {p.volume / 1000:.1f} cm³", "geometry": g, "selected": False,
                             "jointPos": pos, "jointRot": rot})
            self._parts = parts
            self.parts.set_rows(rows)
            self.joints.set_rows([{"name": n, "lo": j.lo, "hi": j.hi, "unit": j.unit, "value": self._value(j)}
                                  for n, j in self._joints.items()])
            if lo[0] > hi[0]:                      # everything hidden: frame it all
                lo, hi = np.zeros(3), np.full(3, 100.0)
            c = (lo + hi) / 2
            self._set(busy=False, features=["All"] + feats, status=f"{len(parts)} parts\n" + "\n".join(self._log),
                      radius=float(max(np.linalg.norm(hi - lo) / 2, 10)),
                      center=QVector3D(*map(float, c)))
        if self._again:
            self._again = False
            self.rebuild()

    def _value(self, joint):
        return joint.clamp(self._values.get(joint.name, joint.default))      # the range may have changed

    def _move(self, name):
        j = self._joints[name]
        value = self._value(j)
        for i, o in enumerate(self._owners):
            if o is j:
                pos, rot = _place(j, value)
                self.parts.set(i, "jointPos", pos)
                self.parts.set(i, "jointRot", rot)
        self.joints.set(list(self._joints).index(name), "value", value)

    @Slot(str, float)
    def setJoint(self, name, value):
        if name in self._joints:
            self._values[name] = value
            self._move(name)

    @Slot(str)
    def resetJoint(self, name):
        if name in self._joints:
            self._values.pop(name, None)
            self._move(name)

    @Slot(int, bool)
    def setShown(self, row, v):
        self.parts.set(row, "shown", v)

    @Slot(int, bool)
    def setSelected(self, row, v):
        self.parts.set(row, "selected", v)

    @Slot(bool)
    def showAll(self, v):
        """v: every feature that is shown by default (hidden ones, like an alternative chassis, stay off);
        not v: hide everything."""
        for i, p in enumerate(self._parts):
            self.parts.set(i, "shown", bool(v) and not p.hidden)

    @Slot(str)
    def toggleFeature(self, f):
        """Folder checkbox: hide the feature's parts if any is shown, else show them all."""
        rows = [i for i, r in enumerate(self.parts.rows) if r["feature"] == f]
        on = not any(self.parts.rows[i]["shown"] for i in rows)
        for i in rows:
            self.parts.set(i, "shown", on)

    def _chosen(self):
        sel = [p for p, r in zip(self._parts, self.parts.rows) if r["selected"]]
        return sel or [p for p, r in zip(self._parts, self.parts.rows) if r["shown"]]

    @Slot()
    def checkClashes(self):
        parts = [p for p, r in zip(self._parts, self.parts.rows) if r["shown"]]
        cl = model.clashes(model.posed(parts, self._joints, {n: self._value(j) for n, j in self._joints.items()}))
        self._set(clashes="\n".join(f"{v:.1f} mm³  {a.name}  ×  {b.name}" for a, b, v in cl) or "no clashes")

    @Slot(bool)
    def sendToWorkbench(self, slice_now):
        parts = self._chosen()
        try:
            msg = workbench.send(parts, Path(self._path).stem, slice_now=slice_now)
        except Exception as e:  # noqa: BLE001
            msg = f"Workbench: {e}"
        self._set(status=msg)


LAST = Path(os.environ.get("XDG_CONFIG_HOME", "~/.config")).expanduser() / "hexcad" / "last-project"


RECENT = LAST.with_name("recent.json")


def recent_projects():
    """Recently opened projects, newest first (files that are gone are left out)."""
    try:
        return [p for p in json.loads(RECENT.read_text()) if Path(p).exists()]
    except (OSError, ValueError):
        return []


def remember(path):
    try:
        LAST.parent.mkdir(parents=True, exist_ok=True)
        LAST.write_text(str(path))
        RECENT.write_text(json.dumps([str(path)] + [p for p in recent_projects() if p != str(path)][:7]))
    except OSError:
        pass


def main(path=None):
    os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")
    app = QGuiApplication.instance() or QGuiApplication(sys.argv)
    app.setApplicationName("HexCAD")
    if not path and LAST.exists():
        path = LAST.read_text().strip()
    if not path or not Path(path).exists():
        print("usage: hexcad view project.py", file=sys.stderr)
        return 2
    remember(Path(path).resolve())
    studio = Studio(path)
    eng = QQmlApplicationEngine()
    eng.rootContext().setContextProperty("studio", studio)
    eng.load(QUrl.fromLocalFile(str(Path(__file__).with_name("main.qml"))))
    if not eng.rootObjects():
        return 1
    shot = os.environ.get("HEXCAD_SCREENSHOT")    # save one screenshot after the first build, then quit
    if shot:
        def grab():
            if studio.busy or not studio.parts.rowCount():
                return QTimer.singleShot(500, grab)
            QTimer.singleShot(2000, lambda: (eng.rootObjects()[0].grabWindow().save(shot), app.quit()))
        QTimer.singleShot(1000, grab)
    studio.rebuild()
    app._keep = (studio, eng)
    return app.exec()

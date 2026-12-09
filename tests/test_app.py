import os
from pathlib import Path

import pytest
from PySide6.QtCore import QObject

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
EX = Path(__file__).parent.parent / "examples" / "bracket.py"


def test_tessellate():
    from hexcad.app import tessellate
    from hexcad.shapes import bx
    data, lo, hi = tessellate(bx([0, 0, 0], [10, 20, 30]).s)
    assert data.shape == (36, 6)                      # 12 triangles, flat shaded
    assert tuple(hi - lo) == pytest.approx((10, 20, 30))


def test_studio_builds_and_lists(qtbot):
    from hexcad.app import Studio
    s = Studio(EX)
    s.rebuild()
    qtbot.waitUntil(lambda: not s.busy and s.parts.rowCount() == 2, timeout=60000)
    assert s.features == ["All", "bracket", "washer"]
    names = [r["name"] for r in s.parts.rows]
    assert names == ["L bracket", "Rib"]
    s.setShown(0, False)
    assert s.parts.rows[0]["shown"] is False
    s.checkClashes()
    assert s.clashes == "no clashes"
    s.showFeature("washer")
    qtbot.waitUntil(lambda: not s.busy and s.parts.rowCount() == 1, timeout=60000)


def test_qml_loads(qtbot):
    from PySide6.QtCore import QUrl
    from PySide6.QtQml import QQmlApplicationEngine
    import hexcad.app as app
    s = app.Studio(EX)
    eng = QQmlApplicationEngine()
    eng.rootContext().setContextProperty("studio", s)
    eng.load(QUrl.fromLocalFile(str(Path(app.__file__).with_name("main.qml"))))
    if not eng.rootObjects():
        pytest.skip("Qt Quick 3D unavailable on this platform")
    s.rebuild()
    qtbot.waitUntil(lambda: s.parts.rowCount() == 2, timeout=60000)


def test_workbench_send(monkeypatch, tmp_path):
    from hexcad import model, workbench
    parts = model.build(model.load(EX))
    seen = {}

    def fake_run(cmd, **kw):
        import json
        seen["args"] = json.loads(cmd[-1])
        return type("R", (), {"returncode": 0, "stdout": "ok", "stderr": ""})()

    monkeypatch.setattr(workbench, "python", lambda: Path("/usr/bin/python3"))
    msg = workbench.send(parts, "bracket", slice_now=True, run=fake_run)
    a = seen["args"]
    assert a["slice"] is True and len(a["files"]) == 2
    assert Path(a["files"][0][0]).stat().st_size > 1000
    assert a["settings"]["fill_pattern"] == "gyroid"
    assert "2 parts sliced" in msg


def test_stl_viewing(tmp_path, qtbot):
    from build123d import export_stl
    from hexcad.app import Studio
    from hexcad.meshfile import stl_part
    from hexcad.shapes import bx
    f = tmp_path / "cube.stl"
    export_stl(bx([0, 0, 0], [10, 20, 30]).s, str(f))
    p = stl_part(f)
    assert p.volume == pytest.approx(6000, rel=1e-3) and p.bbox[1] == pytest.approx((10, 20, 30))
    s = Studio(f)
    s.rebuild()
    qtbot.waitUntil(lambda: not s.busy and s.parts.rowCount() == 1, timeout=30000)
    assert s.parts.rows[0]["name"] == "cube"


def test_workbench_takes_stl_file(monkeypatch, tmp_path):
    import json
    from build123d import export_stl
    from hexcad import workbench
    from hexcad.meshfile import stl_part
    from hexcad.shapes import bx
    f = tmp_path / "cube.stl"
    export_stl(bx([0, 0, 0], [5, 5, 5]).s, str(f))
    seen = {}
    monkeypatch.setattr(workbench, "python", lambda: Path("/usr/bin/python3"))
    workbench.send([stl_part(f)], "x", run=lambda cmd, **kw: seen.update(a=json.loads(cmd[-1])) or
                   type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})())
    assert seen["a"]["files"] == [[str(f.resolve()), "cube"]]


def test_preset_views(qtbot):
    """Keys / buttons 0-6 turn the camera to fixed views and re-centre after panning away."""
    from PySide6.QtCore import QUrl, QMetaObject, Q_ARG, Qt
    from PySide6.QtGui import QVector3D
    from PySide6.QtQml import QQmlApplicationEngine
    import hexcad.app as app
    s = app.Studio(EX)
    eng = QQmlApplicationEngine()
    eng.rootContext().setContextProperty("studio", s)
    eng.load(QUrl.fromLocalFile(str(Path(app.__file__).with_name("main.qml"))))
    if not eng.rootObjects():
        pytest.skip("Qt Quick 3D unavailable on this platform")
    root = eng.rootObjects()[0]
    view = root.findChild(QObject, "view")
    orbit = root.findChild(QObject, "orbit")
    orbit.setProperty("position", QVector3D(500, 500, 500))     # "lost" the model
    orbit.setProperty("eulerRotation", QVector3D(-20, 400, 0))
    QMetaObject.invokeMethod(view, "setView", Qt.DirectConnection, Q_ARG("QVariant", 5))   # top
    qtbot.waitUntil(lambda: abs(orbit.property("eulerRotation").x() + 90) < 1e-3, timeout=3000)
    r, p, c = orbit.property("eulerRotation"), orbit.property("position"), s.center
    assert abs(r.y() - 360) < 1e-3                               # shortest way round (400 -> 360, not 0)
    assert abs(p.x() - c.x()) < 1e-3 and abs(p.y() - c.z()) < 1e-3 and abs(p.z() + c.y()) < 1e-3

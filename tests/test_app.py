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


def test_rebuild_while_the_last_thread_is_ending(qtbot):
    """The result is in but the thread hasn't exited yet: the next rebuild must start, not be forgotten."""
    from hexcad.app import Studio
    s = Studio(EX)
    waited = []
    s._builder = type("Ending", (), {"isRunning": lambda self: True, "wait": lambda self: waited.append(1)})()
    s.rebuild()
    assert waited
    qtbot.waitUntil(lambda: not s.busy and s.parts.rowCount() == 2, timeout=60000)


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


@pytest.fixture
def box_viewer(qtbot, tmp_path):
    """The box example (copied, so tests can edit it) in the real window."""
    from PySide6.QtCore import QUrl
    from PySide6.QtQml import QQmlApplicationEngine
    import hexcad.app as app
    f = tmp_path / "box.py"
    f.write_text(EX.with_name("box.py").read_text())
    s = app.Studio(f)
    eng = QQmlApplicationEngine()
    eng.rootContext().setContextProperty("studio", s)
    eng.load(QUrl.fromLocalFile(str(Path(app.__file__).with_name("main.qml"))))
    if not eng.rootObjects():
        pytest.skip("Qt Quick 3D unavailable on this platform")
    s.rebuild()
    qtbot.waitUntil(lambda: not s.busy and s.joints.rowCount() == 2, timeout=60000)
    yield s, eng.rootObjects()[0], f


def _find(item, name):
    """An item by objectName; delegates are in the visual tree, not among the QObject children."""
    if item.objectName() == name:
        return item
    return next((x for c in item.childItems() if (x := _find(c, name))), None)


def test_joint_slider_moves_the_part_node(qtbot, box_viewer):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QVector3D
    from PySide6.QtTest import QTest
    s, win, _ = box_viewer
    qtbot.waitUntil(lambda: _find(win.contentItem(), "slider-Lid") is not None, timeout=5000)
    slider = _find(win.contentItem(), "slider-Lid")
    lid, box = (win.findChild(QObject, f"part-{n}") for n in ("Lid", "Box"))
    assert lid.property("eulerRotation") == QVector3D(0, 0, 0)

    at = slider.mapToScene(QPointF(slider.width() * 0.75, slider.height() / 2)).toPoint()
    QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, at)                       # a real click on the slider
    value = s.joints.rows[0]["value"]
    assert 70 < value < 95 and slider.property("value") == pytest.approx(value)
    assert abs(lid.property("eulerRotation").x()) > 60 and box.property("eulerRotation").x() == 0
    # the node's transform is the joint's: the lid's front edge is where the math puts it
    j = s._joints["Lid"]
    p = lid.property("position") + lid.property("rotation").rotatedVector(QVector3D(0, 0, 40))
    assert (p.x(), p.y(), p.z()) == pytest.approx(j.apply(value, (0, 0, 40)), abs=1e-3)

    QTest.qWait(600)                                                              # not a double click with the first
    QTest.mouseDClick(win, Qt.LeftButton, Qt.NoModifier, at)
    qtbot.waitUntil(lambda: s.joints.rows[0]["value"] == 0, timeout=2000)
    assert slider.property("value") == 0 and lid.property("eulerRotation").x() == pytest.approx(0)


def test_joint_values_survive_a_rebuild(qtbot, box_viewer):
    s, _, f = box_viewer
    s.setJoint("Lid", 100)
    s.setJoint("Drawer", 20)
    f.write_text(f.read_text().replace("range=(0, 110)", "range=(0, 60)"))
    s.rebuild()
    qtbot.waitUntil(lambda: not s.busy and s.joints.rows[0]["hi"] == 60, timeout=60000)
    assert [r["value"] for r in s.joints.rows] == [60, 20]                        # kept, but inside the new range
    assert s.parts.rows[2]["jointPos"].y() == pytest.approx(-20)
    s.showFeature("drawer")                                                       # only joints that move something
    qtbot.waitUntil(lambda: not s.busy and s.parts.rowCount() == 1, timeout=60000)
    assert [r["name"] for r in s.joints.rows] == ["Drawer"] and s.joints.rows[0]["value"] == 20


def test_clash_check_uses_the_current_pose(qtbot, box_viewer):
    s, _, f = box_viewer
    f.write_text(f.read_text().replace("slide=((0, -1, 0),)", "slide=((0, 1, 0),)"))   # the drawer goes backwards
    s.rebuild()
    qtbot.waitUntil(lambda: not s.busy and s._joints["Drawer"].axis[1] == 1, timeout=60000)
    s.checkClashes()
    assert s.clashes == "no clashes"
    s.setJoint("Drawer", 5)
    s.checkClashes()
    assert "Box  ×  Drawer" in s.clashes


def test_viewer_rebuilds_when_an_imported_file_changes(qtbot, tmp_path):
    from hexcad.app import Studio
    (tmp_path / "dims.py").write_text("W = 10\n")
    f = tmp_path / "p.py"
    f.write_text("from hexcad import feature\nfrom hexcad.shapes import bx, part, color\nfrom dims import W\n"
                 "@feature\ndef a():\n    part('A', [bx([0, 0, 0], [W, 5, 5])], [], color(1, 0, 0))\n")
    s = Studio(f)
    s.rebuild()
    qtbot.waitUntil(lambda: not s.busy and s.parts.rowCount() == 1, timeout=60000)
    assert s.parts.rows[0]["info"].startswith("10.0")
    (tmp_path / "dims.py").write_text("W = 20\n")
    qtbot.waitUntil(lambda: s.parts.rows[0]["info"].startswith("20.0"), timeout=60000)
    f.rename(tmp_path / "gone")                     # git checkout: missing for a moment
    qtbot.wait(700)
    f.write_text((tmp_path / "gone").read_text().replace("W, 5", "W, 7"))
    qtbot.waitUntil(lambda: "7.0" in s.parts.rows[0]["info"], timeout=60000)

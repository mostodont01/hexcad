"""Joints: metadata, transform math, sweep clash check, posed export; builds stay untouched."""
import math
from pathlib import Path

import pytest

from hexcad import cache, cli, model
from hexcad.joints import Joint, assign
from hexcad.server import Remote

# a plate with a knob, hinged at the origin (lies along +X, turns up and over towards a wall whose face is x = -8);
# the knob's far top corner (x 17, z 4) gets there first
SRC = '''
from hexcad import feature, joint
from hexcad.shapes import bx, part, color

@feature
def base():
    part("Wall", [bx([-12, 0, 0], [-8, 10, 40])], [], color(0, 0, 1))

@feature
def lid():
    part("Lid - plate", [bx([0, 0, 0], [20, 10, 2])], [], color(1, 0, 0))
    part("Lid - knob", [bx([15, 4, 2], [17, 6, 4])], [], color(1, 0, 0))
'''
JOINT = '\njoint("Lid", parts=["Lid*"], revolve=((0, 0, 0), (0, -1, 0)), range=(0, 130))\n'
HIT = 90 + math.degrees(math.asin(8 / math.hypot(17, 4)) - math.atan2(4, 17))       # 104.0 degrees


def project(tmp_path, src=SRC + JOINT):
    f = tmp_path / "p.py"
    f.write_text(src)
    return model.load(f)


def make(**kw):
    return Joint.make("J", kw.pop("parts", ["*"]), kw.pop("revolve", None), kw.pop("slide", None),
                      kw.pop("range", (0, 90)), kw.pop("default", 0))


def test_metadata_and_load(tmp_path):
    feats = project(tmp_path)
    j = feats.joints["Lid"]
    assert (j.kind, j.lo, j.hi, j.default, j.parts, j.axis) == ("revolve", 0, 130, 0, ("Lid*",), (0, -1, 0))
    assert project(tmp_path, SRC).joints == {} and model.JOINTS == {}       # cleared by the next load
    assert feats.joints                                                      # ... but this project keeps its own
    assert make(slide=((0, 0, 2),)).axis == make(slide=(0, 0, 5)).axis == (0, 0, 1)
    with pytest.raises(ValueError, match="two joints"):
        project(tmp_path, SRC + JOINT + JOINT)


@pytest.mark.parametrize("kw, msg", [
    ({}, "either revolve"),
    ({"revolve": ((0, 0, 0), (1, 0, 0)), "slide": ((1, 0, 0),)}, "either revolve"),
    ({"revolve": ((0, 0, 0), (0, 0, 0))}, "zero"),
    ({"revolve": ((0, 0), (1, 0, 0))}, "three numbers"),
    ({"slide": ((1, 0, 0),), "range": (5, 5)}, "low, high"),
    ({"slide": ((1, 0, 0),), "range": (5, 10)}, "outside its range"),
])
def test_bad_joints(kw, msg):
    with pytest.raises(ValueError, match=msg):
        make(**kw)


def test_globs_pick_parts_and_warn():
    a, b = make(slide=((1, 0, 0),), parts=["Lid*", "Nope"]), make(slide=((1, 0, 0),), parts="Lid - k*")
    owners, warnings = assign([a, b], ["Box", "Lid - top", "Lid - knob"])
    assert owners == [None, a, a]                                            # the first joint wins
    assert len(warnings) == 2 and "several joints" in warnings[0] and "'Nope' matches no part" in warnings[1]


def test_transform_math():
    j = make(revolve=((0, 10, 5), (0, 0, 3)))                                # about a vertical line through (0, 10)
    assert j.apply(90, (1, 10, 7)) == pytest.approx((0, 11, 7))
    assert j.apply(0, (1, 2, 3)) == pytest.approx((1, 2, 3))
    assert j.apply(37, (0, 10, 99)) == pytest.approx((0, 10, 99))            # points on the axis stay
    s = make(slide=((0, 3, 4),))
    assert s.apply(10, (1, 1, 1)) == pytest.approx((1, 7, 9))
    assert j.box(90, ((1, 10, 0), (3, 11, 2))) == (pytest.approx((-1, 11, 0)), pytest.approx((0, 13, 2)))


def test_posed_shape_matches_the_math(tmp_path):
    feats = project(tmp_path)
    parts = model.build(feats, cache=False)
    wall, plate, _ = model.posed(parts, feats.joints, {"Lid": 90})
    assert wall is parts[0]
    assert plate.bbox[0] == pytest.approx((-2, 0, 0), abs=1e-4) and plate.bbox[1] == pytest.approx((0, 10, 20), abs=1e-4)
    assert plate.volume == pytest.approx(plate.shape.volume) and parts[1].bbox[1][0] == pytest.approx(20)


def test_adding_a_joint_changes_no_build(tmp_path):
    before = {n: cache.feature_key(f) for n, f in project(tmp_path, SRC).items()}
    assert {n: cache.feature_key(f) for n, f in project(tmp_path).items()} == before
    local, log = cache.Local(tmp_path / "c"), []
    model.build(project(tmp_path, SRC), local=local, remote=Remote(""))
    name = local.project_names()[0]
    first = local.get_project(name)
    model.build(project(tmp_path), local=local, remote=Remote(""), log=log.append)
    assert all(": cache" in x for x in log)                                  # nothing rebuilt
    assert local.get_project(name) != first                                  # but the phone app gets the joint


def test_sweep_finds_the_clash_angle(tmp_path):
    feats = project(tmp_path)
    parts = model.build(feats, cache=False)
    res = model.sweep(parts, feats.joints, "Lid", poses=66, min_volume=0.01)  # every 2 degrees
    first = next(v for v, cl in res if cl)
    assert HIT <= first <= HIT + 2.5
    m, s, vol = dict(res)[first][0]
    assert (m.name, s.name) == ("Lid - knob", "Wall") and vol > 0
    with pytest.raises(KeyError, match="no joint 'Door'; have Lid"):
        model.sweep(parts, feats.joints, "Door")


def test_cli(tmp_path, capsys):
    project(tmp_path, SRC + JOINT.replace('"Lid*"', '"Lid*", "Hinge*"'))
    p, out = str(tmp_path / "p.py"), tmp_path / "out"
    assert cli.main(["joints", p]) == 0
    text = capsys.readouterr().out
    assert "Lid: turns about" in text and "lid: Lid - knob" in text and "'Hinge*' matches no part" in text
    assert cli.main(["check", p, "--sweep", "Lid", "--poses", "14"]) == 0
    assert "first overlap at 110.0° (still clear at 100.0°)" in capsys.readouterr().out
    assert cli.main(["check", p, "--sweep", "Lid", "--strict"]) == 1
    assert cli.main(["build", p, "-o", str(out)]) == 0
    plain = (out / "lid-plate.stl").read_bytes()
    assert cli.main(["build", p, "-o", str(out), "--pose", "Lid=90"]) == 0
    assert (out / "lid-plate-posed.stl").exists() and (out / "lid-plate.stl").read_bytes() == plain
    for bad in ["Lid=200", "Door=1", "Lid", "Lid=x"]:
        with pytest.raises(SystemExit):
            cli.main(["build", p, "-o", str(out), "--pose", bad])


def test_box_example():
    feats = model.load(Path(__file__).parent.parent / "examples" / "box.py")
    parts = model.build(feats)
    assert model.clashes(parts) == []
    for n in feats.joints:
        assert not any(cl for _, cl in model.sweep(parts, feats.joints, n))

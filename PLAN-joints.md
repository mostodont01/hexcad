# Plan: movable parts (joints)

**Done 2026-12-16** (all five steps); see the README for how it works now.

Goal: parts that move in the viewer (a hinged lid that opens, a slider, a wheel) without rebuilding, so a model
can be checked open and closed (e.g. a box with a hinged lid).

## Project API

```python
from hexcad import feature, joint

@feature
def box():
    ...
    name(lid, "Lid - top", GREY)

joint("Lid", parts=["Lid*"],                 # glob on part names
      revolve=((0, -6, 34), (1, 0, 0)),     # pivot point, axis direction (mm)
      range=(0, 110), default=0)            # degrees
# or slide=((0, 0, 1),), range=(0, 40)     # direction, mm
```

- `joint()` only records metadata (name, part globs, kind, pivot/axis or direction, range, default). It never
  touches shapes, so the build cache, `hexcad build` STLs and `hexcad info` stay exactly as they are (exports are
  always the modelled pose = `default` must be 0 unless the user says otherwise).
- Joints are module-level (next to features), collected in `model.JOINTS` like `FEATURES`, and cleared in `load()`.
- Chains (a part on a joint on a joint): out of scope for v1; a part may belong to one joint.

## Viewer (PySide6 + QML)

- Side panel: one slider per joint (name, value, range). Moving it sets the transform of that joint's part nodes in
  Qt Quick 3D: translate(-pivot) → rotate(axis, angle) → translate(pivot) (or translate(dir * value)).
- Keyboard: none needed for v1. Double-click a slider = back to default.
- Joint values survive a rebuild-on-save (kept by joint name).
- Picking / part info shows the part at its moved place.

## CLI

- `hexcad joints project.py`: list joints and their parts (and warn on globs that match nothing).
- `hexcad check project.py --sweep "Lid"`: clash check at N poses across the range (default 12), reports the angle
  of the first overlap. Useful for hinges hitting walls.
- `hexcad build --pose "Lid=90"`: optional, exports STLs posed (for renders only, file names get `-posed`).

## Phone web app

- Same sliders in the features sheet; three.js applies the same transform. Joints are stored with the project
  manifest the client pushes to the server.

## Tests

- `joint()` metadata + globs → parts (unit).
- Transform math: pivot rotation of a point, slide (unit, numpy).
- Sweep check finds a known clash angle on a tiny test project (box + hinged plate hitting a wall at ~90°).
- Viewer: slider exists and changes the node rotation (pytest-qt, `QT_QPA_PLATFORM=offscreen`).
- Build cache keys unchanged by adding a joint.

## Order

1. `joint()` + `model.JOINTS` + `hexcad joints` + tests.
2. Viewer sliders.
3. `check --sweep`.
4. Phone app sliders.
5. README section.

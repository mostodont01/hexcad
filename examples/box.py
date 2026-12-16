"""Example with moving parts: a box with a hinged lid and a drawer (try the sliders in `hexcad view examples/box.py`)."""
from hexcad import feature, joint
from hexcad.shapes import bx, color, cyl, part

W, D, H, T = 80, 60, 40, 3                  # outside width, depth, height; wall
HINGE = (0, D + 4, H + T / 2)               # a point on the hinge axis (along X), behind the back wall


@feature
def box():
    inside = bx([T, T, T], [W - T, D - T, H + 1])
    slot = bx([T, -1, T], [W - T, T + 1, H / 2])
    part("Box", [bx([0, 0, 0], [W, D, H])], [inside, slot], color(0.12, 0.30, 0.75))


@feature
def lid():
    _, y, z = HINGE
    top = bx([0, 0, H + 0.2], [W, y, H + 0.2 + T])
    part("Lid", [top, cyl([0, y, z], [W, y, z], 2.5)], [cyl([-1, y, z], [W + 1, y, z], 1.1)], color(0.85, 0.65, 0.13))


@feature
def drawer():
    body = bx([T + 0.2, 0, T + 0.2], [W - T - 0.2, D - T - 0.2, H / 2 - 0.2])
    part("Drawer", [body], [bx([T + 3, 3, T + 3], [W - T - 3, D - T - 3, H])], color(0.6, 0.6, 0.6))


joint("Lid", parts=["Lid*"], revolve=(HINGE, (-1, 0, 0)), range=(0, 110))
joint("Drawer", parts=["Drawer"], slide=((0, -1, 0),), range=(0, 50))

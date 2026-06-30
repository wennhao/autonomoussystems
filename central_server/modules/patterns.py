"""Formation geometry and the active-pattern holder.

`make_*_pattern` are the pure geometry functions — given a centre, a size knob
and a robot count, they return the list of slot coordinates. `PatternManager`
holds whichever pattern the operator has currently selected and produces its
slots on demand.
"""

import math


def make_line_pattern(
        center_x: float,
        center_y: float,
        spacing: float,
        count: int) -> list[tuple[float, float]]:
    line: list[tuple[float, float]] = []

    for i in range(count):
        offset = i - (count - 1) / 2
        x = center_x + offset * spacing
        y = center_y
        line.append((x, y))
    return line


def make_circle_pattern(
        center_x: float,
        center_y: float,
        radius: float,
        count: int) -> list[tuple[float, float]]:
    circle: list[tuple[float, float]] = []

    for i in range(count):
        angle = i * (2 * math.pi / count)
        x = center_x + radius * math.cos(angle)
        y = center_y + radius * math.sin(angle)
        circle.append((x, y))
    return circle


def make_triangle_pattern(
        center_x: float,
        center_y: float,
        size: float,
        count: int) -> list[tuple[float, float]]:
    """Points spread evenly around an equilateral triangle's perimeter.

    `size` is the side length. For count == 3 the points land exactly on
    the three corners.
    """
    triangle: list[tuple[float, float]] = []
    if count == 0:
        return triangle

    # Three corners, one pointing up (90 degrees), spaced 120 degrees apart.
    circumradius = size / math.sqrt(3)
    corners = []
    for k in range(3):
        angle = math.radians(90 + 120 * k)
        corners.append((
            center_x + circumradius * math.cos(angle),
            center_y + circumradius * math.sin(angle),
        ))

    perimeter = 3 * size
    step = perimeter / count
    for i in range(count):
        distance = i * step
        edge = int(distance // size) % 3
        t = (distance - edge * size) / size
        start_x, start_y = corners[edge]
        end_x, end_y = corners[(edge + 1) % 3]
        x = start_x + t * (end_x - start_x)
        y = start_y + t * (end_y - start_y)
        triangle.append((x, y))
    return triangle


def _validate_param(param: float) -> None:
    """Pattern size must be positive. A zero or negative spacing/radius/side
    collapses every slot onto the centre (all robots sent to one point) or
    mirrors the formation — reject it at the boundary instead of producing a
    degenerate pattern the operator can't see is wrong."""
    if param <= 0:
        raise ValueError(f"pattern size must be > 0, got {param}")


class PatternManager:
    """Holds the active formation pattern and produces slot coordinates.

    `param` is the pattern's single size knob: spacing (line), radius (circle),
    or side length (triangle). `version` increases on every change so the
    trigger evaluator can detect an operator re-pattern and replan.
    """

    KINDS = ("line", "circle", "triangle")

    def __init__(self, kind="line", center=(0.5, 0.5), param=0.2):
        if kind not in self.KINDS:
            raise ValueError(f"unknown pattern {kind!r}; choose from {self.KINDS}")
        _validate_param(param)
        self.kind = kind
        self.center = center
        self.param = param
        self.version = 0

    def set(self, kind=None, center=None, param=None):
        # Validate every input before mutating anything, so a bad value can't
        # leave the manager half-updated (new kind, stale version).
        if kind is not None and kind not in self.KINDS:
            raise ValueError(f"unknown pattern {kind!r}; choose from {self.KINDS}")
        if param is not None:
            _validate_param(param)
        if kind is not None:
            self.kind = kind
        if center is not None:
            self.center = center
        if param is not None:
            self.param = param
        self.version += 1

    def slots(self, count):
        cx, cy = self.center
        if self.kind == "line":
            return make_line_pattern(cx, cy, self.param, count)
        if self.kind == "circle":
            return make_circle_pattern(cx, cy, self.param, count)
        if self.kind == "triangle":
            return make_triangle_pattern(cx, cy, self.param, count)
        raise ValueError(f"unknown pattern {self.kind!r}")

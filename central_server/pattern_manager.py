from patterns import (
    make_circle_pattern,
    make_line_pattern,
    make_triangle_pattern,
)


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
        self.kind = kind
        self.center = center
        self.param = param
        self.version = 0

    def set(self, kind=None, center=None, param=None):
        if kind is not None:
            if kind not in self.KINDS:
                raise ValueError(f"unknown pattern {kind!r}; choose from {self.KINDS}")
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

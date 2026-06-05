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

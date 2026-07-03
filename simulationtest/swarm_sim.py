#!/usr/bin/env python3
import math
import random
import colorsys
import sys

try:
    import pygame
except ImportError:
    sys.exit("pygame not found — run: pip install pygame")

WIDTH, HEIGHT = 800, 600
NUM_BOTS = 10
BOT_SIZE = 10
MAX_SPEED = 150.0   # px/s
MAX_FORCE = 600.0   # px/s^2

NEIGHBOR_RADIUS = 100.0
SEP_RADIUS = 26.0

W_SEP = 2.2
W_ALI = 1.0
W_COH = 0.8
W_SEEK = 3.5

BG = (13, 17, 23)
TRAIL_LEN = 8

Vec2 = pygame.math.Vector2


def clamp_mag(v: Vec2, max_mag: float) -> Vec2:
    if v.length_squared() > max_mag * max_mag:
        return v.normalize() * max_mag
    return Vec2(v)


def steer(desired: Vec2, current: Vec2) -> Vec2:
    return clamp_mag(desired - current, MAX_FORCE)


# ── Shape target generators ──────────────────────────────────────────────────

def line_slots(cx: float, cy: float) -> list:
    gap = 55.0
    ox = cx - (NUM_BOTS - 1) * gap / 2
    return [Vec2(ox + i * gap, cy) for i in range(NUM_BOTS)]


def circle_slots(cx: float, cy: float, r: float = 130.0) -> list:
    return [
        Vec2(cx + r * math.cos(2 * math.pi * i / NUM_BOTS - math.pi / 2),
             cy + r * math.sin(2 * math.pi * i / NUM_BOTS - math.pi / 2))
        for i in range(NUM_BOTS)
    ]


def v_slots(cx: float, cy: float) -> list:
    # tip + 4 bots per arm + 1 base = 10
    tip = Vec2(cx + 80, cy)
    upper = [Vec2(cx + 80 - (i + 1) * 40, cy - (i + 1) * 32) for i in range(4)]
    lower = [Vec2(cx + 80 - (i + 1) * 40, cy + (i + 1) * 32) for i in range(4)]
    base = Vec2(cx + 80 - 5 * 40, cy)
    return [tip] + upper + lower + [base]


SHAPE_FN = {"line": line_slots, "circle": circle_slots, "v": v_slots}


# ── Bot ──────────────────────────────────────────────────────────────────────

class Bot:
    def __init__(self, x: float, y: float, color: tuple):
        self.pos = Vec2(x, y)
        a = random.uniform(0, 2 * math.pi)
        s = random.uniform(40, MAX_SPEED)
        self.vel = Vec2(math.cos(a) * s, math.sin(a) * s)
        self.color = color
        self.target_slot = None
        self.trail: list = []

    def update(self, bots: list, dt: float) -> None:
        neighbors = []
        close = []
        for b in bots:
            if b is self:
                continue
            d = self.pos.distance_to(b.pos)
            if d < NEIGHBOR_RADIUS:
                neighbors.append(b)
            if d < SEP_RADIUS:
                close.append((b, d))

        f = Vec2(0, 0)

        # Separation: steer away from bots within SEP_RADIUS, weighted by 1/d^2
        if close:
            away = Vec2(0, 0)
            for b, d in close:
                diff = self.pos - b.pos
                if d > 0:
                    away += diff / (d * d)
            if away.length() > 0:
                f += steer(away.normalize() * MAX_SPEED, self.vel) * W_SEP

        if neighbors:
            avg_vel = Vec2(0, 0)
            avg_pos = Vec2(0, 0)
            for b in neighbors:
                avg_vel += b.vel
                avg_pos += b.pos
            avg_vel /= len(neighbors)
            avg_pos /= len(neighbors)

            # Alignment: match average velocity of neighbors
            if avg_vel.length() > 0.1:
                f += steer(avg_vel.normalize() * MAX_SPEED, self.vel) * W_ALI

            # Cohesion: steer toward average position of neighbors
            to_ctr = avg_pos - self.pos
            if to_ctr.length() > 0.1:
                f += steer(to_ctr.normalize() * MAX_SPEED, self.vel) * W_COH

        # Shape seek: strong pull toward assigned formation slot
        if self.target_slot is not None:
            to_tgt = self.target_slot - self.pos
            if to_tgt.length() > 2.0:
                f += steer(to_tgt.normalize() * MAX_SPEED, self.vel) * W_SEEK

        self.trail.append(Vec2(self.pos))
        if len(self.trail) > TRAIL_LEN:
            self.trail.pop(0)

        self.vel = clamp_mag(self.vel + f * dt, MAX_SPEED)
        self.pos += self.vel * dt
        self.pos.x %= WIDTH
        self.pos.y %= HEIGHT

    def draw(self, surface: pygame.Surface) -> None:
        n = len(self.trail)
        for i, tp in enumerate(self.trail):
            fade = (i + 1) / n * 0.3
            tc = tuple(int(c * fade) for c in self.color)
            s = max(2, int(BOT_SIZE * (i + 1) / n * 0.6))
            pygame.draw.rect(surface, tc, (int(tp.x) - s // 2, int(tp.y) - s // 2, s, s))

        h = BOT_SIZE // 2
        pygame.draw.rect(surface, self.color,
                         (int(self.pos.x) - h, int(self.pos.y) - h, BOT_SIZE, BOT_SIZE))


# ── Swarm ────────────────────────────────────────────────────────────────────

class Swarm:
    def __init__(self):
        self.mode = "free"
        self.bots: list = []
        for i in range(NUM_BOTS):
            r, g, b = colorsys.hsv_to_rgb(i / NUM_BOTS, 0.85, 1.0)
            color = (int(r * 255), int(g * 255), int(b * 255))
            x = random.uniform(100, WIDTH - 100)
            y = random.uniform(100, HEIGHT - 100)
            self.bots.append(Bot(x, y, color))

    def set_shape(self, mode: str) -> None:
        self.mode = mode
        slots = SHAPE_FN[mode](WIDTH / 2, HEIGHT / 2)
        assigned: set = set()
        for bot in self.bots:
            idx = min(
                (i for i in range(len(slots)) if i not in assigned),
                key=lambda i: bot.pos.distance_to(slots[i]),
            )
            bot.target_slot = Vec2(slots[idx])
            assigned.add(idx)

    def free_flock(self) -> None:
        self.mode = "free"
        for bot in self.bots:
            bot.target_slot = None

    def update(self, dt: float) -> None:
        for bot in self.bots:
            bot.update(self.bots, dt)

    def draw(self, surface: pygame.Surface) -> None:
        for bot in self.bots:
            bot.draw(surface)


# ── Main loop ────────────────────────────────────────────────────────────────

def main() -> None:
    pygame.init()
    screen = pygame.display.set_mode((WIDTH, HEIGHT))
    pygame.display.set_caption("Pixel Bot Swarm Simulation")
    clock = pygame.time.Clock()
    font = pygame.font.SysFont("monospace", 15)

    swarm = Swarm()

    MODE_LABELS = {
        "free":   "Free Flock",
        "line":   "Line Formation",
        "circle": "Circle Formation",
        "v":      "V / Arrow",
    }

    KEYS = {
        pygame.K_f: swarm.free_flock,
        pygame.K_l: lambda: swarm.set_shape("line"),
        pygame.K_c: lambda: swarm.set_shape("circle"),
        pygame.K_v: lambda: swarm.set_shape("v"),
    }

    running = True
    while running:
        dt = min(clock.tick(60) / 1000.0, 0.05)

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                running = False
            elif event.type == pygame.KEYDOWN:
                if event.key == pygame.K_ESCAPE:
                    running = False
                elif event.key in KEYS:
                    KEYS[event.key]()

        swarm.update(dt)
        screen.fill(BG)
        swarm.draw(screen)

        screen.blit(
            font.render(f"Mode: {MODE_LABELS[swarm.mode]}", True, (220, 220, 220)),
            (10, 10),
        )
        screen.blit(
            font.render("[F]lock  [L]ine  [C]ircle  [V]-arrow  [ESC] quit", True, (110, 110, 110)),
            (10, 30),
        )

        pygame.display.flip()

    pygame.quit()
    sys.exit()


if __name__ == "__main__":
    main()

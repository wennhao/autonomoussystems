"""Path planning: produce per-robot waypoints, turn them into relative moves,
and hold back moves that would collide.

Three steps that operate on the same paths, previously split across
path_planner.py and collision_arbiter.py (plus encode_move, which used to live
in the MQTT server):

- `plan_straight_paths` — one straight-line waypoint per robot (its assigned slot).
- `encode_move` — convert a world-frame waypoint + the robot's live pose into a
  body-relative (turn, distance) move.
- `arbitrate` — drop the subset of moves predicted to collide this tick.
"""

import math


SLOT_TOLERANCE = 0.05  # metres; a robot within this of its slot is "arrived"


# ── waypoint planning ────────────────────────────────────────────────────────

def plan_straight_paths(robots, slots, assignments):
    paths = {}
    for robot in robots:
        robot_id = robot.robot_id
        slot_index = assignments[robot_id]
        target_slot = slots[slot_index]
        paths[robot_id] = [target_slot]
    return paths


def drop_arrived(poses, paths, tolerance=SLOT_TOLERANCE):
    """Return only the paths of robots still travelling to their waypoint.

    Arrived robots must not reach the arbiter: a robot parked on its slot has
    ~zero remaining distance, so it wins every predicted conflict and can
    defer a moving robot forever.
    """
    pending = {}
    for robot_id, waypoints in paths.items():
        pose = poses.get(robot_id)
        if pose is None or not waypoints:
            continue
        target_x, target_y = waypoints[0]
        if math.hypot(target_x - pose.x, target_y - pose.y) > tolerance:
            pending[robot_id] = waypoints
    return pending


def encode_move(pose, waypoint):
    """Convert a world-frame waypoint + the robot's current pose into a
    body-relative (turn, distance) move (design overview §3.7).

    turn is the heading change to face the waypoint, wrapped to (-pi, pi];
    distance is the straight-line travel after the turn, in metres.
    """
    target_x, target_y = waypoint
    dx = target_x - pose.x
    dy = target_y - pose.y
    distance = math.hypot(dx, dy)
    heading_error = math.atan2(dy, dx) - pose.theta
    # Wrap to (-pi, pi] so the robot always turns the short way.
    turn = math.atan2(math.sin(heading_error), math.cos(heading_error))
    return turn, distance


# ── collision arbitration ────────────────────────────────────────────────────

# metres; minimum separation used by the simple collision arbiter. The arena in
# the staged Windows setup is often around 0.47 m square, so 0.15 m makes normal
# four-robot formations permanently defer. Keep this close to the real robot body
# clearance instead of a large fraction of the arena.
SAFETY_MARGIN = 0.06
ROBOT_SPEED = 0.2      # m/s; assumed constant travel speed.
HORIZON = 2.0          # seconds to project ahead.
TIME_STEP = 0.05       # seconds; sampling resolution for closest approach.


def _position_at(start, target, speed, t):
    """Where a robot is at time t, driving straight from start to target."""
    sx, sy = start
    tx, ty = target
    dx, dy = tx - sx, ty - sy
    distance = math.hypot(dx, dy)
    if distance == 0:
        return target
    travel_time = distance / speed
    if t >= travel_time:
        return target            # already arrived; stays put
    fraction = (speed * t) / distance
    return (sx + dx * fraction, sy + dy * fraction)


def _predicted_collision(start_a, target_a, start_b, target_b,
                         speed, horizon, min_separation, time_step):
    """True if a and b come within min_separation at the same time."""
    steps = int(horizon / time_step)
    for i in range(steps + 1):
        t = i * time_step
        ax, ay = _position_at(start_a, target_a, speed, t)
        bx, by = _position_at(start_b, target_b, speed, t)
        if math.hypot(ax - bx, ay - by) < min_separation:
            return True
    return False


def arbitrate(robots, paths,
              min_separation=SAFETY_MARGIN,
              speed=ROBOT_SPEED,
              horizon=HORIZON,
              time_step=TIME_STEP):
    """Return the subset of paths that are safe to command this tick.

    Robots whose paths are predicted to collide are deferred; of each
    conflicting pair, the one with more remaining distance waits.
    """
    pose_by_id = {robot.robot_id: robot.pose for robot in robots}

    # Only consider robots we have both a pose and a non-empty path for.
    active_ids = [rid for rid in paths if paths[rid] and rid in pose_by_id]

    deferred = set()
    for index, id_a in enumerate(active_ids):
        for id_b in active_ids[index + 1:]:
            start_a = (pose_by_id[id_a].x, pose_by_id[id_a].y)
            start_b = (pose_by_id[id_b].x, pose_by_id[id_b].y)
            target_a = paths[id_a][0]
            target_b = paths[id_b][0]

            if not _predicted_collision(start_a, target_a, start_b, target_b,
                                        speed, horizon, min_separation, time_step):
                continue

            remaining_a = math.dist(start_a, target_a)
            remaining_b = math.dist(start_b, target_b)
            if remaining_a > remaining_b:
                loser = id_a
            elif remaining_b > remaining_a:
                loser = id_b
            else:
                loser = max(id_a, id_b)   # tie-break, deterministic
            deferred.add(loser)

    return {rid: path for rid, path in paths.items() if rid not in deferred}

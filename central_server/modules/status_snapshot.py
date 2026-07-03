"""Build one read-only status snapshot of the running server.

This is the single source of truth for the operator console: the `status`,
`robots`, and `health` commands and the live dashboard all render this dict.
It only *reads* server state, so it is safe to call from the dashboard's worker
thread while the asyncio loop mutates the store (same pattern the Tk GUI uses).
"""

import time

import calibration_status
from path_planning import ROBOT_SPEED, SLOT_TOLERANCE, encode_move

FPS_FLOOR = 2.0      # inbound fps at or below this is unhealthy
STALE_AFTER = 2.0    # seconds without a frame before the camera reads "stale"


def _robot_state(distance, robot_id, deferred, publishing, slot_xy):
    if slot_xy is None:
        return "idle"          # seen, but no slot assigned yet (replan pending)
    if distance <= SLOT_TOLERANCE:
        return "arrived"
    if robot_id in deferred:
        return "deferred"      # held back by the collision arbiter
    if not publishing:
        return "paused"
    return "move"


def _robot_row(robot, *, source, display_id, slot_index=None, slot_xy=None,
               distance=None, eta=None, state="display", display_only=False):
    return {
        "id": robot.robot_id,
        "display_id": display_id,
        "source": source,
        "display_only": display_only,
        "x": robot.pose.x,
        "y": robot.pose.y,
        "theta": robot.pose.theta,
        "confidence": robot.pose.confidence,
        "slot_index": slot_index,
        "slot_xy": slot_xy,
        "distance": distance,
        "eta": eta,
        "state": state,
    }


def _control_robots(server):
    active = server.store.all_active()
    slots = server.patterns.slots(len(active)) if active else []
    assignments = server.last_assignments
    deferred = set(server.last_deferred)
    source = getattr(server, "pose_source", "camera")

    rows = []
    for robot in active:
        slot_index = assignments.get(robot.robot_id)
        slot_xy = None
        if slot_index is not None and 0 <= slot_index < len(slots):
            slot_xy = slots[slot_index]

        distance = eta = None
        if slot_xy is not None:
            _, distance = encode_move(robot.pose, slot_xy)
            eta = distance / ROBOT_SPEED if ROBOT_SPEED > 0 else None

        rows.append(_robot_row(
            robot,
            source=source,
            display_id=str(robot.robot_id),
            slot_index=slot_index,
            slot_xy=slot_xy,
            distance=distance,
            eta=eta,
            state=_robot_state(distance if distance is not None else 0.0,
                               robot.robot_id, deferred, server.publishing, slot_xy),
            display_only=False,
        ))
    return rows


def _display_robots(server):
    display_store = getattr(server, "display_store", None)
    if display_store is None:
        return []
    return [
        _robot_row(
            robot,
            source="sim",
            display_id=f"sim:{robot.robot_id}",
            state="display",
            display_only=True,
        )
        for robot in display_store.all_active()
    ]


def _robots(server):
    return _control_robots(server) + _display_robots(server)


def _camera(server, now):
    last = server.last_frame_wall
    ago = (now - last) if last is not None else None
    connected = last is not None and ago <= STALE_AFTER
    return {
        "process": server.camera.status(),
        "connected": connected,
        "fps": server.last_fps,
        "last_seen_ago": ago,
        "robots_in_last_frame": server.last_robot_count,
    }


def _health(server, camera, calibration, robots):
    # 1. Camera feed alive
    if camera["connected"] and camera["fps"] >= FPS_FLOOR:
        cam = ("pass", f"{camera['fps']:.1f} fps")
    elif camera["connected"]:
        cam = ("warn", f"low rate {camera['fps']:.1f} fps")
    else:
        cam = ("fail", "no frames")

    # 2. Arena calibrated
    if calibration["calibrated"]:
        ids = calibration.get("corner_ids")
        cal = ("pass", f"corners {ids}" if ids else "calibrated")
    else:
        cal = ("fail", calibration.get("error") or "not calibrated")

    # 3. Expected robots seen
    seen = {r["id"] for r in robots}
    if server.expected_robots is None:
        exp = ("unknown", "not set (use 'expect')")
    else:
        missing = sorted(set(server.expected_robots) - seen)
        exp = ("pass", f"{len(seen)}/{len(server.expected_robots)} seen") if not missing \
            else ("fail", f"missing {missing}")

    # 4. Robots converging
    states = [r["state"] for r in robots]
    arrived = states.count("arrived")
    moving = states.count("move")
    held = states.count("deferred")
    total_remaining = sum(r["distance"] for r in robots if r["distance"] is not None)
    prev = getattr(server, "_prev_remaining", None)
    server._prev_remaining = total_remaining
    if not robots:
        conv = ("unknown", "no robots")
    elif moving == 0 and held == 0:
        conv = ("pass", f"all {arrived} arrived")
    else:
        trend = ""
        if prev is not None:
            trend = " down" if total_remaining < prev - 1e-4 else \
                    (" up" if total_remaining > prev + 1e-4 else " flat")
        conv = ("pass", f"{arrived} arrived, {moving} moving, {held} held"
                        f" (sum={total_remaining:.2f}m{trend})")

    return {"camera": cam, "calibration": cal, "expected": exp, "converging": conv}


def build_status(server, calibration_path=None) -> dict:
    """Assemble the full snapshot dict (see module docstring)."""
    now = time.time()
    path = calibration_path or getattr(server, "calibration_path", None)
    calibration = calibration_status.describe(path) if path else {
        "calibrated": False, "error": "no calibration path", "path": None,
        "created_at": None, "corner_ids": None, "arena_size": None,
    }
    camera = _camera(server, now)
    robots = _robots(server)
    return {
        "pattern": {
            "kind": server.patterns.kind,
            "param": server.patterns.param,
            "center": server.patterns.center,
            "version": server.patterns.version,
        },
        "publishing": server.publishing,
        "camera": camera,
        "calibration": calibration,
        "robots": robots,
        "health": _health(server, camera, calibration, robots),
    }

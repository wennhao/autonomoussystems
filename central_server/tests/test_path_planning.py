"""Unit tests for the planning-cycle fixes:

- `drop_arrived` removes robots already at their slot before arbitration, so a
  parked robot (remaining distance ~0) can no longer defer a moving robot
  forever.
- `MqttCentralServer._shape_move` ships turn and distance in one command (the
  firmware turns in place, then drives), instead of the old aim-then-drive
  split that needed several 6-second command slots per move.

Run with:  pytest central_server/tests/test_path_planning.py
"""

import os
import sys
import types

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
MODULES = os.path.join(ROOT, "modules")
for path in (ROOT, MODULES):
    if path not in sys.path:
        sys.path.insert(0, path)

from path_planning import (
    SLOT_TOLERANCE, arbitrate, drop_arrived, encode_move,
)
from state import Pose, RobotState


def _shaper(turn_deadband=0.18, max_distance=0.0, turn_gain=1.0,
            heading_tolerance=0.20, near_radius=0.15, drive_gain=1.0,
            first_drive_gain=0.5):
    """Stand-in for the server: _shape_move only reads these knobs."""
    from server import MqttCentralServer
    fake = types.SimpleNamespace(turn_deadband=turn_deadband,
                                 max_distance=max_distance,
                                 turn_gain=turn_gain,
                                 heading_tolerance=heading_tolerance,
                                 near_radius=near_radius,
                                 drive_gain=drive_gain,
                                 first_drive_gain=first_drive_gain)
    return lambda turn, distance, **kwargs: MqttCentralServer._shape_move(
        fake, turn, distance, **kwargs)


def _interval_for(command_interval=3.5, near_radius=0.15, near_delay_factor=2.0):
    """Stand-in for the server: _command_interval_for only reads these knobs."""
    from server import MqttCentralServer
    fake = types.SimpleNamespace(command_interval=command_interval,
                                 near_radius=near_radius,
                                 near_delay_factor=near_delay_factor)
    return lambda distance: MqttCentralServer._command_interval_for(fake, distance)


def _command_turn(robot_id, turn, physical_ids=(1, 2), sign=1.0, bias=0.0):
    """Stand-in for the server: _command_turn reads these knobs + CAMERA_TOPIC."""
    import server as server_mod
    fake = types.SimpleNamespace(physical_robot_ids=set(physical_ids),
                                 physical_turn_sign=sign,
                                 physical_turn_bias=bias,
                                 control_topics=(server_mod.CAMERA_TOPIC,))
    return server_mod.MqttCentralServer._command_turn(fake, robot_id, turn)


# ── encode_move regression ───────────────────────────────────────────────────

def test_encode_move_straight_ahead():
    pose = Pose(x=0.0, y=0.0, theta=0.0, confidence=1.0)
    turn, distance = encode_move(pose, (0.5, 0.0))
    assert abs(turn) < 1e-9
    assert abs(distance - 0.5) < 1e-9


def test_encode_move_target_to_the_left_is_positive_turn():
    # Server convention: positive turn = counterclockwise (left).
    pose = Pose(x=0.0, y=0.0, theta=0.0, confidence=1.0)
    turn, _ = encode_move(pose, (0.0, 0.5))
    assert turn > 0


# ── drop_arrived ─────────────────────────────────────────────────────────────

def test_drop_arrived_removes_robot_on_its_slot():
    poses = {
        1: Pose(x=0.5, y=0.5, theta=0.0, confidence=1.0),   # on its slot
        2: Pose(x=0.2, y=0.5, theta=0.0, confidence=1.0),   # still travelling
    }
    paths = {1: [(0.5, 0.5)], 2: [(1.0, 0.5)]}
    pending = drop_arrived(poses, paths)
    assert 1 not in pending
    assert pending[2] == [(1.0, 0.5)]


def test_drop_arrived_keeps_robot_just_outside_tolerance():
    poses = {1: Pose(x=0.5, y=0.5, theta=0.0, confidence=1.0)}
    paths = {1: [(0.5 + SLOT_TOLERANCE * 2, 0.5)]}
    assert 1 in drop_arrived(poses, paths)


def test_parked_robot_no_longer_defers_a_mover():
    # Robot 1 is parked on its slot, which lies on robot 2's straight path.
    # Previously robot 1 stayed in the arbiter's path set with ~0 remaining
    # distance, so robot 2 (more remaining) lost every cycle and waited forever.
    parked = RobotState(1, Pose(x=0.5, y=0.5, theta=0.0, confidence=1.0))
    mover = RobotState(2, Pose(x=0.2, y=0.5, theta=0.0, confidence=1.0))
    robots = [parked, mover]
    paths = {1: [(0.5, 0.5)], 2: [(1.0, 0.5)]}

    poses = {robot.robot_id: robot.pose for robot in robots}
    approved = arbitrate(robots, drop_arrived(poses, paths))
    assert 2 in approved


def test_two_movers_on_collision_course_still_defer_one():
    # drop_arrived must not weaken arbitration between robots that both move.
    a = RobotState(1, Pose(x=0.2, y=0.5, theta=0.0, confidence=1.0))
    b = RobotState(2, Pose(x=0.8, y=0.5, theta=0.0, confidence=1.0))
    robots = [a, b]
    paths = {1: [(0.8, 0.5)], 2: [(0.2, 0.5)]}   # head-on swap

    poses = {robot.robot_id: robot.pose for robot in robots}
    approved = arbitrate(robots, drop_arrived(poses, paths))
    assert len(approved) == 1


# ── staged turn-then-drive shaping ───────────────────────────────────────────

def test_shape_move_large_heading_error_turns_in_place_without_driving():
    # Heading phase: outside the accepted range the robot turns and holds
    # position (distance 0) so it never arcs toward the target.
    shape = _shaper(heading_tolerance=0.20)
    turn, distance = shape(0.9, 0.5)
    assert turn != 0.0
    assert distance == 0.0


def test_shape_move_within_tolerance_drives_straight_without_turning():
    # Drive phase: once the heading error is inside the accepted range the
    # robot drives straight with no turn.
    shape = _shaper(heading_tolerance=0.20)
    turn, distance = shape(0.1, 0.5)
    assert turn == 0.0
    assert distance == 0.5


def test_shape_move_caps_distance_when_configured():
    shape = _shaper(max_distance=0.2)
    turn, distance = shape(0.0, 0.5)
    assert distance == 0.2


def test_shape_move_damps_heading_turn_by_gain():
    # In the heading phase the commanded turn is scaled by turn_gain, and the
    # robot does not advance.
    shape = _shaper(turn_gain=0.8, heading_tolerance=0.20)
    turn, distance = shape(1.0, 0.5)
    assert abs(turn - 0.8) < 1e-9
    assert distance == 0.0


def test_shape_move_floors_small_damped_turn_to_deadband():
    # A heading error just past tolerance whose damped turn would fall below
    # the deadband is floored so the servos still move (no stall). Uses a far
    # distance so proximity == 1 and the floor applies.
    shape = _shaper(turn_deadband=0.18, turn_gain=0.5, heading_tolerance=0.20,
                    near_radius=0.15)
    turn, distance = shape(0.24, 0.5)   # 0.24 * 0.5 = 0.12 < 0.18 → floored
    assert abs(turn - 0.18) < 1e-9
    assert distance == 0.0


# ── close-in scaling (anti-overshoot) ─────────────────────────────────────────

def test_shape_move_drive_step_is_fraction_of_remaining():
    # drive_gain drives only part of the remaining distance, so each move
    # shrinks as the robot approaches — no overshoot past the slot.
    shape = _shaper(drive_gain=0.5)
    turn, distance = shape(0.0, 0.4)
    assert turn == 0.0
    assert abs(distance - 0.2) < 1e-9


def test_shape_move_shrinks_turn_when_close_to_slot():
    # The same heading error commands a smaller turn near the slot than far,
    # so it stops hunting the angle over the final centimetres.
    far = _shaper(near_radius=0.2, turn_gain=1.0)(0.9, 0.5)     # proximity 1.0
    near = _shaper(near_radius=0.2, turn_gain=1.0)(0.9, 0.1)    # proximity 0.5
    assert abs(far[0] - 0.9) < 1e-9
    assert abs(near[0] - 0.45) < 1e-9
    assert abs(near[0]) < abs(far[0])


def test_command_interval_grows_as_robot_nears_slot():
    interval = _interval_for(command_interval=3.0, near_radius=0.2, near_delay_factor=2.0)
    assert abs(interval(0.5) - 3.0) < 1e-9   # far: base interval
    assert abs(interval(0.1) - 4.5) < 1e-9   # halfway in: 3.0 * (1 + 1*0.5)
    assert abs(interval(0.0) - 6.0) < 1e-9   # on slot: base * factor


# ── tempered first drive (anti-overshoot at journey start) ───────────────────

def test_shape_move_first_drive_uses_tempered_gain():
    # The first drive of a journey covers only first_drive_gain of the
    # remaining distance, so a long opening shot cannot overshoot the slot.
    shape = _shaper(drive_gain=0.7, first_drive_gain=0.5)
    _, first = shape(0.0, 0.4, first_drive=True)
    _, later = shape(0.0, 0.4, first_drive=False)
    assert abs(first - 0.2) < 1e-9
    assert abs(later - 0.28) < 1e-9


def _make_cycle_server(tmp_path):
    from patterns import PatternManager
    from server import MqttCentralServer

    server = MqttCentralServer(
        "localhost", 1883,
        patterns=PatternManager(kind="line", center=(0.5, 0.5), param=0.2),
        log_path=str(tmp_path / "cycle.jsonl"),
        enable_cli=False,
        command_interval=0.0,     # every cycle may command
        heading_tolerance=0.20,
        drive_gain=0.7,
        physical_turn_bias=0.0,
    )
    published = []
    server._publish = lambda robot_id, command: published.append(command)
    return server, published


def test_first_drive_of_each_journey_is_tempered(tmp_path):
    import time as _time
    server, published = _make_cycle_server(tmp_path)

    # One robot facing its slot (single line slot = pattern centre), 0.4 m out.
    server.store.update(1, Pose(x=0.1, y=0.5, theta=0.0, confidence=1.0))
    server._run_cycle(server.store.all_active(), ["test"], _time.time())
    server._run_cycle(server.store.all_active(), ["test"], _time.time())
    assert abs(published[0]["distance"] - 0.4 * 0.5) < 1e-9   # tempered start
    assert abs(published[1]["distance"] - 0.4 * 0.7) < 1e-9   # normal follow-up

    # Arriving on the slot ends the journey ...
    server.store.update(1, Pose(x=0.5, y=0.5, theta=0.0, confidence=1.0))
    server._run_cycle(server.store.all_active(), ["test"], _time.time())

    # ... so the next journey starts tempered again.
    server.store.update(1, Pose(x=0.1, y=0.5, theta=0.0, confidence=1.0))
    server._run_cycle(server.store.all_active(), ["test"], _time.time())
    assert abs(published[-1]["distance"] - 0.4 * 0.5) < 1e-9


def test_pattern_change_restarts_tempered_drive(tmp_path):
    import time as _time
    server, published = _make_cycle_server(tmp_path)

    server.store.update(1, Pose(x=0.1, y=0.5, theta=0.0, confidence=1.0))
    server._run_cycle(server.store.all_active(), ["test"], _time.time())
    server._run_cycle(server.store.all_active(), ["test"], _time.time())
    assert abs(published[-1]["distance"] - 0.4 * 0.7) < 1e-9  # mid-journey

    server.patterns.set(center=(0.7, 0.5))                    # operator replans
    server._run_cycle(server.store.all_active(), ["test"], _time.time())
    assert abs(published[-1]["distance"] - 0.6 * 0.5) < 1e-9  # tempered again


# ── physical-robot turn bias ──────────────────────────────────────────────────

def test_command_turn_adds_bias_only_for_physical_robots():
    # Physical robot 1 gets the left bias; a sim-only id 5 does not.
    assert abs(_command_turn(1, 0.0, physical_ids=(1, 2), bias=0.05) - 0.05) < 1e-9
    assert _command_turn(5, 0.0, physical_ids=(1, 2), bias=0.05) == 0.0


def test_command_turn_bias_survives_negative_turn_sign():
    # Bias is applied in the server frame before the firmware sign, so a -1
    # sign flips the whole command (bias included) consistently.
    assert abs(_command_turn(1, 0.10, physical_ids=(1,), sign=-1.0, bias=0.05)
               - (-(0.10 + 0.05))) < 1e-9

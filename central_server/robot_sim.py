"""Simulated robot fleet — a no-hardware stand-in for the ESP32 robots.

Subscribes to ``swarm/robots/{id}/commands``, applies each ``move`` to an
internal pose, and republishes every pose on ``swarm/camera/frames`` so the
central server closes the control loop exactly as it would with the real
overhead camera + robots. Use this to drive a full end-to-end test on one PC
with zero hardware, zero Unity, and zero camera.

The pose update is the exact inverse of ``path_planning.encode_move`` (the
server computes ``turn = atan2(dy, dx) - theta`` and ``distance = hypot``), so::

    new_theta = theta + turn
    x += distance * cos(new_theta)
    y += distance * sin(new_theta)

makes each robot land precisely on its assigned slot.

Examples
--------
Three robots, animated motion (default), broker on localhost::

    python robot_sim.py --robots "1:0.1,0.1 2:0.8,0.2 3:0.4,0.9"

Teleport straight to each commanded waypoint instead of animating::

    python robot_sim.py --instant

See ``docs/tests/06_staged_integration_windows.md`` (Stage 3).
"""
from __future__ import annotations

import argparse
import json
import math
import threading
import time

import paho.mqtt.client as mqtt

CAMERA_TOPIC = "swarm/camera/frames"
COMMAND_TOPIC_FILTER = "swarm/robots/+/commands"
CONFIDENCE = 0.95  # constant; the real camera derives this from marker geometry


def _wrap(angle: float) -> float:
    """Wrap an angle to (-pi, pi]."""
    return math.atan2(math.sin(angle), math.cos(angle))


class SimRobot:
    """One simulated robot: a pose plus an in-progress turn-then-drive plan."""

    def __init__(self, robot_id: int, x: float, y: float, theta: float = 0.0) -> None:
        self.robot_id = robot_id
        self.x = x
        self.y = y
        self.theta = theta
        # Remaining motion of the current command (consumed over several ticks).
        self.remaining_turn = 0.0
        self.remaining_distance = 0.0
        self.last_sequence = -1

    def set_move(self, turn: float, distance: float) -> None:
        """Start a new turn-then-drive plan, replacing any in-progress one.

        Replacing mid-move mirrors a real robot restarting on each fresh command
        (the open-loop re-issue behaviour the server exhibits at ~1 Hz).
        """
        self.remaining_turn = turn
        self.remaining_distance = distance

    def halt(self) -> None:
        self.remaining_turn = 0.0
        self.remaining_distance = 0.0

    def apply_instant(self, turn: float, distance: float) -> None:
        self.theta = _wrap(self.theta + turn)
        self.x += distance * math.cos(self.theta)
        self.y += distance * math.sin(self.theta)

    def step(self, dt: float, turn_rate: float, speed: float) -> None:
        """Advance the plan by ``dt`` seconds: turn fully, then drive."""
        if abs(self.remaining_turn) > 1e-9:
            step = math.copysign(min(abs(self.remaining_turn), turn_rate * dt),
                                 self.remaining_turn)
            self.theta = _wrap(self.theta + step)
            self.remaining_turn -= step
            return  # finish the turn before translating (turn-then-drive)
        if self.remaining_distance > 1e-9:
            step = min(self.remaining_distance, speed * dt)
            self.x += step * math.cos(self.theta)
            self.y += step * math.sin(self.theta)
            self.remaining_distance -= step

    def snapshot(self) -> dict:
        return {
            "robot_id": self.robot_id,
            "x": round(self.x, 4),
            "y": round(self.y, 4),
            "theta": round(self.theta, 4),
            "confidence": CONFIDENCE,
        }


class Fleet:
    """Thread-safe collection of simulated robots."""

    def __init__(self, robots: dict[int, SimRobot], instant: bool,
                 turn_rate: float, speed: float) -> None:
        self._robots = robots
        self._instant = instant
        self._turn_rate = turn_rate
        self._speed = speed
        self._lock = threading.Lock()

    def apply_command(self, command: dict) -> None:
        """Handle one move/halt command (called on paho's network thread)."""
        robot_id = command.get("robot_id")
        kind = command.get("command")
        sequence = command.get("sequence")
        with self._lock:
            robot = self._robots.get(robot_id)
            if robot is None:
                print(f"robot {robot_id} <- {kind}: unknown robot, ignored")
                return
            # Drop stale / out-of-order commands, exactly like the firmware.
            if sequence is not None and sequence <= robot.last_sequence:
                return
            if sequence is not None:
                robot.last_sequence = sequence

            if kind == "move":
                turn = float(command.get("turn", 0.0))
                distance = float(command.get("distance", 0.0))
                if self._instant:
                    robot.apply_instant(turn, distance)
                else:
                    robot.set_move(turn, distance)
                print(f"robot {robot_id} <- move turn={turn:+.3f} "
                      f"distance={distance:.3f} seq={sequence}")
            elif kind in ("halt", "stop"):  # accept both keywords
                robot.halt()
                print(f"robot {robot_id} <- {kind} (seq={sequence})")
            else:
                print(f"robot {robot_id} <- unknown command {kind!r}, ignored")

    def step(self, dt: float) -> None:
        with self._lock:
            for robot in self._robots.values():
                if not self._instant:
                    robot.step(dt, self._turn_rate, self._speed)

    def snapshot(self) -> list[dict]:
        with self._lock:
            return [robot.snapshot() for robot in self._robots.values()]


def _create_client() -> mqtt.Client:
    if hasattr(mqtt, "CallbackAPIVersion"):
        return mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    return mqtt.Client()


def parse_robots(spec: str) -> dict[int, SimRobot]:
    """Parse ``"1:0.1,0.1 2:0.8,0.2,1.57"`` into a dict of SimRobot."""
    robots: dict[int, SimRobot] = {}
    for entry in spec.split():
        try:
            id_part, pose_part = entry.split(":")
            coords = [float(v) for v in pose_part.split(",")]
        except ValueError as error:
            raise SystemExit(f"bad --robots entry {entry!r}: {error}")
        if len(coords) < 2:
            raise SystemExit(f"bad --robots entry {entry!r}: need at least x,y")
        robot_id = int(id_part)
        theta = coords[2] if len(coords) > 2 else 0.0
        robots[robot_id] = SimRobot(robot_id, coords[0], coords[1], theta)
    if not robots:
        raise SystemExit("no robots parsed from --robots")
    return robots


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Simulated robot fleet (ESP32 stand-in): consume move/halt "
                    "commands and report poses back to the server.")
    parser.add_argument("--host", default="localhost", help="MQTT broker host")
    parser.add_argument("--port", default=1883, type=int, help="MQTT broker port")
    parser.add_argument(
        "--robots", default="1:0.1,0.1 2:0.8,0.2 3:0.4,0.9",
        help='space-separated "id:x,y[,theta]" start poses (metres, radians)')
    parser.add_argument("--speed", default=0.25, type=float,
                        help="drive speed in m/s for animated motion")
    parser.add_argument("--turn-rate", default=2.5, type=float,
                        help="turn rate in rad/s for animated motion")
    parser.add_argument("--rate", default=10.0, type=float,
                        help="pose publish + physics rate in Hz")
    parser.add_argument("--instant", action="store_true",
                        help="teleport to each commanded waypoint instead of animating")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    fleet = Fleet(parse_robots(args.robots), args.instant,
                  args.turn_rate, args.speed)

    client = _create_client()

    def on_connect(client, userdata, flags, reason_code=None, properties=None):
        print(f"Connected; subscribing to {COMMAND_TOPIC_FILTER}")
        client.subscribe(COMMAND_TOPIC_FILTER)

    def on_message(client, userdata, message):
        try:
            command = json.loads(message.payload.decode("utf-8"))
        except json.JSONDecodeError as error:
            print(f"bad command ignored: {error}")
            return
        fleet.apply_command(command)

    client.on_connect = on_connect
    client.on_message = on_message

    print(f"Connecting to MQTT broker at {args.host}:{args.port}")
    client.connect(args.host, args.port)
    client.loop_start()  # network I/O + on_message on paho's thread

    dt = 1.0 / args.rate
    frame_id = 0
    print(f"Publishing {len(fleet.snapshot())} robot poses on {CAMERA_TOPIC} "
          f"at {args.rate:.0f} Hz. Ctrl-C to stop.")
    try:
        while True:
            fleet.step(dt)
            frame_id += 1
            payload = {
                "timestamp": time.time(),
                "frame_id": frame_id,
                "robots": fleet.snapshot(),
            }
            client.publish(CAMERA_TOPIC, json.dumps(payload))
            time.sleep(dt)
    except KeyboardInterrupt:
        print("\nStopping.")
    finally:
        client.loop_stop()
        client.disconnect()


if __name__ == "__main__":
    main()

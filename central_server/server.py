import argparse
import asyncio
import json
import math
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'modules'))

import paho.mqtt.client as mqtt

from assignment import assign_hungarian
from camera_control import CameraProcess
from event_logger import EventLogger
from operator_cli import OperatorCli
from path_planning import (
    arbitrate, drop_arrived, encode_move, plan_straight_paths,
)
from patterns import PatternManager
from state import StateStore, handle_camera_frame
from trigger_evaluator import TriggerEvaluator


CAMERA_TOPIC = "swarm/camera/frames"
# Unity publishes simulated poses on a separate topic by design: the real overhead
# camera reports on CAMERA_TOPIC, simulated (Unity) robots here. The server ingests
# both while keeping the source topic available for normalization/logging.
SIMULATED_TOPIC = "swarm/simulated/frames"
FRAME_TOPICS = (CAMERA_TOPIC, SIMULATED_TOPIC)
ROBOT_COMMAND_TOPIC = "swarm/robots/{robot_id}/commands"
_HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CALIBRATION = "camera/calibration/arena_calibration.json"
DEFAULT_SIM_UNITY_BOUNDS = (-40.0, 40.0, -40.0, 40.0)  # min x, max x, min z, max z
CAMERA_HEADING_OFFSET = math.pi
POSE_SOURCE_TOPICS = {
    "camera": (CAMERA_TOPIC,),
    "sim": (SIMULATED_TOPIC,),
    "both": FRAME_TOPICS,
}


def _parse_robot_ids(value):
    if value is None:
        return set()
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return set()
        parts = text.replace(",", " ").split()
    else:
        parts = value
    return {int(part) for part in parts}


class MqttCentralServer:
    def __init__(self, broker_host, broker_port, patterns=None,
                 log_path="logs/central_server.jsonl", enable_cli=True,
                 calibration_path=DEFAULT_CALIBRATION,
                 sim_unity_bounds=DEFAULT_SIM_UNITY_BOUNDS,
                 pose_source="camera",
                 physical_robot_ids=(1, 2),
                 physical_turn_sign=1.0,
                 physical_turn_bias=0.05,
                 command_interval=4.0,
                 max_distance=0.0,
                 turn_deadband=0.18,
                 turn_gain=0.8,
                 heading_tolerance=0.20,
                 near_radius=0.15,
                 drive_gain=0.7,
                 first_drive_gain=0.5,
                 near_delay_factor=1.5):
        self.broker_host = broker_host
        self.broker_port = broker_port
        # Resolve relative paths against this file's dir (not cwd) and make it
        # absolute so the camera subprocess (different cwd) finds it too.
        if not os.path.isabs(calibration_path):
            calibration_path = os.path.join(_HERE, calibration_path)
        self.calibration_path = os.path.abspath(calibration_path)
        self.sim_unity_bounds = tuple(sim_unity_bounds)
        if pose_source not in POSE_SOURCE_TOPICS:
            raise ValueError(f"unknown pose source {pose_source!r}; choose from {tuple(POSE_SOURCE_TOPICS)}")
        self.pose_source = pose_source
        self.control_topics = POSE_SOURCE_TOPICS[pose_source]
        self.frame_topics = FRAME_TOPICS
        self.physical_robot_ids = _parse_robot_ids(physical_robot_ids)
        self.physical_turn_sign = 1.0 if float(physical_turn_sign) >= 0.0 else -1.0
        self.physical_turn_bias = float(physical_turn_bias)
        self.command_interval = max(0.0, float(command_interval))
        self.max_distance = max(0.0, float(max_distance))
        self.turn_deadband = max(0.0, float(turn_deadband))
        self.turn_gain = max(0.0, float(turn_gain))
        self.heading_tolerance = max(0.0, float(heading_tolerance))
        self.near_radius = max(0.0, float(near_radius))
        self.drive_gain = min(1.0, max(0.0, float(drive_gain)))
        self.first_drive_gain = min(1.0, max(0.0, float(first_drive_gain)))
        self.near_delay_factor = max(1.0, float(near_delay_factor))

        self.store = StateStore()
        self.display_store = StateStore()
        self.patterns = patterns or PatternManager()
        self.triggers = TriggerEvaluator()
        self.logger = EventLogger(log_path)
        self.sequences = {}
        self.last_assignments = {}
        self._last_command_time = {}
        self._reserved_sim_id_warnings = set()
        # Robots that already got a drive command this journey; cleared per
        # robot on arrival and for everyone on a pattern change, so the first
        # (longest) drive of each journey can be tempered against overshoot.
        self._started_driving = set()
        self._journey_pattern_version = None

        # The operator console launches/stops the camera publisher through this.
        self.camera = CameraProcess()
        # Robots the operator expects to see (for the health check); None = unset.
        self.expected_robots = None

        # Throttled "camera frames arriving" confirmation (stdout).
        self._frames_seen = 0
        self._frame_log_count = 0
        self._frame_log_time = None

        # Latest camera/cycle telemetry for the operator console (read-only).
        self.last_frame_wall = None     # time.time() of the most recent frame
        self.last_fps = 0.0             # inbound rate from the 1 Hz window
        self.last_robot_count = 0       # robots in the most recent frame
        self.last_commanded = []        # robot_ids issued a move last cycle
        self.last_deferred = []         # robot_ids held by the collision arbiter
        self.last_reasons = []          # trigger reasons of the last cycle
        self._last_cycle_log_time = 0.0
        self._last_cycle_log_signature = None
        self._suppressed_cycles = 0

        self.publishing = True
        self.stopping = False
        self.enable_cli = enable_cli

        self.loop = None
        self._frame_queue = None
        self._cycle_lock = None
        self._shutdown_event = None

        self.client = self._create_client()
        self.client.on_connect = self.on_connect
        self.client.on_message = self.on_message

    # ── lifecycle ─────────────────────────────────────────────────────────────

    async def run(self):
        self.loop = asyncio.get_running_loop()
        self._frame_queue = asyncio.Queue()
        self._cycle_lock = asyncio.Lock()
        self._shutdown_event = asyncio.Event()

        print(f"Connecting to MQTT broker at {self.broker_host}:{self.broker_port}")
        self.client.connect(self.broker_host, self.broker_port)
        self.client.loop_start()  # paho network I/O on its own thread

        tasks = [
            asyncio.create_task(self._consume_frames()),
            asyncio.create_task(self._fallback_loop()),
        ]
        if self.enable_cli:
            tasks.append(asyncio.create_task(OperatorCli(self).run()))

        await self._shutdown_event.wait()

        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

        if self.camera.is_running():
            print("Stopping camera publisher...")
            self.camera.stop()
        self.client.loop_stop()
        self.client.disconnect()
        self.logger.close()
        print("Server stopped.")

    def request_shutdown(self):
        """Safe to call from any thread (CLI executor, signal handler)."""
        self.stopping = True
        if self.loop is not None:
            self.loop.call_soon_threadsafe(self._shutdown_event.set)

    # ── MQTT callbacks (run on paho's network thread) ──────────────────────────

    def on_connect(self, client, userdata, flags, reason_code=None, properties=None):
        print(
            f"Connected to broker, subscribing to {', '.join(self.frame_topics)} "
            f"(control from {', '.join(self.control_topics)})"
        )
        for topic in self.frame_topics:
            client.subscribe(topic)

    def on_message(self, client, userdata, message):
        if message.topic not in self.frame_topics:
            return
        try:
            frame = json.loads(message.payload.decode("utf-8"))
        except json.JSONDecodeError as error:
            print(f"Invalid frame on {message.topic} ignored: {error}")
            return
        frame = self._normalise_frame(frame, message.topic)
        frame = self._drop_reserved_sim_ids(frame, message.topic)
        if self.loop is not None:
            # Hand the frame to the asyncio loop; on_message must not block.
            self.loop.call_soon_threadsafe(
                self._frame_queue.put_nowait, (message.topic, frame))

    def _normalise_frame(self, frame, topic):
        """Return a server-frame dict, converting legacy Unity frames if needed."""
        if topic == CAMERA_TOPIC and isinstance(frame, dict):
            return self._wrap_frame_theta(
                frame, source=frame.get("source", "camera"),
                heading_offset=CAMERA_HEADING_OFFSET)

        if topic != SIMULATED_TOPIC or not isinstance(frame, dict):
            return frame

        # Current Unity publishes directly in arena metres/radians. Older Unity
        # builds sent raw world x/z and degrees; keep that path working so the
        # separated topic can be used before every editor has been recompiled.
        if frame.get("coordinate_frame") == "arena_metres":
            return self._wrap_frame_theta(frame, source="unity")

        arena_w, arena_h = self._arena_size_metres()
        min_x, max_x, min_z, max_z = self.sim_unity_bounds
        width = max(max_x - min_x, 1e-6)
        depth = max(max_z - min_z, 1e-6)
        scale_x = arena_w / width
        scale_y = arena_h / depth

        robots_out = []
        for robot in frame.get("robots", []):
            try:
                robot_id = int(robot["robot_id"])
                unity_x = float(robot["x"])
                unity_z = float(robot["y"])
                theta = float(robot["theta"])
            except (KeyError, TypeError, ValueError):
                continue

            theta_units = frame.get("theta_units") or robot.get("theta_units")
            if theta_units != "radians" or abs(theta) > 2 * math.pi:
                theta = math.radians(theta)

            # Unity local +Z is the robot forward axis. Convert its yaw to the
            # server convention: radians, CCW-positive, 0 along arena +x.
            forward_x = math.sin(theta) * scale_x
            forward_y = math.cos(theta) * scale_y
            heading = math.atan2(forward_y, forward_x)

            robots_out.append({
                "robot_id": robot_id,
                "x": (unity_x - min_x) * scale_x,
                "y": (unity_z - min_z) * scale_y,
                "theta": self._wrap_angle(heading),
                "confidence": robot.get("confidence", 0.95),
                "source": "unity",
            })

        frame_id = frame.get("frame_id", frame.get("message_id", 0))
        return {
            "timestamp": frame.get("timestamp", time.time()),
            "frame_id": frame_id,
            "source": "unity",
            "coordinate_frame": "arena_metres",
            "theta_units": "radians",
            "robots": robots_out,
        }

    @staticmethod
    def _wrap_angle(angle):
        return math.atan2(math.sin(angle), math.cos(angle))

    def _wrap_frame_theta(self, frame, source, heading_offset=0.0):
        robots_out = []
        for robot in frame.get("robots", []):
            if not isinstance(robot, dict):
                continue
            normalised = dict(robot)
            try:
                theta = float(normalised["theta"])
            except (KeyError, TypeError, ValueError):
                continue
            normalised["theta"] = self._wrap_angle(theta + heading_offset)
            normalised.setdefault("source", source)
            robots_out.append(normalised)
        out = dict(frame)
        out["robots"] = robots_out
        out.setdefault("source", source)
        out.setdefault("theta_units", "radians")
        return out

    def _drop_reserved_sim_ids(self, frame, topic):
        if (
            topic != SIMULATED_TOPIC
            or CAMERA_TOPIC not in self.control_topics
            or not self.physical_robot_ids
            or not isinstance(frame, dict)
        ):
            return frame

        robots = frame.get("robots")
        if not isinstance(robots, list):
            return frame

        kept = []
        dropped = []
        for robot in robots:
            try:
                robot_id = int(robot["robot_id"])
            except (KeyError, TypeError, ValueError):
                kept.append(robot)
                continue
            if robot_id in self.physical_robot_ids:
                dropped.append(robot_id)
            else:
                kept.append(robot)

        if not dropped:
            return frame

        new_warnings = sorted(set(dropped) - self._reserved_sim_id_warnings)
        if new_warnings:
            self._reserved_sim_id_warnings.update(new_warnings)
            print(
                "Ignoring simulated poses for physical robot ids "
                f"{new_warnings}; camera poses stay authoritative"
            )

        filtered = dict(frame)
        filtered["robots"] = kept
        return filtered

    def _arena_size_metres(self):
        try:
            with open(self.calibration_path) as f:
                data = json.load(f)
            arena_size = data.get("arena_size")
            if isinstance(arena_size, list) and len(arena_size) >= 2:
                return float(arena_size[0]), float(arena_size[1])
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            pass
        return 1.0, 0.8

    # ── async workers ──────────────────────────────────────────────────────────

    async def _consume_frames(self):
        while not self.stopping:
            topic, frame = await self._frame_queue.get()
            await self._handle_frame(frame, topic)

    async def _fallback_loop(self):
        # Drives the 1 Hz fallback trigger and drift correction even if the
        # camera stream pauses between frames.
        while not self.stopping:
            await asyncio.sleep(self.triggers.fallback_interval)
            await self._maybe_run_cycle()

    async def _handle_frame(self, frame, topic=CAMERA_TOPIC):
        is_control_topic = topic in self.control_topics
        if isinstance(frame, dict) and is_control_topic:
            self._log_frame_receipt(frame, topic)
        async with self._cycle_lock:
            try:
                target_store = self.store if is_control_topic else self.display_store
                handle_camera_frame(target_store, frame)
            except (KeyError, TypeError) as error:
                print(f"Invalid camera frame ignored: {error}")
                self.logger.log_error(f"bad frame: {error}")
                return
        if not is_control_topic:
            return
        await self._maybe_run_cycle()

    def _log_frame_receipt(self, frame, topic):
        """Print a throttled (~1 Hz) confirmation that camera frames are arriving.

        The first frame logs immediately so the operator sees the camera connect
        in real time; after that it summarises once per second with the measured
        inbound rate, so a 30 fps stream doesn't flood the console.
        """
        self._frames_seen += 1
        robots = frame.get("robots", [])
        n_robots = len(robots)
        ids = [robot.get("robot_id") for robot in robots if isinstance(robot, dict)]
        # Per-frame telemetry the operator console reads.
        self.last_frame_wall = time.time()
        self.last_robot_count = n_robots
        now = time.monotonic()
        if self._frame_log_time is None:
            print(f"frames on {topic}: frame {self._frames_seen}, robots={ids}")
            self._frame_log_time = now
            self._frame_log_count = self._frames_seen
            return
        elapsed = now - self._frame_log_time
        if elapsed >= 2.0:
            fps = (self._frames_seen - self._frame_log_count) / elapsed
            self.last_fps = fps
            print(f"frames on {topic}: {fps:.1f} fps in, robots={ids}")
            self._frame_log_time = now
            self._frame_log_count = self._frames_seen

    async def _maybe_run_cycle(self):
        async with self._cycle_lock:
            now = time.time()
            active = self.store.all_active()
            reasons = self.triggers.evaluate(active, self.patterns.version, now)
            if not reasons:
                return
            self._run_cycle(active, reasons, now)
            self.triggers.mark_cycle(active, self.patterns.version, now)

    # ── planning cycle ─────────────────────────────────────────────────────────

    def _run_cycle(self, active, reasons, now):
        self.last_reasons = reasons
        if not active:
            self.last_assignments = {}
            self.last_commanded = []
            self.last_deferred = []
            self.logger.log_cycle(now=now, reasons=reasons, robots=active,
                                  assignments={}, commanded=[], deferred=[])
            return

        slots = self.patterns.slots(len(active))
        assignments = assign_hungarian(active, slots)
        paths = plan_straight_paths(active, slots, assignments)
        poses = {robot.robot_id: robot.pose for robot in active}
        # Arrived robots are excluded before arbitration: a robot parked on
        # its slot has ~zero remaining distance, so it would win every
        # predicted conflict and defer a moving robot forever.
        pending = drop_arrived(poses, paths)
        approved = arbitrate(active, pending)
        deferred = [rid for rid in pending if rid not in approved]

        self.last_assignments = assignments

        # Journey bookkeeping: a pattern change starts everyone afresh, and a
        # robot that arrived (dropped from pending) starts afresh next time.
        if self.patterns.version != self._journey_pattern_version:
            self._journey_pattern_version = self.patterns.version
            self._started_driving.clear()
        self._started_driving.intersection_update(pending.keys())

        commanded = []
        if self.publishing:
            for robot_id, waypoints in approved.items():
                pose = poses[robot_id]
                turn, distance = encode_move(pose, waypoints[0])
                if not self._command_due(robot_id, now, distance):
                    continue
                turn, distance = self._shape_move(
                    turn, distance,
                    first_drive=robot_id not in self._started_driving)
                self._publish_move(robot_id, turn, distance)
                self._last_command_time[robot_id] = now
                commanded.append(robot_id)
                if distance > 0.0:
                    self._started_driving.add(robot_id)

        self.last_commanded = commanded
        self.last_deferred = deferred
        self._log_cycle_summary(
            now=now,
            reasons=reasons,
            robots=active,
            assignments=assignments,
            commanded=commanded,
            deferred=deferred,
        )

    def _log_cycle_summary(self, *, now, reasons, robots, assignments, commanded, deferred):
        active_ids = tuple(sorted(robot.robot_id for robot in robots))
        signature = (
            tuple(reasons),
            active_ids,
            tuple(sorted(commanded)),
            tuple(sorted(deferred)),
            self.publishing,
            self.patterns.version,
        )
        should_log = (
            signature != self._last_cycle_log_signature
            or now - self._last_cycle_log_time >= 5.0
        )
        if not should_log:
            self._suppressed_cycles += 1
            return

        suffix = ""
        if self._suppressed_cycles:
            suffix = f" (+{self._suppressed_cycles} quiet cycles)"
        print(
            f"Cycle [{', '.join(reasons)}]: {len(robots)} active, "
            f"commanded {commanded}, deferred {deferred}{suffix}"
        )
        self.logger.log_cycle(now=now, reasons=reasons, robots=robots,
                              assignments=assignments, commanded=commanded,
                              deferred=deferred)
        self._last_cycle_log_time = now
        self._last_cycle_log_signature = signature
        self._suppressed_cycles = 0

    # ── publishing ─────────────────────────────────────────────────────────────

    def _publish_move(self, robot_id, turn, distance):
        command = {
            "timestamp": time.time(),
            "robot_id": robot_id,
            "command": "move",
            "turn": self._command_turn(robot_id, turn),
            "distance": distance,
            "sequence": self._next_sequence(robot_id),
        }
        self._publish(robot_id, command)

    def _command_turn(self, robot_id, turn):
        if robot_id in self.physical_robot_ids and CAMERA_TOPIC in self.control_topics:
            # Physical robots drift a touch right of their slot; add a small
            # left (CCW-positive) bias to land them on centre. Applied in the
            # server frame before the firmware turn-sign so it survives -1 signs.
            return (turn + self.physical_turn_bias) * self.physical_turn_sign
        return turn

    def _command_due(self, robot_id, now, distance):
        interval = self._command_interval_for(distance)
        if interval <= 0.0:
            return True
        last = self._last_command_time.get(robot_id)
        return last is None or now - last >= interval

    def _command_interval_for(self, distance):
        """Base interval, stretched as the robot closes on its slot so the
        camera can settle before each small final correction."""
        if self.command_interval <= 0.0 or self.near_radius <= 0.0:
            return self.command_interval
        proximity = min(distance / self.near_radius, 1.0)  # 1 far, →0 on slot
        return self.command_interval * (1.0 + (self.near_delay_factor - 1.0) * (1.0 - proximity))

    def _shape_move(self, turn, distance, first_drive=False):
        """Stage one move into a heading phase then a drive phase (server-side).

        The robot converges by alternating, one command per cycle:

        - Heading phase: while the heading error to the waypoint is outside the
          accepted range (``heading_tolerance``), turn toward it in place and
          hold position (distance 0). The turn is damped by ``turn_gain`` and
          floored at ``turn_deadband`` so it is always large enough for the
          servos to act on.
        - Drive phase: once the heading is inside the accepted range, drive
          straight with no turn.

        The next camera frame re-evaluates from the fresh pose, so motion is a
        sequence of clean turn / drive steps instead of a single arc.

        Close in, corrections shrink so the robot stops overshooting: the drive
        step is a fraction (``drive_gain``) of the remaining distance, and inside
        ``near_radius`` both the turn and that fraction taper toward zero so the
        final centimetres don't trigger the left/right angle hunting.
        """
        proximity = 1.0
        if self.near_radius > 0.0:
            proximity = min(distance / self.near_radius, 1.0)  # 1 far, →0 on slot

        if abs(turn) > self.heading_tolerance:
            commanded = turn * self.turn_gain * proximity
            # Floor to the minimum effective turn only when not close in; near
            # the slot tiny/zero turns are wanted to stop the angle oscillation.
            if proximity >= 1.0 and abs(commanded) < self.turn_deadband:
                commanded = math.copysign(self.turn_deadband, turn)
            return commanded, 0.0

        # The opening drive of a journey covers the whole remaining distance
        # in one shot, so it overshoots hardest; temper it separately.
        gain = self.first_drive_gain if first_drive else self.drive_gain
        step = distance * gain
        if self.max_distance > 0.0:
            step = min(step, self.max_distance)
        return 0.0, step

    def _publish_halt(self, robot_id):
        command = {
            "timestamp": time.time(),
            "robot_id": robot_id,
            "command": "stop",
            "sequence": self._next_sequence(robot_id),
        }
        self._publish(robot_id, command)

    def _publish(self, robot_id, command):
        topic = ROBOT_COMMAND_TOPIC.format(robot_id=robot_id)
        payload = json.dumps(command)
        info = self.client.publish(topic, payload)
        rc = getattr(info, "rc", None)
        mid = getattr(info, "mid", None)
        print(f"publish command -> {topic} rc={rc} mid={mid} payload={payload}")

    def halt_all(self):
        """Broadcast a halt to every currently active robot. Returns the count."""
        active = self.store.all_active()
        for robot in active:
            self._publish_halt(robot.robot_id)
        return len(active)

    def _next_sequence(self, robot_id):
        sequence = self.sequences.get(robot_id, 0) + 1
        self.sequences[robot_id] = sequence
        return sequence

    # ── operator status ────────────────────────────────────────────────────────

    def print_status(self):
        active = self.store.all_active()
        print(f"pattern: {self.patterns.kind} param={self.patterns.param} "
              f"centre={self.patterns.center} | publishing: {self.publishing}")
        if not active:
            print("no active robots")
            return
        print(f"{'robot':<6}{'slot':<6}{'x':<8}{'y':<8}{'theta':<8}")
        for robot in active:
            slot = self.last_assignments.get(robot.robot_id, "-")
            print(f"{robot.robot_id:<6}{str(slot):<6}"
                  f"{robot.pose.x:<8.2f}{robot.pose.y:<8.2f}"
                  f"{robot.pose.theta:<8.2f}")

    @staticmethod
    def _create_client():
        if hasattr(mqtt, "CallbackAPIVersion"):
            return mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        return mqtt.Client()


def parse_args():
    parser = argparse.ArgumentParser(description="MQTT entrypoint for the central server.")
    parser.add_argument("--host", default="localhost", help="MQTT broker host")
    parser.add_argument("--port", default=1883, type=int, help="MQTT broker port")
    parser.add_argument("--pattern", default="line",
                        choices=PatternManager.KINDS, help="initial formation pattern")
    parser.add_argument("--center", nargs=2, type=float, default=(0.5, 0.5),
                        metavar=("X", "Y"), help="pattern centre in metres")
    parser.add_argument("--param", type=float, default=0.2,
                        help="pattern size: spacing (line) / radius (circle) / side (triangle)")
    parser.add_argument("--log-path", default="logs/central_server.jsonl",
                        help="JSON-lines log output path")
    parser.add_argument("--calibration", default=DEFAULT_CALIBRATION,
                        help="arena calibration file the console reports on and the "
                             "camera publisher uses")
    parser.add_argument("--sim-unity-bounds", nargs=4, type=float,
                        default=DEFAULT_SIM_UNITY_BOUNDS,
                        metavar=("MIN_X", "MAX_X", "MIN_Z", "MAX_Z"),
                        help="legacy Unity world bounds mapped onto the calibrated "
                             "arena when frames lack coordinate_frame=arena_metres")
    parser.add_argument("--pose-source", choices=POSE_SOURCE_TOPICS, default="camera",
                        help="which pose topic to ingest: camera, sim, or both")
    parser.add_argument("--physical-robot-ids", default="1,2",
                        help="comma/space separated robot ids reserved for the real camera "
                             "when pose-source includes both camera and sim; empty disables")
    parser.add_argument("--physical-turn-sign", type=float, choices=(-1.0, 1.0), default=1.0,
                        help="turn multiplier for physical robot ids; use -1 only for firmware "
                             "that turns clockwise on a positive turn command")
    parser.add_argument("--physical-turn-bias", type=float, default=0.05,
                        help="constant turn bias in radians added for physical robot ids "
                             "(positive = steer left/CCW to correct a rightward landing drift)")
    parser.add_argument("--command-interval", type=float, default=4.0,
                        help="minimum seconds between move commands per robot; higher "
                             "waits longer for a fresh camera frame before re-adjusting")
    parser.add_argument("--max-distance", type=float, default=0.0,
                        help="cap each commanded distance in metres; 0 disables")
    parser.add_argument("--turn-deadband", type=float, default=0.18,
                        help="turns below this many radians are sent as 0 (camera noise filter)")
    parser.add_argument("--turn-gain", type=float, default=0.8,
                        help="scale factor applied to each commanded turn; <1 steers less "
                             "aggressively, 1 disables damping")
    parser.add_argument("--heading-tolerance", type=float, default=0.20,
                        help="accepted heading error in radians: above it the robot turns "
                             "in place (no drive), within it it drives straight")
    parser.add_argument("--near-radius", type=float, default=0.15,
                        help="distance in metres under which close-in scaling applies "
                             "(smaller turns, longer delay); 0 disables")
    parser.add_argument("--drive-gain", type=float, default=0.7,
                        help="fraction of the remaining distance driven per step; <1 shrinks "
                             "each move as the robot approaches (less overshoot)")
    parser.add_argument("--first-drive-gain", type=float, default=0.5,
                        help="fraction of the remaining distance for the FIRST drive of a "
                             "journey; tempers the long opening shot against overshoot")
    parser.add_argument("--near-delay-factor", type=float, default=1.5,
                        help="command-interval multiplier reached on the slot; scales from "
                             "1x at near-radius up to this on target")
    parser.add_argument("--no-cli", action="store_true",
                        help="run headless, without the operator console")
    return parser.parse_args()


def main():
    # The console prints a few unicode glyphs (▶ ✓ →); make stdout robust on
    # legacy code-page terminals so a print never crashes the server.
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    args = parse_args()
    patterns = PatternManager(kind=args.pattern, center=tuple(args.center), param=args.param)
    server = MqttCentralServer(
        args.host, args.port,
        patterns=patterns,
        log_path=args.log_path,
        enable_cli=not args.no_cli,
        calibration_path=args.calibration,
        sim_unity_bounds=args.sim_unity_bounds,
        pose_source=args.pose_source,
        physical_robot_ids=args.physical_robot_ids,
        physical_turn_sign=args.physical_turn_sign,
        physical_turn_bias=args.physical_turn_bias,
        command_interval=args.command_interval,
        max_distance=args.max_distance,
        turn_deadband=args.turn_deadband,
        turn_gain=args.turn_gain,
        heading_tolerance=args.heading_tolerance,
        near_radius=args.near_radius,
        drive_gain=args.drive_gain,
        first_drive_gain=args.first_drive_gain,
        near_delay_factor=args.near_delay_factor,
    )
    try:
        asyncio.run(server.run())
    except KeyboardInterrupt:
        print("\nInterrupted.")


if __name__ == "__main__":
    main()

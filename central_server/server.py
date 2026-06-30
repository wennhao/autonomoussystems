import argparse
import asyncio
import json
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
    SLOT_TOLERANCE, arbitrate, encode_move, plan_straight_paths,
)
from patterns import PatternManager
from state import StateStore, handle_camera_frame
from trigger_evaluator import TriggerEvaluator


CAMERA_TOPIC = "swarm/camera/frames"
ROBOT_COMMAND_TOPIC = "swarm/robots/{robot_id}/commands"
_HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CALIBRATION = "camera/arena_calibration.json"


class MqttCentralServer:
    def __init__(self, broker_host, broker_port, patterns=None,
                 log_path="logs/central_server.jsonl", enable_cli=True,
                 calibration_path=DEFAULT_CALIBRATION):
        self.broker_host = broker_host
        self.broker_port = broker_port
        # Resolve relative paths against this file's dir (not cwd) and make it
        # absolute so the camera subprocess (different cwd) finds it too.
        if not os.path.isabs(calibration_path):
            calibration_path = os.path.join(_HERE, calibration_path)
        self.calibration_path = os.path.abspath(calibration_path)

        self.store = StateStore()
        self.patterns = patterns or PatternManager()
        self.triggers = TriggerEvaluator()
        self.logger = EventLogger(log_path)
        self.sequences = {}
        self.last_assignments = {}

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
        print(f"Connected to broker, subscribing to {CAMERA_TOPIC}")
        client.subscribe(CAMERA_TOPIC)

    def on_message(self, client, userdata, message):
        if message.topic != CAMERA_TOPIC:
            return
        try:
            frame = json.loads(message.payload.decode("utf-8"))
        except json.JSONDecodeError as error:
            print(f"Invalid camera frame ignored: {error}")
            return
        if self.loop is not None:
            # Hand the frame to the asyncio loop; on_message must not block.
            self.loop.call_soon_threadsafe(self._frame_queue.put_nowait, frame)

    # ── async workers ──────────────────────────────────────────────────────────

    async def _consume_frames(self):
        while not self.stopping:
            frame = await self._frame_queue.get()
            await self._handle_frame(frame)

    async def _fallback_loop(self):
        # Drives the 1 Hz fallback trigger and drift correction even if the
        # camera stream pauses between frames.
        while not self.stopping:
            await asyncio.sleep(self.triggers.fallback_interval)
            await self._maybe_run_cycle()

    async def _handle_frame(self, frame):
        if isinstance(frame, dict):
            self._log_frame_receipt(frame)
        async with self._cycle_lock:
            try:
                handle_camera_frame(self.store, frame)
            except (KeyError, TypeError) as error:
                print(f"Invalid camera frame ignored: {error}")
                self.logger.log_error(f"bad frame: {error}")
                return
        await self._maybe_run_cycle()

    def _log_frame_receipt(self, frame):
        """Print a throttled (~1 Hz) confirmation that camera frames are arriving.

        The first frame logs immediately so the operator sees the camera connect
        in real time; after that it summarises once per second with the measured
        inbound rate, so a 30 fps stream doesn't flood the console.
        """
        self._frames_seen += 1
        n_robots = len(frame.get("robots", []))
        # Per-frame telemetry the operator console reads.
        self.last_frame_wall = time.time()
        self.last_robot_count = n_robots
        now = time.monotonic()
        if self._frame_log_time is None:
            print(f"▶ receiving camera frames — frame {self._frames_seen} ({n_robots} robots)")
            self._frame_log_time = now
            self._frame_log_count = self._frames_seen
            return
        elapsed = now - self._frame_log_time
        if elapsed >= 1.0:
            fps = (self._frames_seen - self._frame_log_count) / elapsed
            self.last_fps = fps
            print(f"▶ camera frame {self._frames_seen}  ({fps:.1f} fps in, {n_robots} robots)")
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
        approved = arbitrate(active, paths)
        deferred = [rid for rid in paths if rid not in approved]

        self.last_assignments = assignments
        poses = {robot.robot_id: robot.pose for robot in active}

        commanded = []
        if self.publishing:
            for robot_id, waypoints in approved.items():
                if not waypoints:
                    continue
                pose = poses.get(robot_id)
                if pose is None:
                    continue
                turn, distance = encode_move(pose, waypoints[0])
                if distance <= SLOT_TOLERANCE:
                    continue  # arrived; stop issuing moves to this robot
                self._publish_move(robot_id, turn, distance)
                commanded.append(robot_id)

        self.last_commanded = commanded
        self.last_deferred = deferred
        print(f"Cycle [{', '.join(reasons)}]: {len(active)} active, "
              f"commanded {commanded}, deferred {deferred}")
        self.logger.log_cycle(now=now, reasons=reasons, robots=active,
                              assignments=assignments, commanded=commanded,
                              deferred=deferred)

    # ── publishing ─────────────────────────────────────────────────────────────

    def _publish_move(self, robot_id, turn, distance):
        command = {
            "timestamp": time.time(),
            "robot_id": robot_id,
            "command": "move",
            "turn": turn,
            "distance": distance,
            "sequence": self._next_sequence(robot_id),
        }
        self._publish(robot_id, command)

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
        self.client.publish(topic, json.dumps(command))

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
    )
    try:
        asyncio.run(server.run())
    except KeyboardInterrupt:
        print("\nInterrupted.")


if __name__ == "__main__":
    main()

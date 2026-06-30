from __future__ import annotations  # `set[int] | None` hints work on Python 3.9

import argparse
import json
import math
import time

import cv2
import numpy as np
import paho.mqtt.client as mqtt

from arena_calibration import _init_aruco_detector, _detect_markers, load_calibration


CAMERA_TOPIC = "swarm/camera/frames"
DEFAULT_BROKER = "localhost"
DEFAULT_PORT = 1883
DEFAULT_FPS = 30.0
DEFAULT_MARKER_SIZE = 0.05
DEFAULT_DICT = "DICT_4X4_250"
DEFAULT_CALIBRATION = "arena_calibration.json"
DEFAULT_REF_ID_THRESHOLD = 100
DEFAULT_MIN_DETECTIONS = 2
DEFAULT_HOLD_FRAMES = 8
DEFAULT_SMOOTHING = 0.45
MAX_CONSECUTIVE_DROPOUTS = 30


def apply_homography(H: np.ndarray, pt: np.ndarray) -> np.ndarray:
    p = np.array([pt[0], pt[1], 1.0], dtype=np.float64)
    q = H @ p
    if abs(q[2]) < 1e-9:
        raise ValueError(f"Degenerate homography projection at point {pt}")
    return q[:2] / q[2]


def compute_arena_pose(corners: np.ndarray, H: np.ndarray) -> tuple:
    """Return (x, y, theta) in arena coordinates from a marker's 4 pixel corners."""
    center_px = corners.mean(axis=0)
    # Forward vector: midpoint of top edge (corner 0 = top-left, corner 1 = top-right)
    forward_px = (corners[0] + corners[1]) / 2.0

    center_arena = apply_homography(H, center_px)
    forward_arena = apply_homography(H, forward_px)

    dx = forward_arena[0] - center_arena[0]
    dy = forward_arena[1] - center_arena[1]
    theta = math.atan2(dy, dx)
    return float(center_arena[0]), float(center_arena[1]), float(theta)


def compute_confidence(corners: np.ndarray, marker_size_m: float, H: np.ndarray) -> float:
    arena_corners = np.array([apply_homography(H, c) for c in corners])
    perimeter = sum(
        np.linalg.norm(arena_corners[(i + 1) % 4] - arena_corners[i])
        for i in range(4)
    )
    expected = 4.0 * marker_size_m
    ratio = perimeter / expected if expected > 0 else 1.0
    return float(max(0.0, min(1.0, 1.0 - abs(1.0 - ratio))))


def smooth_angle(previous: float, current: float, alpha: float) -> float:
    delta = math.atan2(math.sin(current - previous), math.cos(current - previous))
    return previous + alpha * delta


class ArUcoCameraPublisher:
    def __init__(
        self,
        source,
        broker: str,
        port: int,
        fps: float,
        marker_size: float,
        calibration_path: str,
        dict_name: str,
        ref_id_threshold: int,
        robot_ids: set[int] | None,
        min_detections: int,
        hold_frames: int,
        smoothing: float,
    ):
        try:
            calibration = load_calibration(calibration_path)
        except FileNotFoundError:
            print(
                f"Calibration file '{calibration_path}' not found.\n"
                "Run arena_calibration.py first:\n"
                "  python arena_calibration.py --source <camera> --corners '0,0 1,0 1,0.8 0,0.8'"
            )
            raise SystemExit(1)

        self.H = calibration["H"]
        self.marker_size = marker_size
        self.ref_id_threshold = ref_id_threshold
        self.robot_ids = robot_ids
        self.min_detections = max(1, min_detections)
        self.hold_frames = max(0, hold_frames)
        self.smoothing = max(0.0, min(1.0, smoothing))
        self.seen_streaks = {}
        self.last_seen_frame = {}
        self.last_poses = {}
        self.detector_dict_name = dict_name
        self.frame_interval = 1.0 / fps
        self.frame_id = 0

        dict_id = getattr(cv2.aruco, dict_name, None)
        if dict_id is None:
            print(f"Error: unknown ArUco dictionary '{dict_name}'")
            raise SystemExit(1)
        self.detector = _init_aruco_detector(dict_id)

        self.cap = cv2.VideoCapture(source)
        if not self.cap.isOpened():
            print(f"Error: cannot open camera source '{source}'")
            raise SystemExit(1)

        self.mqtt_client = self._create_mqtt_client(broker, port)

    def _create_mqtt_client(self, broker: str, port: int):
        if hasattr(mqtt, "CallbackAPIVersion"):
            client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        else:
            client = mqtt.Client()
        try:
            client.connect(broker, port)
        except ConnectionRefusedError:
            print(f"Error: cannot connect to MQTT broker at {broker}:{port}")
            raise SystemExit(1)
        client.loop_start()
        return client

    def _separate_markers(self, corners: list, ids: list) -> tuple:
        ref_corners, ref_ids = [], []
        robot_corners, robot_ids = [], []
        for c, i in zip(corners, ids):
            if i >= self.ref_id_threshold:
                ref_corners.append(c)
                ref_ids.append(i)
            elif self.robot_ids is not None and i not in self.robot_ids:
                continue
            else:
                robot_corners.append(c)
                robot_ids.append(i)
        return ref_corners, ref_ids, robot_corners, robot_ids

    def _compute_robot_poses(self, robot_corners: list, robot_ids: list) -> list:
        seen_ids = set()
        poses = []
        for corners_entry, robot_id in zip(robot_corners, robot_ids):
            if robot_id in seen_ids:
                print(f"Warning: duplicate marker ID {robot_id} in frame — using first occurrence")
                continue
            seen_ids.add(robot_id)

            corners_2d = corners_entry[0]  # shape (4, 2)
            try:
                x, y, theta = compute_arena_pose(corners_2d, self.H)
                confidence = compute_confidence(corners_2d, self.marker_size, self.H)
            except ValueError as e:
                print(f"Warning: skipping robot {robot_id} — {e}")
                continue

            poses.append({
                "robot_id": int(robot_id),
                "x": round(x, 4),
                "y": round(y, 4),
                "theta": round(theta, 4),
                "confidence": round(confidence, 4),
            })
        return poses

    def _stabilize_robot_poses(self, raw_poses: list) -> list:
        raw_by_id = {pose["robot_id"]: pose for pose in raw_poses}

        for robot_id, pose in raw_by_id.items():
            self.seen_streaks[robot_id] = self.seen_streaks.get(robot_id, 0) + 1
            self.last_seen_frame[robot_id] = self.frame_id

            previous = self.last_poses.get(robot_id)
            if previous is None or self.smoothing >= 1.0:
                stable_pose = pose
            else:
                alpha = self.smoothing
                stable_pose = {
                    "robot_id": robot_id,
                    "x": round(previous["x"] + alpha * (pose["x"] - previous["x"]), 4),
                    "y": round(previous["y"] + alpha * (pose["y"] - previous["y"]), 4),
                    "theta": round(smooth_angle(previous["theta"], pose["theta"], alpha), 4),
                    "confidence": pose["confidence"],
                }
            self.last_poses[robot_id] = stable_pose

        candidate_ids = set(self.last_poses)
        if self.robot_ids is not None:
            candidate_ids &= self.robot_ids

        stable = []
        for robot_id in sorted(candidate_ids):
            last_seen = self.last_seen_frame.get(robot_id, -10**9)
            if self.frame_id - last_seen > self.hold_frames:
                self.last_poses.pop(robot_id, None)
                self.last_seen_frame.pop(robot_id, None)
                self.seen_streaks.pop(robot_id, None)
                continue
            if self.seen_streaks.get(robot_id, 0) < self.min_detections:
                continue
            stable.append(self.last_poses[robot_id])
        return stable

    def _publish_frame(self, poses: list) -> None:
        self.frame_id += 1
        payload = {
            "timestamp": time.time(),
            "frame_id": self.frame_id,
            "robots": poses,
        }
        self.mqtt_client.publish(CAMERA_TOPIC, json.dumps(payload))

    def run(self) -> None:
        print(f"Publishing to {CAMERA_TOPIC} — press Ctrl-C to stop.")
        print(
            f"ArUco dictionary: {self.detector_dict_name}; "
            f"robot IDs are < {self.ref_id_threshold}, reference IDs are >= {self.ref_id_threshold}"
        )
        if self.robot_ids is not None:
            print(f"Publishing only robot IDs: {sorted(self.robot_ids)}")
        print(
            f"Filtering: min detections={self.min_detections}, "
            f"hold frames={self.hold_frames}, smoothing={self.smoothing}"
        )
        dropouts = 0
        try:
            while True:
                loop_start = time.monotonic()

                ret, frame = self.cap.read()
                if not ret:
                    dropouts += 1
                    if dropouts > MAX_CONSECUTIVE_DROPOUTS:
                        print("Error: too many consecutive frame failures — stopping.")
                        break
                    continue
                dropouts = 0

                corners, ids = _detect_markers(frame, self.detector)
                _, _, robot_corners, robot_ids = self._separate_markers(corners, ids)
                raw_poses = self._compute_robot_poses(robot_corners, robot_ids)
                poses = self._stabilize_robot_poses(raw_poses)
                self._publish_frame(poses)

                robot_id_list = [p["robot_id"] for p in poses]
                raw_robot_id_list = [p["robot_id"] for p in raw_poses]
                print(
                    f"Frame {self.frame_id}: detected {ids} | "
                    f"raw robots {raw_robot_id_list} | published robots {robot_id_list}"
                )

                elapsed = time.monotonic() - loop_start
                sleep_time = self.frame_interval - elapsed
                if sleep_time > 0:
                    time.sleep(sleep_time)

        except KeyboardInterrupt:
            print("\nStopped by user.")
        finally:
            self.cap.release()
            self.mqtt_client.loop_stop()
            self.mqtt_client.disconnect()


def main():
    parser = argparse.ArgumentParser(
        description="ArUco camera publisher — detects robot markers and publishes poses to MQTT."
    )
    parser.add_argument(
        "--source", default="0",
        help="Camera source: integer index or URL (e.g. http://192.168.1.5:8080/video)",
    )
    parser.add_argument("--broker", default=DEFAULT_BROKER)
    parser.add_argument("--port", default=DEFAULT_PORT, type=int)
    parser.add_argument("--fps", default=DEFAULT_FPS, type=float)
    parser.add_argument(
        "--marker-size", default=DEFAULT_MARKER_SIZE, type=float,
        help="Physical side length of robot markers in metres",
    )
    parser.add_argument("--calibration", default=DEFAULT_CALIBRATION)
    parser.add_argument("--dict", default=DEFAULT_DICT, help="ArUco dictionary name")
    parser.add_argument(
        "--ref-id-threshold", default=DEFAULT_REF_ID_THRESHOLD, type=int,
        help="Marker IDs >= this value are reference markers, not robots",
    )
    parser.add_argument(
        "--robot-ids", nargs="*", type=int, default=None,
        help="Optional whitelist of real robot marker IDs, e.g. --robot-ids 2 3",
    )
    parser.add_argument(
        "--min-detections", default=DEFAULT_MIN_DETECTIONS, type=int,
        help="Consecutive detections required before publishing a new robot ID",
    )
    parser.add_argument(
        "--hold-frames", default=DEFAULT_HOLD_FRAMES, type=int,
        help="Keep publishing the last pose for this many missed frames",
    )
    parser.add_argument(
        "--smoothing", default=DEFAULT_SMOOTHING, type=float,
        help="Pose smoothing alpha from 0.0 to 1.0; lower is smoother",
    )
    args = parser.parse_args()

    dict_attr = getattr(cv2.aruco, args.dict, None)
    if dict_attr is None:
        print(f"Error: unknown ArUco dictionary '{args.dict}'")
        raise SystemExit(1)

    source = int(args.source) if args.source.isdigit() else args.source

    publisher = ArUcoCameraPublisher(
        source=source,
        broker=args.broker,
        port=args.port,
        fps=args.fps,
        marker_size=args.marker_size,
        calibration_path=args.calibration,
        dict_name=args.dict,
        ref_id_threshold=args.ref_id_threshold,
        robot_ids=set(args.robot_ids) if args.robot_ids else None,
        min_detections=args.min_detections,
        hold_frames=args.hold_frames,
        smoothing=args.smoothing,
    )
    publisher.run()


if __name__ == "__main__":
    main()

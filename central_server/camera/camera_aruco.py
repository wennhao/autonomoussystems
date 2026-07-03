from __future__ import annotations  # `set[int] | None` hints work on Python 3.9

import argparse
import json
import math
import os
import sys
import time

import cv2
import numpy as np
import paho.mqtt.client as mqtt

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "calibration"))

from arena_calibration import _init_aruco_detector, _detect_markers, load_calibration

CAMERA_TOPIC = "swarm/camera/frames"
DEFAULT_BROKER = "10.115.135.100"
DEFAULT_PORT = 1883
DEFAULT_FPS = 10.0
DEFAULT_LOG_INTERVAL = 2.0
DEFAULT_MARKER_SIZE = 0.05
DEFAULT_DICT = "DICT_4X4_250"
DEFAULT_CALIBRATION = "calibration/arena_calibration.json"
DEFAULT_REF_ID_THRESHOLD = 100
DEFAULT_MIN_DETECTIONS = 2
DEFAULT_HOLD_FRAMES = 8
DEFAULT_SMOOTHING = 0.45
MAX_CONSECUTIVE_DROPOUTS = 30
DEFAULT_MIN_MARKER_PX = 20
DEFAULT_MIN_CONFIDENCE = 0.0
DEFAULT_EMA_ALPHA = 0.4
DEFAULT_MAX_REPROJ_ERROR = 0.03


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


def _preprocess_frame(frame: np.ndarray, clahe) -> np.ndarray:
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    if clahe is not None:
        gray = clahe.apply(gray)
    return gray


def _build_detector_params(min_marker_px: int, frame_w: float, frame_h: float):
    if hasattr(cv2.aruco, "DetectorParameters"):
        params = cv2.aruco.DetectorParameters()
    else:
        params = cv2.aruco.DetectorParameters_create()
    # Sub-pixel corner refinement for improved pose accuracy
    if hasattr(cv2.aruco, "CORNER_REFINE_SUBPIX"):
        params.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
    params.cornerRefinementWinSize = 5
    params.cornerRefinementMaxIterations = 30
    params.cornerRefinementMinAccuracy = 0.1
    # Adaptive threshold windows — helps with varying lighting across the arena
    params.adaptiveThreshWinSizeMin = 3
    params.adaptiveThreshWinSizeMax = 23
    params.adaptiveThreshWinSizeStep = 10
    # Minimum marker size in pixels — controls working distance range
    if frame_w > 0 and frame_h > 0:
        max_dim = max(frame_w, frame_h)
        params.minMarkerPerimeterRate = (4.0 * min_marker_px) / max_dim
    return params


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
            min_marker_px: int = DEFAULT_MIN_MARKER_PX,
            min_confidence: float = DEFAULT_MIN_CONFIDENCE,
            ema_alpha: float = DEFAULT_EMA_ALPHA,
            max_reproj_error: float = DEFAULT_MAX_REPROJ_ERROR,
            use_clahe: bool = True,
            log_interval: float = DEFAULT_LOG_INTERVAL,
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
        self._corner_positions = calibration.get("corner_positions")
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
        self._log_interval = max(0.2, log_interval)
        self._last_log_time = 0.0
        self._last_log_signature = None
        self._frames_since_log = 0
        self.min_confidence = min_confidence
        self._ema_alpha = ema_alpha
        self._ema_stale_seconds = 1.0
        self._robot_ema: dict = {}
        self._robot_last_seen: dict = {}
        self._max_reproj_error = max_reproj_error
        self._last_reproj_error = None
        self._last_low_confidence = {}
        self._last_ignored_robot_ids = []
        self._last_pose_errors = []
        self._clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)) if use_clahe else None

        dict_id = getattr(cv2.aruco, dict_name, None)
        if dict_id is None:
            print(f"Error: unknown ArUco dictionary '{dict_name}'")
            raise SystemExit(1)

        self.cap = cv2.VideoCapture(source)
        if not self.cap.isOpened():
            print(f"Error: cannot open camera source '{source}'")
            raise SystemExit(1)

        frame_w = self.cap.get(cv2.CAP_PROP_FRAME_WIDTH)
        frame_h = self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT)
        detector_params = _build_detector_params(min_marker_px, frame_w, frame_h)
        self.detector = _init_aruco_detector(dict_id, detector_params)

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
        ignored_robot_ids = []
        for c, i in zip(corners, ids):
            if i >= self.ref_id_threshold:
                ref_corners.append(c)
                ref_ids.append(i)
            elif self.robot_ids is not None and i not in self.robot_ids:
                ignored_robot_ids.append(i)
                continue
            else:
                robot_corners.append(c)
                robot_ids.append(i)
        self._last_ignored_robot_ids = sorted(set(int(i) for i in ignored_robot_ids))
        return ref_corners, ref_ids, robot_corners, robot_ids

    def _compute_robot_poses(self, robot_corners: list, robot_ids: list) -> list:
        # Group by ID, keep the highest-confidence detection per robot
        best: dict = {}
        self._last_low_confidence = {}
        self._last_pose_errors = []
        for corners_entry, robot_id in zip(robot_corners, robot_ids):
            corners_2d = corners_entry[0]  # shape (4, 2)
            try:
                confidence = compute_confidence(corners_2d, self.marker_size, self.H)
            except ValueError:
                confidence = 0.0
            if robot_id not in best or confidence > best[robot_id][1]:
                best[robot_id] = (corners_2d, confidence)

        poses = []
        for robot_id, (corners_2d, confidence) in best.items():
            # Skip low-confidence detections (correlates with distance and occlusion)
            if confidence < self.min_confidence:
                self._last_low_confidence[int(robot_id)] = round(confidence, 3)
                continue

            try:
                x, y, theta = compute_arena_pose(corners_2d, self.H)
            except ValueError as e:
                self._last_pose_errors.append(f"{robot_id}: {e}")
                continue

            # EMA temporal smoothing
            x, y, theta = self._ema_update(robot_id, x, y, theta)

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
            last_seen = self.last_seen_frame.get(robot_id, -10 ** 9)
            if self.frame_id - last_seen > self.hold_frames:
                self.last_poses.pop(robot_id, None)
                self.last_seen_frame.pop(robot_id, None)
                self.seen_streaks.pop(robot_id, None)
                continue
            if self.seen_streaks.get(robot_id, 0) < self.min_detections:
                continue
            stable.append(self.last_poses[robot_id])
        return stable

    def _ema_update(self, robot_id: int, x: float, y: float, theta: float) -> tuple:
        now = time.monotonic()
        state = self._robot_ema.get(robot_id)
        last_seen = self._robot_last_seen.get(robot_id, 0.0)

        if state is not None and (now - last_seen) > self._ema_stale_seconds:
            state = None  # reset EMA after robot was absent longer than stale threshold

        self._robot_last_seen[robot_id] = now

        if state is None:
            self._robot_ema[robot_id] = {
                "x": x, "y": y,
                "sin_t": math.sin(theta), "cos_t": math.cos(theta),
            }
            return x, y, theta

        alpha = self._ema_alpha
        x_s = alpha * x + (1.0 - alpha) * state["x"]
        y_s = alpha * y + (1.0 - alpha) * state["y"]
        sin_s = alpha * math.sin(theta) + (1.0 - alpha) * state["sin_t"]
        cos_s = alpha * math.cos(theta) + (1.0 - alpha) * state["cos_t"]
        theta_s = math.atan2(sin_s, cos_s)
        self._robot_ema[robot_id] = {"x": x_s, "y": y_s, "sin_t": sin_s, "cos_t": cos_s}
        return x_s, y_s, theta_s

    def _check_reproj_error(self, ref_corners: list, ref_ids: list) -> None:
        self._last_reproj_error = None
        if self._corner_positions is None or not ref_ids:
            return
        errors = []
        for corners_entry, ref_id in zip(ref_corners, ref_ids):
            known = self._corner_positions.get(str(ref_id))
            if known is None:
                continue
            pixel_center = corners_entry[0].mean(axis=0)
            try:
                arena_pos = apply_homography(self.H, pixel_center)
            except ValueError:
                continue
            errors.append(math.hypot(arena_pos[0] - known[0], arena_pos[1] - known[1]))
        if errors:
            mean_err = sum(errors) / len(errors)
            self._last_reproj_error = mean_err

    def _publish_frame(self, poses: list) -> None:
        self.frame_id += 1
        payload = {
            "timestamp": time.time(),
            "frame_id": self.frame_id,
            "robots": poses,
        }
        self.mqtt_client.publish(CAMERA_TOPIC, json.dumps(payload))

    def _log_summary(self, ids: list, ref_ids: list, robot_ids: list,
                     raw_poses: list, poses: list) -> None:
        self._frames_since_log += 1
        now = time.monotonic()
        seen_ids = sorted(ids)
        seen_robots = sorted(set(int(i) for i in robot_ids))
        raw_ids = sorted(p["robot_id"] for p in raw_poses)
        published_ids = sorted(p["robot_id"] for p in poses)
        held_ids = sorted(set(published_ids) - set(raw_ids))
        low_conf = dict(sorted(self._last_low_confidence.items()))
        ignored_ids = self._last_ignored_robot_ids
        pending = {
            rid: self.seen_streaks.get(rid, 0)
            for rid in raw_ids
            if rid not in published_ids and self.seen_streaks.get(rid, 0) < self.min_detections
        }
        missing_expected = []
        if self.robot_ids is not None:
            missing_expected = sorted(self.robot_ids - set(seen_robots))

        reproj_bad = (
            self._last_reproj_error is not None
            and self._last_reproj_error > self._max_reproj_error
        )
        signature = (
            tuple(seen_ids),
            tuple(published_ids),
            tuple(held_ids),
            tuple(low_conf.items()),
            tuple(ignored_ids),
            tuple(pending.items()),
            tuple(missing_expected),
            reproj_bad,
            tuple(self._last_pose_errors),
        )
        if (
            signature == self._last_log_signature
            and now - self._last_log_time < self._log_interval
        ):
            return

        elapsed = max(now - self._last_log_time, 1e-6)
        fps = self._frames_since_log / elapsed if self._last_log_time else 0.0
        parts = [
            f"camera f{self.frame_id}",
            f"{fps:.1f}fps" if self._last_log_time else "start",
            f"seen={seen_ids}",
            f"refs={sorted(ref_ids)}",
            f"robots_seen={seen_robots}",
            f"published={published_ids}",
        ]
        if held_ids:
            parts.append(f"held={held_ids}")
        if pending:
            parts.append(
                "pending_min=" + ",".join(
                    f"{rid}:{count}/{self.min_detections}"
                    for rid, count in pending.items()
                )
            )
        if low_conf:
            parts.append(
                "low_conf=" + ",".join(
                    f"{rid}:{confidence:.2f}" for rid, confidence in low_conf.items()
                )
            )
        if ignored_ids:
            parts.append(f"ignored_by_robot_ids={ignored_ids}")
        if missing_expected:
            parts.append(f"missing_expected={missing_expected}")
        if self._last_reproj_error is not None:
            level = "WARN" if reproj_bad else "ok"
            parts.append(f"reproj_{level}={self._last_reproj_error:.3f}m")
        if self._last_pose_errors:
            parts.append("pose_errors=" + " | ".join(self._last_pose_errors[:3]))
        if poses:
            pose_bits = " ".join(
                f"{p['robot_id']}:({p['x']:.2f},{p['y']:.2f},th={p['theta']:.2f},c={p['confidence']:.2f})"
                for p in poses[:5]
            )
            if len(poses) > 5:
                pose_bits += f" +{len(poses) - 5} more"
            parts.append(pose_bits)

        print(" | ".join(parts))
        self._last_log_time = now
        self._last_log_signature = signature
        self._frames_since_log = 0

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
            f"hold frames={self.hold_frames}, smoothing={self.smoothing}; "
            f"publish fps={1.0 / self.frame_interval:.1f}, log interval={self._log_interval:.1f}s"
        )
        if self._corner_positions:
            print(f"Reprojection monitoring active (threshold: {self._max_reproj_error} m).")
        else:
            print("Note: re-run arena_calibration.py to enable reprojection monitoring.")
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

                gray = _preprocess_frame(frame, self._clahe)
                corners, ids = _detect_markers(gray, self.detector)
                ref_corners, ref_ids, robot_corners, robot_ids = self._separate_markers(corners, ids)
                self._check_reproj_error(ref_corners, ref_ids)
                raw_poses = self._compute_robot_poses(robot_corners, robot_ids)
                poses = self._stabilize_robot_poses(raw_poses)
                self._publish_frame(poses)
                self._log_summary(ids, ref_ids, robot_ids, raw_poses, poses)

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
        "--log-interval", default=DEFAULT_LOG_INTERVAL, type=float,
        help="Seconds between camera diagnostic summaries when detection state is unchanged",
    )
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
    parser.add_argument(
        "--min-marker-px", default=DEFAULT_MIN_MARKER_PX, type=int,
        help=(
            "Minimum marker side length in pixels. Markers appearing smaller are ignored. "
            "Raise this to reject detections from too far away. Default: %(default)s"
        ),
    )
    parser.add_argument(
        "--min-confidence", default=DEFAULT_MIN_CONFIDENCE, type=float,
        help=(
            "Minimum detection confidence [0-1]. Poses below this are discarded. "
            "Default 0.0 publishes every detected robot and keeps confidence in the log."
        ),
    )
    parser.add_argument(
        "--ema-alpha", default=DEFAULT_EMA_ALPHA, type=float,
        help=(
            "EMA smoothing factor for robot poses [0-1]. "
            "Lower = smoother but more lag. 1.0 = no smoothing. Default: %(default)s"
        ),
    )
    parser.add_argument(
        "--max-reproj-error", default=DEFAULT_MAX_REPROJ_ERROR, type=float,
        help="Max reference marker reprojection error in metres before a warning is logged. Default: %(default)s",
    )
    parser.add_argument(
        "--no-clahe", action="store_true",
        help="Disable CLAHE contrast enhancement (on by default; disable for already well-lit arenas).",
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
        min_marker_px=args.min_marker_px,
        min_confidence=args.min_confidence,
        ema_alpha=args.ema_alpha,
        max_reproj_error=args.max_reproj_error,
        use_clahe=not args.no_clahe,
        log_interval=args.log_interval,
    )
    publisher.run()


if __name__ == "__main__":
    main()

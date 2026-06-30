import argparse
import datetime
import json
from typing import Optional

import cv2
import numpy as np


def _init_aruco_detector(dict_id: int, params=None):
    aruco_dict = cv2.aruco.getPredefinedDictionary(dict_id)
    if hasattr(cv2.aruco, "ArucoDetector"):
        if params is None:
            params = cv2.aruco.DetectorParameters()
        return cv2.aruco.ArucoDetector(aruco_dict, params)

    # Fallback for OpenCV < 4.7
    class _LegacyDetector:
        def __init__(self, d, p):
            self._d = d
            self._p = p

        def detectMarkers(self, frame):
            return cv2.aruco.detectMarkers(frame, self._d, parameters=self._p)

    fallback_params = params if params is not None else cv2.aruco.DetectorParameters_create()
    return _LegacyDetector(aruco_dict, fallback_params)


def _detect_markers(frame: np.ndarray, detector) -> tuple:
    corners, ids, _ = detector.detectMarkers(frame)
    if ids is None:
        return [], []
    return corners, ids.flatten().tolist()


def _pixel_center(corners_entry: np.ndarray) -> np.ndarray:
    return corners_entry[0].mean(axis=0)


def compute_homography(
    pixel_points: np.ndarray,
    arena_points: np.ndarray,
) -> Optional[np.ndarray]:
    H, _ = cv2.findHomography(pixel_points, arena_points, cv2.RANSAC, 5.0)
    return H


def save_calibration(
    path: str,
    H: np.ndarray,
    corner_ids: list,
    arena_size: list,
    corner_positions: Optional[dict] = None,
) -> None:
    data = {
        "H": H.tolist(),
        "corner_ids": corner_ids,
        "arena_size": arena_size,
        "created_at": datetime.datetime.now().isoformat(timespec="seconds"),
    }
    if corner_positions is not None:
        data["corner_positions"] = corner_positions
    with open(path, "w") as f:
        json.dump(data, f, indent=2)
    print(f"Calibration saved to {path}")


def load_calibration(path: str) -> dict:
    with open(path) as f:
        data = json.load(f)
    data["H"] = np.array(data["H"], dtype=np.float64)
    return data


def run_calibration(
    source,
    output_path: str,
    corner_ids: list,
    corner_positions_metres: list,
    dict_id: int,
) -> None:
    id_to_pos = dict(zip(corner_ids, corner_positions_metres))
    arena_size = [
        max(p[0] for p in corner_positions_metres),
        max(p[1] for p in corner_positions_metres),
    ]

    detector = _init_aruco_detector(dict_id)
    cap = cv2.VideoCapture(source)

    if not cap.isOpened():
        print(f"Error: cannot open camera source '{source}'")
        return

    print("Calibration tool started.")
    print(f"Looking for corner markers with IDs: {corner_ids}")
    print("Press S to save when all corners are detected. Press Q to quit.")

    H = None
    dropouts = 0
    try:
        while True:
            ret, frame = cap.read()
            if not ret:
                dropouts += 1
                if dropouts > 30:
                    print("Warning: too many consecutive frame failures — check camera source.")
                    break
                continue
            dropouts = 0

            corners, ids = _detect_markers(frame, detector)
            cv2.aruco.drawDetectedMarkers(frame, corners if corners else None, np.array(ids).reshape(-1, 1) if ids else None)

            detected_corner_ids = [i for i in ids if i in id_to_pos] if ids else []
            missing = [i for i in corner_ids if i not in detected_corner_ids]

            if not missing:
                # All 4 corners visible — build homography in deterministic order
                pixel_points = []
                arena_points = []
                id_to_corners = dict(zip(ids, corners))
                for cid in corner_ids:
                    pixel_points.append(_pixel_center(id_to_corners[cid]))
                    arena_points.append(id_to_pos[cid])
                pixel_points = np.array(pixel_points, dtype=np.float32)
                arena_points = np.array(arena_points, dtype=np.float32)
                H = compute_homography(pixel_points, arena_points)

                if H is not None:
                    cv2.putText(frame, "READY — press S to save, Q to quit",
                                (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 200, 0), 2)
                else:
                    cv2.putText(frame, "Homography failed — reposition markers",
                                (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 255), 2)
            else:
                cv2.putText(frame, f"Missing marker IDs: {missing}",
                            (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 180, 255), 2)

            cv2.imshow("Arena Calibration", frame)
            key = cv2.waitKey(1) & 0xFF
            if key in (ord("s"), ord("S")):
                if H is not None:
                    save_calibration(
                        output_path, H, corner_ids, arena_size,
                        {str(k): v for k, v in id_to_pos.items()},
                    )
                    break
                else:
                    print("Cannot save — homography not ready yet.")
            elif key in (ord("q"), ord("Q")):
                print("Calibration cancelled.")
                break
    finally:
        cap.release()
        cv2.destroyAllWindows()


def main():
    parser = argparse.ArgumentParser(
        description="Interactive arena homography calibration using ArUco corner markers."
    )
    parser.add_argument(
        "--source", default="0",
        help="Camera source: integer index or URL (e.g. http://192.168.1.5:8080/video)",
    )
    parser.add_argument("--output", default="arena_calibration.json")
    parser.add_argument(
        "--corners", default="0,0 1,0 1,0.8 0,0.8",
        help="Arena corner positions in metres, space-separated x,y pairs matching --corner-ids order",
    )
    parser.add_argument(
        "--corner-ids", nargs=4, type=int, default=[100, 101, 102, 103],
        metavar=("ID0", "ID1", "ID2", "ID3"),
        help="ArUco IDs of the 4 reference corner markers",
    )
    parser.add_argument("--dict", default="DICT_4X4_250", help="ArUco dictionary name")
    args = parser.parse_args()

    corner_positions = [
        [float(v) for v in pair.split(",")]
        for pair in args.corners.split()
    ]
    if len(corner_positions) != 4:
        print("Error: --corners must have exactly 4 pairs (e.g. '0,0 1,0 1,0.8 0,0.8')")
        return

    dict_id = getattr(cv2.aruco, args.dict, None)
    if dict_id is None:
        print(f"Error: unknown ArUco dictionary '{args.dict}'")
        return

    source = int(args.source) if args.source.isdigit() else args.source
    run_calibration(source, args.output, args.corner_ids, corner_positions, dict_id)


if __name__ == "__main__":
    main()

"""Quick test: opens a camera and prints which ArUco marker IDs it can see each frame.
No calibration needed. Use this to verify detection works before running arena_calibration.py.

    python test_detection.py --source 0
"""
import argparse
import cv2
import numpy as np


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", default="0", help="Camera index or URL")
    parser.add_argument("--dict", default="DICT_4X4_250")
    args = parser.parse_args()

    source = int(args.source) if args.source.isdigit() else args.source

    dict_id = getattr(cv2.aruco, args.dict, None)
    if dict_id is None:
        print(f"Unknown dictionary: {args.dict}")
        return

    aruco_dict = cv2.aruco.getPredefinedDictionary(dict_id)
    if hasattr(cv2.aruco, "ArucoDetector"):
        detector = cv2.aruco.ArucoDetector(aruco_dict, cv2.aruco.DetectorParameters())
    else:
        detector = None

    cap = cv2.VideoCapture(source)
    if not cap.isOpened():
        print(f"Cannot open camera source '{source}'")
        return

    print("Running — hold a marker up to the camera. Press Q to quit.")

    while True:
        ret, frame = cap.read()
        if not ret:
            continue

        if detector:
            corners, ids, _ = detector.detectMarkers(frame)
        else:
            corners, ids, _ = cv2.aruco.detectMarkers(frame, aruco_dict)

        if ids is not None:
            ids_flat = ids.flatten().tolist()
            print(f"Detected: {ids_flat}")
            cv2.aruco.drawDetectedMarkers(frame, corners, ids)
        else:
            print("No markers detected")

        cv2.imshow("ArUco detection test", frame)
        if cv2.waitKey(1) & 0xFF == ord("q"):
            break

    cap.release()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()

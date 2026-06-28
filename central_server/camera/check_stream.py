"""Quick camera-stream check — no ArUco, no calibration.

Opens a video source (phone IP-webcam URL or a local camera index) with the same
OpenCV VideoCapture the publisher uses, grabs a few frames, and reports whether
the stream works. Use this to verify the camera half of the system in isolation.

    python3 check_stream.py --source http://192.168.1.50:8080/video
    python3 check_stream.py --source 0
"""
import argparse
import time

import cv2


def main():
    parser = argparse.ArgumentParser(description="Verify a camera/phone video stream opens in OpenCV.")
    parser.add_argument(
        "--source", default="0",
        help="Camera source: integer index or URL (e.g. http://192.168.1.50:8080/video)",
    )
    parser.add_argument("--tries", default=30, type=int, help="How many frames to attempt before giving up")
    args = parser.parse_args()

    source = int(args.source) if args.source.isdigit() else args.source
    cap = cv2.VideoCapture(source)
    if not cap.isOpened():
        print(f"FAIL: cannot open camera source '{source}'")
        raise SystemExit(1)

    for _ in range(args.tries):
        ret, frame = cap.read()
        if ret and frame is not None:
            h, w = frame.shape[:2]
            print(f"OK: stream '{source}' delivering frames at {w}x{h}.")
            cap.release()
            return
        time.sleep(0.1)

    cap.release()
    print(f"FAIL: opened '{source}' but received no frames (stream stalled or wrong URL path).")
    raise SystemExit(1)


if __name__ == "__main__":
    main()

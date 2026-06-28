"""Minimal camera → MQTT demo publisher — no ArUco, no calibration.

Opens a video source (phone IP-webcam URL or a local camera index) and publishes
one `swarm/camera/frames` message per captured image, with an empty `robots` list.
It detects nothing — it only proves the connection works end to end: the camera
delivers images and the server confirms it is receiving frames.

For a real pose-publishing camera, use camera_aruco.py (which needs calibration).

    python3 demo_publish.py --source http://192.168.1.50:8080/video
    python3 demo_publish.py --source 0          # built-in webcam
"""
import argparse
import json
import time

import cv2
import paho.mqtt.client as mqtt


CAMERA_TOPIC = "swarm/camera/frames"
MAX_CONSECUTIVE_DROPOUTS = 30


def create_mqtt_client(broker: str, port: int):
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


def main():
    parser = argparse.ArgumentParser(
        description="Demo camera publisher — streams a source to MQTT with empty poses (no ArUco)."
    )
    parser.add_argument(
        "--source", default="0",
        help="Camera source: integer index or URL (e.g. http://192.168.1.50:8080/video)",
    )
    parser.add_argument("--broker", default="localhost")
    parser.add_argument("--port", default=1883, type=int)
    parser.add_argument("--fps", default=10.0, type=float, help="Publish rate cap")
    args = parser.parse_args()

    source = int(args.source) if args.source.isdigit() else args.source

    cap = cv2.VideoCapture(source)
    if not cap.isOpened():
        print(f"Error: cannot open camera source '{source}'")
        raise SystemExit(1)

    client = create_mqtt_client(args.broker, args.port)
    frame_interval = 1.0 / args.fps
    frame_id = 0
    dropouts = 0

    print(f"Streaming '{source}' → {CAMERA_TOPIC} (empty robots, no ArUco). Ctrl-C to stop.")
    try:
        while True:
            loop_start = time.monotonic()

            ret, image = cap.read()
            if not ret or image is None:
                dropouts += 1
                if dropouts > MAX_CONSECUTIVE_DROPOUTS:
                    print("Error: too many consecutive frame failures — stopping.")
                    break
                continue
            dropouts = 0

            frame_id += 1
            payload = {"timestamp": time.time(), "frame_id": frame_id, "robots": []}
            client.publish(CAMERA_TOPIC, json.dumps(payload))
            print(f"frame {frame_id} sent")

            sleep_time = frame_interval - (time.monotonic() - loop_start)
            if sleep_time > 0:
                time.sleep(sleep_time)
    except KeyboardInterrupt:
        print("\nStopped by user.")
    finally:
        cap.release()
        client.loop_stop()
        client.disconnect()


if __name__ == "__main__":
    main()

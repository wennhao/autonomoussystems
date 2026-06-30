"""Bridge Unity's simulated camera frames into the server's camera topic.

The Unity project (``unity/TINAS``) publishes robot poses on
``swarm/simulated/frames`` with ``theta`` in **degrees** (it sends
``transform.eulerAngles.y`` raw) and ``x, y`` in **Unity world units**. The
central server listens on ``swarm/camera/frames`` and expects ``theta`` in
**radians** and ``x, y`` in **arena metres**.

This bridge subscribes to the Unity topic, converts degrees to radians, applies
an optional scale + offset to map Unity units into the calibrated arena, can
shift robot ids into a disjoint range (so simulated robots don't collide with
real ArUco ids), and republishes on the server's topic. It lets the server
"see" Unity robots **without editing the Unity project** (only the broker IP in
``Assets/Scripts/MainInfo.cs`` must point at your broker).

Run the real camera publisher *and* this bridge at the same time to feed real
markers and Unity robots into one formation (the "combined" run).

Examples
--------
Pass-through (Unity already roughly in metres), just fix the degrees::

    python unity_bridge.py

Map a Unity scene where 1 metre = 50 Unity units, arena centred at (0.5, 0.5),
and push Unity ids into the 50+ range::

    python unity_bridge.py --scale 0.02 --offset 0.5 0.5 --id-offset 50

See ``docs/tests/06_staged_integration_windows.md`` (Stage 2).
"""
from __future__ import annotations

import argparse
import json
import math
import time

import paho.mqtt.client as mqtt

DEFAULT_IN_TOPIC = "swarm/simulated/frames"
DEFAULT_OUT_TOPIC = "swarm/camera/frames"


def _create_client() -> mqtt.Client:
    if hasattr(mqtt, "CallbackAPIVersion"):
        return mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    return mqtt.Client()


def transform_frame(frame: dict, args: argparse.Namespace) -> dict:
    """Convert a Unity frame dict into a server-shaped camera frame dict."""
    off_x, off_y = args.offset
    robots_out = []
    for robot in frame.get("robots", []):
        try:
            robot_id = int(robot["robot_id"]) + args.id_offset
            x = float(robot["x"]) * args.scale + off_x
            y = float(robot["y"]) * args.scale + off_y
            theta = float(robot["theta"])
        except (KeyError, TypeError, ValueError):
            continue  # skip a malformed robot entry, keep the rest of the frame
        if not args.theta_radians:
            theta = math.radians(theta)
        theta = math.atan2(math.sin(theta), math.cos(theta))  # wrap to (-pi, pi]
        robots_out.append({
            "robot_id": robot_id,
            "x": round(x, 4),
            "y": round(y, 4),
            "theta": round(theta, 4),
            "confidence": args.confidence,
        })
    # Unity calls its counter "message_id"; the server only reads "robots", but
    # we normalise to "frame_id" so downstream logs/tools see a standard frame.
    frame_id = frame.get("frame_id", frame.get("message_id", 0))
    return {"timestamp": time.time(), "frame_id": frame_id, "robots": robots_out}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Republish Unity's simulated frames onto the server's camera "
                    "topic, converting degrees->radians and scaling coordinates.")
    parser.add_argument("--host", default="localhost", help="MQTT broker host")
    parser.add_argument("--port", default=1883, type=int, help="MQTT broker port")
    parser.add_argument("--in-topic", default=DEFAULT_IN_TOPIC,
                        help="Unity source topic")
    parser.add_argument("--out-topic", default=DEFAULT_OUT_TOPIC,
                        help="server camera topic to republish on")
    parser.add_argument("--scale", default=1.0, type=float,
                        help="multiply Unity x,y by this (Unity-units -> metres)")
    parser.add_argument("--offset", nargs=2, type=float, default=(0.0, 0.0),
                        metavar=("X", "Y"),
                        help="add this offset (metres) after scaling")
    parser.add_argument("--id-offset", default=0, type=int,
                        help="add this to every Unity robot id (avoid id clashes)")
    parser.add_argument("--theta-radians", action="store_true",
                        help="treat incoming theta as radians (skip deg->rad)")
    parser.add_argument("--confidence", default=0.95, type=float,
                        help="confidence value to stamp on each bridged pose")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    client = _create_client()
    state = {"count": 0, "last_log": 0.0}

    def on_connect(client, userdata, flags, reason_code=None, properties=None):
        print(f"Connected; subscribing to {args.in_topic} -> {args.out_topic}")
        client.subscribe(args.in_topic)

    def on_message(client, userdata, message):
        try:
            frame = json.loads(message.payload.decode("utf-8"))
        except json.JSONDecodeError as error:
            print(f"bad Unity frame ignored: {error}")
            return
        out = transform_frame(frame, args)
        client.publish(args.out_topic, json.dumps(out))
        state["count"] += 1
        now = time.monotonic()
        if now - state["last_log"] >= 1.0:
            ids = [r["robot_id"] for r in out["robots"]]
            print(f"bridged frame {state['count']}: {len(ids)} robots {ids}")
            state["last_log"] = now

    client.on_connect = on_connect
    client.on_message = on_message

    print(f"Connecting to MQTT broker at {args.host}:{args.port}")
    client.connect(args.host, args.port)
    try:
        client.loop_forever()
    except KeyboardInterrupt:
        print("\nStopping.")
        client.disconnect()


if __name__ == "__main__":
    main()

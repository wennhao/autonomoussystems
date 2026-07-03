"""Live MQTT publish check for central_server move commands.

This does not use the camera. It connects to the real broker, subscribes to
swarm/robots/+/commands, forces one central-server planning cycle with fake
robot poses, and prints the command topics/payloads received back from MQTT.

Run from the repo root or central_server:
    python central_server/tests/check_command_publish.py --host 10.115.135.190
"""

import argparse
import json
import os
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
MODULES = os.path.join(ROOT, "modules")
if MODULES not in sys.path:
    sys.path.insert(0, MODULES)

import paho.mqtt.client as mqtt

from patterns import PatternManager
from server import MqttCentralServer
from state import Pose, StateStore


COMMAND_FILTER = "swarm/robots/+/commands"


def create_client(client_id: str):
    if hasattr(mqtt, "CallbackAPIVersion"):
        return mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id)
    return mqtt.Client(client_id=client_id)


def main():
    parser = argparse.ArgumentParser(description="Check central server command publishing.")
    parser.add_argument("--host", default="localhost", help="MQTT broker host/IP")
    parser.add_argument("--port", default=1883, type=int, help="MQTT broker port")
    parser.add_argument("--timeout", default=3.0, type=float, help="Seconds to wait for echo")
    args = parser.parse_args()

    received = []
    subscriber = create_client("central-command-publish-check-sub")

    def on_connect(client, userdata, flags, reason_code=None, properties=None):
        print(f"subscriber connected, subscribing to {COMMAND_FILTER}")
        client.subscribe(COMMAND_FILTER)

    def on_message(client, userdata, message):
        payload = message.payload.decode("utf-8", errors="replace")
        received.append((message.topic, payload))
        print(f"RECEIVED {message.topic}: {payload}")

    subscriber.on_connect = on_connect
    subscriber.on_message = on_message
    subscriber.connect(args.host, args.port)
    subscriber.loop_start()
    time.sleep(0.5)

    server = MqttCentralServer(
        args.host,
        args.port,
        patterns=PatternManager(kind="line", center=(0.5, 0.5), param=0.3),
        log_path=os.path.join(ROOT, "logs", "check_command_publish.jsonl"),
        enable_cli=False,
    )
    server.client.connect(args.host, args.port)
    server.client.loop_start()

    # Put robots far enough from the target line that the server must command moves.
    server.store = StateStore()
    server.store.update(1, Pose(x=0.05, y=0.05, theta=0.0, confidence=1.0))
    server.store.update(2, Pose(x=0.95, y=0.05, theta=0.0, confidence=1.0))

    print("forcing one planning cycle")
    server._run_cycle(server.store.all_active(), ["publish-check"], time.time())
    print(f"server.last_commanded = {server.last_commanded}")

    deadline = time.time() + args.timeout
    while time.time() < deadline and len(received) < len(server.last_commanded):
        time.sleep(0.05)

    server.client.loop_stop()
    server.client.disconnect()
    subscriber.loop_stop()
    subscriber.disconnect()
    server.logger.close()

    expected = {f"swarm/robots/{robot_id}/commands" for robot_id in server.last_commanded}
    seen = {topic for topic, _ in received}

    print("")
    print(f"expected topics: {sorted(expected)}")
    print(f"seen topics:     {sorted(seen)}")

    if expected and expected <= seen:
        print("PASS: broker received every command topic the server reported as commanded")
        return

    print("FAIL: server reported commanded robots, but not all command topics were seen")
    raise SystemExit(1)


if __name__ == "__main__":
    main()

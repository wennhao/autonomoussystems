import argparse
import json
import time

import paho.mqtt.client as mqtt

from assignment import assign_hungarian
from camera_input import handle_camera_frame
from path_planner import plan_straight_paths
from patterns import make_line_pattern
from state_store import StateStore


CAMERA_TOPIC = "swarm/camera/frames"
ROBOT_COMMAND_TOPIC = "swarm/robots/{robot_id}/commands"


class MqttCentralServer:
    def __init__(self, broker_host: str, broker_port: int):
        self.broker_host = broker_host
        self.broker_port = broker_port
        self.store = StateStore()
        self.sequences: dict[int, int] = {}

        self.client = self._create_client()
        self.client.on_connect = self.on_connect
        self.client.on_message = self.on_message

    def run(self) -> None:
        print(f"Connecting to MQTT broker at {self.broker_host}:{self.broker_port}")
        self.client.connect(self.broker_host, self.broker_port)
        self.client.loop_forever()

    def on_connect(self, client, userdata, flags, reason_code=None, properties=None):
        print(f"Connected to broker, subscribing to {CAMERA_TOPIC}")
        client.subscribe(CAMERA_TOPIC)

    def on_message(self, client, userdata, message):
        if message.topic != CAMERA_TOPIC:
            return

        try:
            frame = json.loads(message.payload.decode("utf-8"))
            paths = self.process_camera_frame(frame)
            self.publish_paths(paths)
        except (KeyError, TypeError, json.JSONDecodeError) as error:
            print(f"Invalid camera frame ignored: {error}")

    def process_camera_frame(self, frame: dict) -> dict[int, list[tuple[float, float]]]:
        handle_camera_frame(self.store, frame)

        now = time.time()
        active_robots = self.store.all_active(now)
        slots = make_line_pattern(0.5, 0.5, 0.2, len(active_robots))
        assignments = assign_hungarian(active_robots, slots)
        paths = plan_straight_paths(active_robots, slots, assignments)

        print(f"Processed frame {frame.get('frame_id')}: {len(active_robots)} active robots")
        return paths

    def publish_paths(self, paths: dict[int, list[tuple[float, float]]]) -> None:
        for robot_id, waypoints in paths.items():
            if not waypoints:
                continue

            waypoint_x, waypoint_y = waypoints[0]
            command = {
                "timestamp": time.time(),
                "robot_id": robot_id,
                "command": "goto",
                "waypoint": {
                    "x": waypoint_x,
                    "y": waypoint_y,
                },
                "sequence": self._next_sequence(robot_id),
            }

            topic = ROBOT_COMMAND_TOPIC.format(robot_id=robot_id)
            self.client.publish(topic, json.dumps(command))
            print(f"Published command for robot {robot_id} to {topic}")

    def _next_sequence(self, robot_id: int) -> int:
        sequence = self.sequences.get(robot_id, 0) + 1
        self.sequences[robot_id] = sequence
        return sequence

    @staticmethod
    def _create_client():
        if hasattr(mqtt, "CallbackAPIVersion"):
            return mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        return mqtt.Client()


def parse_args():
    parser = argparse.ArgumentParser(description="MQTT entrypoint for the central server.")
    parser.add_argument("--host", default="localhost", help="MQTT broker host")
    parser.add_argument("--port", default=1883, type=int, help="MQTT broker port")
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    server = MqttCentralServer(args.host, args.port)
    server.run()

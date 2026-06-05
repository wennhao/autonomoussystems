from models import Pose
from state_store import StateStore


def handle_camera_frame(store: StateStore, frame: dict) -> None:
    frame_time = frame["timestamp"]

    for robot in frame["robots"]:
        pose = Pose(
            x=robot["x"],
            y=robot["y"],
            theta=robot["theta"],
            confidence=robot.get("confidence"),
        )
        robot_id = robot["robot_id"]
        store.update(robot_id, pose, frame_time)

"""Robot state: the core data types, the live store, and the camera-frame parser.

Three tightly-coupled concerns that were previously split across models.py,
state_store.py and camera_input.py:

- `Pose` / `RobotState` — the data the whole pipeline passes around.
- `StateStore` — the in-memory record of where each robot was last seen, with a
  0.5 s "lost" threshold.
- `handle_camera_frame` — turn one decoded camera frame (a dict) into `Pose`
  updates in the store. This is the pipeline's entry step.
"""

from dataclasses import dataclass
from typing import Optional


LOST_AFTER = 0.5  # seconds; a robot not seen within this window is marked lost


@dataclass
class Pose:
    x: float
    y: float
    theta: float
    confidence: Optional[float] = None


@dataclass
class RobotState:
    robot_id: int
    pose: Pose
    last_seen: float
    lost: bool = False


class StateStore:
    def __init__(self):
        self.robots: dict[int, RobotState] = {}

    def update(self, robot_id: int, pose: Pose, timestamp: float) -> None:
        self.robots[robot_id] = RobotState(robot_id, pose, timestamp)

    def get(self, robot_id: int) -> Optional[RobotState]:
        return self.robots.get(robot_id)

    def all_active(self, now: float) -> list[RobotState]:
        active = []

        for robot in self.robots.values():
            if now - robot.last_seen < LOST_AFTER:
                active.append(robot)
                robot.lost = False
            else:
                robot.lost = True
        return active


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

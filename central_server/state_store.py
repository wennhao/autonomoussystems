from typing import Optional

from models import Pose, RobotState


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
            if now - robot.last_seen < 0.5:
                active.append(robot)
                robot.lost = False
            else:
                robot.lost = True
        return active

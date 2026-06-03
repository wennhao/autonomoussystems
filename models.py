from dataclasses import dataclass
from typing import Optional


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

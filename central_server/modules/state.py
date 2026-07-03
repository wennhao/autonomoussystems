"""Robot state: the core data types, the live store, and the camera-frame parser.

Three tightly-coupled concerns that were previously split across models.py,
state_store.py and camera_input.py:

- `Pose` / `RobotState` — the data the whole pipeline passes around.
- `StateStore` — the in-memory record of where each robot was last seen.
- `handle_camera_frame` — turn one decoded camera frame (a dict) into `Pose`
  updates in the store. This is the pipeline's entry step.

Robots do not expire: once a robot is seen it stays in the store (and stays
"active") until the process restarts. There is no time-based lost-detection, so
the frame `timestamp` is not required and is ignored if present.

An operator can also explicitly `ignore()` a robot/marker id (e.g. a spurious
detection or a marker that isn't actually a robot). Ignored ids are dropped
immediately and rejected on every later `update()`, so a camera that keeps
re-detecting the same marker won't bring it back. `unignore()` reverses this;
the id reappears on its next `update()` if the camera is still reporting it.
The ignore-list is in-memory only and resets with the process, same as the
store itself.
"""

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


class StateStore:
    def __init__(self):
        self.robots: dict[int, RobotState] = {}
        self.ignored: set[int] = set()

    def update(self, robot_id: int, pose: Pose) -> None:
        if robot_id in self.ignored:
            return
        self.robots[robot_id] = RobotState(robot_id, pose)

    def get(self, robot_id: int) -> Optional[RobotState]:
        return self.robots.get(robot_id)

    def all_active(self) -> list[RobotState]:
        """Every robot the store has ever seen. Robots never expire."""
        return list(self.robots.values())

    def ignore(self, robot_id: int) -> None:
        """Block a robot/marker id and drop it from the store immediately."""
        self.ignored.add(robot_id)
        self.robots.pop(robot_id, None)

    def unignore(self, robot_id: int) -> None:
        """Allow a previously-ignored id to be tracked again on its next update()."""
        self.ignored.discard(robot_id)


def handle_camera_frame(store: StateStore, frame: dict) -> None:
    # A missing/garbled `robots` list raises to the caller (the whole frame is
    # bad). A single malformed *entry*, though, is skipped so one glitchy
    # detection can't blank every other robot's pose update for this frame.
    for robot in frame["robots"]:
        try:
            robot_id = robot["robot_id"]
            pose = Pose(
                x=robot["x"],
                y=robot["y"],
                theta=robot["theta"],
                confidence=robot.get("confidence"),
            )
        except (KeyError, TypeError):
            continue
        store.update(robot_id, pose)

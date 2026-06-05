import time

from assignment import assign_hungarian
from camera_input import handle_camera_frame
from patterns import make_line_pattern
from state_store import StateStore
from path_planner import plan_straight_paths


if __name__ == "__main__":
    store = StateStore()
    now = time.time()

    fake_frame_1 = {
        "timestamp": now,
        "frame_id": 1,
        "robots": [
            {"robot_id": 1, "x": 0.10, "y": 0.20, "theta": 0.00, "confidence": 0.95},
            {"robot_id": 2, "x": 0.50, "y": 0.25, "theta": 1.57, "confidence": 0.92},
        ],
    }

    fake_frame_2 = {
        "timestamp": now + 0.10,
        "frame_id": 2,
        "robots": [
            {"robot_id": 1, "x": 0.14, "y": 0.22, "theta": 0.05, "confidence": 0.96},
            {"robot_id": 2, "x": 0.47, "y": 0.28, "theta": 1.50, "confidence": 0.90},
            {"robot_id": 3, "x": 0.80, "y": 0.40, "theta": 3.14, "confidence": 0.88},
        ],
    }

    fake_frame_3 = {
        "timestamp": now + 0.20,
        "frame_id": 3,
        "robots": [
            {"robot_id": 1, "x": 0.20, "y": 0.24, "theta": 0.10, "confidence": 0.94},
            {"robot_id": 3, "x": 0.76, "y": 0.42, "theta": 3.10, "confidence": 0.91},
        ],
    }

    handle_camera_frame(store, fake_frame_2)

    active_robots = store.all_active(now + 0.10)
    slots = make_line_pattern(0.5, 0.5, 0.2, len(active_robots))
    assignments = assign_hungarian(active_robots, slots)

    print("active robots:", active_robots)
    print("slots:", slots)
    print("assignments:", assignments)
    paths = plan_straight_paths(active_robots, slots, assignments)
    print("paths:", paths)

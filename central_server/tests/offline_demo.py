import argparse
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'modules'))

from assignment import assign_hungarian
from path_planning import SLOT_TOLERANCE, arbitrate, encode_move, plan_straight_paths
from patterns import PatternManager
from state import StateStore, handle_camera_frame


def parse_args():
    parser = argparse.ArgumentParser(
        description="Offline harness: run the pipeline on hardcoded fake frames.")
    parser.add_argument("--pattern", default="line",
                        choices=PatternManager.KINDS, help="formation pattern")
    parser.add_argument("--center", nargs=2, type=float, default=(0.5, 0.5),
                        metavar=("X", "Y"), help="pattern centre in metres")
    parser.add_argument("--param", type=float, default=0.2,
                        help="pattern size: spacing/radius/side")
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    patterns = PatternManager(kind=args.pattern, center=tuple(args.center), param=args.param)

    store = StateStore()
    now = time.time()

    fake_frame_2 = {
        "timestamp": now + 0.10,
        "frame_id": 2,
        "robots": [
            {"robot_id": 1, "x": 0.14, "y": 0.22, "theta": 0.05, "confidence": 0.96},
            {"robot_id": 2, "x": 0.47, "y": 0.28, "theta": 1.50, "confidence": 0.90},
            {"robot_id": 3, "x": 0.80, "y": 0.40, "theta": 3.14, "confidence": 0.88},
        ],
    }

    handle_camera_frame(store, fake_frame_2)

    active_robots = store.all_active()
    slots = patterns.slots(len(active_robots))
    assignments = assign_hungarian(active_robots, slots)
    paths = plan_straight_paths(active_robots, slots, assignments)
    approved = arbitrate(active_robots, paths)

    print("pattern:", patterns.kind, "centre:", patterns.center, "param:", patterns.param)
    print("active robots:", [r.robot_id for r in active_robots])
    print("slots:", slots)
    print("assignments:", assignments)
    print("deferred by collision arbiter:", [r for r in paths if r not in approved])

    poses = {r.robot_id: r.pose for r in active_robots}
    for robot_id, waypoints in approved.items():
        turn, distance = encode_move(poses[robot_id], waypoints[0])
        # Mirror the live server: a robot already within tolerance gets no move.
        if distance <= SLOT_TOLERANCE:
            print(f"robot {robot_id} -> arrived (within {SLOT_TOLERANCE} m, no move)")
            continue
        print(f"robot {robot_id} -> move turn={turn:.4f} distance={distance:.4f}")

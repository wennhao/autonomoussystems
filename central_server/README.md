# Central server

The **centralised computer** of *Swarm Disaster* (TINLab Autonomous Systems). A
single Python process that subscribes to overhead-camera robot poses over MQTT,
assigns each robot to a formation slot (Hungarian match), plans a straight-line
path, and publishes a per-robot `move` (`turn` + `distance`) command back over
MQTT. Robots are dumb actuators — this server plans, it doesn't steer
cycle-by-cycle. Camera poses are ground truth; there's no robot status return path.

## Owned elsewhere

| Part | Owner | What it does |
|---|---|---|
| **MQTT broker** | infra | The message bus everything connects to (`mosquitto`) |
| **Camera** | camera team | Publishes poses to `swarm/camera/frames` (Unity or real ArUco) |
| **Real robots** | hardware team | Subscribe to `swarm/robots/{id}/commands`, execute moves |
| **Unity** | sim team | Both camera (publishes poses) and robot sim (consumes commands) |

Wire contract: [`docs/mqtt_protocol.md`](docs/mqtt_protocol.md) — don't change it unilaterally.

## Setup

Python 3.11+, venv at the repo root. Run from **inside `central_server/`** (flat imports).

```bash
source ../.venv/bin/activate   # from central_server/
pip install -r requirements.txt
```

## Running

```bash
python server.py --host localhost --port 1883                    # local broker
python server.py --host 192.168.1.50 --port 1883                  # shared broker
```

`--pose-source` picks which pose stream drives planning:

```bash
python server.py --host <ip> --pose-source camera                 # physical robots (default)
python server.py --host <ip> --pose-source sim                    # Unity only
python server.py --host <ip> --pose-source both --physical-robot-ids 1,2   # both, IDs kept disjoint
```

One `move` per active control robot per cycle; malformed frames are logged and
skipped. Stop with `Ctrl-C`.

### Key flags

| Flag | Default | Meaning |
|---|---:|---|
| `--pose-source camera\|sim\|both` | `camera` | Which pose topic drives planning |
| `--physical-robot-ids` | `1,2` | IDs reserved for camera poses under `both`; matching Unity poses ignored |
| `--command-interval` | `4.0` | Min seconds between move commands per robot |
| `--max-distance` | `0.0` | Max forward distance per command, metres (`0` = uncapped) |
| `--turn-deadband` | `0.18` | Min effective turn (rad) so damped corrections still move the servos |
| `--turn-gain` | `0.8` | Scale on commanded turn; `<1` steers less aggressively |
| `--heading-tolerance` | `0.20` | Heading error (rad) below which the robot drives instead of turning |
| `--drive-gain` / `--first-drive-gain` | `0.7` / `0.5` | Fraction of remaining distance driven per step / on the first move |
| `--near-radius` / `--near-delay-factor` | `0.15` / `1.5` | Close-in scaling: smaller turns, longer delay near the slot |
| `--physical-turn-bias` / `--physical-turn-sign` | `0.05` / `1` | Constant turn correction for physical robots only |
| `--pattern` / `--center X Y` / `--param` | `line` / `0.5 0.5` / `0.2` | Initial formation, centre, size |
| `--no-cli` | off | Disable the interactive operator console |

Robots within `SLOT_TOLERANCE` (5 cm) of their slot are excluded from collision
arbitration so a parked robot can't indefinitely defer a moving one.

### Topics

| Direction | Topic | Payload |
|---|---|---|
| Subscribe | `swarm/camera/frames` | Real camera poses, `robots[]` list (metres, radians) |
| Subscribe | `swarm/simulated/frames` | Unity poses, `coordinate_frame="arena_metres"`, radians |
| Publish | `swarm/robots/{robot_id}/commands` | `move`: `turn` (rad), `distance` (m), `sequence` |

Full schemas: [`docs/mqtt_protocol.md`](docs/mqtt_protocol.md).

## Offline demo / local test

```bash
python offline_demo.py     # plans against hardcoded fake frames, no broker needed
```

End-to-end with a local broker: start `mosquitto`, `server.py`, `mosquitto_sub`
on `swarm/robots/1/commands`, then `mosquitto_pub` a frame to `swarm/camera/frames`.
No timestamp needed. On Windows, pipe JSON to `mosquitto_pub -s` (not `-m`, which
strips quotes from native-exe args). No test suite, linter, or build step.

## Operator console

Running `server.py` without `--no-cli` opens a `swarm>` console driving the
whole loop, including the camera. Type `help` for the full list.

| Command | Does |
|---|---|
| `camera start <src> [aruco\|demo]` / `camera stop` / `camera` | Launch / stop / show camera status |
| `camera check <url>` | Test a stream without publishing |
| `calib` | Arena calibration status |
| `line\|circle\|triangle [size]`, `center <x> <y>` | Choose formation, replans immediately |
| `robots` | Per-robot table: position, slot, distance, ETA, state |
| `expect [id ...]` / `health` | Set expected robots / one-shot health check |
| `dashboard` (`watch`) | Live full-screen dashboard, `q` to exit |
| `stop`, `start`, `quit` | Halt all / pause / resume / shut down |

Prefer a window? `python server_gui.py` runs the same server with a top-down
arena canvas and Line/Circle/Triangle controls.

## Pipeline

```
camera frame (dict)
  → state.handle_camera_frame              # parse JSON → Pose, write to StateStore
  → state.StateStore.all_active()          # every robot ever seen; robots never expire
  → patterns.PatternManager.slots          # target slot coordinates for N robots
  → assignment.assign_hungarian            # robot_id → slot index (optimal, Euclidean)
  → path_planning.plan_straight_paths      # robot_id → [target slot]
  → path_planning.arbitrate                # drop moves predicted to collide this tick
  → path_planning.encode_move + publish    # world waypoint → body-relative (turn, distance)
```

Core types (`state.py`): `Pose(x, y, theta, confidence?)`, `RobotState(robot_id, pose)`.

## Design docs

- [`docs/central_computer_design_overview.md`](docs/central_computer_design_overview.md) — **start here.** Component model, lifecycle, schemas (authoritative)
- [`docs/mqtt_protocol.md`](docs/mqtt_protocol.md) — the wire contract with camera/robot/Unity teams
- [`docs/`](docs/README.md) — hands-on test walkthroughs (connect → camera+server → ArUco → end-to-end → operator console) plus [`docs/05_integration_checklist.md`](docs/05_integration_checklist.md) for cross-team gotchas before a live demo

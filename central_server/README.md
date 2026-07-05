# Central server

The **centralised computer** of *Swarm Disaster* (TINLab Autonomous Systems).
A single Python process that:

1. subscribes to overhead-camera robot poses over MQTT,
2. assigns each robot to a slot in a target formation (optimal Hungarian match),
3. plans a straight-line path to that slot, and
4. publishes a per-robot `move` (`turn` + `distance`) command back over MQTT.

Robots are dumb actuators (own "turn, then drive" controller) — this server
only plans, never steers cycle-by-cycle. Camera poses are treated as ground
truth; there's no robot status return path.

## Not in this folder (other teams)

You only need a broker address to talk to these — owned and run elsewhere:

| Part | Owner | What it does |
|---|---|---|
| **MQTT broker** | infra | The message bus everything connects to (e.g. `mosquitto`). |
| **Camera** | camera team | Publishes robot poses to `swarm/camera/frames`. Can be Unity or the real ArUco overhead camera. |
| **Real robots** | hardware team | Subscribe to `swarm/robots/{id}/commands` and execute moves. |
| **Unity** | sim team | Acts as both camera (publishes poses) and robot simulator (consumes commands). |

Wire contract: [`docs/mqtt_protocol.md`](docs/mqtt_protocol.md) — don't change it unilaterally.

## Setup

Python 3.11+. Virtualenv expected at the **repo root** (`../.venv`).

```bash
# from the repo root
source .venv/bin/activate
# paho-mqtt, scipy, opencv-contrib-python, numpy, websockets, rich
pip install -r central_server/requirements.txt
```

Run from **inside `central_server/`** (modules use flat imports, e.g. `from assignment import ...`):

```bash
cd central_server
```

## Connecting to MQTT

Point at whichever broker the team is using:

```bash
# local broker on this machine
python server.py --host localhost --port 1883

# shared broker elsewhere — use the broker machine's IP
python server.py --host 192.168.1.50 --port 1883
```

| Flag | Default | Meaning |
|---|---|---|
| `--host` | `localhost` | Broker hostname or IP |
| `--port` | `1883` | Broker port |

The server subscribes to both pose topics (so the GUI can show available
sources) but only `--pose-source` drives planning. One `move` command is
published per active control robot each cycle; frames and commands are logged
to stdout. Stop with `Ctrl-C`. Malformed pose frames are logged and skipped —
the server keeps running.

## Run modes

Use `--pose-source` to choose which pose stream controls the planner.

### Physical robots only (default, safest for hardware)

Real ArUco camera on `swarm/camera/frames`.

```bash
python server.py --host 10.115.135.100 --port 1883 --pose-source camera
python server_gui.py --host 10.115.135.100 --port 1883 --pose-source camera
```

### Unity / simulated robots only

Unity poses on `swarm/simulated/frames` drive planning; camera frames are still subscribed for display.

```bash
python server.py --host 10.115.135.100 --port 1883 --pose-source sim
python server_gui.py --host 10.115.135.100 --port 1883 --pose-source sim
```

### Physical + Unity together

Both camera and Unity poses act as control robots — keep IDs unique across both.
By default IDs `1` and `2` are reserved for physical robots, so Unity poses
with those IDs are ignored before they can overwrite real camera poses.

```bash
python server.py --host 10.115.135.100 --port 1883 --pose-source both --physical-robot-ids 1,2
python server_gui.py --host 10.115.135.100 --port 1883 --pose-source both --physical-robot-ids 1,2
```

- Sim-only run needing IDs `1`/`2`? Use `--pose-source sim` instead.
- To disable the reserved-ID filter while using `both`, pass an empty value:
  `--physical-robot-ids ""`

### Control and tuning flags

| Flag | Default | Meaning |
|---|---:|---|
| `--pose-source camera\|sim\|both` | `camera` | Which pose topic controls planning. |
| `--physical-robot-ids` | `1,2` | IDs reserved for real camera poses when `--pose-source both`; matching Unity poses are ignored. |
| `--command-interval` | `4.0` | Minimum seconds between move commands per robot. Higher waits longer for a fresh camera frame before re-adjusting; decrease for faster sim. |
| `--max-distance` | `0.0` | Maximum forward distance, in metres, sent in one command; `0` disables the cap. |
| `--turn-deadband` | `0.18` | Minimum effective turn in radians during the heading phase (floor so a damped correction still moves the servos). |
| `--turn-gain` | `0.8` | Scale factor applied to each commanded turn; `<1` steers less aggressively, `1` disables damping. |
| `--heading-tolerance` | `0.20` | Accepted heading error in radians: above it the robot turns in place (no drive), within it it drives straight. The robot alternates turn / drive each cycle until aligned. |
| `--drive-gain` | `0.7` | Fraction of the remaining distance driven per step; `<1` shrinks each move as the robot approaches, cutting overshoot. |
| `--first-drive-gain` | `0.5` | Fraction of the remaining distance for the **first** drive of a journey (after arrival or a pattern change); tempers the long opening shot. |
| `--near-radius` | `0.15` | Distance in metres under which close-in scaling applies (smaller turns, longer delay); `0` disables. |
| `--near-delay-factor` | `1.5` | Command-interval multiplier reached on the slot; scales from `1x` at `near-radius` up to this on target. |
| `--physical-turn-bias` | `0.05` | Constant turn bias in radians added for physical robot IDs only (positive = steer left/CCW to correct a rightward landing drift). |
| `--physical-turn-sign` | `1` | Turn multiplier for physical robot IDs; use `-1` only for firmware that turns clockwise on a positive turn. |
| `--sim-unity-bounds MIN_X MAX_X MIN_Z MAX_Z` | `-40 40 -40 40` | Legacy Unity world bounds used only if Unity frames are not already in arena metres. |
| `--calibration` | `camera/calibration/arena_calibration.json` | Arena calibration file used for camera status and legacy Unity scaling. |
| `--pattern line\|circle\|triangle` | `line` | Initial formation pattern. |
| `--center X Y` | `0.5 0.5` | Initial formation centre in arena metres. |
| `--param VALUE` | `0.2` | Pattern size: line spacing, circle radius, or triangle side. |
| `--no-cli` | off | Run `server.py` without the interactive operator console. |

Each move command carries turn + distance; the robot (firmware and Unity
alike) turns in place first, then drives. Robots already within
`SLOT_TOLERANCE` of their slot are excluded from collision arbitration, so a
parked robot can't indefinitely defer a moving one. For Unity-only testing,
reduce the delay:

```bash
python server.py --host 10.115.135.100 --pose-source sim --command-interval 1.0
```

### Topics

| Direction | Topic | Payload |
|---|---|---|
| Subscribe | `swarm/camera/frames` | Real camera poses, all physical robots in a `robots[]` list (metres, `theta` in radians). |
| Subscribe | `swarm/simulated/frames` | Unity simulated poses. Current Unity should publish `coordinate_frame="arena_metres"` and radians. |
| Publish | `swarm/robots/{robot_id}/commands` | One `move` per robot: `turn` (rad), `distance` (m), monotonic `sequence`. |

Full schemas: [`docs/mqtt_protocol.md`](docs/mqtt_protocol.md).

## Offline demo (no broker needed)

Runs the planning pipeline on hardcoded fake frames and prints the result:

```bash
python offline_demo.py
```

## End-to-end local test

Whole loop on your machine with a local broker (`mosquitto` must be installed):

```bash
mosquitto -v                                                    # terminal 1: broker
python server.py --host localhost --port 1883            # terminal 2: this server
mosquitto_sub -h localhost -t swarm/robots/1/commands           # terminal 3: watch output
mosquitto_pub -h localhost -t swarm/camera/frames \
  -m '{"frame_id":1,"robots":[{"robot_id":1,"x":0.1,"y":0.2,"theta":0.0,"confidence":0.95}]}'   # terminal 4: inject a frame
```

No timestamp needed — robots never expire, any frame is accepted as-is. On
Windows PowerShell, pipe the JSON to `mosquitto_pub -s` instead of `-m` (which
strips double quotes from native-exe arguments).

There is no test suite, linter, or build step.

## Operator console

Running `server.py` without `--no-cli` opens an interactive console (`swarm>`)
that controls the whole loop — including the camera — from one terminal.
Type `help` for the full list. Highlights:

| Command | Does |
|---|---|
| `camera start <src> [aruco\|demo]` | Launch the camera publisher (defaults to `aruco` if calibrated, else `demo`) |
| `camera stop` / `camera` | Stop it / show camera process + frame status (fps, last seen) |
| `camera check <url>` | Test a stream is reachable without publishing |
| `calib` | Show arena calibration status (from `--calibration`, default `camera/arena_calibration.json`) |
| `line\|circle\|triangle [size]`, `center <x> <y>` | Choose the formation (replans immediately) |
| `robots` | Per-robot table: position, assigned slot, distance-to-slot, ETA, state |
| `expect [id ...]` | Set which robot ids you expect, for the health check |
| `health` | One-shot check: camera feed / calibration / expected robots / convergence |
| `dashboard` (alias `watch`) | Live full-screen dashboard, refreshing ~2×/sec — press `q` to exit |
| `stop`, `start`, `quit` | Halt all robots / pause / resume publishing / shut down (also stops the camera) |

Dashboard and one-shot commands render the same snapshot
(`status_snapshot.build_status`). The camera runs as a subprocess the console
manages (`camera_control.py`); output logs to `logs/camera.log`.

Prefer a window? `python server_gui.py` runs the same server with a top-down
arena canvas (robots as dots with heading arrows, target slots as numbered
rings, dashed line to each robot's slot) plus Line/Circle/Triangle controls.
See [`docs/tests/04_operator_console.md`](docs/tests/04_operator_console.md) §C.

## Pipeline

`server.MqttCentralServer` drives the live path; `offline_demo.py` calls the same
steps directly:

```
camera frame (dict)
  → state.handle_camera_frame              # parse JSON robots → Pose, write to StateStore
  → state.StateStore.all_active()          # every robot ever seen; robots never expire
  → patterns.PatternManager.slots          # generate target slot coordinates for N robots
  → assignment.assign_hungarian            # map robot_id → slot index (optimal, Euclidean cost)
  → path_planning.plan_straight_paths      # robot_id → [target slot] (single waypoint)
  → path_planning.arbitrate                # drop moves predicted to collide this tick
  → path_planning.encode_move + publish    # world waypoint → body-relative (turn, distance), emit move
```

Core data types in `state.py`: `Pose(x, y, theta, confidence?)` and `RobotState(robot_id, pose)`.

## Design docs

Read before architectural changes — they explain *why* each choice was made:

- [`docs/central_computer_design_overview.md`](docs/central_computer_design_overview.md) — **start here.** Component model and lifecycle (the authoritative current design)
- [`docs/mqtt_protocol.md`](docs/mqtt_protocol.md) — the wire contract with the camera/robot/Unity teams (don't change unilaterally)
- [`docs/centralised_computer_research.md`](docs/centralised_computer_research.md) — the original trade-off study. **Historical:** its control-model recommendation (waypoint/`goto`) was superseded by relative-move; the design overview is current
- [`docs/tests/`](docs/tests/README.md) — hands-on test suite (connect → camera+server → ArUco → full end-to-end → operator console), plus [`docs/tests/05_integration_checklist.md`](docs/tests/05_integration_checklist.md) for the cross-team hardware/Unity gotchas to watch before a live demo

# Central server

The **centralised computer** of *Swarm Disaster* (TINLab Autonomous Systems).
A single Python process that:

1. subscribes to overhead-camera robot poses over MQTT,
2. assigns each robot to a slot in a target formation (optimal Hungarian match),
3. plans a straight-line path to that slot, and
4. publishes a per-robot `move` (`turn` + `distance`) command back over MQTT.

The robots are dumb actuators — they run their own "turn, then drive" controller.
This server only plans; it never steers cycle-by-cycle. Camera poses are treated
as ground truth (no robot status return path).

## Not in this folder (other teams)

This server is one piece of a larger system. The following are **owned and run by
other people** — you only need a broker address to talk to them:

| Part | Owner | What it does |
|---|---|---|
| **MQTT broker** | infra | The message bus everything connects to (e.g. `mosquitto`). |
| **Camera** | camera team | Publishes robot poses to `swarm/camera/frames`. Can be Unity or the real ArUco overhead camera. |
| **Real robots** | hardware team | Subscribe to `swarm/robots/{id}/commands` and execute moves. |
| **Unity** | sim team | Acts as both camera (publishes poses) and robot simulator (consumes commands). |

The server does not start, embed, or manage any of these. It just connects to the
broker they share. Everything the server needs to interoperate is the wire
contract in [`docs/mqtt_protocol.md`](docs/mqtt_protocol.md) — that file is the
agreement; do not change it unilaterally.

## Setup

Python 3.11+ (developed and tested on 3.11; see design overview §7 for the choice).
A virtualenv is expected at the **repo root** (`../.venv`).

```bash
# from the repo root
source .venv/bin/activate
# paho-mqtt, scipy, opencv-contrib-python, numpy, websockets, rich
pip install -r central_server/requirements.txt
```

Run everything from **inside `central_server/`** — the modules use flat imports
(`from assignment import ...`), so that has to be the working directory.

```bash
cd central_server
```

## Connecting to MQTT

Point the server at whichever broker the rest of the team is using.

```bash
# local broker on this machine
python3 server.py --host localhost --port 1883

# shared broker elsewhere — use the broker machine's IP
python3 server.py --host 192.168.1.50 --port 1883
```

| Flag | Default | Meaning |
|---|---|---|
| `--host` | `localhost` | Broker hostname or IP |
| `--port` | `1883` | Broker port |

On connect the server subscribes to `swarm/camera/frames` and, for every frame it
receives, publishes one command per active robot to `swarm/robots/{robot_id}/commands`.
It logs each frame and each published command to stdout. Stop with `Ctrl-C`.

Malformed camera frames are logged and skipped — the server keeps running.

### Topics

| Direction | Topic | Payload |
|---|---|---|
| Subscribe | `swarm/camera/frames` | One JSON message per frame, all robots in a `robots[]` list (metres, `theta` in radians). |
| Publish | `swarm/robots/{robot_id}/commands` | One `move` per robot: `turn` (rad), `distance` (m), monotonic `sequence`. |

Full schemas and field semantics: [`docs/mqtt_protocol.md`](docs/mqtt_protocol.md).

## Offline demo (no broker needed)

`offline_demo.py` runs the same planning pipeline on hardcoded fake frames and
prints the result — useful for exercising assignment/planning without any MQTT setup:

```bash
python3 offline_demo.py
```

## End-to-end local test

If you want to run the whole loop on your own machine with a local broker
(`mosquitto` must be installed):

```bash
mosquitto -v                                                    # terminal 1: broker
python3 server.py --host localhost --port 1883           # terminal 2: this server
mosquitto_sub -h localhost -t swarm/robots/1/commands           # terminal 3: watch output
mosquitto_pub -h localhost -t swarm/camera/frames \
  -m '{"frame_id":1,"robots":[{"robot_id":1,"x":0.1,"y":0.2,"theta":0.0,"confidence":0.95}]}'   # terminal 4: inject a frame
```

No timestamp is needed — robots never expire, so any frame is accepted as-is.
(On Windows PowerShell, pipe the JSON to `mosquitto_pub -s` instead of `-m`,
which strips the double quotes from native-exe arguments.)

There is no test suite, linter, or build step.

## Operator console

Running `server.py` without `--no-cli` opens an interactive console (`swarm>`)
that controls the whole loop from one terminal — including launching the camera.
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
| `halt`, `stop`, `start`, `quit` | Halt all robots / pause / resume publishing / shut down (also stops the camera) |

The dashboard and one-shot commands all render the same snapshot
(`status_snapshot.build_status`). The camera runs as a separate subprocess the
console manages (`camera_control.py`); its output is logged to `logs/camera.log`.

Prefer a window? `python server_gui.py` runs the same server with a **top-down
arena canvas** (robots as dots with heading arrows, target slots as numbered
rings, dashed line to each robot's slot) plus the Line/Circle/Triangle controls —
a graphical alternative to the terminal console. See
[`docs/tests/04_operator_console.md`](docs/tests/04_operator_console.md) §C.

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

Each step is a plain, swappable module. Core data types live in `state.py`:
`Pose(x, y, theta, confidence?)` and `RobotState(robot_id, pose)`.

## Design docs

Read these before architectural changes — they explain *why* each choice was made:

- [`docs/central_computer_design_overview.md`](docs/central_computer_design_overview.md) — **start here.** Component model and lifecycle (the authoritative current design)
- [`docs/mqtt_protocol.md`](docs/mqtt_protocol.md) — the wire contract with the camera/robot/Unity teams (don't change unilaterally)
- [`docs/centralised_computer_research.md`](docs/centralised_computer_research.md) — the original trade-off study. **Historical:** its control-model recommendation (waypoint/`goto`) was superseded by relative-move; the design overview is current
- [`docs/tests/`](docs/tests/README.md) — hands-on test suite (connect → camera+server → ArUco → full end-to-end → operator console), plus [`docs/tests/05_integration_checklist.md`](docs/tests/05_integration_checklist.md) for the cross-team hardware/Unity gotchas to watch before a live demo

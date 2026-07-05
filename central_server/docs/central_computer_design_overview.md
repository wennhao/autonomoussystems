# Central Computer — Design Overview

**Project:** Swarm Disaster (TINLab Autonomous Systems) · **Subsystem:** Centralised computer ("the server")

Shared mental model of what the central computer does, its components, and how
it talks to the camera, physical-robot, and simulated-robot subsystems.

## 1. Locked decisions

- **Control model: relative-move.** Robots don't know where they are and have
  no compass — only the overhead camera (ArUco) knows each robot's pose,
  *including heading*. The server does all the geometry and hands each robot a
  body-relative `(turn, distance)`: rotate in place, then drive. Open-loop on
  calibrated actuators; the camera sees the result next frame and the server
  corrects. (Supersedes an earlier "absolute waypoint" plan — a robot can't
  drive to a coordinate it can't locate itself against.)
- **Architecture:** centralised — the server is the single source of planning.
- **Goal assignment:** Hungarian algorithm (`scipy.optimize.linear_sum_assignment`).
- **Path planning:** straight-line baseline, pluggable for future obstacle support.
- **Collision avoidance:** reactive predicted-collision check before issuing moves.
- **State estimation:** latest camera pose directly, no filtering in v1.
- **Language:** Python 3.11+ (see §7 for when that would change).

Open dependencies on other subsystems (transport, coordinate system, ArUco ID
allocation) are in §8.

## 2. What the server is

A single Python process. It receives robot positions from the camera, holds a
target pattern (e.g. three corners of a triangle), assigns each robot to a
slot via Hungarian, and — using the camera-measured heading — emits a
body-relative `(turn, distance)` move toward that slot. It re-checks several
times per second and reissues a corrected move when a robot drifts off-target.
It decides every move (robots can't self-localise) but doesn't stream a
motor-rate steering signal — moves are per frame/replan, not per millisecond.

## 3. Lifecycle

1. **Boot** — connect to the transport, subscribe to camera output, wait for the first frame.
2. **Discovery** — one state-store entry per detected `robot_id`. Robots never expire once seen; they stay active until the server restarts.
3. **Pattern request** — operator picks a pattern (e.g. "triangle, side 0.6 m"); the pattern manager generates target slots.
4. **Assignment** — cost matrix of Euclidean distance robot↔slot, solved via `linear_sum_assignment`.
5. **Path planning** — one waypoint per robot (the assigned slot) in arena coordinates.
6. **Collision check** — project planned paths forward; if two robots are predicted to collide within a horizon (e.g. 2 s), the one with more remaining distance waits.
7. **Command publish** — encode `turn = wrap(atan2(dy, dx) - theta)`, `distance = hypot(dy, dx)`, publish `move`. Same schema for physical and simulated robots.
8. **Steady state** — event loop; a robot outside tolerance (5 cm, `SLOT_TOLERANCE`) gets a fresh corrective move next cycle. Arrival is judged from camera pose, not any robot self-report.
9. **Re-pattern** — a new pattern request returns the cycle to step 3.

**As built (v1), two refinements were skipped deliberately, same observable effect:**
- No explicit "occupied/idle" state — arrival is just publish-time slot-tolerance gating; no "formation complete" signal yet.
- No final-orientation trim — formations only need robots at the right *spot*. The `move` schema still supports a pure rotation (`distance=0`) if ever needed.

## 4. Internal components

One process, logically separated into modules/classes (no microservices, no IPC):

| Component | Role |
|---|---|
| **Transport layer** | Wraps MQTT/sockets: inbound camera frames → state store, outbound commands → publisher |
| **State store** | Latest pose per robot: `update`, `get`, `all_active`. Never expires; no liveness timeout |
| **Trigger evaluator** | Decides whether to act this tick: pattern change, or 1 s periodic fallback. No trigger → idle tick |
| **Pattern manager** | Active pattern → slot coordinates. v1 types: line, triangle, circle |
| **Assignment solver** | Cost matrix + Hungarian → `robot_id → slot index`. Runs only when triggered |
| **Path planner** | `(start_pose, end_pose, world_state) → [waypoint, ...]`; v1 baseline is just the slot. Knows nothing about turns |
| **Collision arbiter** | Approves/defers proposed commands per tick based on predicted conflicts |
| **Command publisher** | Waypoint + current pose → body-relative `(turn, distance)`; only component that mixes plan with live heading. Per-robot `sequence` for dedup — replaying a relative move pushes the robot to the wrong place, so this matters more than under absolute targets |
| **Logger** | JSON-lines per tick: camera state, triggers, assignment, commands, errors — feeds the STR |
| **Operator interface** | CLI/GUI: pick pattern, start/stop, view state, halt-all |

## 5. Message schemas

Contracts with other subsystems (exact wire format is JSON over MQTT; field set is fixed here).

**Camera → Server**, one message per frame:

| Field | Type | Notes |
|---|---|---|
| `timestamp` | float | Accepted but ignored — not used for liveness |
| `frame_id` | int | Monotonic, for dedup/ordering |
| `robots[].robot_id` | int | ArUco marker ID |
| `robots[].x`, `.y` | float | Arena metres |
| `robots[].theta` | float | Radians, 0 = +x axis |
| `robots[].confidence` | float | 0..1, optional |

Missing robots are simply absent from `robots[]`.

**Server → Robot**, one message per robot, body-frame quantities:

| Field | Type | Notes |
|---|---|---|
| `timestamp` | float | Server clock |
| `robot_id` | int | Target robot |
| `command` | string | `"move"` or `"halt"` |
| `turn` | float | Radians, applied first, +CCW, range `(-pi, pi]`. `move` only |
| `distance` | float | Metres, after the turn, `>=0`. `move` only |
| `sequence` | int | Monotonic per robot |

`distance=0` is a pure rotation; `turn=0` is a pure drive; `halt` carries
neither. Full wire details: `mqtt_protocol.md`.

**No status return path in v1** — robots don't ack. The camera is ground
truth for both position and heading; there's no robot-side compass/odometry.

## 6. Why relative-move shapes the design

- The heading sensor lives in the camera, not the robot — so the robot needs no compass or position estimate.
- Robots implement only two calibrated open-loop primitives (rotate-by-angle, drive-by-distance) — no P-controller, no localisation.
- The loop closes at the server, at frame rate. Open-loop moves drift; expect a short burst of corrective moves per repositioning — more than "one `goto` and forget," far less than per-millisecond steering. MQTT is fine for this.
- Latency tolerance is moderate: a stale `theta` gives a slightly wrong `turn`, corrected next frame. Keep robot speed conservative if it moves fast relative to camera frame rate.
- Sequence numbers are load-bearing: replaying a relative move double-applies it (unlike an idempotent absolute `goto`).
- Python is sufficient — low rates, and the numeric work (scipy/numpy) is optimised C underneath.

## 7. Language choice

Python 3.11+: `scipy.optimize.linear_sum_assignment` for Hungarian, `numpy` for
vector math, `asyncio` for the event loop, `paho-mqtt` for transport. Server
is expected to stay in the 1000–2000 line range.

Conditions that would justify switching: sharing message types with Unity →
**C#**; control loop needing >100 Hz → **C#/Rust**; hard ROS requirement →
**C++/rclpy**; heavy real-time vision in-server → **C++**. None currently
apply. ROS specifically would be a poor fit — the server is small and robots
are dumb actuators, so ROS's integration overhead buys nothing here.

## 8. Dependencies on other subsystems

Not blockers for starting the build, but must resolve before integration:

1. **Coordinate frame & turn sign** — origin, axis orientation, and that
   `theta`/`turn` both increase CCW. Breaks silently (robot turns the wrong
   way every time) if the robot disagrees. Highest-risk item — test first.
2. **Units** — metres and radians throughout. Confirm with the team.
3. **Transport** — MQTT broker location, or raw sockets/ports.
4. **ArUco ID allocation** — who assigns IDs, and how physical vs simulated is distinguished.
5. **Robot move-primitive calibration** — rotate-by-angle and drive-by-distance; accuracy sets how much drift the server corrects.
6. **Camera frame rate** — now the correction rate of the whole loop, not just a freshness figure.
7. **Robot speed cap** — for collision math and to keep per-frame correction ahead of drift.

## 9. What the server is *not*

Not a real-time motor controller, doesn't run vision algorithms or simulate
physics, doesn't own the transport layer, and doesn't track robot hardware
health — once seen, a robot stays in the roster until the server restarts,
even if the camera stops detecting it.

## 10. Build order

State store + fake camera → pattern manager → assignment solver → path
planner (trivial baseline) → collision arbiter → command publisher to stdout
→ transport wired in → operator interface → logger/STR output. Steps 1–6
need no other subsystem and can be built while camera/robot subsystems are
still in progress.

## 11. Open items to confirm with the team

Robot owners accept the "two calibrated primitives, not a localising
controller" scope; turn-sign/coordinate-frame agreement is bench-tested before
anything else; transport, units, and ID allocation are decided; whether the
Unity team would benefit from shared C# data types.

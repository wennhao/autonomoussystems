# TODO — central_server

Status key: `[ ]` not started · `[~]` in progress · `[x]` done

---

## Core pipeline

- [x] State store — `update`, `get`, `all_active`, lost-robot threshold (500 ms)
- [x] Camera input handler — parse JSON frame, write poses to state store, swallow malformed messages
- [x] Assignment solver — Hungarian via `scipy.optimize.linear_sum_assignment`, Euclidean cost matrix
- [x] Path planner (baseline) — single straight-line waypoint per robot
- [x] Command publisher — emit command over MQTT with per-robot monotonic `sequence`
- [ ] **Relative-move encoder** — convert to the new wire contract (see `docs/mqtt_protocol.md`)
  - Code still emits the old absolute `goto {x, y}`; design is now relative `move {turn, distance}`
  - At publish time, combine the next waypoint with the robot's current pose: `turn = wrap(atan2(target_y - y, target_x - x) - theta)`, `distance = hypot(target_y - y, target_x - x)`
  - Emit `{"command": "move", "turn", "distance", "sequence", ...}`; keep `halt`
  - Robot-side obligation (other teams): two calibrated open-loop primitives — rotate-in-place by an angle, drive forward by a distance. No position estimate, no compass; camera `theta` is the only heading source. Server corrects drift on the next frame.
  - Re-issue a corrective move while the camera shows the robot outside slot tolerance (~5 cm); optional final pure-rotation (`distance` 0) to trim heading
- [ ] **Trigger evaluator** — only replan/publish when a real trigger fires, not every frame
  - Triggers: robot reached waypoint (within ~5 cm), robot lost, robot recovered, operator pattern change, 1 Hz fallback
  - Currently: `publish_paths` fires unconditionally on every camera frame
- [ ] **Collision arbiter** — stub exists (`collision_arbiter.py`) but is not wired into the pipeline
  - Project each robot's straight-line path forward in time
  - Check pairwise intersections within a configurable horizon (e.g. 2 s)
  - Defer the conflicting robot with more remaining distance; emit `halt` or `no-op` for that tick
  - Re-evaluate deferred robot on the next triggered cycle

---

## Pattern manager

- [x] Line pattern — `make_line_pattern(n, center, spacing)`
- [ ] **Triangle pattern** — equilateral, parameterised by centre `(x, y)`, side length, rotation
- [ ] **Circle pattern** — n equally-spaced points, parameterised by centre and radius
- [ ] Remove hardcoded `center=(0.5, 0.5)` and `spacing=0.2` from `main.py` and `mqtt_receiver.py` — make configurable (CLI arg or config file)

---

## Event loop

- [ ] **Replace `loop_forever` with asyncio** — current paho blocking loop is not compatible with the asyncio model described in the design overview
  - Use `asyncio`-native MQTT client or run paho in an executor
  - Camera-frame handler and trigger evaluator should both be coroutines on the same event loop

---

## Operator interface

- [ ] **Minimal CLI** for the mondelinge toets
  - Select pattern type and parameters at runtime
  - Start / stop the server
  - Request `halt-all` (broadcast `halt` to every active robot)
  - Print current assignment table (robot → slot) and robot states

---

## Logger

- [ ] **Structured JSON-lines logger** for the STR (System Test Report)
  - Per-tick log entry: timestamp, active triggers, robot poses, assignment result, approved commands, deferred commands, any errors
  - Write to a rotating file; configurable output path

---

## State estimation

- [ ] **Evaluate pose noise** during first integration tests with real camera data
  - If jitter causes assignment to flip between ticks, add hysteresis (only reassign if cost improvement > threshold)
  - If dropout causes teleport artefacts, add linear extrapolation or Kalman filter (`filterpy`)

---

## Integration / testing

- [ ] Confirm coordinate system with camera and robot teams (origin, axis orientation, units) — **including turn sign**: `theta` and command `turn` must both increase counter-clockwise, or robots turn the wrong way every move. Bench-test this first.
- [ ] Confirm robot move-primitive calibration with robot teams (rotate-by-angle, drive-by-distance accuracy) — sets how much per-move drift the server corrects
- [ ] Confirm robot speed cap (needed for collision timing math and to keep moves correctable within the camera frame rate)
- [ ] Confirm ArUco ID allocation — who assigns IDs, how server distinguishes physical from simulated
- [ ] End-to-end test with real MQTT broker, fake camera frames, and mosquitto_sub to verify output
- [ ] End-to-end test with actual camera + at least one physical robot

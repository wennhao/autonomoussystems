# TODO — central_server

Status key: `[ ]` not started · `[~]` in progress · `[x]` done

Last reviewed: 2026-06-30. The core pipeline and all v1 server components from
the design overview are now implemented. What remains is mostly **tuning,
hardening, and cross-team integration** that needs real hardware/data — plus a
few small behavioural gaps against the design.

> **Before any live demo with real robots or Unity, read
> [`docs/tests/05_integration_checklist.md`](docs/tests/05_integration_checklist.md)** —
> it collects the cross-team gotchas (turn-sign/frame agreement, command cadence,
> ID allocation, deferred-robot handling) into one pre-flight risk register.

---

## Done (built and wired into the pipeline)

- [x] State store — `update`, `get`, `all_active` (`state.py`); robots never expire (no lost-detection)
- [x] Camera input handler — parse JSON frame → `Pose`, write to store (`state.py`)
- [x] Assignment solver — Hungarian via `scipy.optimize.linear_sum_assignment`, Euclidean cost (`assignment.py`)
- [x] Path planner (baseline) — single straight-line waypoint per robot (`path_planning.py`)
- [x] Relative-move encoder — `encode_move` converts world waypoint + live pose → body-relative `(turn, distance)`, wrapped to `(-pi, pi]` (`path_planning.py`)
- [x] Command publisher — emits `move` / `halt` with per-robot monotonic `sequence`; gates on `SLOT_TOLERANCE` (0.05 m) so arrived robots stop getting moves (`server.py`)
- [x] Trigger evaluator — replans only on pattern change or 1 Hz fallback (`trigger_evaluator.py`); idle ticks do nothing
- [x] Collision arbiter — predicted closest-approach check, defers the robot with more remaining distance, re-evaluated next cycle (`path_planning.py`)
- [x] Pattern manager — line / circle / triangle, parameterised by centre + size, with a `version` counter for re-pattern detection (`patterns.py`)
- [x] Hardcoded centre/spacing removed — now `--pattern` / `--center` / `--param` CLI args, runtime-changeable
- [x] Asyncio event loop — paho on its own network thread, frames handed to an `asyncio.Queue`; frame consumer, 1 Hz fallback, and CLI run as coroutines (`server.py`)
- [x] Operator CLI — pattern switch, centre, status table, halt-all, pause/resume publishing, quit (`operator_cli.py`)
- [x] Tkinter operator GUI — same controls + live robot table; server runs on a background thread (`server_gui.py`, `start_gui.command`)
- [x] Structured JSON-lines logger — per-cycle entry (triggers, poses, assignments, commanded, deferred, errors) to a rotating file (`event_logger.py`)
- [x] Hardening (2026-06-30): pattern size validated `> 0` at the boundary (`patterns.py`, with a GUI error path); camera frame parser skips a single malformed robot entry instead of dropping the whole frame (`state.py`); `camera_aruco.py` made import-safe on Python 3.9 (`from __future__ import annotations`); offline demo mirrors the publish-time tolerance gate.

---

## Still to finish

### Behavioural gaps vs. the design overview

- [x] ~~Final orientation trim~~ — **not needed.** Formations only require robots to reach the right spots, not a target heading (confirmed 2026-06-26). The design's optional closing pure-rotation move (§3.8 / §5.2) is intentionally not implemented; `encode_move` points a robot at its slot and stops on arrival, which is correct for this requirement.
- [ ] **Slot occupied / robot idle state** — design §3.8 marks a slot "occupied" and a robot "idle" once it has arrived. Current code achieves the *effect* (distance-gated, no move sent) but keeps no explicit idle state, so it can't report "formation complete" or skip arrived robots in the arbiter. Add if the demo needs a "done" signal.
- [x] ~~**Confirm the "reached waypoint" trigger decision**~~ — recorded as a conscious deviation in the design overview changelog (v0.3, 2026-06-30) and §3.8 implementation note: publish-time tolerance gating + 1 Hz fallback replaces the "robot reached waypoint" trigger. No longer a silent mismatch.
- [ ] **Deferred robots emit nothing** — the arbiter just drops a deferred robot's command (effective no-op). Design §4.7 also allows emitting an explicit `halt`. Confirm a silent no-op is acceptable, or emit `halt` for a robot held back mid-move.

### Tuning (needs real data — placeholders right now)

- [ ] **Collision-arbiter constants** in `path_planning.py` are guesses: `SAFETY_MARGIN=0.15 m`, `ROBOT_SPEED=0.2 m/s`, `HORIZON=2.0 s`, `TIME_STEP=0.05 s`. Re-derive from the agreed robot speed cap and physical robot footprint once known.
- [ ] **Constant-speed assumption** — the arbiter projects motion at a single fixed `ROBOT_SPEED` and ignores the turn-then-drive timing (a robot spends time rotating before it moves). Revisit if predicted collisions prove inaccurate in testing.

### State estimation (pending first integration with real camera)

- [ ] **Evaluate pose noise** with real ArUco data. No filtering today — poses are used raw (design §1, "no filtering in v1").
  - If jitter flips assignments between ticks, add hysteresis (only reassign if cost improvement > threshold).
  - If dropout causes teleport artefacts, add linear extrapolation or a Kalman filter (`filterpy`).

### Tests

- [ ] **No automated tests exist.** Add unit tests for the pure functions that are easy to pin down: `patterns.*` (slot geometry), `assign_hungarian` (hand-computed cases), `encode_move` (turn wrapping / sign), `path_planning.arbitrate` (constructed conflict scenarios). These need no broker.

### Integration / cross-team (blockers before real-hardware run)

- [ ] Confirm coordinate system with camera + robot teams — origin, axis orientation, units, **and turn sign**: `theta` and command `turn` must both increase counter-clockwise or robots turn the wrong way every move (design §8.1, highest-risk item). Bench-test first.
- [ ] Confirm robot move-primitive calibration (rotate-by-angle, drive-by-distance accuracy) — sets how much per-move drift the server has to correct.
- [ ] Confirm robot speed cap — feeds the collision-timing math and keeps moves correctable within the camera frame rate.
- [ ] Confirm ArUco ID allocation — who assigns IDs, how the server tells physical from simulated robots.
- [ ] End-to-end test: real mosquitto broker + injected fake frames + `mosquitto_sub` on the command topic (procedure is in `README.md`).
- [ ] End-to-end test with the actual overhead camera + at least one physical robot.

### Housekeeping (optional)

- [ ] `central_server/camera/` (`arena_calibration.py`, `camera_aruco.py`) lives in this repo but the camera is another team's subsystem per `README.md`. Clarify whether this is our calibration helper or a stray copy; document or move it.
</invoke>

# Integration checklist — what to watch out for with Unity & real robots

Tests [00](00_demo_connect.md)–[04](04_operator_console.md) prove the server works
on its own machine with a fake or single real camera. This doc is different: it is
the **risk register for the live demo** — the things that work in isolation but
break the moment a *real camera*, *real robots*, or *Unity* join over the shared
broker. Read it before the first hardware/Unity run.

The server's planning math is internally consistent and verified
(`python offline_demo.py`). **Almost every realistic failure is at the cross-team
boundary**, not inside the server. They are ordered below by how likely they are
to wreck the demo.

Legend: 🔴 blocker · 🟠 high · 🟡 medium · 🟢 low.

---

## 🔴 1. Coordinate frame & turn sign (the #1 risk)

Design overview §8.1 calls this the highest-risk item, and it is. The server is
self-consistent: `encode_move` (`path_planning.py`) computes
`turn = atan2(dy, dx) - theta` in the **same arena frame** the camera reports
`theta` in. It breaks **silently** — no error, robots just diverge — if a consumer's
turn direction disagrees with the camera's heading convention.

The agreed convention (from `mqtt_protocol.md`, do not deviate):

| Quantity | Convention |
|---|---|
| `x`, `y` | metres, arena coordinates |
| `theta` (camera→server) | radians, **0 = +x axis, +CCW** |
| `turn` (server→robot) | radians, applied first, **+CCW**, range `(-pi, pi]` |
| `distance` | metres, forward travel **after** the turn, `>= 0` |

**What goes wrong:** if a robot treats `+turn` as clockwise while the camera
measures `theta` counter-clockwise, the robot turns the **wrong way on every move**
and walks away from its slot instead of toward it. A mirrored arena axis (common
when a homography or a Unity scene is set up left-handed) produces the same effect.

**Bench test before anything else (one robot, no formation):**

1. Place one marker/robot at a known spot, heading along +x. Confirm the camera
   publishes `theta ≈ 0`.
2. Rotate the robot/marker 90° **counter-clockwise**. Confirm `theta` goes to
   **≈ +1.57** (not −1.57). If it goes negative, the camera/arena frame is
   mirrored — fix the calibration corner order (`02_aruco_markers.md`) or the
   Unity axis, don't patch the server.
3. Put a slot directly **left** of the robot and let the server command one move.
   The robot must turn **left (CCW)**. If it turns right, the robot's turn sign is
   inverted — fix it on the robot/Unity side.

Only proceed to formations once a single robot reliably drives **toward** its slot.

---

## 🟠 2. Open-loop re-issue churn vs. robot speed

The loop re-plans and re-publishes a fresh corrective move to every not-yet-arrived
robot **~once per second** (the `fallback-1hz` trigger; `trigger_evaluator.py`,
`server.py`). Each move is open-loop "turn, then drive" computed from the latest
camera pose.

**What goes wrong:** with the placeholder `ROBOT_SPEED = 0.2 m/s`
(`path_planning.py`) a 0.4 m move takes ~2 s — so the robot gets a **new** command
mid-move, every second, derived from an in-transit pose. If the robot firmware
**restarts** its motion on each new command, it re-turns and zig-zags and may never
settle, even though the math is correct.

**Mitigations / things to test:**
- Measure how long a real robot takes to execute a typical move; compare to the
  1 s cycle. If moves take ≫ 1 s, robots will churn.
- Keep robots **slow and moves short** so a move completes within ~1 cycle, or
  raise `TriggerEvaluator.fallback_interval` so corrections are less frequent.
- Decide robot-side behaviour: ideally the robot finishes its current move (or at
  least its current turn) before applying the next, rather than hard-restarting.
- It **will** converge eventually (every command targets the fixed slot); the risk
  is it looking broken on stage. Test the cadence, don't assume.

---

## 🟠 3. Deferred robots are not actually stopped

The collision arbiter (`path_planning.arbitrate`) **drops** the losing robot's
command for the tick — it publishes nothing. But there is no status return path, so
a robot that was already moving from a *previous* command **keeps driving toward the
collision**. "The one with more remaining distance waits" only holds if that robot
was at rest.

**Decision needed (flagged in `TODO.md`):** for real robots, consider emitting an
explicit `halt` to a previously-commanded, now-deferred robot so it actually stops.
The `halt` command already exists (`server._publish_halt`); it is just not wired
into the arbiter path. Until then, treat collision avoidance as **best-effort** and
keep slot spacing larger than the robot footprint so crossings are rare.

---

## 🟡 4. Assignment jitter under real pose noise

Slots are regenerated and the Hungarian solve re-runs every cycle on **raw,
unfiltered** poses (design §1, "no filtering in v1"). Two robots near-equidistant
to two slots can have their assignment **flip tick-to-tick** as ArUco noise jitters
the poses, so robots oscillate / turn back and forth.

- Watch for it on the dashboard (`state` flipping, `dist` not trending down).
- Mitigation (in `TODO.md`): assignment hysteresis — only reassign if the new
  matching beats the current one by more than a threshold. Have it ready if jitter
  shows up; not needed if poses are clean.

---

## 🟡 5. Formation centre / size vs. arena bounds

The default is `--center 0.5 0.5 --param 0.2` (`server.py`), but the committed
calibration (`camera/arena_calibration.json`) is a **0.47 × 0.47 m** arena — so the
default centre sits **outside** the calibrated arena and slots land off the mat.
Robots then get driven out of camera view, lose detection, and freeze.

- Set `--center` / `--param` to fit the **real** arena (e.g. centre it and keep
  `param` small enough that every slot stays inside the bounds). The operator
  console (`center x y`, `line|circle|triangle <size>`) changes it live.
- Recalibrate (`02_aruco_markers.md`) if the camera has moved since the committed
  `arena_calibration.json` was made.
- For Unity: confirm **1 Unity world unit = 1 metre**, or the centre/size are in the
  wrong scale.

---

## 🟡 6. Robot ID allocation (sim + real on one broker)

The state store keys on `robot_id` (`state.py`). If Unity sim robots and real
robots publish **overlapping IDs** into the same `swarm/camera/frames`, they collide
in the store and the server can't tell them apart (design §8.4, still open).

- Allocate **disjoint ID ranges** before a mixed run (e.g. real robots 0–9, sim
  robots 10–19). ArUco robot IDs must stay **below `--ref-id-threshold`** (default
  100; ≥100 are arena-corner markers).
- Agree who hands out IDs.

---

## 🟡 7. The consumer must honour `sequence` and execute the latest move

Design §6 stresses this is **load-bearing for relative moves**: replaying a relative
move double-applies it (unlike an absolute `goto`, which is idempotent). The server
emits a monotonic `sequence` per robot and re-issues a fresh move ~1×/s.

- The robot/Unity side must **execute only the latest move and drop older/duplicate
  `sequence` values** — not queue them. A consumer that queues every move builds a
  growing backlog of stale commands and lags badly.
- The server publishes at MQTT **QoS 0** (`server._publish`), so the broker won't
  redeliver; a dropped command is simply corrected by the next ~1 s cycle. If you
  switch to QoS 1 for reliability, the `sequence` drop on the consumer becomes even
  more important (QoS 1 can redeliver duplicates).

---

## 🟢 8. "Robots never expire" — occlusion & removal

Once seen, a robot stays active until the server restarts (design §9). If a marker
is occluded or a robot is removed mid-demo, the server keeps commanding its
last-known slot, and the formation count won't shrink (slots stay sized for N).
This is by design, but know it so it doesn't surprise you live — to clear a robot
from the roster you **restart the server**.

---

## Unity-specific quick checklist

Unity acts as **both** camera (publishes poses) and robots (consumes commands). Before a joint run, confirm with the sim team:

- [ ] Publishes to `swarm/camera/frames` with exactly
      `{frame_id, robots:[{robot_id, x, y, theta, confidence?}]}`.
- [ ] `x`, `y` in **metres** (1 unit = 1 m); `theta` in **radians**, 0 = +x, **+CCW**
      (Unity is left-handed and degrees by default — convert on Unity's side).
- [ ] Subscribes to `swarm/robots/{id}/commands`; parses `{command, turn, distance, sequence}`.
- [ ] Executes **turn first (+CCW), then drive `distance` forward**, then stop.
- [ ] Applies only the **latest `sequence`** per robot (see §7).
- [ ] Robot IDs don't collide with real robots (§6).

## Real-robot-specific quick checklist

- [ ] Two calibrated open-loop primitives exist: **rotate-by-angle** and
      **drive-by-distance** (design §8.5). Note their accuracy — it sets how much
      drift the server has to correct.
- [ ] Marker mounted so the marker's **top edge points in the robot's forward/drive
      direction** (the camera derives `theta` from the marker's top edge,
      `camera_aruco.compute_arena_pose`).
- [ ] Turn sign verified by the §1 bench test.
- [ ] Speed cap agreed and fed into `ROBOT_SPEED` / the collision constants
      (`path_planning.py`, currently placeholders — §2, §3).

---

## 10-minute pre-demo smoke test (run in this order)

1. **Broker up**, server up (`00_demo_connect.md`). Camera dot goes ● on the
   dashboard.
2. **One robot, turn-sign bench test** (§1). Single robot drives toward one slot.
   *Do not skip this — it catches the #1 failure.*
3. **Two robots, a line**, well inside the arena (§5). Both converge; `dist` trends
   to 0 on the dashboard; commands stop within 5 cm.
4. **Re-pattern live** (`triangle`, `circle` from the console). Every robot
   re-targets.
5. **Add a robot** mid-run — within ~1 s it joins and the formation re-solves.
6. **Halt** from the console stops everything. This is your stage kill-switch.

If 1–3 pass, the demo's core works. 4–6 are the things that make it look polished.

---

## Cross-references

- `mqtt_protocol.md` — the wire contract (units, topics, schema).
- `central_computer_design_overview.md` §8 — full list of cross-team dependencies.
- `../../TODO.md` — open tuning/hardening items (collision constants, hysteresis,
  halt-on-defer, "formation complete" signal).

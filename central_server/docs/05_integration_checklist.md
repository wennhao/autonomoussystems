# Integration checklist — what to watch out for with Unity & real robots

Tests [00](00_demo_connect.md)–[04](04_operator_console.md) prove the server
works alone with a fake or single real camera. This is the **risk register for
the live demo** — things that work in isolation but break once a *real
camera*, *real robots*, or *Unity* join over the shared broker. Read before
the first hardware/Unity run.

The server's planning math is self-consistent and verified
(`python offline_demo.py`). Almost every realistic failure is at the
**cross-team boundary**. Ordered by how likely each is to wreck the demo,
tagged by severity: blocker, high, medium, low.

## 1. [Blocker] Coordinate frame & turn sign — the #1 risk

`encode_move` computes `turn = atan2(dy, dx) - theta` in the same frame the
camera reports `theta`. It breaks **silently** — no error, robots just
diverge — if a consumer's turn direction disagrees with the camera's heading
convention.

| Quantity | Convention |
|---|---|
| `x`, `y` | metres, arena coordinates |
| `theta` (camera→server) | radians, 0 = +x axis, **+CCW** |
| `turn` (server→robot) | radians, applied first, **+CCW**, range `(-pi, pi]` |
| `distance` | metres, forward, after the turn, `>=0` |

If a robot treats `+turn` as clockwise while the camera measures CCW, it turns
the **wrong way on every move**. A mirrored arena axis (left-handed homography
or Unity scene) produces the same effect.

**Bench test before anything else** (one robot, no formation): place a marker
heading along +x, confirm `theta ≈ 0`. Rotate it 90° CCW, confirm `theta → +1.57`
(not −1.57) — if negative, the frame is mirrored, fix calibration/Unity axis,
don't patch the server. Put a slot directly left of the robot; it must turn
**left**. If it turns right, the robot's turn sign is inverted — fix it robot-side.

Only move to formations once a single robot reliably drives **toward** its slot.

## 2. [High] Open-loop re-issue churn vs. robot speed

The loop re-plans ~once/sec (`fallback-1hz`). With the placeholder
`ROBOT_SPEED = 0.2 m/s`, a 0.4 m move takes ~2 s, so the robot gets a **new**
command mid-move. If firmware restarts motion on each new command, it may
zig-zag and never settle even though the math is correct.

Test: measure how long a real move takes vs. the 1 s cycle. Keep moves short,
or raise `TriggerEvaluator.fallback_interval`. Ideally the robot finishes its
current turn before applying the next. It **will** converge eventually — the
risk is looking broken on stage.

## 3. [High] Deferred robots are not actually stopped

The collision arbiter drops the losing robot's command for the tick, but a
robot already moving from a *previous* command **keeps driving** — there's no
status return path to know otherwise. "More remaining distance waits" only
holds if that robot was at rest.

For real robots, consider emitting an explicit `halt` to a deferred robot that
was already moving (`server._publish_halt` exists but isn't wired into the
arbiter path). Until then, treat collision avoidance as best-effort and keep
slot spacing larger than the robot footprint.

## 4. [Medium] Assignment jitter under real pose noise

Slots and the Hungarian solve rerun every cycle on **raw, unfiltered** poses.
Two robots near-equidistant to two slots can flip assignment tick-to-tick as
ArUco noise jitters the poses, causing oscillation. Watch the dashboard for
`state` flipping / `dist` not trending down; add assignment hysteresis if it shows up.

## 5. [Medium] Formation centre/size vs. arena bounds

Default `--center 0.5 0.5 --param 0.2`, but a committed calibration may be a
smaller arena (e.g. 0.47×0.47 m) — the default centre then sits **outside**
it and slots land off the mat, driving robots out of camera view. Set
`--center`/`--param` to fit the real arena (adjustable live from the operator
console); recalibrate if the camera moved. For Unity, confirm 1 world unit = 1 metre.

## 6. [Medium] Robot ID allocation (sim + real on one broker)

The state store keys on `robot_id`. Overlapping IDs between Unity and real
robots collide in the store. Allocate disjoint ranges before a mixed run (e.g.
real 0–9, sim 10–19); ArUco robot IDs must stay below `--ref-id-threshold`
(default 100 — ≥100 are corner markers).

## 7. [Medium] Consumers must honour `sequence` and execute the latest move

Replaying a relative move double-applies it (unlike an idempotent absolute
`goto`). The server emits a monotonic `sequence` and re-issues ~1×/s — the
robot/Unity side must execute only the **latest** sequence and drop stale
ones, not queue them. Published at MQTT QoS 0, so a dropped command is simply
corrected next cycle; switching to QoS 1 makes the sequence-drop even more important.

## 8. [Low] "Robots never expire" — occlusion & removal

Once seen, a robot stays active until the server restarts. An occluded or
removed marker keeps getting commanded to its last-known slot, and the
formation count won't shrink. By design — restart the server to clear the roster.

## Unity-specific checklist

- [ ] Publishes `swarm/camera/frames` as `{frame_id, robots:[{robot_id, x, y, theta, confidence?}]}`
- [ ] `x`,`y` in metres, `theta` in radians, 0 = +x, +CCW (Unity is left-handed/degrees by default — convert)
- [ ] Subscribes `swarm/robots/{id}/commands`; parses `{command, turn, distance, sequence}`
- [ ] Turns first (+CCW), then drives, then stops
- [ ] Applies only the latest `sequence` per robot
- [ ] Robot IDs don't collide with real robots

## Real-robot-specific checklist

- [ ] Two calibrated open-loop primitives exist: rotate-by-angle, drive-by-distance
- [ ] Marker's top edge points in the robot's forward direction (camera derives `theta` from it)
- [ ] Turn sign verified by the §1 bench test
- [ ] Speed cap agreed and fed into `ROBOT_SPEED` / collision constants

## 10-minute pre-demo smoke test

1. Broker + server up ([00](00_demo_connect.md)) — camera dot ●.
2. **Turn-sign bench test** (§1) — one robot drives toward one slot. Don't skip this.
3. Two robots on a line, well inside the arena — both converge, `dist → 0`, commands stop within 5 cm.
4. Re-pattern live (triangle/circle) — every robot re-targets.
5. Add a robot mid-run — joins within ~1 s, formation re-solves.
6. Halt from the console stops everything — the stage kill-switch.

If 1–3 pass, the demo's core works; 4–6 make it look polished.

## Cross-references

- [`mqtt_protocol.md`](mqtt_protocol.md) — the wire contract
- [`central_computer_design_overview.md`](central_computer_design_overview.md) §8 — cross-team dependencies

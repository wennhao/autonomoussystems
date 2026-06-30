# Central Computer — Design Overview

**Project:** Swarm Disaster (TINLab Autonomous Systems)
**Subsystem:** Centralised computer ("the server")
**Status:** Draft v0.1
**Audience:** Project team and docent
**Purpose:** Provide a shared mental model of what the central computer does, what its components are, and how it interacts with the camera, physical-robot, and simulated-robot subsystems. This document assumes the design decisions from the research document have been accepted.

---

## 1. Locked decisions (from research document)

- **Control model:** Relative-move mode. The robots do not know where they are and have no compass — the overhead camera (ArUco) is the only thing that knows each robot's pose, *including heading*. The server therefore does all the geometry and hands each robot a body-relative `(turn, distance)`: rotate in place by `turn`, then drive `distance`. The robot executes this open-loop on calibrated actuators; the camera sees the result next frame and the server corrects. (This supersedes the research document's "waypoint mode (absolute x,y target)" decision: a robot cannot drive to an absolute coordinate it cannot locate itself against. See §6 for the consequence on message rate.)
- **Architecture:** Centralised. The server is the single source of all planning and decision logic.
- **Goal assignment:** Hungarian algorithm.
- **Path planning:** Straight-line baseline; pluggable for future obstacle support.
- **Collision avoidance:** Reactive predicted-collision check before issuing waypoints.
- **State estimation:** Use the latest camera pose directly. No filtering in v1.
- **Language:** Python 3.11+ provisional. Conditions for revisiting in §7.

The remaining open dependencies on other subsystems (transport choice, coordinate system, ArUco ID allocation) are listed in §8.

---

## 2. What the server is, in one paragraph

The central computer is a single Python process running on a laptop or desktop. It receives a stream of robot positions from the overhead-camera subsystem, holds a target pattern (a set of slot coordinates such as the three corners of a triangle), assigns each robot to a slot using the Hungarian algorithm, and — using each robot's camera-measured heading — emits a body-relative `(turn, distance)` move so every robot heads to its assigned slot. It re-checks the world several times per second and reissues a corrected move whenever a robot is off-target (drift from the previous open-loop move, or the user requested a new pattern). The robots cannot self-localise, so the server is the one that decides each move; it does not, however, stream a steering signal at a fixed motor-control rate — moves are issued per frame/replan, not per millisecond.

---

## 3. Lifecycle — from boot to forming a triangle

A concrete walkthrough of what the server does from start-up:

**3.1 Boot.** The server starts, opens its connection to the transport (MQTT broker or TCP socket), subscribes to the camera-output channel, and waits for the first position frame. No commands are sent yet.

**3.2 Discovery.** As camera frames arrive, the server populates its state store with one entry per detected `robot_id`, holding the latest pose `(x, y, theta)`. The server now knows how many robots exist and where they are. Robots never expire: once seen, a `robot_id` stays in the store (and stays active) until the server restarts.

**3.3 Pattern request.** The operator (or a configuration file, or a hardcoded default) selects a pattern: e.g. "triangle, side 0.6 m, centred on arena origin". The pattern manager generates the corresponding slot list: three target points in arena coordinates.

**3.4 Assignment.** The assignment solver builds a cost matrix where entry `(i, j)` is the Euclidean distance from robot *i* to slot *j*. It calls `scipy.optimize.linear_sum_assignment` and gets back the optimal assignment. Each robot now has exactly one target slot.

**3.5 Path planning.** For each robot, the path planner produces a waypoint list *in arena coordinates*. In the v1 baseline this is just the assigned slot — a single waypoint per robot. (The conversion from "next waypoint in arena coordinates" to the robot's body-relative `(turn, distance)` happens later, at publish time in §3.7, because it depends on the robot's current heading.)

**3.6 Collision check.** Before any command is sent, the collision arbiter projects each robot's planned straight-line path forward in time and checks pairwise intersections. If two robots are predicted to collide within a configurable horizon (e.g. 2 seconds), the one with more remaining distance waits — its command is delayed by a short interval and re-evaluated on the next cycle.

**3.7 Command publish.** For each robot whose path was approved, the command publisher takes the next waypoint and the robot's current pose `(x, y, theta)` and encodes a body-relative move: `turn = wrap(atan2(target_y - y, target_x - x) - theta)`, `distance = hypot(target_y - y, target_x - x)`. It emits a `move` message to that robot's command channel. Both physical and simulated robots receive the same schema (see §5).

**3.8 Steady state.** The server now enters its event loop. Because each move is open-loop, a robot will generally land slightly off its waypoint; the server compares the camera pose to the slot and, if outside tolerance (e.g. 5 cm), encodes a fresh corrective move. When a robot is within tolerance (verified from camera data, not from any robot self-report), it stops issuing moves to it.

> **Implementation note (v1, as built).** Two refinements described above are
> *intentionally not implemented* — the v1 server achieves the same observable
> effect without them:
> - **No explicit "occupied"/"idle" marking.** Arrival is enforced purely by
>   per-robot slot-tolerance gating at publish time (`SLOT_TOLERANCE`, 5 cm): an
>   arrived robot simply gets no further move. There is no stored idle state, so
>   the server cannot yet emit a "formation complete" signal (tracked in `TODO.md`).
> - **No final-orientation trim.** Formations only require robots to reach the
>   right *spots*, not a target heading, so the optional closing pure-rotation
>   move (`distance = 0`) is not produced. `encode_move` points a robot at its
>   slot and stops on arrival. The `move` schema (§5.2) still *supports* a pure
>   rotation if a future requirement needs one.

**3.9 Re-pattern.** If the operator requests a new pattern, the cycle returns to step 3.3.

---

## 4. Internal components

The server is one process, but logically separates into the following components. In Python, each is a class or module. There are no microservices and no inter-process communication inside the server.

### 4.1 Transport layer (input + output)

A thin wrapper around the chosen transport (MQTT or sockets). Two responsibilities: deliver inbound camera messages to the state store, and serialise outbound robot commands to the publisher. Implemented once and replaceable if the transport choice changes.

### 4.2 State store

Holds the latest pose for every known robot. Methods: `update(robot_id, pose)`, `get(robot_id)`, `all_active()`. Robots never expire — once seen, a robot stays in the store and stays active until the server restarts. There is no time-based lost-detection, so the frame `timestamp` is not used for liveness (it is ignored if present).

### 4.3 Trigger evaluator

A small piece of logic that decides whether the server needs to act on this tick. Triggers:

- The operator requested a new pattern.
- 1-second periodic fallback (catch-all). Because robots never expire, the active set only grows, and the fallback re-plans for any newly seen robot within one interval. Reaching a waypoint is not a separate trigger — per-robot slot-tolerance gating at publish time (within 5 cm) stops commands to arrived robots and re-issues corrective moves to drifting ones on the next cycle.

If no trigger fires, the server does nothing. This is the efficient bit — most ticks are idle.

### 4.4 Pattern manager

Holds the currently active pattern and produces the slot coordinate list. Pattern types in v1: line, triangle, circle, each parameterised by centre, size, and orientation. New pattern types are added by writing a function that returns a list of `(x, y)` points.

### 4.5 Assignment solver

Builds the cost matrix and runs `scipy.optimize.linear_sum_assignment`. Returns a dict mapping `robot_id` → slot index. Called only when triggered, not every tick.

### 4.6 Path planner

For each (robot, slot) pair, returns a list of waypoints *in arena coordinates*. Baseline implementation: a list containing just the slot. The interface is `plan(start_pose, end_pose, world_state) → [waypoint, ...]`. Designed so a future A* implementation can be dropped in without touching anything else. The planner stays in world coordinates and knows nothing about turns — the body-relative encoding is the command publisher's job (§4.8).

### 4.7 Collision arbiter

Given the set of proposed paths and current robot poses, produces an approved set of commands. Robots whose paths conflict get their commands deferred. Outputs either a `goto` command, a `halt` command, or `no-op` (wait this tick) per robot.

### 4.8 Command publisher

Converts each approved waypoint plus the robot's current pose into a body-relative `(turn, distance)` (see §3.7), serialises it into the `move` schema (§5), and hands it to the transport layer. This is the only component that mixes a planned target with live heading, and the only one that produces robot-frame quantities. Maintains a per-robot sequence number so downstream can drop duplicate or stale moves — which matters more than under absolute targets, since replaying a relative move pushes the robot to the wrong place.

### 4.9 Logger

Records, per tick: incoming camera state, active triggers, assignment results, approved commands, deferred commands, and any errors. Output is a structured JSON-lines file. This is what feeds the STR (System Test Report) and what allows debugging without re-running the whole swarm.

### 4.10 Operator interface

A minimal CLI or simple web UI to: select pattern type and parameters, start/stop the server, view current state, request a halt-all. Not a hard requirement for a demo but needed for the mondelinge toets.

---

## 5. Data and message schemas

These are the contracts with other subsystems. The exact wire format (JSON vs binary) is decided with the comms team, but the field set is fixed by this subsystem.

### 5.1 Camera → Server (input)

One message per camera frame, all detected robots in a single payload.

| Field | Type | Notes |
|-------|------|-------|
| `timestamp` | float | Seconds since epoch, set by camera subsystem. Accepted but ignored — not used for liveness |
| `frame_id` | int | Monotonic; for dedup and ordering |
| `robots` | list | One entry per detected robot |
| `robots[].robot_id` | int | ArUco marker ID |
| `robots[].x` | float | Arena coordinates, metres |
| `robots[].y` | float | Arena coordinates, metres |
| `robots[].theta` | float | Heading, radians, 0 = +x axis |
| `robots[].confidence` | float | 0..1, optional |

Missing robots are simply absent from `robots[]`.

### 5.2 Server → Robot (output)

One message per robot, sent when the robot is off-target (drift, new assignment, recovery). All quantities are in the robot's **body frame**, computed by the server from the camera-measured heading.

| Field | Type | Notes |
|-------|------|-------|
| `timestamp` | float | Server clock |
| `robot_id` | int | Target robot |
| `command` | string | `"move"` or `"halt"` |
| `turn` | float | Relative heading change, radians, applied first. +CCW, range `(-pi, pi]`. `move` only. |
| `distance` | float | Forward travel, metres, after the turn. `>= 0`. `move` only. |
| `sequence` | int | Monotonic per robot |

A pure rotation (final orientation trim) is `distance = 0`; a pure drive is `turn = 0`. `halt` stops the robot and carries no `turn`/`distance`. The same schema is used for physical and simulated robots — the OCD's "single shared architecture" requirement falls out of this directly. Full wire details and frame conventions live in `mqtt_protocol.md`.

### 5.3 No status return path in v1

Robots do not send acknowledgements. The server treats the camera as ground truth: a robot has reached its slot when the camera says so, and the camera's `theta` is the *only* heading source — there is no robot-side compass or odometry report. This avoids two-way comms complexity and matches Lesson 3's "external supervisor with full position knowledge" model.

---

## 6. Why relative-move mode shapes the design

Several properties of the server above are direct consequences of the relative-move control model. Listing them here so the link is explicit:

- **The heading sensor lives in the camera, not the robot.** ArUco gives the server each robot's `theta`, so the robot needs neither a compass nor a position estimate. This is what makes a body-relative `(turn, distance)` command possible: the server, not the robot, holds the world frame.
- **The robot subsystems implement a *much smaller* obligation than a full "drive to (x, y)" controller.** They need exactly two calibrated primitives — rotate-in-place by a commanded angle, and drive forward a commanded distance — both open-loop. No P-controller, no localisation, no compass. The simulated-robot and physical-robot owners need to know this, and they need to calibrate those two primitives (see §8).
- **The loop is closed at the server, at frame rate.** Open-loop moves drift; the server corrects by recomputing from the next camera frame. This is the honest cost of the model: it sits *between* pure waypoint mode and velocity mode. Message rate is higher than "one `goto` and forget" — expect a short burst of corrective moves per robot per repositioning — but still far below a per-millisecond steering signal. The transport (MQTT) is fine for this; it is not in the real-time-control regime.
- **Latency tolerance is moderate.** A stale `theta` produces a slightly wrong `turn`, which the next frame corrects. Tolerable for slow robots; if robots move fast relative to the camera frame rate, corrections lag — keep robot speed conservative (see §8, robot speed cap).
- **Sequence numbers matter more here.** Replaying an absolute `goto` is idempotent; replaying a relative `move` is not — it double-applies. Per-robot `sequence` dedup is load-bearing, not a nicety.
- **Python is sufficient.** The numerical work happens at low rates and uses optimised C libraries under the hood (scipy, numpy). No real-time guarantees are needed.

---

## 7. Language choice — Python, with conditions for switching

Python 3.11+ is the working assumption. The rationale is concrete:

- `scipy.optimize.linear_sum_assignment` is the Hungarian solver, one function call.
- `numpy` covers all the vector math (distances, predicted collision points).
- `asyncio` provides the event loop and concurrent I/O without manual threading.
- `paho-mqtt` or `socketserver` covers the transport.
- The whole server is reasonably expected to be 1000–2000 lines.

Conditions that would justify switching:

| Condition | Switch to | Reason |
|-----------|-----------|--------|
| Team wants to share message classes/data types with Unity sim | C# | Compile-time consistency between server and sim |
| Control loop must run at > 100 Hz | C# or Rust | Python's interpreter overhead becomes visible |
| Adding ROS integration becomes a hard requirement | C++ or Python with rclpy | ROS native ecosystems |
| Heavy real-time vision processing leaks into server scope | C++ | Performance |

None of these conditions currently apply. The first is the most plausible — coordinating data structures with the Unity team is a small but real benefit. It would be worth a one-hour conversation to confirm Python doesn't create integration friction with the Unity subsystem before final commitment.

ROS is mentioned because the course teaches it. ROS would be a poor fit here: the server is small, the robots already won't run ROS (per OCD they are dumb actuators), and ROS adds significant integration overhead for no architectural benefit in a single-process centralised design. Note the ROS lessons separately as background knowledge, not as a runtime choice for this project.

---

## 8. Dependencies on other subsystems

These are not blockers for starting to build the server — much of it can be developed against a fake camera input — but they must be resolved before integration:

1. **Arena coordinate system and turn sign.** Origin and axis orientation, which physical direction is "+x", and that `theta` *and* the command `turn` both increase counter-clockwise. The relative-move model breaks silently if the robot's turn sign disagrees with the camera's heading sign — a robot would turn the wrong way every time. This must be nailed down and tested first.
2. **Units.** Metres and radians assumed throughout this document. Confirm with the team.
3. **Transport.** MQTT broker (and where it runs) or raw sockets (and port assignments). Shared decision; affects which Python library this subsystem imports.
4. **ArUco ID allocation.** Who assigns IDs to physical robots and to simulated robots, and how does the server know which is which? Needed if any per-robot behaviour differs (e.g. simulated robots might be allowed in regions where physical robots are not).
5. **Robot move-primitive calibration.** Each robot must provide two calibrated open-loop primitives: rotate-in-place by a commanded angle, and drive forward by a commanded distance. The accuracy of these sets how much per-move drift the server has to correct. (A poorly-calibrated turn still works — the camera corrects it — but costs extra corrective moves.) The robot teams own this; the server only needs to know the primitives exist.
6. **Camera frame rate.** This is now the *correction rate* of the whole control loop, not just a freshness figure. It bounds how fast robots can usefully move before open-loop drift outruns correction.
7. **Robot speed cap.** Used for predicted-collision math and to keep robots slow enough that per-frame correction keeps up.

---

## 9. What the server is *not*

To prevent scope creep:

- It is not a real-time controller. It does not drive motors.
- It does not run vision algorithms — the camera subsystem already gives it parsed poses.
- It does not simulate physics — Unity does that for sim robots; reality does it for physical robots.
- It does not own the transport layer. It uses whatever transport the team picks.
- It does not manage robot hardware health (battery, connectivity drops), and it does not detect "robot lost": once a robot is seen it stays in the roster until the server restarts, even if the camera stops detecting it.

---

## 10. Build order

Recommended order to build the server, each step independently testable:

1. State store + fake camera input. Verify the server can hold and query robot poses.
2. Pattern manager. Verify slot lists are generated correctly for each pattern type.
3. Assignment solver. Test with hardcoded poses; verify Hungarian output against hand-computed cases.
4. Path planner (baseline). Trivial; one waypoint output per robot.
5. Collision arbiter. Test with constructed conflict scenarios.
6. Command publisher emitting to stdout. End-to-end demo with fake camera + printed commands.
7. Transport layer wired in. First real integration with another subsystem.
8. Operator interface.
9. Logger and structured output for STR.

Steps 1–6 require no other subsystem. They can be completed in week 2–3 even while the camera and robot subsystems are still being built.

---

## 11. Open items to confirm with the team

- Relative-move mode requires each robot to provide two calibrated open-loop primitives (rotate-by-angle, drive-by-distance) — *not* a localising controller. Confirm both robot owners accept this scope and can calibrate them.
- Turn-sign / coordinate-frame agreement (item §8.1) is the highest-risk integration point — agree and bench-test it before anything else.
- Transport choice — get a decision in week 2.
- Units, ID allocation — get decisions in week 2.
- Whether the Unity team would benefit from shared data types in C#, justifying a language switch.

---

## 12. References

See research document §7. Same reference set applies.

---

## 13. Changelog

| Version | Date | Changes |
|---------|------|---------|
| 0.1 | TBD | Initial draft based on locked decisions from research document. |
| 0.2 | 2026-06-05 | Switched control model from waypoint mode (absolute `goto x,y`) to relative-move mode (`move turn,distance`). Rationale: robots cannot self-localise, so they cannot drive to an absolute coordinate; ArUco gives the camera each robot's heading, so the server computes a body-relative move instead. Updated §1, §2, §3.5–3.8, §4.6, §4.8, §5.2–5.3, §6, §8, §11. Supersedes the research doc's waypoint-mode decision (still recorded there as the historical trade-off study). |
| 0.3 | 2026-06-30 | Documented v1 as-built deviations so they are no longer silent mismatches: (a) "robot reached waypoint" is not a separate replan trigger — it is replaced by publish-time slot-tolerance gating plus the 1 Hz fallback (§4.3, already reflected); (b) no explicit slot-"occupied"/robot-"idle" state and no final-orientation trim (§3.8 implementation note). No behavioural change — these record decisions already made in code. Added cross-team integration risks reference (`docs/tests/05_integration_checklist.md`). |

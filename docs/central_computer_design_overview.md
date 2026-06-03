# Central Computer — Design Overview

**Project:** Swarm Disaster (TINLab Autonomous Systems)
**Subsystem:** Centralised computer ("the server")
**Status:** Draft v0.1
**Audience:** Project team and docent
**Purpose:** Provide a shared mental model of what the central computer does, what its components are, and how it interacts with the camera, physical-robot, and simulated-robot subsystems. This document assumes the design decisions from the research document have been accepted.

---

## 1. Locked decisions (from research document)

- **Control model:** Waypoint mode. The server tells each robot where to go (an absolute target position in arena coordinates). Robots traverse to that point themselves.
- **Architecture:** Centralised. The server is the single source of all planning and decision logic.
- **Goal assignment:** Hungarian algorithm.
- **Path planning:** Straight-line baseline; pluggable for future obstacle support.
- **Collision avoidance:** Reactive predicted-collision check before issuing waypoints.
- **State estimation:** Use the latest camera pose directly. No filtering in v1.
- **Language:** Python 3.11+ provisional. Conditions for revisiting in §7.

The remaining open dependencies on other subsystems (transport choice, coordinate system, ArUco ID allocation) are listed in §8.

---

## 2. What the server is, in one paragraph

The central computer is a single Python process running on a laptop or desktop. It receives a stream of robot positions from the overhead-camera subsystem, holds a target pattern (a set of slot coordinates such as the three corners of a triangle), assigns each robot to a slot using the Hungarian algorithm, and emits waypoint commands so every robot drives to its assigned slot. It re-checks the world several times per second and reissues commands only when something meaningful changes (a robot reached its waypoint, a robot was lost, the user requested a new pattern). It does not run a tight control loop and does not steer robots cycle-by-cycle — the robots handle their own "drive to point" behaviour.

---

## 3. Lifecycle — from boot to forming a triangle

A concrete walkthrough of what the server does from start-up:

**3.1 Boot.** The server starts, opens its connection to the transport (MQTT broker or TCP socket), subscribes to the camera-output channel, and waits for the first position frame. No commands are sent yet.

**3.2 Discovery.** As camera frames arrive, the server populates its state store with one entry per detected `robot_id`. Each entry holds the latest pose `(x, y, theta)` and a `last_seen` timestamp. The server now knows how many robots exist and where they are.

**3.3 Pattern request.** The operator (or a configuration file, or a hardcoded default) selects a pattern: e.g. "triangle, side 0.6 m, centred on arena origin". The pattern manager generates the corresponding slot list: three target points in arena coordinates.

**3.4 Assignment.** The assignment solver builds a cost matrix where entry `(i, j)` is the Euclidean distance from robot *i* to slot *j*. It calls `scipy.optimize.linear_sum_assignment` and gets back the optimal assignment. Each robot now has exactly one target slot.

**3.5 Path planning.** For each robot, the path planner produces a waypoint list. In the v1 baseline this is just the assigned slot — a single waypoint per robot.

**3.6 Collision check.** Before any command is sent, the collision arbiter projects each robot's planned straight-line path forward in time and checks pairwise intersections. If two robots are predicted to collide within a configurable horizon (e.g. 2 seconds), the one with more remaining distance waits — its command is delayed by a short interval and re-evaluated on the next cycle.

**3.7 Command publish.** For each robot whose path was approved, the command publisher emits a `goto` message to that robot's command channel. Both physical and simulated robots receive the same schema (see §5).

**3.8 Steady state.** The server now enters its event loop. It continues ingesting camera frames, but no new commands are issued unless a *trigger* fires (§4.3). When a robot reaches its waypoint (verified from camera data, not from any robot self-report), the server marks the slot as "occupied" and the robot as "idle".

**3.9 Re-pattern.** If the operator requests a new pattern, the cycle returns to step 3.3.

---

## 4. Internal components

The server is one process, but logically separates into the following components. In Python, each is a class or module. There are no microservices and no inter-process communication inside the server.

### 4.1 Transport layer (input + output)

A thin wrapper around the chosen transport (MQTT or sockets). Two responsibilities: deliver inbound camera messages to the state store, and serialise outbound robot commands to the publisher. Implemented once and replaceable if the transport choice changes.

### 4.2 State store

Holds the latest pose for every known robot. Methods: `update(robot_id, pose, timestamp)`, `get(robot_id)`, `all_active(now)`. Robots not seen for more than 500 ms are marked lost; lost robots are excluded from assignment but kept in the store so they can be recovered if detection resumes.

### 4.3 Trigger evaluator

A small piece of logic that decides whether the server needs to act on this tick. Triggers:

- New camera frame ingested and a robot has reached its waypoint (within tolerance, e.g. 5 cm).
- A robot was lost (no detection for > 500 ms).
- A previously-lost robot was recovered.
- The operator requested a new pattern.
- 1-second periodic fallback (catch-all in case a real trigger was missed).

If no trigger fires, the server does nothing. This is the efficient bit — most ticks are idle.

### 4.4 Pattern manager

Holds the currently active pattern and produces the slot coordinate list. Pattern types in v1: line, triangle, circle, each parameterised by centre, size, and orientation. New pattern types are added by writing a function that returns a list of `(x, y)` points.

### 4.5 Assignment solver

Builds the cost matrix and runs `scipy.optimize.linear_sum_assignment`. Returns a dict mapping `robot_id` → slot index. Called only when triggered, not every tick.

### 4.6 Path planner

For each (robot, slot) pair, returns a list of waypoints. Baseline implementation: a list containing just the slot. The interface is `plan(start_pose, end_pose, world_state) → [waypoint, ...]`. Designed so a future A* implementation can be dropped in without touching anything else.

### 4.7 Collision arbiter

Given the set of proposed paths and current robot poses, produces an approved set of commands. Robots whose paths conflict get their commands deferred. Outputs either a `goto` command, a `halt` command, or `no-op` (wait this tick) per robot.

### 4.8 Command publisher

Serialises approved commands into the message schema (§5) and hands them to the transport layer. Maintains a per-robot sequence number to detect duplicates downstream.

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
| `timestamp` | float | Seconds since epoch, set by camera subsystem |
| `frame_id` | int | Monotonic; for dedup and ordering |
| `robots` | list | One entry per detected robot |
| `robots[].robot_id` | int | ArUco marker ID |
| `robots[].x` | float | Arena coordinates, metres |
| `robots[].y` | float | Arena coordinates, metres |
| `robots[].theta` | float | Heading, radians, 0 = +x axis |
| `robots[].confidence` | float | 0..1, optional |

Missing robots are simply absent from `robots[]`.

### 5.2 Server → Robot (output)

One message per robot, sent on assignment change or when the previous waypoint is reached.

| Field | Type | Notes |
|-------|------|-------|
| `timestamp` | float | Server clock |
| `robot_id` | int | Target robot |
| `command` | string | `"goto"`, `"halt"`, `"resume"`, `"clear"` |
| `waypoint.x` | float | For `goto` only |
| `waypoint.y` | float | For `goto` only |
| `waypoint.theta` | float | Optional final orientation |
| `max_speed` | float | Optional cap, m/s |
| `sequence` | int | Monotonic per robot |

The same schema is used for physical and simulated robots — the OCD's "single shared architecture" requirement falls out of this directly.

### 5.3 No status return path in v1

Robots do not send acknowledgements. The server treats the camera as ground truth: a robot has reached its waypoint when the camera says so. This avoids two-way comms complexity and matches Lesson 3's "external supervisor with full position knowledge" model.

---

## 6. Why waypoint mode shapes the design

Several properties of the server above are direct consequences of having chosen waypoint mode in the research document. Listing them here so the link is explicit:

- **The server is event-driven, not periodic.** It does not need to run at a fixed control rate. Commands are issued only when something changes. This is only safe because robots execute autonomously between commands.
- **The message rate is low.** A single `goto` per robot when assignment changes — perhaps once every several seconds. The transport choice (MQTT, sockets, even HTTP) is therefore not performance-critical.
- **Latency tolerance is high.** A 200 ms delay between camera frame and command is fine. A direction-per-tick design would have failed at the same latency.
- **The robot subsystems must each implement a local "drive to (x, y)" controller.** This is a small obligation (a P-controller on heading + a P-controller on distance) and it has been pushed onto them by this choice. The simulated-robot person and the physical-robot person both need to know this — flag it now.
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

1. **Arena coordinate system.** Origin and axis orientation. The server and all other subsystems must agree, including which direction is "forward" for a robot at `theta = 0`.
2. **Units.** Metres and radians assumed throughout this document. Confirm with the team.
3. **Transport.** MQTT broker (and where it runs) or raw sockets (and port assignments). Shared decision; affects which Python library this subsystem imports.
4. **ArUco ID allocation.** Who assigns IDs to physical robots and to simulated robots, and how does the server know which is which? Needed if any per-robot behaviour differs (e.g. simulated robots might be allowed in regions where physical robots are not).
5. **Camera frame rate.** Affects how stale the server's view of the world can be.
6. **Robot speed cap.** Used both for predicted-collision math and for issuing `max_speed` in commands.

---

## 9. What the server is *not*

To prevent scope creep:

- It is not a real-time controller. It does not drive motors.
- It does not run vision algorithms — the camera subsystem already gives it parsed poses.
- It does not simulate physics — Unity does that for sim robots; reality does it for physical robots.
- It does not own the transport layer. It uses whatever transport the team picks.
- It does not manage robot hardware health (battery, connectivity drops). It can detect "robot lost" via the camera but cannot diagnose why.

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

- Waypoint mode requires each robot subsystem to implement a local controller. Confirm both robot owners accept this scope.
- Transport choice — get a decision in week 2.
- Coordinate system, units, ID allocation — get decisions in week 2.
- Whether the Unity team would benefit from shared data types in C#, justifying a language switch.

---

## 12. References

See research document §7. Same reference set applies.

---

## 13. Changelog

| Version | Date | Changes |
|---------|------|---------|
| 0.1 | TBD | Initial draft based on locked decisions from research document. |

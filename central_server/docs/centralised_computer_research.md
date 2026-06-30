# Research Document — Centralised Computer Subsystem

**Project:** Swarm Disaster (TINLab Autonomous Systems)
**Subsystem owner:** *to be filled*
**Status:** Draft v0.1 — **historical trade-off study (partially superseded)**
**Purpose:** Surface and analyse the open design decisions for the centralised computer subsystem before locking down requirements (SRS), architecture (SSDD), and interfaces (IDD).

> ⚠️ **Read this as the historical decision log, not the current design.**
> This document recommends **waypoint mode** (absolute `goto {x, y}` targets,
> §3.1, §3.8.2, §5). That decision was later **reversed**: the robots cannot
> self-localise, so the system uses **relative-move mode** (`move {turn, distance}`)
> instead. The authoritative, as-built design is
> [`central_computer_design_overview.md`](central_computer_design_overview.md)
> and the wire contract is [`mqtt_protocol.md`](mqtt_protocol.md). Where this doc
> and the design overview disagree, the design overview wins. This file is kept
> for the trade-off analysis (why each option was weighed) that the SRS/SSDD/IDD
> reference — not as a guide to what the server actually does.

---

## 1. Scope of this document

This document is a feasibility and trade-off study for the **centralised computer** subsystem of Swarm Disaster, as defined in OCD §0.2.1: *"develop a centralised controller to process positions, compute paths and send movement."*

In scope: control model, goal assignment, path planning, collision handling, implementation language/runtime, internal architecture, interface contracts with the camera and robot subsystems, and state estimation.

Out of scope: physics of the physical robots, internals of the Unity simulation, computer-vision pipeline for ArUco detection, transport-layer choice between Wi-Fi/Ethernet (shared decision with comms).

This is a *research* document; it presents options and recommendations, not final decisions. Each open question is flagged with **DECIDE:** at the section end.

---

## 2. Position of the subsystem in the architecture

According to OCD §0.2 Figure 1 the centralised computer:

- **Receives** from the overhead-camera subsystem: absolute position and orientation of every robot in the arena.
- **Sends** to each physical and simulated robot: movement commands.
- **Holds** all decision logic; robots themselves are dumb actuators.

The OCD already locks in the centralised architecture (vs. distributed or hybrid), citing pattern formation with full position knowledge — which maps directly onto Lesson 3's "global / supervised" approach (goal assignment + path planning) rather than the local potential-field approach.

**Inconsistency to resolve.** The OCD prose in §0.2.0 says robots *"act as actuators that follow waypoints"*, while the Figure 1 caption says the central computer sends *"Simple movement towards a direction"*. These describe two different control models and the choice affects every other design decision below. See §3.1.

---

## 3. Open design decisions

### 3.1 Control model: waypoint mode vs. continuous direction-per-tick

The two candidate models:

| Property | Waypoint mode | Direction-per-tick |
|----------|---------------|--------------------|
| Central computer role | Planner | Active controller |
| Per-robot output | Sequence of (x, y) targets | Heading + speed (or velocity vector) each cycle |
| Control loop location | Distributed (each robot interpolates between waypoints) | Central computer |
| Required message rate | Low (e.g. on replan, 1–5 Hz) | High (e.g. 10–30 Hz) |
| Latency sensitivity | Tolerates ~hundreds of ms | Degrades quickly above ~50 ms |
| Robot intelligence needed | Local "drive to point" controller | None beyond motor execution |
| Recovery on comms drop | Robot continues toward last waypoint | Robot stops or drifts |
| Effort in robot subsystem | More (needs a controller) | Less (motor commands only) |
| Effort in central computer | Less per cycle, more planning logic | Heavier control loop, simpler per-message logic |

Discussion. The OCD prose ("dumb actuators following waypoints") implies waypoint mode, but the diagram caption implies direction-per-tick. The choice is not a stylistic preference — it determines:

- The IDD message schema for `central → robot`.
- The required control frequency and therefore the comms budget.
- Whether the robot subsystem teams have to implement a local controller (P / PID / pure-pursuit to a waypoint).
- The failure mode if the camera blanks for one frame or a robot misses a message.

For a small swarm (≤10 robots) in a bounded arena doing pattern formation, **waypoint mode is the lower-risk choice**: comms requirements are an order of magnitude lower, the central computer doesn't need real-time guarantees, and a transient packet loss is harmless. The cost is pushing a small controller onto each robot — but the physical-robot and simulated-robot subsystems already need *some* low-level movement logic to translate any command into motor output, so this is a small delta.

A hybrid is also possible: send waypoints, but at a higher rate that effectively replans every cycle. This is closer to model-predictive control and is overkill for static pattern formation.

**DECIDE:** Confirm waypoint mode with the team and update OCD §0.2.0 / Figure 1 caption so they agree. Document the rejected alternative in OCD §0.6.2.

### 3.2 Goal assignment

The problem: given *n* robot start positions and *n* (or fewer) target slots in the desired pattern, assign each robot to a slot such that total cost is minimised.

For pattern formation this is essentially the assignment problem. Lesson 3 prescribes the **Hungarian algorithm** (Kuhn–Munkres), which solves it in O(n³) — trivial for n ≤ 20.

Candidate approaches:

- **Brute force.** Try all n! permutations. For n = 3 this is 6 permutations; for n = 6 it is 720; for n = 10 it is 3.6 million. Fine up to about n = 8.
- **Hungarian.** O(n³). For n = 10 this is ~1000 operations. The reference implementation is `scipy.optimize.linear_sum_assignment` in Python (~10 lines of code total, including building the cost matrix).
- **Nearest-target greedy.** Each robot picks its nearest unclaimed slot. O(n²). Cheap but produces sub-optimal assignments and can deadlock when two robots compete for the same slot.
- **Auction algorithms.** Distributed approach used in the literature for large fleets. Overkill for n ≤ 10 in a centralised setup.

The cost function for the assignment matrix is itself a design choice. Options:

- **Euclidean distance** (simplest, ignores obstacles).
- **Shortest-path distance** on a grid (more accurate when obstacles or other robots block direct paths; requires running a path-planning step n × n times).
- **Time-to-reach** (Euclidean distance / max speed; equivalent to Euclidean if all robots have equal speed).

For Swarm Disaster: arena is bounded and the OCD does not mention static obstacles. Euclidean distance is sufficient as the cost metric.

**DECIDE:** Use `scipy.optimize.linear_sum_assignment` with Euclidean cost. Document in SSDD §3.0(b). Mention brute force and greedy as rejected alternatives.

### 3.3 Path planning

Once a robot has been assigned to a slot, the central computer must produce a path from current pose to that slot. Options:

- **Straight line (no planner).** Send the slot coordinates as a single waypoint. Robot drives in a straight line. Works iff there are no static obstacles and no other-robot collisions on the path. Combined with reactive collision avoidance (§3.4), this is sufficient for pattern formation in an empty arena.
- **Grid-based A* / Dijkstra.** Discretise the arena into a grid, run A* with a Euclidean heuristic. Used in the lesson's reference paper for aerial swarms. Adds resolution-vs-speed trade-off; path is piecewise-linear with grid artefacts.
- **Potential fields.** From Lesson 3 part 1. Treats other robots and obstacles as repulsive sources, target as attractor. Smooth paths but suffers from local minima; not a good fit when targets are known exactly.
- **RRT / RRT\***. Sampling-based planners for non-trivial geometry. Overkill for an empty rectangular arena.

For an empty bounded arena, straight-line + reactive collision handling is the right baseline. A* becomes worth the complexity only if static obstacles enter scope.

**DECIDE:** Start with straight-line paths and reactive collision avoidance. Architect the path-planning function as a pluggable component so A* or potential fields can be swapped in if requirements grow.

### 3.4 Collision and priority handling

With n ≥ 3 robots moving toward assigned slots in a shared 2D plane, two robots can occupy overlapping paths or arrive at the same intermediate point at the same time. Lesson 3 §23 sketches a priority-based scheme: robots already on a path get priority; conflicting robots are delayed.

Implementation options:

- **Priority by start time.** Robots whose paths were planned first get to execute; later robots wait or detour.
- **Priority by remaining distance.** Robot closest to its target moves first; others wait.
- **Velocity Obstacles (VO) / Reciprocal Velocity Obstacles (RVO).** Each robot adjusts its velocity to avoid collision cones formed by others. Standard in multi-robot navigation literature. ORCA is the most-cited refinement.
- **Time-windowed reservation table.** Each robot reserves grid cells at specific time slices; conflicts produce wait actions. Pairs naturally with A*.
- **Reactive collision check at command-issue time.** Before sending a waypoint, simulate the path against currently-active robot trajectories; if a conflict is predicted within the next T seconds, delay the command or insert a detour waypoint.

For pattern formation with n ≤ 10 in an empty arena, the reactive check at command-issue time is the simplest correct approach. RVO/ORCA is the literature default but introduces continuous velocity-vector outputs, which conflicts with the waypoint control model from §3.1.

**DECIDE:** Reactive predicted-collision check before issuing waypoints, with priority by remaining distance to target. Re-evaluate against RVO if waypoint mode is rejected in §3.1.

### 3.5 Implementation language and runtime

The OCD does not constrain the central computer's language. Candidates:

- **Python.** `scipy` (Hungarian, linear algebra), `numpy` (vector math), `networkx` (graphs if A* is needed), `opencv-python` (if any vision processing leaks across subsystem boundaries), `paho-mqtt` (MQTT client), `asyncio` (concurrent I/O). Fast to develop, slow at tight control loops because of the GIL.
- **C#.** Shares language with the Unity simulation subsystem — reusable data structures, message types, and possibly utility code. M2MQTT / MQTTnet available. Tighter for higher-rate control if direction-per-tick is chosen.
- **C++.** Highest performance, used by ROS. Steep development cost; not justified for n ≤ 10 robots.
- **Node.js / TypeScript.** Reasonable I/O performance, weaker numerical library ecosystem.

For waypoint mode (recommended in §3.1), Python's overhead is irrelevant — the central computer issues ~1–5 messages per robot per second. Python wins on development speed and library availability.

For direction-per-tick at 20–30 Hz, Python is still feasible but C# becomes more attractive because of the Unity code-sharing benefit.

**DECIDE:** Python 3.11+ with `scipy`, `numpy`, and an MQTT or socket library. Justify in SRS §3.11 (Design and construction constraints).

### 3.6 Internal architecture of the central computer

The subsystem decomposes into roughly the following components, regardless of language choice:

1. **State store.** Latest known pose per robot (with timestamp). Updated by the camera-input handler.
2. **Camera input handler.** Receives camera messages, parses them, updates the state store. Handles malformed messages, late arrivals, missing robots.
3. **Pattern manager.** Holds the active target pattern (slot coordinates). Generates patterns on request (line / triangle / circle parameterised by centre and size).
4. **Assignment solver.** On a new pattern or major state change, runs Hungarian to map robots to slots.
5. **Path planner.** For each (robot, slot) pair, produces a waypoint list. In the baseline, this is a single waypoint at the slot.
6. **Collision arbiter.** Reviews proposed waypoints against currently-active trajectories; inserts waits or detours.
7. **Command publisher.** Serialises commands and pushes them to each robot over the chosen transport.
8. **Control loop / scheduler.** Drives the above at a fixed cadence; decides when to replan.
9. **Logger.** Records inputs, decisions, and outputs for post-run analysis and for the test report (STR).

Concurrency model:

- **Single-threaded event loop** (e.g. `asyncio` in Python). Sufficient because all interesting work is I/O-bound or fast computation. Easier to reason about. Recommended.
- **Multi-threaded** with one thread per subsystem above. Adds locking complexity; no real benefit at this scale.
- **Multi-process.** Only justified if a single component (e.g. heavy A*) saturates a core, which it won't at n ≤ 10.

**DECIDE:** Single-process, single-threaded asyncio event loop. Components implemented as plain Python modules/classes with explicit interfaces, not microservices.

### 3.7 State estimation and dropout handling

Raw camera output is noisy and intermittent: ArUco detection can fail for one frame due to motion blur, lighting, or occlusion. The central computer must decide how to handle this.

Options for missing or late camera data:

- **No filtering.** Use last-known pose verbatim. Simple, but a single missed frame can make a robot appear to teleport when detection resumes.
- **Linear extrapolation.** Predict pose from previous pose + velocity estimate during gaps. Reasonable for short gaps (<200 ms).
- **Kalman filter.** Optimal for noisy linear systems with Gaussian noise. Standard in robotics. Adds ~30 lines of code with `filterpy`.
- **Particle filter.** Overkill for 2D pose on a flat arena.

Dropout policy (no detection for > N frames):

- Mark robot as "lost"; halt commands; alert other subsystems.
- Avoid driving a lost robot since the central computer has no idea where it is.

**DECIDE:** Start with no filtering (use latest camera pose directly). Add Kalman filter only if testing shows noise/jitter affects assignment stability. Lost-robot threshold: 500 ms with no detection.

### 3.8 Interface schemas

These are owned by the central computer subsystem because they define what data the component consumes and produces. The transport (MQTT topic / TCP socket / etc.) is a shared decision with the comms team, but the message contents are not.

#### 3.8.1 Camera → Central (input)

Per detection cycle, one message containing all detected robots:

```
{
  "timestamp": <float, seconds since epoch>,
  "frame_id": <int>,
  "robots": [
    {
      "robot_id": <int>,          # ArUco marker ID
      "x": <float, metres>,        # arena coordinates
      "y": <float, metres>,
      "theta": <float, radians>,   # heading
      "confidence": <float, 0..1>  # detection confidence
    },
    ...
  ]
}
```

Rate: matches camera framerate (typically 30 Hz). Missing robots are simply absent from the `robots` list.

#### 3.8.2 Central → Robot (output) — waypoint mode

Per robot, sent on assignment change or when the robot reaches its current waypoint:

```
{
  "timestamp": <float>,
  "robot_id": <int>,
  "command": "goto",
  "waypoint": {
    "x": <float, metres>,
    "y": <float, metres>,
    "theta": <float, radians, optional>  # final orientation if relevant
  },
  "max_speed": <float, m/s>,         # optional cap
  "sequence": <int>                   # monotonically increasing; for dedup
}
```

Other commands needed: `"halt"` (stop immediately), `"resume"`, `"clear"` (drop queued waypoints).

The same schema is used for physical and simulated robots, satisfying OCD §0.2.0's "identical communication interface" requirement.

#### 3.8.3 Robot → Central (status, optional)

Status acknowledgements are useful for debugging but not strictly required since the camera already provides the ground-truth position. Defer to v2.

**DECIDE:** Lock these schemas in IDD §5.1 before any subsystem starts coding against them. Use JSON over MQTT or raw TCP; the binary alternative (Protocol Buffers, MessagePack) is not justified at this data volume.

### 3.9 Replanning trigger policy

The central computer must decide *when* to recompute assignments and paths. Options:

- **On pattern change** (user requests a new shape). Always required.
- **Periodic** (e.g. once per second). Robust but wasteful.
- **Event-driven** — replan when:
  - A robot deviates from its expected trajectory by more than ε (suggests slippage or external interference).
  - A robot is lost or recovered.
  - The set of available robots changes.

**DECIDE:** Event-driven replanning with a fallback periodic re-check at 1 Hz. Document trigger conditions in SSDD.

---

## 4. Items requiring experimental validation

The following cannot be answered from literature alone and need to be tested during the build/test/redesign cycle (course weeks 3–7):

1. **Camera latency.** End-to-end delay from physical robot movement to pose in central computer state store. Determines control-loop tolerances.
2. **Comms round-trip time.** Camera → central → robot → camera-observed-movement. Must be lower than the time it takes a robot to deviate significantly from its waypoint.
3. **Pose noise level.** Standard deviation of ArUco position estimates for a stationary robot. Drives the §3.7 filtering decision.
4. **Assignment stability.** Does the Hungarian solver produce stable assignments as robots move, or does the optimal solution flip frequently? May need hysteresis.
5. **Maximum supported swarm size.** Find the n at which either control loop or comms becomes the bottleneck.

Each of these maps onto a STD test case (§6 of the J-STD-016 document).

---

## 5. Recommendations summary

| Decision | Recommendation | Trade-off accepted |
|----------|----------------|--------------------|
| Control model (§3.1) | Waypoint mode | Pushes simple controller to robot subsystem |
| Goal assignment (§3.2) | Hungarian, Euclidean cost | Ignores path-blocking; acceptable in empty arena |
| Path planning (§3.3) | Straight line, pluggable | No support for static obstacles without swap |
| Collision avoidance (§3.4) | Reactive predicted-collision check | Less optimal than RVO/ORCA |
| Language (§3.5) | Python 3.11+ | Higher CPU overhead than C#; irrelevant at this scale |
| Architecture (§3.6) | Single-process asyncio | No horizontal scalability; not needed |
| State estimation (§3.7) | No filter initially, Kalman if needed | May need rework if noise is high |
| Interfaces (§3.8) | JSON, schemas above | Slightly larger payloads than binary formats |
| Replanning (§3.9) | Event-driven + 1 Hz fallback | More logic than periodic-only |

---

## 6. Open questions for the team

1. Waypoint vs. direction-per-tick — needs a written team decision and an updated OCD diagram.
2. Transport choice (MQTT broker vs. raw TCP/UDP). Affects both this subsystem's library and the comms subsystem's design.
3. ArUco marker ID assignment scheme — who allocates IDs and how is the central computer told which IDs are physical vs. simulated?
4. Arena coordinate system — origin, axes, units. Must be the same for camera, central computer, and both robot subsystems.
5. Number of robots target — minimum is 2 physical + 1 simulated per OCD; what is the design ceiling?

---

## 7. References

1. Tan, Y. (Ed.). (2016). *Handbook on Design, Control and Modeling of Swarm Robotics.* IGI Global. — Course recommended literature. Chapters 7–8 cover formation control and goal assignment.
2. Turpin, M., Michael, N., & Kumar, V. (2014). "Goal Assignment and Trajectory Planning for Large Teams of Aerial Robots." Referenced in Lesson 3 slides.
3. Kuhn, H. W. (1955). "The Hungarian method for the assignment problem." *Naval Research Logistics Quarterly*, 2(1–2), 83–97.
4. Hart, P. E., Nilsson, N. J., & Raphael, B. (1968). "A formal basis for the heuristic determination of minimum cost paths." *IEEE Transactions on SSC*, 4(2), 100–107. — A* original.
5. van den Berg, J., Guy, S. J., Lin, M., & Manocha, D. (2011). "Reciprocal n-body Collision Avoidance" (ORCA). *Robotics Research*, 70, 3–19.
6. Garrido-Jurado, S., et al. (2014). "Automatic generation and detection of highly reliable fiducial markers under occlusion." *Pattern Recognition*, 47(6), 2280–2292. — Already cited in OCD as [3].
7. OASIS. (2019). *MQTT Version 5.0.* OASIS Standard. — Already cited in OCD.
8. SciPy documentation: `scipy.optimize.linear_sum_assignment`. https://docs.scipy.org/doc/scipy/reference/generated/scipy.optimize.linear_sum_assignment.html

---

## 8. Changelog

| Version | Date | Changes |
|---------|------|---------|
| 0.1 | TBD | Initial draft. Open decisions identified; recommendations made pending team confirmation. |

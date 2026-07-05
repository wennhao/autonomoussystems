# Staged integration test (Windows) — server → camera → Unity → simulated ESP32

A single, build-it-up walkthrough for **Windows**. You add one moving part at a
time so that when something breaks you know exactly which piece did it:

1. **Stage 1** — the **GUI server + real camera + ArUco markers**: calibrate the
   arena, detect markers, and watch the GUI draw *where each robot should go*.
2. **Stage 2** — add **Unity** (from-zero setup included): the server sees the
   Unity robots, drives them, and — with care — alongside the real camera.
3. **Stage 3** — **everything together** with the ESP32 **simulated** (you don't
   need a physical robot): broker + GUI server + camera/Unity + a software robot
   fleet that closes the loop.

This doc is **GUI-first** (it uses `server_gui.py` everywhere, as you asked) and
**single-PC by default** — broker, server, Unity, and the simulator all run on
one Windows machine over `localhost`. The phone only shows up in Stage 1 as the
camera. It complements the existing suite:

- Plumbing/console basics: [`00`](00_demo_connect.md)–[`04`](04_operator_console.md).
- The **risk register** for the live demo: [`05_integration_checklist.md`](05_integration_checklist.md) — read it once; this doc points back to it.

> **Two helper scripts live in `central_server/`**:
> `robot_sim.py` (the simulated ESP32 fleet) and `unity_bridge.py` (optional
> legacy adapter for older Unity builds). They need only `paho-mqtt`, already in
> `requirements.txt`. Both print `--help`.

---

## Stage 0 — One-time setup

Do these once. Later stages assume they're done.

### 0.1 Python venv + dependencies (repo root, PowerShell)

```powershell
cd C:\Users\laure\PycharmProjects\PythonProject8
py -m venv .venv                 # first time only
.venv\Scripts\Activate.ps1
pip install -r central_server\requirements.txt
```

If PowerShell refuses with *"running scripts is disabled"*:
`Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned`, or use
`.venv\Scripts\activate.bat`. After activation, `python` is the venv interpreter.
**Re-activate in every new terminal** (each stage below opens several).

### 0.2 Mosquitto broker

Install from [mosquitto.org/download](https://mosquitto.org/download/) → it lands
in `C:\Program Files\mosquitto\`. The server, camera, Unity, and simulator all
talk through it.

There's already a **`mosquitto.conf`** at the repo root; it opens port 1883 to the
LAN so the phone/Unity can connect, with no auth:

```conf
listener 1883 0.0.0.0
allow_anonymous true
```

> Keep this on a **closed hotspot/LAN only** — the broker has no authentication.

Start it (leave this terminal running for the whole session):

```powershell
& "C:\Program Files\mosquitto\mosquitto.exe" -c mosquitto.conf -v
```

(If you added `C:\Program Files\mosquitto\` to `PATH`, just `mosquitto -c mosquitto.conf -v`.)
The first run may pop a **Windows Defender Firewall** prompt — choose **Allow** on
Private networks (needed for the phone/other devices to reach 1883).

### 0.3 Prove the loop with zero hardware (30-second smoke test)

Before any camera or Unity, confirm the server + simulator close the loop. Three
terminals (all with the venv active):

```powershell
# Terminal A — broker (already running from 0.2)

# Terminal B — GUI server, from central_server\
cd central_server
python server_gui.py --host localhost --port 1883

# Terminal C — simulated robot fleet, from central_server\
cd central_server
python robot_sim.py --robots "1:0.1,0.1 2:0.9,0.1 3:0.5,0.9"
```

In the GUI, choose `triangle`, set `centre x/y` to `0.5 / 0.5`, set `param` to
`0.3`, then click **GO / move**. You should see three robot dots slide into a
triangle, the dashed lines to their target rings shrink, and the dots turn
**green** (arrived) within ~5 cm. Switch the pattern (line/circle/triangle) in
the GUI, adjust centre/param, and click **GO / move** again to re-target. That's
the whole pipeline working with **no camera, no Unity, no ESP32** — a good
baseline to return to if a later stage misbehaves.

> **GUI reading tip.** The header **● camera … fps** dot lights up whenever *any*
> frames arrive on `swarm/camera/frames` or `swarm/simulated/frames` — including
> from `robot_sim.py` or Unity, not just a real camera. The separate **publisher:** field stays
> `stopped` unless the GUI launched a camera itself (it has no start-camera
> button), so don't worry that it reads `stopped` while robots clearly appear.

---

## Stage 1 — GUI server + camera + ArUco markers

**Goal:** the real overhead/phone camera detects ArUco markers, the server turns
them into poses, and the GUI draws **where each robot must go** (numbered target
rings + dashed assignment lines).

```
 phone/USB cam ─▶ camera_aruco.py ─▶ swarm/camera/frames ─▶ server_gui.py
                  (ArUco→arena pose)        (broker)        (arena + slots drawn)
```

### 1.1 Launch the GUI server

```powershell
cd central_server
python server_gui.py --host localhost --port 1883
```

The window has, top to bottom:

- **Header strip** — `● camera  N fps` (frames inbound), `publisher: …`,
  `● calibrated / ○ not calibrated`, `publishing/paused`, and a robot tally.
- **formation** controls — `line / circle / triangle`, `param` (size), `centre x/y`,
  **GO / move**, **pause publishing**, **STOP ALL**. The server starts paused; it
  only sends move commands after you press **GO / move**. GO is blocked if no
  robots have been detected yet, or if a robot is outside the calibrated arena
  bounds; in that case recalibrate the arena before moving.
- **arena (top-down, metres)** — the map. Robots are coloured dots with a heading
  arrow; **target slots are numbered dashed rings**; a grey dashed line joins each
  robot to its assigned slot. Dot colour = state (green arrived, blue moving, amber
  deferred). This is the "where they need to go" view.
- **health** row — camera feed / arena calib / robots seen / converging.
- **robot table** — id, slot, x, y, θ, dist, eta, conf, state.

It will say *not calibrated* and show *no robots detected* until the camera runs.

### 1.2 Find and check the camera (separate terminal)

```powershell
cd central_server\camera

# Which local cameras exist? (USB/webcam) — press Q to close previews
python identify_cameras.py

# Does ArUco detection work at all? Hold a marker up — press Q to quit
python test_detection.py --source 0

# Phone over hotspot (DroidCam default): verify the stream opens
python check_stream.py --source http://172.20.10.1:4747/video
```

Use `--source 0` (or `1`, `2`…) for a USB/built-in camera, or the phone URL
`http://172.20.10.1:4747/video`. `check_stream.py` prints `OK: stream … at WxH`
when reachable. See [platform notes](README.md#platform-notes-macos--linux-vs-windows)
for finding IPs and the hotspot shortcut.

### 1.3 Print the markers

All markers are dictionary **`DICT_4X4_250`** (any online "4x4 / DICT_4X4_250"
generator). Print a few cm across, flat and well-lit:

- **4 corner markers**, IDs **100, 101, 102, 103** — tape one at each arena corner.
  They define the coordinate frame (IDs ≥ 100 are treated as corners).
- **robot markers**, IDs **0–99** (e.g. `1`, `2`, `3`) — these are the robots.

### 1.3.1 Place the corner markers

Yes, the order of the four corner ArUco markers matters. The calibration command
matches each marker ID to the coordinate at the same position in `--corners`.
For the example below:

| marker ID | arena coordinate | physical corner |
|---|---:|---|
| `100` | `0,0` | origin / lower-left |
| `101` | `1,0` | +x corner / lower-right |
| `102` | `1,0.8` | +x,+y corner / upper-right |
| `103` | `0,0.8` | +y corner / upper-left |

The words lower/upper/left/right mean "as you define the arena on the GUI map",
not necessarily how it appears in the camera preview. Pick one corner as the
origin `(0,0)`, define +x along one arena edge, define +y along the adjacent edge,
then tape the IDs to match that coordinate system. If you swap IDs or list the
coordinates in a different order, the map can rotate, mirror, or give wrong
headings.

Measure corner positions to the **centre of each corner marker**, because the
calibration code uses each ArUco marker's detected centre point. If the marker is
taped slightly inside the arena boundary, measure to that marker centre, not to
the outside table edge. For example, if your usable arena is 1.00 m wide but the
corner marker centres are 0.94 m apart, use `0,0 0.94,0 0.94,0.94 0,0.94`.

Robot positions are also marker-centre positions. The displayed robot dot is the
centre of the robot's ArUco marker, so mount the marker close to the robot's real
rotation centre if you want movement to line up cleanly.

Heading comes from the robot marker orientation. The server convention is:

- `theta = 0` means the robot points along arena +x.
- `theta = +1.57` means the robot points 90 degrees counter-clockwise from +x,
  i.e. along arena +y.
- The black marker border orientation matters: mount every robot marker the same
  way, with the marker's "front" aligned to the robot's forward direction.

After calibration, do the turn-sign sanity check in 1.6 before driving robots.

### 1.4 Calibrate the arena

Aim the camera so **all four corner markers are visible at once**, then:

```powershell
cd central_server\camera
python arena_calibration.py `
  --source http://172.20.10.1:4747/video `
  --corners '0,0 1,0 1,0.8 0,0.8' `
  --corner-ids 100 101 102 103
```

> PowerShell uses backtick `` ` `` for line-continuation (not `\`). For a USB
> camera use `--source 0`.

`--corners` are the real-world metre positions of IDs `100 101 102 103` **in that
order** — the example is a **1.0 m × 0.8 m** arena; measure yours and match both
the numbers and the tape. Use the distance between the **marker centres** as the
coordinate values. When all four are seen the preview shows **READY** —
press **S** to save, **Q** to cancel. This writes `arena_calibration.json` into
`central_server\camera\` (the GUI and publisher both read it from there).

The GUI header dot should flip to **● calibrated** within a second.

### 1.5 Run the publisher and watch the arena fill

```powershell
cd central_server\camera
python camera_aruco.py --source http://172.20.10.1:4747/video
```

It loads the calibration, detects robot markers, maps each to an arena pose, and
publishes on `swarm/camera/frames`. Per-frame logs read like
`camera frame 42: seen=[100,101,102,103,1] raw_robots=[1] published=[1]`. The
publisher defaults to 5 fps and prints summaries every 2 seconds or when the
detected/published IDs change. For slower debugging, add e.g.
`--fps 2 --log-interval 5`.

In the **GUI**:

- the **● camera** dot lights and **fps** climbs; **robots seen** health goes green;
- each detected marker appears as a **dot with a heading arrow** in the arena;
- **numbered dashed rings** show the target slots, and a **dashed line** points each
  robot at its assigned slot — *this is the "where they need to go" display*;
- the **robot table** lists `dist`/`eta`/`state` per robot.

**Try it:** click `circle` / `triangle` and change `param` → **GO / move**. The rings
rearrange and every robot's dashed line re-points. Slide a marker toward its ring;
its dot turns **green** when within 5 cm and the server stops commanding it.

**Pass:** markers are detected, drawn in the arena with correct headings, target
slots and assignment lines render, and pattern changes reshape the slots live.

### 1.6 Turn-sign sanity (do this once — it's the #1 demo risk)

From [`05`](05_integration_checklist.md): point a robot marker along **+x** → the
table θ should read ≈ `0.00`. Rotate it **90° counter-clockwise** → θ should climb
toward **+1.57**, *not* −1.57. If it goes negative, the camera's frame is mirrored
and every real robot will turn the wrong way — fix that before Stage 3.

---

## Stage 2 — Add Unity

**Goal:** the server sees the Unity robots (and, optionally, real markers at the
same time) and drives them. Unity is the other team's project at `unity\TINAS`.
The broker defaults to `127.0.0.1`, and the MQTT scripts expose broker fields in
the Inspector for non-local brokers.

### 2.1 Install Unity and open the project (first time)

1. Install **Unity Hub** from [unity.com](https://unity.com/).
2. Install Editor version **`6000.4.7f1`** — the exact build this project uses.
   Find it in the [editor archive](https://unity.com/releases/editor/archive) (or
   Hub → **Installs** → **Install Editor**; Hub also offers to fetch the right
   version when you open the project). Include **Windows Build Support**.
3. In Hub → **Projects** → **Add ▾** → **Add project from disk** → select the
   folder `C:\Users\laure\PycharmProjects\PythonProject8\unity\TINAS`. Open it.
   First load compiles scripts and may take a few minutes.
4. In the **Project** window (bottom of the screen) open `Assets/Scenes/SampleScene`
   (double-click) so the scene is loaded.

### 2.2 Point Unity at your broker

For a single-PC run, leave the default broker address as `127.0.0.1`. If the
broker is on another machine (or you're on a hotspot), select the camera/robot
MQTT components in the scene and set their **MQTT broker** Inspector fields to
that broker IP (e.g. `172.20.10.3`) and port `1883`.

### 2.3 Press Play — what you should see

> **⚠️ Start the broker *first*.** Unity **freezes while the robots connect** to
> the MQTT broker, and **if they can't connect it stays frozen**. So make sure the
> **broker (0.2) is running and the address in `MainInfo.cs` is correct** *before*
> you press Play. If it does lock up, close it via **Task Manager → end the
> *Unity* task** (not Unity Hub), fix the broker/address, and try again.

Press **Play** (top-centre of the Editor). With the **broker (0.2)** and **GUI
server (1.1)** already running, the scene spawns **10 robots** (IDs **0–9**) at
random positions and each connects to the broker. The on-screen text shows
`Robot N connection: True` once connected. Unity does two MQTT things:

- **subscribes** to `swarm/robots/{id}/commands` — so the server can drive each robot;
- **publishes** all robot poses about every `0.2 s` on `swarm/simulated/frames`.

The server subscribes to both `swarm/camera/frames` and `swarm/simulated/frames`,
so real camera frames and Unity frames stay on separate topics. Unity now sends
`theta` in radians and publishes `x,y` in calibrated arena metres. The Inspector
fields **Arena calibration** map Unity world bounds (default `-40..40` on X/Z)
onto the real arena size (default `1.0 m × 0.8 m`; adjust to your measured arena).

### 2.4 Coordinate scale

For the combined real-camera + Unity run, set Unity's **Arena calibration** fields
to the same arena size you used in `arena_calibration.py --corners`. The helper
conversion maps Unity X/Z positions into real-world metres before publishing, and
Unity converts server move distances from metres back into Unity world units when
robots execute commands.

### 2.5 Make the Unity robots visible and moving (Unity-alone — recommended)

This is the realistic Stage-2 demo: **the server drives the Unity robots, no real
camera.** No bridge is needed for the current Unity scripts. With broker + GUI
server running, press Play in Unity. In the GUI, use metre-scale formations such
as `centre x/y = 0.5 / 0.4` and `param = 0.3` for the default `1.0 m × 0.8 m`
arena, then **GO / move**.

Within a second the GUI arena fills with the 10 Unity robots and the server
starts issuing `move` commands; in Unity you'll see the robots rotate and drive
toward their slots.

**Pass:** Unity robots appear in the GUI arena, receive `move` commands, and drive
toward their slots in the Unity scene.

> The Unity-side signed-turn and 5-second pose-cadence issues are fixed in the
> current scripts. If you run an older Unity checkout, update it before testing
> Stage 2.

### 2.6 "Combining" the real camera **and** Unity — what's actually possible

You asked what state this needs to be in. There are **two different "combined"**,
and they're not equally easy:

**A. Visualisation-combined (possible now).** Both feeds show up together in the
server. Run the real camera (`camera_aruco.py`, Stage 1) and Unity at the same
time. They publish onto separate frame topics, and the server draws both.
Requirements:

- **Disjoint IDs.** Unity robots are IDs **0–9**. Give the real markers IDs
  **10–99** so they don't collide.
- Matching arena calibration: set Unity's arena width/height fields to the same
  measured metres used by camera calibration.

**B. Control-combined (possible with calibration).** Driving *both* real robots
*and* Unity robots into one shared metric formation requires the Unity arena
calibration fields to match the physical arena. The server sends moves in metres;
Unity converts those move distances back into Unity world units before executing.

Items 1–3 are the hard blockers for *any* working Unity demo; 4–6 are quality/scope.

---

## Stage 3 — Everything together, ESP32 simulated

**Goal:** the full pipeline with the ESP32 robots **simulated in software** (you
have no hardware). `robot_sim.py` **is** the ESP32 stand-in: it subscribes to
`swarm/robots/{id}/commands`, applies each `move` to an internal pose exactly as
the firmware would (turn `turn` rad, drive `distance` m), and reports the new pose
back on `swarm/camera/frames` — closing the loop with no camera and no robot.

```
              ┌───────────────────────── broker (mosquitto :1883) ─────────────────────────┐
              │                                                                             │
  server_gui.py ──move/halt──▶ swarm/robots/{id}/commands ──▶  robot_sim.py   (sim ESP32)   │
       ▲                                                          │ updates pose             │
       │                                                          ▼                          │
       └────────── swarm/camera/frames ◀── robot_sim.py poses  ◀──┘                          │
                                       ◀── camera_aruco.py (real markers, optional)          │
                                       ◀── Unity on swarm/simulated/frames (optional)        │
```

### 3.1 Run order (each in its own terminal, venv active)

```powershell
# 1) broker  (Stage 0.2, already running)

# 2) GUI server — from central_server\
cd central_server
python server_gui.py --host localhost --port 1883

# 3) simulated ESP32 fleet — from central_server\
cd central_server
python robot_sim.py --robots "1:0.1,0.1 2:0.9,0.1 3:0.5,0.9 4:0.2,0.8"
```

In the GUI, choose the formation and centre/param values you want, then click
**GO / move**. That alone is a complete simulated end-to-end. Then layer on the optional real
pieces from Stages 1–2 **using disjoint IDs** so nobody collides:

- **Real camera** (Stage 1) — give markers IDs that don't clash with the sim's
  (e.g. sim uses 1–4, markers use 10+). Run `camera_aruco.py`.
- **Unity** (Stage 2) — Press Play in Unity. Unity is IDs 0–9; keep the sim and
  markers off 0–9 if you add Unity too.

> `robot_sim.py` flags: `--instant` teleports straight to each waypoint (fastest to
> watch convergence); default is animated at `--speed 0.25` m/s, `--turn-rate 2.5`
> rad/s; `--rate 10` sets the pose publish rate (Hz).

### 3.2 What to verify (pass criteria)

- Every simulated robot gets `move` commands and drives to its slot; dots go green;
  the server stops commanding it within 5 cm (`SLOT_TOLERANCE`).
- Changing the pattern in the GUI re-targets everyone.
- **STOP ALL** stops every robot immediately (kill-switch).
- With real markers and/or Unity added, all sources appear in one arena with **no
  ID collisions**.

### 3.3 Pre-demo 10-minute smoke checklist (from [`05`](05_integration_checklist.md))

1. Broker + GUI server up; a source connects (camera dot ●).
2. **Single-robot turn-sign bench check** (Stage 1.6) — must pass.
3. Two robots on a `line`, inside the arena — both converge, `dist` → 0.
4. Re-pattern live (triangle, circle) — every robot re-targets.
5. Add a robot mid-run (new marker / extra `--robots` entry) — within ~1 s it joins
   and the formation re-solves.
6. **STOP ALL** — everything stops.

> **Before real ESP32 hardware:** confirm the firmware's stop keyword matches the
> server. The server emits `command:"halt"`; an earlier scan of
> `esp_code/ESP_code.ino` suggested it may key on `stop`. `robot_sim.py` accepts
> **both**, so the simulation passes even if the firmware doesn't — reconcile this
> (and the turn-sign/units in [`05`](05_integration_checklist.md)) before wiring real robots.

---

## Troubleshooting

| Stage | Symptom | Cause / fix |
|---|---|---|
| any | `ConnectionRefusedError` on connect | Broker not running, or wrong `--host/--port`. Start Mosquitto (0.2); confirm port 1883. |
| any | `'source' is not recognized` / `Activate.ps1` blocked | Activate the venv with `.venv\Scripts\Activate.ps1` (not bash `source`); allow scripts (0.1). |
| any | `ModuleNotFoundError: paho` / `cv2` / `rich` | venv not active or deps not installed: `pip install -r central_server\requirements.txt`. |
| any | Phone/Unity can't reach broker | Firewall blocking 1883 — allow it (platform notes §5); make sure `mosquitto.conf` has `listener 1883` (not localhost-only). |
| 1 | GUI header **publisher: stopped** but robots appear | Expected — that field tracks only a GUI-launched camera. Inbound frames still fill the arena and light the **● camera** dot. |
| 1 | Calibration never shows **READY** | Not all of IDs 100–103 visible at once, or too small/blurry. Reposition; improve lighting. |
| 1 | Publisher logs `published robots []` | Marker not detected: wrong dictionary (need `DICT_4X4_250`), ID ≥ 100 (treated as a corner), or poor print/lighting. |
| 1 | Poses mirrored / θ negative on CCW turn | Frame mirrored — `--corners` order doesn't match tape, or arena measured wrong. Recalibrate (1.4); see 1.6. |
| 2 | Unity **frozen** after pressing Play | It can't reach the broker. Start Mosquitto (0.2) and fix `MainInfo.cs` *before* Play. To recover: Task Manager → end the **Unity** task (not Hub). |
| 2 | Unity says CONNECTION FAILED | Wrong broker IP in `MainInfo.cs` (2.2), or broker/firewall down. Use `127.0.0.1` for same-PC. |
| 2 | Unity robots appear but don't move | Check the robot MQTT connection text, broker address/port Inspector fields, and ID collisions with real markers/sim robots. |
| 2 | Unity robots barely visible / off-canvas | Arena calibration mismatch — set Unity's arena width/height and Unity min/max X/Z fields to match the scene and measured arena. |
| 2 | Convergence very slow / jerky | Unity should publish every ~0.2 s. Confirm `mqttMsgDelaySeconds` in `RobotHandlerMQTT.cs` has not been changed back to `5`. |
| 3 | Two robots fight over one slot / flicker | ID collision between sim, markers, and/or Unity. Use disjoint ID ranges (3.1). |

---

## Appendix — command cheat-sheet

```powershell
# Broker (repo root)
& "C:\Program Files\mosquitto\mosquitto.exe" -c mosquitto.conf -v

# GUI server (central_server\)
python server_gui.py --host localhost --port 1883

# Camera: discover / test / calibrate / publish (central_server\camera\)
python identify_cameras.py
python test_detection.py --source 0
python check_stream.py  --source http://172.20.10.1:4747/video
python arena_calibration.py --source http://172.20.10.1:4747/video --corners '0,0 1,0 1,0.8 0,0.8' --corner-ids 100 101 102 103
python camera_aruco.py  --source http://172.20.10.1:4747/video

# Simulated ESP32 fleet (central_server\)
python robot_sim.py --robots "1:0.1,0.1 2:0.9,0.1 3:0.5,0.9"

# Inspect traffic (any terminal)
mosquitto_sub -h localhost -t 'swarm/robots/+/commands' -v
mosquitto_sub -h localhost -t 'swarm/camera/frames' -v
mosquitto_sub -h localhost -t 'swarm/simulated/frames' -v
```

**Topics & payloads**

```
swarm/camera/frames                 (camera / robot_sim → server)
  {"frame_id":1,"robots":[{"robot_id":1,"x":0.10,"y":0.20,"theta":0.00,"confidence":0.95}]}

swarm/simulated/frames              (Unity → server)
  {"message_id":1,"source":"unity","coordinate_frame":"arena_metres","theta_units":"radians",
   "robots":[{"robot_id":1,"x":0.10,"y":0.20,"theta":0.00,"confidence":0.95}]}

swarm/robots/{robot_id}/commands    (server → robot / sim / Unity)
  {"timestamp":…,"robot_id":1,"command":"move","turn":<rad CCW>,"distance":<m>,"sequence":1}
  {"timestamp":…,"robot_id":1,"command":"halt","sequence":2}

```

# TINAS Swarm Robot Controller

TINAS connects camera-based robot tracking, a central formation server, Unity
simulation, and ESP32-driven physical robots over MQTT.

```text
camera / Unity / simulator
        -> swarm/camera/frames or swarm/simulated/frames
        -> central_server/server_gui.py
        -> swarm/robots/{id}/commands
        -> Unity robots or ESP32 robots
```

Each command = a turn (radians), then a forward distance (metres).

## Project Layout

| Path | Purpose |
|---|---|
| `central_server/` | Python server, GUI, camera publisher, simulated robots |
| `central_server/camera/` | ArUco detection and arena calibration |
| `central_server/docs/` | Design docs and hands-on test walkthroughs |
| `unity/TINAS/` | Unity robot simulation |
| `robot/robot.ino` | ESP32 physical robot firmware |
| `mosquitto.conf` | Local MQTT broker config for LAN/hotspot testing |

## Requirements

Windows or macOS, Python 3.10+, Mosquitto MQTT broker. Optional: Unity Editor
`6000.4.7f1`, Arduino IDE with ESP32 board support, phone/USB camera.

## Setup

```powershell
# Windows
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r central_server\requirements.txt
```

```bash
# macOS
python3 -m venv .venv
source .venv/bin/activate
pip install -r central_server/requirements.txt
```

Activate the venv in every new terminal. If PowerShell blocks activation:
`Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned`.

## Run it

1. **Broker** — `& "C:\Program Files\mosquitto\mosquitto.exe" -c mosquitto.conf -v`
   (macOS: `brew install mosquitto && mosquitto -c mosquitto.conf -v`). Listens on
   `0.0.0.0:1883` — trusted networks only.
2. **Server GUI** — `cd central_server && python server_gui.py --host localhost --port 1883`.
   Starts paused; pick a formation and press `GO / move`. Blocked if no robots
   are detected or one is outside the calibrated arena.
3. **Smoke test without hardware** — `python robot_sim.py --robots "1:0.15,0.15 2:0.85,0.15 3:0.15,0.85"`
   proves broker + server + assignment + movement. Then `GO / move` in the GUI.

## Camera and ArUco

- Dictionary `DICT_4X4_250`. Corner markers `100`–`103`, robot markers `0`–`99`.
  Measure to each marker's **centre**.
- Calibrate: `cd central_server\camera` then
  `python arena_calibration.py --source http://172.20.10.1:4747/video --corners '0,0 0.6,0 0.6,0.6 0,0.6' --corner-ids 100 101 102 103`
  (`--source 0` for a USB camera).
- Publish: `python camera_aruco.py --source http://172.20.10.1:4747/video --robot-ids 1 2 3 --fps 5`
- Heading: `theta=0` is arena +x, `theta=+1.57` is arena +y. Mount every robot
  marker the same way relative to forward.

Full walkthrough with troubleshooting: [`central_server/docs/02_aruco_markers.md`](central_server/docs/02_aruco_markers.md).

## Unity

Open `unity/TINAS` in Unity Hub (editor `6000.4.7f1`), open `Assets/Scenes/SampleScene`.
Broker address `127.0.0.1`, port `1883`, arena size matching the real/test arena.
**Start the broker before pressing Play** — Unity freezes while connecting and
stays frozen if it can't reach the broker. Unity robot IDs are `0`–`9`; don't
reuse those for real ArUco robots or `robot_sim.py` at the same time.

## ESP32 physical robots

Open `robot/robot.ino` in Arduino IDE (`PubSubClient`, `ArduinoJson`, `ESP32Servo`
+ ESP32 board support). Edit per robot before flashing: Wi-Fi creds, `MQTT_HOST`
(broker PC IP), unique `ROBOT_ID`, servo pins/calibration (`LEFT/RIGHT_SERVO_PIN`,
`*_STOP_US`, `*_INVERT`, `TURN_90_MS`, `SPEED_M_PER_S`).

> **Important:** the server sends halt as `{"command":"halt"}`; if the sketch
> checks for `"stop"` instead, update it so `STOP ALL` works.

## MQTT protocol

```json
// camera/server pose frame
{"frame_id": 1, "robots": [{"robot_id": 1, "x": 0.10, "y": 0.20, "theta": 0.00, "confidence": 0.95}]}
// server/robot move command
{"timestamp": 1779207217.19, "robot_id": 1, "command": "move", "turn": 0.785, "distance": 0.42, "sequence": 1}
```

Full contract: [`central_server/docs/mqtt_protocol.md`](central_server/docs/mqtt_protocol.md).

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| GUI has no robots | camera/Unity/sim not publishing, wrong broker host, or wrong IDs |
| Camera log has `missing_expected` | marker not visible, wrong ID, blur, glare, too small |
| Camera log has `reproj_WARN` | recalibrate arena with all four corners visible |
| GUI blocks GO | robot outside calibrated arena, or none detected |
| Robots deferred | planned paths too close; increase formation spacing |
| ESP32 doesn't receive/halt | check `MQTT_HOST`, `ROBOT_ID`, and the `halt`/`stop` firmware mismatch above |

Detailed test walkthroughs, integration risks, and design docs live in
[`central_server/docs/`](central_server/docs/README.md).

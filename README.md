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

The central server plans relative robot moves. Each command is a turn in radians
followed by a forward distance in metres.

## Project Layout

| Path | Purpose |
|---|---|
| `central_server/` | Python server, GUI, camera publisher, simulated robots |
| `central_server/camera/` | ArUco detection and arena calibration |
| `unity/TINAS/` | Unity robot simulation |
| `esp_code/ESP_code.ino` | ESP32 physical robot firmware |
| `mosquitto.conf` | Local MQTT broker config for LAN/hotspot testing |
| `central_server/docs/tests/06_staged_integration_windows.md` | Detailed staged Windows integration test |

## Requirements

- Windows PC or macOS machine
- Python 3.10+ recommended
- Mosquitto MQTT broker
- Optional: Unity Editor `6000.4.7f1`
- Optional: Arduino IDE with ESP32 board support
- Optional: phone/USB camera for ArUco tracking

## 1. Python Setup

From the repo root on Windows PowerShell:

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r central_server\requirements.txt
```

On macOS:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r central_server/requirements.txt
```

If PowerShell blocks activation:

```powershell
Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
```

Activate the venv again in every new terminal.

## 2. MQTT Broker

Install Mosquitto from `https://mosquitto.org/download/`.

Start the broker from the repo root on Windows:

```powershell
& "C:\Program Files\mosquitto\mosquitto.exe" -c mosquitto.conf -v
```

On macOS:

```bash
brew install mosquitto
mosquitto -c mosquitto.conf -v
```

`mosquitto.conf` listens on `0.0.0.0:1883`, so phones, Unity, and ESP32 boards on
the same LAN/hotspot can connect. Keep this on a trusted network only.

If Windows Defender asks, allow Mosquitto on private networks.

## 3. Start the Central Server GUI

In a second terminal on Windows:

```powershell
cd central_server
python server_gui.py --host localhost --port 1883
```

On macOS:

```bash
cd central_server
python3 server_gui.py --host localhost --port 1883
```

The GUI starts paused. Select a formation, adjust centre and spacing/size, then
press `GO / move`. Robots do not move just because you preview a pattern.

The GUI blocks `GO / move` if no robots are detected or if robot positions are
outside the calibrated arena.

## 4. Smoke Test Without Hardware

Use the simulated robot fleet to prove broker, server, assignments, and movement:

Windows:

```powershell
cd central_server
python robot_sim.py --robots "1:0.15,0.15 2:0.85,0.15 3:0.15,0.85"
```

macOS:

```bash
cd central_server
python3 robot_sim.py --robots "1:0.15,0.15 2:0.85,0.15 3:0.15,0.85"
```

In the GUI, choose a formation and press `GO / move`.

## 5. Camera and ArUco Setup

Print ArUco markers from dictionary `DICT_4X4_250`.

- Corner/reference markers: IDs `100`, `101`, `102`, `103`
- Robot markers: IDs `0` to `99`

Place corner markers in the same order as the calibration command. For a
`0.60 m x 0.60 m` arena:

| ID | Coordinate | Corner |
|---|---|---|
| `100` | `0,0` | origin |
| `101` | `0.6,0` | +x |
| `102` | `0.6,0.6` | +x,+y |
| `103` | `0,0.6` | +y |

Measure to the centre of each corner marker, not the outside table edge.

Calibrate on Windows PowerShell:

```powershell
cd central_server\camera
python arena_calibration.py `
  --source http://172.20.10.1:4747/video `
  --corners '0,0 0.6,0 0.6,0.6 0,0.6' `
  --corner-ids 100 101 102 103
```

Calibrate on macOS:

```bash
cd central_server/camera
python3 arena_calibration.py \
  --source http://172.20.10.1:4747/video \
  --corners '0,0 0.6,0 0.6,0.6 0,0.6' \
  --corner-ids 100 101 102 103
```

For a USB camera, use `--source 0`.

Run the camera publisher for three expected robots:

Windows:

```powershell
python camera_aruco.py --source http://172.20.10.1:4747/video --robot-ids 1 2 3 --fps 5 --log-interval 3
```

macOS:

```bash
python3 camera_aruco.py --source http://172.20.10.1:4747/video --robot-ids 1 2 3 --fps 5 --log-interval 3
```

If a marker is detected but not published, read the camera log:

- `robots_seen=[...]`: robot marker IDs detected
- `published=[...]`: robot IDs sent to the server
- `missing_expected=[...]`: expected IDs not detected
- `ignored_by_robot_ids=[...]`: detected IDs excluded by `--robot-ids`
- `low_conf=...`: low confidence, but confidence no longer filters by default
- `reproj_WARN=...`: calibration likely does not match the current setup

Heading convention:

- `theta = 0`: robot points along arena +x
- `theta = +1.57`: robot points along arena +y
- Mount all robot markers in the same orientation relative to robot forward

## 6. Unity Setup

Open `unity/TINAS` in Unity Hub with editor `6000.4.7f1`.

Open `Assets/Scenes/SampleScene`, then check the MQTT scripts in the Inspector:

- Broker address: `127.0.0.1` if Unity runs on the broker PC
- Broker port: `1883`
- Arena calibration: set width/height to match the real or test arena

Press Play after the broker and `server_gui.py` are running.

Unity publishes simulated robot frames to:

```text
swarm/simulated/frames
```

Unity robots subscribe to:

```text
swarm/robots/{id}/commands
```

Unity robot IDs are currently `0` to `9`. Avoid using the same IDs for real
ArUco robots or `robot_sim.py` at the same time.

## 7. ESP32 Physical Robot Setup

Open `esp_code/ESP_code.ino` in Arduino IDE.

Install libraries:

- `PubSubClient`
- `ArduinoJson`
- `ESP32Servo`

Install ESP32 board support for your board.

Before flashing each robot, edit these constants:

```cpp
const char* WIFI_SSID = "...";
const char* WIFI_PASS = "...";
const char* MQTT_HOST = "...";  // IP of the PC running Mosquitto
const int ROBOT_ID = 1;         // unique per robot
```

Also check servo pins and calibration:

```cpp
const int LEFT_SERVO_PIN  = 20;
const int RIGHT_SERVO_PIN = 19;
const int LEFT_STOP_US  = 1500;
const int RIGHT_STOP_US = 1500;
const bool LEFT_INVERT  = false;
const bool RIGHT_INVERT = true;
unsigned long TURN_90_MS = 3000;
float SPEED_M_PER_S = 0.05f;  // measured drive speed at DEFAULT_SPEED; distance arrives in metres
```

Each ESP32 subscribes to:

```text
swarm/robots/{ROBOT_ID}/commands
```

Important: the server sends halt commands as:

```json
{"command":"halt"}
```

The current ESP32 sketch checks for `"stop"`. Before using real robots, update
the sketch to accept `"halt"` as well as `"stop"` so the GUI `HALT all` button
works on physical robots.

## 8. Run Everything Together

Recommended startup order:

1. Start Mosquitto broker.
2. Start `server_gui.py`.
3. Start camera publisher or Unity.
4. Power ESP32 robots after broker/server are up.
5. Confirm all expected robot IDs appear in the GUI.
6. Choose formation, centre, and spacing/size.
7. Press `GO / move`.
8. Use `HALT all` as the kill switch.

For early tests, use only one source of robot poses at a time:

- `robot_sim.py` only
- Unity only
- real camera + real ESP32 only

When combining sources, all robot IDs must be unique.

## 9. MQTT Protocol

Camera/server pose frame:

```json
{
  "frame_id": 1,
  "robots": [
    {"robot_id": 1, "x": 0.10, "y": 0.20, "theta": 0.00, "confidence": 0.95}
  ]
}
```

Server/robot move command:

```json
{
  "timestamp": 1779207217.187376,
  "robot_id": 1,
  "command": "move",
  "turn": 0.7853981634,
  "distance": 0.42,
  "sequence": 1
}
```

See `central_server/docs/mqtt_protocol.md` for the detailed contract.

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| GUI has no robots | camera publisher/Unity/sim not publishing frames, wrong broker host, or wrong IDs |
| Camera log has `missing_expected` | marker not visible, wrong marker ID, blur, glare, too small |
| Camera log has `ignored_by_robot_ids` | marker detected but excluded by `--robot-ids` |
| Camera log has `reproj_WARN` | recalibrate arena with all four corner markers visible |
| GUI blocks GO because outside arena | wrong calibration or robot marker projected outside arena bounds |
| Robots are deferred | planned paths are too close; increase formation spacing/size |
| ESP32 does not receive commands | wrong `MQTT_HOST`, Wi-Fi, firewall, or `ROBOT_ID` mismatch |
| ESP32 does not halt | firmware must accept `command:"halt"` |

## More Detailed Walkthrough

For a step-by-step Windows integration path, use:

```text
central_server/docs/tests/06_staged_integration_windows.md
```

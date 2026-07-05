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

Windows (PowerShell), from repo root:

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r central_server\requirements.txt
```

macOS:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r central_server/requirements.txt
```

- Activate the venv in every new terminal.
- If PowerShell blocks activation: `Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned`

## 2. MQTT Broker

Install from `https://mosquitto.org/download/`.

Windows:

```powershell
& "C:\Program Files\mosquitto\mosquitto.exe" -c mosquitto.conf -v
```

macOS:

```bash
brew install mosquitto
mosquitto -c mosquitto.conf -v
```

- `mosquitto.conf` listens on `0.0.0.0:1883` — phones, Unity, and ESP32 on the
  same LAN/hotspot can connect. Trusted networks only.
- Allow Mosquitto through Windows Defender if prompted.

## 3. Start the Central Server GUI

Windows:

```powershell
cd central_server
python server_gui.py --host localhost --port 1883
```

macOS:

```bash
cd central_server
python3 server_gui.py --host localhost --port 1883
```

- Starts paused — robots don't move until you press `GO / move`.
- Pick a formation, adjust centre and spacing/size, then `GO / move`.
- Blocked if no robots are detected, or a robot is outside the calibrated arena.

## 4. Smoke Test Without Hardware

Simulated robot fleet — proves broker, server, assignment, and movement:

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

In the GUI, pick a formation and press `GO / move`.

## 5. Camera and ArUco Setup

- Print ArUco markers, dictionary `DICT_4X4_250`.
- Corner/reference markers: IDs `100`–`103`. Robot markers: IDs `0`–`99`.
- Place corner markers in the same order as the calibration command, measuring
  to each marker's **centre**, not the table edge.

Example for a `0.60 m x 0.60 m` arena:

| ID | Coordinate | Corner |
|---|---|---|
| `100` | `0,0` | origin |
| `101` | `0.6,0` | +x |
| `102` | `0.6,0.6` | +x,+y |
| `103` | `0,0.6` | +y |

Calibrate (Windows):

```powershell
cd central_server\camera
python arena_calibration.py `
  --source http://172.20.10.1:4747/video `
  --corners '0,0 0.6,0 0.6,0.6 0,0.6' `
  --corner-ids 100 101 102 103
```

Calibrate (macOS):

```bash
cd central_server/camera
python3 arena_calibration.py \
  --source http://172.20.10.1:4747/video \
  --corners '0,0 0.6,0 0.6,0.6 0,0.6' \
  --corner-ids 100 101 102 103
```

Use `--source 0` for a USB camera.

Run the camera publisher (Windows):

```powershell
python camera_aruco.py --source http://172.20.10.1:4747/video --robot-ids 1 2 3 --fps 5 --log-interval 3
```

macOS:

```bash
python3 camera_aruco.py --source http://172.20.10.1:4747/video --robot-ids 1 2 3 --fps 5 --log-interval 3
```

Camera log fields, if a marker is detected but not published:

- `robots_seen=[...]`: robot marker IDs detected
- `published=[...]`: robot IDs sent to the server
- `missing_expected=[...]`: expected IDs not detected
- `ignored_by_robot_ids=[...]`: detected IDs excluded by `--robot-ids`
- `low_conf=...`: low confidence (no longer filters by default)
- `reproj_WARN=...`: calibration likely doesn't match the current setup

Heading convention:

- `theta = 0`: robot points along arena +x
- `theta = +1.57`: robot points along arena +y
- Mount all robot markers in the same orientation relative to robot forward

## 6. Unity Setup

- Open `unity/TINAS` in Unity Hub, editor `6000.4.7f1`.
- Open `Assets/Scenes/SampleScene`; check MQTT scripts in the Inspector:
  - Broker address `127.0.0.1` (if Unity runs on the broker PC), port `1883`
  - Arena calibration width/height matching the real or test arena
- Press Play after the broker and `server_gui.py` are running.

Topics:

```text
Unity publishes -> swarm/simulated/frames
Unity subscribes -> swarm/robots/{id}/commands
```

Unity robot IDs are `0`–`9`. Don't reuse those IDs for real ArUco robots or
`robot_sim.py` at the same time.

## 7. ESP32 Physical Robot Setup

Open `esp_code/ESP_code.ino` in Arduino IDE. Install libraries `PubSubClient`,
`ArduinoJson`, `ESP32Servo`, plus ESP32 board support.

Edit per robot before flashing:

```cpp
const char* WIFI_SSID = "...";
const char* WIFI_PASS = "...";
const char* MQTT_HOST = "...";  // IP of the PC running Mosquitto
const int ROBOT_ID = 1;         // unique per robot
```

Servo pins and calibration:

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

Each ESP32 subscribes to `swarm/robots/{ROBOT_ID}/commands`.

> **Important:** the server sends halt as `{"command":"halt"}`, but the ESP32
> sketch checks for `"stop"`. Update the sketch to accept both before using
> real robots, so the GUI `STOP ALL` button works.

## 8. Run Everything Together

1. Start Mosquitto broker.
2. Start `server_gui.py`.
3. Start camera publisher or Unity.
4. Power ESP32 robots after broker/server are up.
5. Confirm all expected robot IDs appear in the GUI.
6. Choose formation, centre, and spacing/size.
7. Press `GO / move`.
8. Use `STOP ALL` as the kill switch.

For early tests, use one pose source at a time (`robot_sim.py`, Unity, or real
camera+ESP32). When combining sources, all robot IDs must be unique.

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

Full contract: `central_server/docs/mqtt_protocol.md`.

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

Step-by-step Windows integration path: `central_server/docs/tests/06_staged_integration_windows.md`

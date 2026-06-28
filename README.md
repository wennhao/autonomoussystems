# TINAS — Swarm Robot Controller

Camera reads ArUco markers → central server assigns robots to formation slots → sends movement commands over MQTT.

```
┌─────────────────────────────────────────────────────┐
│                  MQTT Broker (localhost)             │
└──────────┬──────────────────────────┬───────────────┘
           │ swarm/camera/frames      │ swarm/robots/{id}/commands
           │ (robot poses, 30 Hz)     │ (relative move commands)
           ▼                          ▲
┌──────────────────┐        ┌─────────────────────────┐
│  Camera source   │        │     Central Server      │
│  Unity / ArUco   │        │  central_server/        │
└──────────────────┘        │  - assign (Hungarian)   │
                            │  - plan paths           │
┌──────────────────┐        │  - publish commands     │
│  Robots          │        └─────────────────────────┘
│  Unity sim  ◄────┘
│  Physical carts
└──────────────────┘
```

---

## Setup

```bash
cd central_server
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python3 server.py --host localhost --port 1883
```

Install MQTT broker (macOS):
```bash
brew install mosquitto
```

---

## Running

Open **3 terminals**, all in `central_server/` with the venv active.

**1. MQTT broker**
```bash
/usr/local/sbin/mosquitto -v
```

**2. Central server**
```bash
python3 mqtt_receiver.py
```

**3. Camera source** — pick one:

| Source | Command |
|--------|---------|
| Laptop webcam | `python3 camera_aruco.py --source 0` |
| Phone (browser) | `python3 camera_phone.py --cert cert.pem --key key.pem` |
| IP Webcam app | `python3 camera_aruco.py --source http://192.168.x.x:8080/video` |
| Unity sim | run Unity scene — it publishes automatically |

---

## Phone camera setup (first time)

Generate a self-signed cert (one time, not committed to git):
```bash
openssl req -x509 -newkey rsa:2048 -keyout key.pem -out cert.pem -days 365 -nodes -subj "/CN=tinas"
```

Run:
```bash
python3 camera_phone.py --cert cert.pem --key key.pem --skip-calibration
```

Open the printed `https://` URL on your phone → tap **Advanced → Proceed** → allow camera.

---

## Arena calibration (required for real robots)

Print 4 ArUco markers with IDs **100–103**, place them at the arena corners, then:

```bash
python3 arena_calibration.py --source 0 --corners '0,0 1,0 1,0.8 0,0.8'
```

This creates `arena_calibration.json`. Remove `--skip-calibration` after this is done.

---

## MQTT topics

| Topic | Direction | Description |
|-------|-----------|-------------|
| `swarm/camera/frames` | camera → server | Robot poses at 30 Hz |
| `swarm/robots/{id}/commands` | server → robot | Movement commands |

---

## Repo

| Folder | Description |
|--------|-------------|
| `central_server/` | Python orchestrator (assignment, path planning, MQTT) |
| `unity/` | Unity simulation (camera publisher + robot subscribers) |
| `tinlabautonomous/` | Standalone Pygame swarm reference sim |

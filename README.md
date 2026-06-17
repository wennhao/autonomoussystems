# TINAS — Swarm Robot Controller

School project for the TINLab Autonomous Systems course.

A central server orchestrates a swarm of robots into formations. It reads robot positions from a camera, solves the optimal assignment, and sends movement commands back over MQTT.

## Architecture

```
┌─────────────────────────────────────────────────────┐
│                  MQTT Broker (localhost)             │
└──────────┬──────────────────────────┬───────────────┘
           │ swarm/camera/frames      │ swarm/robots/{id}/commands
           │ (robot poses, 30 Hz)     │ (goto waypoints)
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

**Central server** is the brain — it subscribes to camera data and publishes waypoints.  
**Unity** acts as both the camera (publishes poses) and the robot simulator (receives commands).  
**Physical carts** subscribe to the same command topics as simulated robots — same protocol, no special case.

## Quick start

```bash
cd central_server
pip install -r requirements.txt
python3 mqtt_receiver.py --host localhost --port 1883
```

Requires a running MQTT broker (`mosquitto -v` for local testing).

## Repo structure

| Folder | Description |
|---|---|
| `central_server/` | Python orchestrator: state, assignment, path planning, MQTT |
| `unity/` | Unity simulation (camera publisher + robot subscribers) |
| `tinlabautonomous/` | Swarm simulation |

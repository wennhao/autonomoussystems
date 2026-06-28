# MQTT protocol

Broker for local testing: `localhost:1883`. For integration, use the IP of the
machine running the broker.

## What changed

Robot commands are now **relative moves** (`turn` + `distance`) instead of an
absolute `goto {x, y}`. The robots don't know where they are, so the server uses
the camera's heading to compute the move in the robot's own frame. The camera
message is unchanged.

## Topics

```text
swarm/camera/frames              # camera publishes
swarm/robots/{robot_id}/commands # server publishes
```

## Camera → server

One message per frame:

```json
{
  "timestamp": 1779207217.077376,
  "frame_id": 1,
  "robots": [
    { "robot_id": 1, "x": 0.10, "y": 0.20, "theta": 0.00, "confidence": 0.95 }
  ]
}
```

- `x`, `y` in metres; `theta` in radians, CCW from +x.
- `confidence` optional. Missing robots are omitted from `robots`.

## Server → robot

One message per robot:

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

- `command`: `"move"` or `"halt"`.
- `turn`: relative heading change in radians, applied first. +CCW, range `(-pi, pi]`.
- `distance`: forward travel in metres after the turn. `>= 0`.
- The robot turns, then drives, then stops. Pure turn = `distance` 0; pure drive = `turn` 0.
- `halt` carries no `turn`/`distance`.
- `sequence` increases per robot; robots drop duplicate/stale commands.

## Quick test

```bash
mosquitto -v                                                # broker
python3 server.py --host localhost --port 1883             # server
mosquitto_sub -h localhost -t swarm/robots/1/commands       # watch output
mosquitto_pub -h localhost -t swarm/camera/frames -m '{"timestamp":'"$(date +%s)"'.0,"frame_id":1,"robots":[{"robot_id":1,"x":0.10,"y":0.20,"theta":0.00,"confidence":0.95}]}'
```

`timestamp` must be current — the server drops robots whose frames are older than
0.5 s as lost, so use `$(date +%s)` rather than a hardcoded value.

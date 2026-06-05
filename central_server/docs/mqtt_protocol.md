# MQTT protocol

Broker for local testing:

```text
localhost:1883
```

For integration, use the IP address of the laptop/PC running the broker.

## Topics

```text
swarm/camera/frames
swarm/robots/{robot_id}/commands
```

Camera publishes to:

```text
swarm/camera/frames
```

The central computer publishes robot commands to:

```text
swarm/robots/1/commands
swarm/robots/2/commands
swarm/robots/3/commands
```

## Camera message

One JSON message per camera frame:

```json
{
  "timestamp": 1779207217.077376,
  "frame_id": 1,
  "robots": [
    {
      "robot_id": 1,
      "x": 0.10,
      "y": 0.20,
      "theta": 0.00,
      "confidence": 0.95
    }
  ]
}
```

Notes:

- `x` and `y` are in metres.
- `theta` is in radians.
- `robot_id` is the ArUco/robot ID.
- `confidence` is optional.
- Missing robots are left out of the `robots` list.

## Robot command

One JSON message per robot:

```json
{
  "timestamp": 1779207217.187376,
  "robot_id": 1,
  "command": "goto",
  "waypoint": {
    "x": 0.30,
    "y": 0.50
  },
  "sequence": 1
}
```

For now the only command we use is:

```text
goto
```

`sequence` increases per robot. Robots can use it to ignore duplicate old
commands.

## Quick test

Start broker:

```bash
mosquitto -v
```

Run central computer MQTT receiver:

```bash
python3 mqtt_receiver.py --host localhost --port 1883
```

Send fake camera frame:

```bash
mosquitto_pub -h localhost -t swarm/camera/frames -m '{"timestamp":1779207217.077376,"frame_id":1,"robots":[{"robot_id":1,"x":0.10,"y":0.20,"theta":0.00,"confidence":0.95}]}'
```

Listen for robot 1 commands:

```bash
mosquitto_sub -h localhost -t swarm/robots/1/commands
```

# Wire the camera into the server with ArUco markers

Builds on [01](01_camera_and_server.md) — here the phone feeds **real robot
poses** to the server. Calibrate the arena, run the publisher, move one marker
by hand, watch `move` commands.

```
phone ──MJPEG──▶ camera_aruco.py ──▶ swarm/camera/frames ──▶ server ──▶ swarm/robots/{id}/commands
        (ArUco → arena pose)              (broker)                    (watch with mosquitto_sub)
```

Do [01](01_camera_and_server.md) first. Venv setup: [platform notes](README.md#platform-notes-macoslinux-vs-windows).

## 0. Print the markers

Dictionary **`DICT_4X4_250`**. **4 corner markers**, IDs **100–103**, one per
arena corner (define the coordinate frame). **1 robot marker**, ID **0–99**
(e.g. `1`), moved by hand. IDs **≥ `--ref-id-threshold`** (default 100) are
corners; below it, robots. Print a few cm across, keep flat and well-lit.

## 1. Start broker and server

```bash
mosquitto -c mosquitto.conf -v          # repo root
cd central_server && python server.py --host localhost --port 1883
```

## 2. Calibrate the arena

All four corner markers visible at once, then (from `central_server/camera/`):

```bash
python arena_calibration.py \
  --source http://172.20.10.1:4747/video \
  --corners '0,0 1,0 1,0.8 0,0.8' \
  --corner-ids 100 101 102 103
```

(Windows: backslash `cd`, backtick `` ` `` for line continuation.)

`--corners` are real-world metre positions of IDs `100 101 102 103` **in that
order** — measure to each marker's **centre**, adjust for your arena. Preview
shows **READY** once all four are seen; **S** to save, **Q** to cancel. Writes
`arena_calibration.json` into `central_server/camera/` — run the publisher
from the same folder.

## 3. Start the publisher

```bash
python camera_aruco.py --source http://172.20.10.1:4747/video
```

Loads the calibration, detects robot markers (ID < 100), maps to arena pose,
publishes to `swarm/camera/frames`. Useful flags: `--marker-size 0.05` (feeds
`confidence`), `--ref-id-threshold 100`, `--broker`/`--port`.

## 4. Watch the commands

```bash
mosquitto_sub -h localhost -t 'swarm/robots/+/commands' -v
```

Slide the marker around. **Pass:** `move` commands track it, e.g.
`{"timestamp": ..., "robot_id": 1, "command": "move", "turn": -2.21, "distance": 0.5, "sequence": 1}`.
`distance` shrinks to 0 and commands stop within **5 cm** (`SLOT_TOLERANCE`);
move it away and they resume.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `Calibration file '…json' not found` | run step 2, and run the publisher from the same folder |
| Calibration never shows READY | not all 4 corner IDs visible, or too small/blurry |
| Preview closes instantly / no GUI | headless box — OpenCV needs a desktop session |
| Publisher logs `robots []` every frame | marker undetected: wrong dictionary, ID ≥ 100, poor lighting/size |
| Poses mirrored or wrong scale | `--corners` order doesn't match physical placement — re-measure and recalibrate |
| Cycle logs but no command | marker within 5 cm of its slot; move it further away |

## Next

Single marker works? Run the full acceptance test: [`03_full_end_to_end.md`](03_full_end_to_end.md).

# Wire the camera into the server with ArUco markers

Builds on [`01_camera_and_server.md`](01_camera_and_server.md). There the two
halves were checked in isolation; here the **phone actually feeds real robot
poses to the server**. You calibrate the arena, run the publisher, and move a
single ArUco marker by hand while the server emits `move` commands for it.

```
  phone ──MJPEG──▶ camera_aruco.py ──▶ swarm/camera/frames ──▶ server ──▶ swarm/robots/{id}/commands
                   (ArUco → arena pose)        (broker)                              (watch with mosquitto_sub)
```

Do [`01_camera_and_server.md`](01_camera_and_server.md) first — if either half
fails there, fix it before adding markers.

## 0. Print the markers

All markers come from dictionary **`DICT_4X4_100`**. Use any online ArUco
generator set to "4x4" / "DICT_4X4_100".

- **4 corner markers**, IDs **100, 101, 102, 103** — tape one at each corner of
  the arena rectangle. These define the coordinate frame.
- **1 robot marker**, an ID in **0–99** (e.g. ID `1`) — this stands in for a
  robot; you'll slide it around by hand.

IDs **≥ `--ref-id-threshold`** (default **100**) are treated as arena corners;
IDs **below** it are robots. So keep robots in 0–99 and corners in 100–103.

Print them a few centimetres across and keep them flat and well-lit — small,
warped, or blurry markers won't be detected.

## 1. Start the broker and server

Same as test 1. Broker from the repo root:

```bash
mosquitto -c mosquitto.conf -v
```

Server, inside `central_server/`:

```bash
cd central_server
python3 server.py --host localhost --port 1883
```

## 2. Calibrate the arena

Point the phone at the arena so **all four corner markers are visible at once**,
then run the calibration tool from the camera folder. Substitute your phone's
stream URL (this doc uses `192.168.1.50`; laptop is `192.168.1.209`):

```bash
cd central_server/camera
python3 arena_calibration.py \
  --source http://192.168.1.50:8080/video \
  --corners '0,0 1,0 1,0.8 0,0.8' \
  --corner-ids 100 101 102 103
```

- `--corners` are the real-world positions (metres) of corner IDs
  `100 101 102 103`, in that order. The example is a 1.0 m × 0.8 m arena —
  measure yours and adjust both `--corners` and the physical tape positions.
- A preview window opens. When all four corners are detected it shows
  **"READY"**. Press **S** to save, **Q** to cancel.

This writes `arena_calibration.json` into the **current directory**
(`central_server/camera/`). The publisher reads it from there, so run both from
this folder.

## 3. Start the camera publisher

Same folder, same stream URL:

```bash
cd central_server/camera
python3 camera_aruco.py --source http://192.168.1.50:8080/video
```

It loads `arena_calibration.json`, detects robot markers (IDs < 100), maps each
to an arena pose via the homography, and publishes to `swarm/camera/frames`.
Per-frame logs look like `Frame 42: robots [1]`.

Useful flags:

- `--marker-size 0.05` — physical marker side length in metres. It doesn't change
  the pose, but it feeds the `confidence` estimate, so set it to your real print.
- `--ref-id-threshold 100` — the robot/corner ID split (leave default unless you
  renumbered markers).
- `--broker` / `--port` — if the broker isn't on localhost.

## 4. Watch the commands

In another terminal:

```bash
mosquitto_sub -h localhost -t 'swarm/robots/+/commands' -v
```

Slide the robot marker around under the phone.

**Pass:** as the marker moves, the server emits `move` commands for that robot ID,
e.g.

```
swarm/robots/1/commands {"timestamp": ..., "robot_id": 1, "command": "move", "turn": -2.21, "distance": 0.5, "sequence": 1}
```

`distance` shrinks toward 0 and commands stop once the marker sits within **5 cm**
of its assigned slot (`SLOT_TOLERANCE`). Move it away again and commands resume.
That live round trip — marker → pose → assignment → `move` — is the test passing.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `Calibration file '…json' not found` | Run step 2; run the publisher from the **same folder** that holds `arena_calibration.json` (`central_server/camera/`). |
| Calibration never shows "READY" | Not all four corner IDs (100–103) are visible at once, or they're too small/blurry. Reposition the phone; improve lighting. |
| Publisher runs but logs `robots []` every frame | Robot marker not detected: wrong dictionary (must be `DICT_4X4_100`), the ID is ≥ 100 (those are treated as corners), poor lighting, or the marker is too small/warped/blurry. |
| Poses look mirrored or way off scale | `--corners` order doesn't match the physical corner-ID placement, or the arena measurements are wrong. Re-tape/re-measure and recalibrate. |
| Server logs a cycle but no command | Marker is within 5 cm of its slot (`distance ≤ SLOT_TOLERANCE`); moves are suppressed. Move it further away. |

## Next

Single marker tracking works? Run the full multi-robot acceptance test:
[`03_full_end_to_end.md`](03_full_end_to_end.md).

# Demo: connect the camera and watch the server receive frames

The shortest possible end-to-end demo, made for recording: start the **broker**,
start the **server**, then start the **camera** — and watch the server confirm,
live, that camera frames are arriving. **No ArUco markers, no calibration.**

This proves the pipe is connected: phone → MQTT broker → server. It does *not*
detect robots (frames carry an empty `robots` list) — that's tests
[02](02_aruco_markers.md) and [03](03_full_end_to_end.md).

```
  Terminal 1: mosquitto            (the broker / message bus)
  Terminal 2: server.py            (the server — prints "▶ receiving camera frames")
  Terminal 3: demo_publish.py      (the camera — streams the phone to MQTT)
```

## Setup (once)

- Deps installed (from the repo root):

  ```bash
  source .venv/bin/activate
  pip install -r central_server/requirements.txt
  ```

- Phone and laptop on the **same network**. A phone **IP-webcam app** streaming
  MJPEG over HTTP:
  - *IP Webcam* (Android) → `http://<phone-ip>:8080/video`
  - *DroidCam* → `http://<phone-ip>:4747/video`

  Open that URL in the laptop browser first to confirm you can see the video.
  This doc uses `192.168.1.50` for the phone — substitute yours.

## The demo

**Terminal 1 — broker** (repo root):

```bash
mosquitto -c mosquitto.conf -v
```

**Terminal 2 — server** (inside `central_server/`):

```bash
cd central_server
python3 server.py --host localhost --port 1883 --no-cli
```

Wait for:

```
Connected to broker, subscribing to swarm/camera/frames
```

It now sits idle — no camera yet, nothing to report.

**Terminal 3 — camera** (inside `central_server/camera/`):

```bash
cd central_server/camera
python3 demo_publish.py --source http://192.168.1.50:8080/video
```

It starts capturing the phone and publishing a frame per image:

```
Streaming 'http://192.168.1.50:8080/video' → swarm/camera/frames (empty robots, no ArUco). Ctrl-C to stop.
frame 1 sent
frame 2 sent
...
```

**The money shot — back in Terminal 2**, the instant the camera connects the
server confirms it is receiving frames, then summarises the rate ~once per second:

```
▶ receiving camera frames — frame 1 (0 robots)
▶ camera frame 11  (10.0 fps in, 0 robots)
▶ camera frame 21  (10.0 fps in, 0 robots)
```

`0 robots` is expected — this demo detects nothing, it only proves the
connection. Stop the camera (Ctrl-C in Terminal 3) and the server's `▶` lines
stop: clear, on-camera cause and effect.

## Quick variations

- **No phone handy?** Use the laptop's built-in webcam: `--source 0`.
- **Slower, calmer log for the video:** `python3 demo_publish.py --source … --fps 2`.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `cannot open camera source` | Wrong/unreachable URL. Confirm it loads in a browser; DroidCam uses port `4747`, IP Webcam `8080`; some apps use `/video` vs `/videofeed`. |
| Camera prints `frame N sent` but server shows no `▶` line | Server not connected to the same broker, or pointed at a different `--host`. Both must use the same broker. |
| `cannot connect to MQTT broker` | Start Terminal 1 (the broker) first. |
| Phone can't reach the laptop | Same-network check; macOS firewall may block port 1883. |

## Next

Connection proven? Add markers and calibration so the camera reports real robot
poses: [`02_aruco_markers.md`](02_aruco_markers.md).

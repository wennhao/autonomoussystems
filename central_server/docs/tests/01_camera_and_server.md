# Verify the camera and the server

A minimal test that checks the **two halves work independently**, with **no ArUco
markers and no calibration**:

- **Server half** — broker + `server.py` turn a camera frame into a `move`
  command. Verified by injecting a synthetic frame by hand.
- **Camera half** — your phone's video stream actually opens in OpenCV (the same
  capture the publisher uses). Verified with `check_stream.py`.

```
  Server half:   mosquitto_pub  ──▶ swarm/camera/frames ──▶ server ──▶ swarm/robots/{id}/commands
  Camera half:   phone (IP webcam) ──MJPEG over HTTP──▶ check_stream.py  (frames arrive?)
```

Wiring the camera *into* the server (real poses feeding real commands) needs
markers + calibration — that's a separate test.

## 0. Prerequisites

- Python deps installed (from the repo root):

  ```bash
  source .venv/bin/activate
  pip install -r central_server/requirements.txt
  ```

- For the **camera half only**: phone and laptop on the **same network** (a phone
  hotspot or a LAN), and a phone **IP-webcam app** exposing an MJPEG stream:
  - Android: *IP Webcam* (Hristo Klechorov) → `http://<phone-ip>:8080/video`
  - *DroidCam* (Android/iOS) → `http://<phone-ip>:4747/video` (default port `4747`,
    not `8080`; if `/video` stalls try `http://<phone-ip>:4747/mjpegfeed?640x480`)
  - *EpocCam* / any other app giving an `http://…/video` MJPEG URL

  No desktop client is needed: `check_stream.py` opens the MJPEG-over-HTTP URL
  directly via `cv2.VideoCapture`. The DroidCam/EpocCam desktop apps only matter
  when you want a *virtual webcam device* — we don't.

  Find your laptop's IP with `ipconfig getifaddr en0` (macOS). This doc uses
  `192.168.1.50` as the phone — substitute your own.

The two halves are independent; you can run either first.

## A. Verify the server

1. Start the broker (repo root):

   ```bash
   mosquitto -c mosquitto.conf -v
   ```

   It listens on `0.0.0.0:1883`, anonymous. Leave it running.

   > Closed hotspot/LAN only — there is no auth.

2. Start the server (new terminal, inside `central_server/`):

   ```bash
   cd central_server
   python3 server.py --host localhost --port 1883
   ```

   You should see `Connected to broker, subscribing to swarm/camera/frames`.

3. Watch the command topic (new terminal):

   ```bash
   mosquitto_sub -h localhost -t 'swarm/robots/+/commands' -v
   ```

4. Inject a synthetic camera frame (new terminal) — this stands in for the camera.
   The `timestamp` **must be the current time**: the server drops any robot whose
   frame is older than 0.5 s (it treats it as lost), so `$(date +%s)` is used to
   stamp the frame live rather than a hardcoded value:

   ```bash
   mosquitto_pub -h localhost -t swarm/camera/frames \
     -m '{"timestamp":'"$(date +%s)"'.0,"frame_id":1,"robots":[{"robot_id":1,"x":0.9,"y":0.9,"theta":0.0,"confidence":0.95}]}'
   ```

**Pass:** the subscriber immediately shows a `move` for robot 1, e.g.

```
swarm/robots/1/commands {"timestamp": ..., "robot_id": 1, "command": "move", "turn": -2.21, "distance": 0.5, "sequence": 1}
```

and the server logs a line like `Cycle [recovered=[1]]: 1 active, commanded [1], deferred []`.

## B. Verify the camera

With the phone app streaming, open the stream URL in the laptop's browser first
to confirm you can see video. Then run the check from the camera folder:

```bash
cd central_server/camera
python3 check_stream.py --source http://192.168.1.50:8080/video
```

**Pass:** it prints `OK: stream '…' delivering frames at WxH.`

This uses the same `cv2.VideoCapture` the publisher uses, so a pass means the
camera is ready to plug into the pipeline — no markers needed for this check.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| Server: `Connection refused` | Broker isn't running, or wrong `--host`/`--port`. Start `mosquitto` first. |
| Frame received (broker forwards it) but no command, subscriber stays empty | Stale `timestamp`: the server drops robots older than 0.5 s as lost. Use a live timestamp via `$(date +%s)` as shown, not a hardcoded number. |
| Server logs a cycle but no command appears | The synthetic robot is within 5 cm of its slot (`distance ≤ SLOT_TOLERANCE`), so moves are suppressed. Use coordinates far from the line centre (0.5, 0.5), like `x:0.9, y:0.9`. |
| `check_stream.py`: `cannot open camera source` | Wrong/unreachable URL. Confirm it loads in a browser; some apps use `/video` vs `/videofeed`. |
| `check_stream.py`: opened but no frames | Stream stalled or wrong path. Restart the phone app; re-check the URL. |
| Phone can't reach the laptop | Same-network check; use the laptop's LAN IP (not `localhost`); macOS firewall may block port 1883. |

## Next

Both halves pass independently? Wire the camera *into* the server with markers and
calibration: [`02_aruco_markers.md`](02_aruco_markers.md).

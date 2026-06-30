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

> **Works on macOS, Linux, and Windows.** Where commands differ between shells
> both are shown. See the
> [platform notes](README.md#platform-notes-macos--linux-vs-windows) for venv
> activation, installing Mosquitto, and finding your IP.

## 0. Prerequisites

Activate the venv and install deps from the **repo root**:

**macOS / Linux:**

```bash
source .venv/bin/activate
pip install -r central_server/requirements.txt
```

**Windows (PowerShell):**

```powershell
.venv\Scripts\Activate.ps1
pip install -r central_server/requirements.txt
```

After activating, use bare `python` (it points at the venv on every platform).

For the **camera half only**: phone and laptop on the **same network** (a phone
hotspot or a LAN), and a phone **IP-webcam app** exposing an MJPEG stream:

- *DroidCam* (Android/iOS) → `http://<phone-ip>:4747/video` (default port `4747`,
  not `8080`; if `/video` stalls try `http://<phone-ip>:4747/mjpegfeed?640x480`)
- Android: *IP Webcam* (Hristo Klechorov) → `http://<phone-ip>:8080/video`
- *EpocCam* / any other app giving an `http://…/video` MJPEG URL

No desktop client is needed: `check_stream.py` opens the MJPEG-over-HTTP URL
directly via `cv2.VideoCapture`. The DroidCam/EpocCam desktop apps only matter
when you want a *virtual webcam device* — we don't.

Find your laptop's IP (so the phone can be reached, and to sanity-check the
network): macOS `ipconfig getifaddr en0`, Linux `hostname -I`, Windows
`ipconfig` (read the IPv4 Address). On a phone hotspot the host phone is usually
`172.20.10.1`, so this doc uses `http://172.20.10.1:4747/video` — substitute your
own IP/port.

The two halves are independent; you can run either first.

## A. Verify the server

1. Start the broker (repo root):

   ```bash
   mosquitto -c mosquitto.conf -v
   ```

   > Windows, if `mosquitto` isn't on `PATH`:
   > `& "C:\Program Files\mosquitto\mosquitto.exe" -c mosquitto.conf -v`

   It listens on `0.0.0.0:1883`, anonymous. Leave it running.

   > Closed hotspot/LAN only — there is no auth.

2. Start the server (new terminal, inside `central_server/`):

   ```bash
   cd central_server
   python server.py --host localhost --port 1883
   ```

   You should see `Connected to broker, subscribing to swarm/camera/frames`.

3. Watch the command topic (new terminal):

   ```bash
   mosquitto_sub -h localhost -t 'swarm/robots/+/commands' -v
   ```

4. Inject a synthetic camera frame (new terminal) — this stands in for the camera.
   **No timestamp is needed.** The server keeps every robot it has seen (robots
   never expire), so a frame carrying just `frame_id` and `robots` is enough. A
   `timestamp` field is accepted but ignored.

   **macOS / Linux** (bash/zsh):

   ```bash
   mosquitto_pub -h localhost -t swarm/camera/frames \
     -m '{"frame_id":1,"robots":[{"robot_id":1,"x":0.9,"y":0.9,"theta":0.0,"confidence":0.95}]}'
   ```

   **Windows (PowerShell)** — **pipe the JSON to `mosquitto_pub -s`** (which reads
   the message from stdin). Do **not** pass it via `-m`: PowerShell strips the
   double quotes when handing an argument to a native `.exe`, so the server
   receives `{frame_id:...}` (unquoted keys) and rejects it with *"Expecting
   property name enclosed in double quotes"*. Piping via stdin keeps the quotes
   intact:

   ```powershell
   '{"frame_id":1,"robots":[{"robot_id":1,"x":0.9,"y":0.9,"theta":0.0,"confidence":0.95}]}' |
     mosquitto_pub -h localhost -t swarm/camera/frames -s
   ```

   > Prefer not to hand-write the quotes? Build the object and let
   > `ConvertTo-Json` produce the JSON, then pipe it the same way:
   >
   > ```powershell
   > $frame = @{
   >   frame_id = 1
   >   robots   = @(@{ robot_id = 1; x = 0.9; y = 0.9; theta = 0.0; confidence = 0.95 })
   > }
   > ($frame | ConvertTo-Json -Compress -Depth 5) | mosquitto_pub -h localhost -t swarm/camera/frames -s
   > ```

**Pass:** the subscriber immediately shows a `move` for robot 1, e.g.

```
swarm/robots/1/commands {"timestamp": ..., "robot_id": 1, "command": "move", "turn": -2.21, "distance": 0.5, "sequence": 1}
```

and the server logs a line like `Cycle [pattern-change, fallback-1hz]: 1 active, commanded [1], deferred []`.

## B. Verify the camera

With the phone app streaming, open the stream URL in the laptop's browser first
to confirm you can see video. Then run the check from the camera folder:

```bash
cd central_server/camera
python check_stream.py --source http://172.20.10.1:4747/video
```

> Windows uses backslashes for the `cd`: `cd central_server\camera`.

**Pass:** it prints `OK: stream '…' delivering frames at WxH.`

This uses the same `cv2.VideoCapture` the publisher uses, so a pass means the
camera is ready to plug into the pipeline — no markers needed for this check.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| *'source' is not recognized* / `source: command not found` | PowerShell/Windows. Activate with `.venv\Scripts\Activate.ps1`. See [platform notes §1](README.md#1-create-and-activate-the-venv-repo-root). |
| `python` opens the Microsoft Store (Windows) | The venv isn't active, or the Store alias is intercepting. Activate the venv first; if it persists, use `py` or disable the alias in *Settings → Apps → App execution aliases*. |
| Server: `Connection refused` | Broker isn't running, or wrong `--host`/`--port`. Start `mosquitto` first. |
| PowerShell + `-m`: `Invalid camera frame ignored: Expecting property name enclosed in double quotes: line 1 column 2 (char 1)` | PowerShell strips the double quotes when passing the JSON as a native-exe argument, so the keys arrive unquoted. Don't use `-m`; pipe the payload to `mosquitto_pub -s` (reads the message from stdin) as shown in step 4. |
| Server logs a cycle but no command appears | The synthetic robot is within 5 cm of its slot (`distance ≤ SLOT_TOLERANCE`), so moves are suppressed. Use coordinates far from the line centre (0.5, 0.5), like `x:0.9, y:0.9`. |
| `check_stream.py`: `cannot open camera source` | Wrong/unreachable URL. Confirm it loads in a browser; some apps use `/video` vs `/videofeed`. |
| `check_stream.py`: opened but no frames | Stream stalled or wrong path. Restart the phone app; re-check the URL. |
| Phone can't reach the laptop | Same-network check; use the laptop's LAN IP (not `localhost`); the firewall may block port 1883 (macOS Firewall / Windows Defender Firewall — see [platform notes §5](README.md#5-firewall)). |

## Next

Both halves pass independently? Wire the camera *into* the server with markers and
calibration: [`02_aruco_markers.md`](02_aruco_markers.md).

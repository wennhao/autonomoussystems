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

> **Works on macOS, Linux, and Windows.** Commands below are shown for both
> shells where they differ. See the
> [platform notes](README.md#platform-notes-macos--linux-vs-windows) for venv
> activation, installing Mosquitto, and finding your IP.

## Setup (once per terminal)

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

After activating, `python` points at the venv on every platform — the commands
below use bare `python`.

Then: phone and laptop on the **same network** (a phone hotspot is the quickest
setup), with a phone **IP-webcam app** streaming MJPEG over HTTP:

- *DroidCam* (Android/iOS) → `http://<phone-ip>:4747/video` (default port `4747`)
- *IP Webcam* (Android) → `http://<phone-ip>:8080/video`

Open that URL in the laptop browser first to confirm you can see the video. On a
phone hotspot the host phone is usually `172.20.10.1`, so this doc uses
`http://172.20.10.1:4747/video` — substitute your own IP/port.

## The demo

**Terminal 1 — broker** (repo root). Activate the venv first if you haven't:

macOS / Linux / Windows (with `mosquitto` on `PATH`):

```bash
mosquitto -c mosquitto.conf -v
```

> Windows, if `mosquitto` isn't on `PATH`:
> `& "C:\Program Files\mosquitto\mosquitto.exe" -c mosquitto.conf -v`

**Terminal 2 — server** (inside `central_server/`):

```bash
cd central_server
python server.py --host localhost --port 1883 --no-cli
```

Wait for:

```
Connected to broker, subscribing to swarm/camera/frames
```

It now sits idle — no camera yet, nothing to report.

**Terminal 3 — camera** (inside `central_server/camera/`):

```bash
cd central_server/camera
python demo_publish.py --source http://172.20.10.1:4747/video
```

> Windows uses backslashes for the `cd`: `cd central_server\camera`.

It starts capturing the phone and publishing a frame per image:

```
Streaming 'http://172.20.10.1:4747/video' → swarm/camera/frames (empty robots, no ArUco). Ctrl-C to stop.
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
- **Slower, calmer log for the video:** `python demo_publish.py --source … --fps 2`.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `source: command not found` / *'source' is not recognized* on Windows | You're in PowerShell. Use `.venv\Scripts\Activate.ps1`, not `source .venv/bin/activate`. See the [platform notes](README.md#1-create-and-activate-the-venv-repo-root). |
| `mosquitto` *is not recognized* (Windows) | Not on `PATH`. Use the full path `& "C:\Program Files\mosquitto\mosquitto.exe" …` or add the install dir to `PATH`. |
| `cannot open camera source` | Wrong/unreachable URL. Confirm it loads in a browser; DroidCam uses port `4747`, IP Webcam `8080`; some apps use `/video` vs `/videofeed`. |
| Camera prints `frame N sent` but server shows no `▶` line | Server not connected to the same broker, or pointed at a different `--host`. Both must use the same broker. |
| `cannot connect to MQTT broker` | Start Terminal 1 (the broker) first. |
| Phone can't reach the laptop | Same-network check; use the laptop's LAN IP; the firewall may block port 1883 (macOS Firewall / Windows Defender Firewall — see [platform notes §5](README.md#5-firewall)). |

## Next

Connection proven? Add markers and calibration so the camera reports real robot
poses: [`02_aruco_markers.md`](02_aruco_markers.md).

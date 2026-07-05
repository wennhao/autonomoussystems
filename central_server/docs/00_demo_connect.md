# Demo: connect the camera and watch the server receive frames

Shortest possible end-to-end demo: start the **broker**, then the **server**,
then the **camera** — and watch the server confirm live that frames are
arriving. **No ArUco markers, no calibration** — this only proves the pipe is
connected (phone → MQTT → server); frames carry an empty `robots` list. Real
detection is [02](02_aruco_markers.md) / [03](03_full_end_to_end.md).

```
Terminal 1: mosquitto            (the broker)
Terminal 2: server.py            (prints "▶ receiving camera frames")
Terminal 3: demo_publish.py      (streams the phone to MQTT)
```

Venv/broker/IP setup: see [platform notes](README.md#platform-notes-macoslinux-vs-windows).
You'll also need a phone **IP-webcam app** streaming MJPEG over HTTP on the
same network — *DroidCam* → `http://<phone-ip>:4747/video`, *IP Webcam* →
`http://<phone-ip>:8080/video`. Open the URL in a browser first to confirm it
works. On a hotspot the host phone is usually `172.20.10.1` (used below).

## Run it

**Terminal 1 — broker** (repo root):

```bash
mosquitto -c mosquitto.conf -v
```

**Terminal 2 — server** (`central_server/`):

```bash
python server.py --host localhost --port 1883 --no-cli
```

Wait for `Connected to broker, subscribing to swarm/camera/frames`, then it sits idle.

**Terminal 3 — camera** (`central_server/camera/`):

```bash
python demo_publish.py --source http://172.20.10.1:4747/video
```

It streams `frame N sent`. **Back in Terminal 2**, the moment the camera
connects:

```
▶ receiving camera frames — frame 1 (0 robots)
▶ camera frame 11  (10.0 fps in, 0 robots)
```

`0 robots` is expected. Stop the camera (Ctrl-C) and the `▶` lines stop —
clear cause and effect.

No phone? Use the built-in webcam: `--source 0`. Slower log for video: `--fps 2`.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `cannot open camera source` | Wrong/unreachable URL — confirm it loads in a browser; DroidCam uses `4747`, IP Webcam `8080` |
| Camera prints frames but server shows no `▶` | Different broker/`--host` on each side |
| `cannot connect to MQTT broker` | Start Terminal 1 first |
| Phone can't reach the laptop | Same network; firewall may block port 1883 ([platform notes §5](README.md#platform-notes-macoslinux-vs-windows)) |

## Next

Connection proven? Add markers and calibration: [`02_aruco_markers.md`](02_aruco_markers.md).

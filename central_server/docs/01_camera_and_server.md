# Verify the camera and the server

Checks the **two halves independently**, no ArUco/calibration:

- **Server half** — broker + `server.py` turn a synthetic camera frame into a `move` command.
- **Camera half** — the phone's MJPEG stream opens in OpenCV (`check_stream.py`).

```
Server half:  mosquitto_pub ──▶ swarm/camera/frames ──▶ server ──▶ swarm/robots/{id}/commands
Camera half:  phone (MJPEG) ──▶ check_stream.py  (frames arrive?)
```

Wiring the camera *into* the server (real poses → real commands) is [02](02_aruco_markers.md).
Venv/IP/firewall setup: [platform notes](README.md#platform-notes-macoslinux-vs-windows).
Either half can be tested first.

## A. Verify the server

1. Broker (repo root): `mosquitto -c mosquitto.conf -v` — listens on `0.0.0.0:1883`, anonymous, closed LAN only.
2. Server (`central_server/`): `python server.py --host localhost --port 1883` — wait for `Connected to broker, subscribing to swarm/camera/frames`.
3. Watch commands: `mosquitto_sub -h localhost -t 'swarm/robots/+/commands' -v`
4. Inject a synthetic frame (no timestamp needed — robots never expire):

   **macOS/Linux:**
   ```bash
   mosquitto_pub -h localhost -t swarm/camera/frames \
     -m '{"frame_id":1,"robots":[{"robot_id":1,"x":0.9,"y":0.9,"theta":0.0,"confidence":0.95}]}'
   ```

   **Windows (PowerShell)** — pipe to `-s`, don't use `-m` (it strips quotes from native-exe args):
   ```powershell
   '{"frame_id":1,"robots":[{"robot_id":1,"x":0.9,"y":0.9,"theta":0.0,"confidence":0.95}]}' |
     mosquitto_pub -h localhost -t swarm/camera/frames -s
   ```

**Pass:** the subscriber shows a `move` for robot 1, e.g.
`{"timestamp": ..., "robot_id": 1, "command": "move", "turn": -2.21, "distance": 0.5, "sequence": 1}`,
and the server logs a `Cycle [pattern-change, fallback-1hz]: 1 active, commanded [1], deferred []`.

## B. Verify the camera

Phone and laptop on the same network, IP-webcam app streaming MJPEG (e.g.
DroidCam `http://<phone-ip>:4747/video`). Open it in a browser first, then:

```bash
cd central_server/camera
python check_stream.py --source http://172.20.10.1:4747/video
```

**Pass:** prints `OK: stream '…' delivering frames at WxH.` — same `cv2.VideoCapture`
the publisher uses, so a pass means the camera is ready to plug in.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `python` opens the Microsoft Store (Windows) | venv not active; disable the Store alias if it persists |
| Server: `Connection refused` | broker not running, or wrong `--host`/`--port` |
| PowerShell + `-m`: *"Expecting property name enclosed in double quotes"* | quotes got stripped — pipe to `mosquitto_pub -s` instead |
| Server logs a cycle but no command | synthetic robot within 5 cm of its slot (`SLOT_TOLERANCE`) — use coords away from `0.5, 0.5`, e.g. `0.9, 0.9` |
| `check_stream.py`: `cannot open camera source` | wrong/unreachable URL; some apps use `/video` vs `/videofeed` |
| Phone can't reach the laptop | use the laptop's LAN IP, not `localhost`; check firewall (port 1883) |

## Next

Both pass? Wire the camera into the server with markers: [`02_aruco_markers.md`](02_aruco_markers.md).

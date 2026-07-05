# Operator console + live dashboard

Test the `swarm>` console: launch the camera, watch robots converge on a live
dashboard, pick patterns, run the health check. Works with **no hardware**
(inject synthetic frames) or a real camera.

Venv/broker setup: [platform notes](README.md#platform-notes-macoslinux-vs-windows).
The dashboard needs `rich` (already in `requirements.txt`).

## Setup

```bash
mosquitto -c mosquitto.conf -v          # repo root
cd central_server && python server.py --host localhost --port 1883
```

You get a `swarm>` prompt (started **without** `--no-cli`). Type `help` for the full list.

## A. No hardware — inject a robot and watch it

1. Inject a synthetic frame (second terminal, no timestamp needed):

   ```bash
   mosquitto_pub -h localhost -t swarm/camera/frames \
     -m '{"frame_id":1,"robots":[{"robot_id":1,"x":0.9,"y":0.9,"theta":0.0,"confidence":0.95}]}'
   ```

   (Windows: pipe to `mosquitto_pub -s` instead of `-m`.)

2. At `swarm>`, try:

   | Type | Expect |
   |---|---|
   | `robots` | table with robot `1`, slot, `dist`, `eta`, `state` (`move`) |
   | `triangle 0.3` | `pattern -> triangle …`; `robots` shows updated slot/distance |
   | `health` | camera feed / arena calib / robots seen / converging |
   | `expect 1` | `health` now **PASS**es *robots seen* |
   | `calib` | calibrated yes/no |

3. `dashboard` — full-screen panel, refreshing ~2×/sec. Re-inject frames with
   new `x`/`y` toward `0.5,0.5` and watch `dist` shrink, `state` flip to
   `✓ arrived` within 5 cm. `q` to exit.

**Pass:** dashboard renders live and `q` returns to `swarm>`.

## B. With a real camera

```
swarm> camera check http://172.20.10.1:4747/video   # OK: stream … delivering frames at WxH
swarm> camera start http://172.20.10.1:4747/video demo
swarm> dashboard                                     # camera dot ●, fps > 0
swarm> camera stop                                   # dot drops to ○ ('quit' also stops it)
```

Use `aruco` instead of `demo` once the arena is calibrated ([02](02_aruco_markers.md)) for real poses.

## C. Graphical window

`server_gui.py` runs the same server with a top-down arena view instead of the
console:

```bash
python server_gui.py --host localhost --port 1883
```

- **arena canvas** — robots as dots with heading arrows, target slots as
  numbered rings, dashed line to each robot's slot. Colour = state (green
  arrived, blue moving, amber deferred). Arena rectangle uses the
  calibration's size when calibrated, else 1×1 m default.
- **formation controls** — line/circle/triangle, param, centre x/y, apply, pause, STOP ALL.
- **robot table** — id, slot, x, y, θ, distance, state.

Inject the same frames as section A, click `circle`, change `param` → apply —
slot rings rearrange and dashed lines re-point.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `ModuleNotFoundError: rich` | `pip install -r central_server/requirements.txt` |
| Dashboard garbled / boxes are `?` | terminal isn't UTF-8 — use Windows Terminal or similar |
| `camera start` says no calibration, 'demo' mode | expected — calibrate ([02](02_aruco_markers.md)) then use `aruco` |
| `health`: robots seen UNKNOWN | run `expect <id ...>` |
| Robots never reach `arrived` | a single injected frame is static — inject new poses closer to the slot |
| `server_gui.py`: `TclError: no display` | Tk needs a desktop session — use `server.py` if headless |

## Next

Pair with [`03_full_end_to_end.md`](03_full_end_to_end.md) to drive a real formation while watching convergence live.

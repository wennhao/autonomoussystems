# Operator console + live dashboard

A quick test of the `swarm>` operator console: launch the camera, watch robots
converge on a **live full-screen dashboard**, pick patterns, and run the health
check. Works with **no hardware** (inject synthetic frames) or with a real camera.

> **Works on macOS, Linux, and Windows.** See the
> [platform notes](README.md#platform-notes-macos--linux-vs-windows) for venv
> activation, installing Mosquitto, and finding your IP. The dashboard needs the
> `rich` package — it's in `central_server/requirements.txt`, so a normal
> `pip install -r central_server/requirements.txt` covers it.

## Setup

Activate the venv (repo root) and start the broker:

```bash
mosquitto -c mosquitto.conf -v
```

> Windows, if `mosquitto` isn't on `PATH`:
> `& "C:\Program Files\mosquitto\mosquitto.exe" -c mosquitto.conf -v`

Start the server **with the console** (i.e. *without* `--no-cli`), inside `central_server/`:

```bash
cd central_server
python server.py --host localhost --port 1883
```

You get a `swarm>` prompt. Type `help` to see every command.

## A. No hardware — inject a robot and watch it

1. **Inject a synthetic frame** from a second terminal (stands in for the camera —
   no timestamp needed, robots never expire):

   **macOS / Linux:**

   ```bash
   mosquitto_pub -h localhost -t swarm/camera/frames \
     -m '{"frame_id":1,"robots":[{"robot_id":1,"x":0.9,"y":0.9,"theta":0.0,"confidence":0.95}]}'
   ```

   **Windows (PowerShell)** — pipe to `mosquitto_pub -s` (don't use `-m`; PowerShell
   strips the quotes from native-exe args):

   ```powershell
   '{"frame_id":1,"robots":[{"robot_id":1,"x":0.9,"y":0.9,"theta":0.0,"confidence":0.95}]}' |
     mosquitto_pub -h localhost -t swarm/camera/frames -s
   ```

2. Back at `swarm>`, try each command:

   | Type | Expect |
   |---|---|
   | `robots` | a table with robot `1`, its slot, `dist`, `eta`, and `state` (`move`) |
   | `triangle 0.3` | `pattern -> triangle …`; `robots` again shows the slot/distance changed |
   | `health` | four lines — `camera feed`, `arena calib`, `robots seen`, `converging` |
   | `expect 1` | `expecting robots [1]`; `health` now shows **PASS** for *robots seen* |
   | `calib` | calibrated yes/no for `camera/arena_calibration.json` |

3. **Open the dashboard:**

   ```
   swarm> dashboard
   ```

   A full-screen panel appears (header with camera/calib/pattern, a robots table,
   a health footer), refreshing ~2×/sec. Re-inject frames with new `x`/`y` values
   (e.g. move robot 1 toward `0.5,0.5`) and watch `dist` shrink and `state` flip to
   `✓ arrived` once it's within 5 cm. **Press `q` to exit** back to the prompt.

**Pass:** the dashboard renders cleanly, updates live as you inject frames, and `q`
returns you to `swarm>`.

## B. With a real camera

1. Check the stream is reachable (no publishing):

   ```
   swarm> camera check http://172.20.10.1:4747/video
   ```

   Expect `OK: stream … delivering frames at WxH`.

2. Launch the publisher and watch it on the dashboard:

   ```
   swarm> camera start http://172.20.10.1:4747/video demo
   swarm> dashboard
   ```

   The camera dot goes ● and `fps` climbs above 0. Use `aruco` instead of `demo`
   once the arena is calibrated (test [02](02_aruco_markers.md)) to get real poses.

3. Stop it:

   ```
   swarm> camera stop
   ```

   The dashboard camera dot drops to ○. `quit` also stops the camera automatically.

## C. Graphical window — see the arena

Prefer a window over the terminal? `server_gui.py` runs the **same server** with a
live **top-down arena view** and clickable pattern controls (it's the GUI operator
interface, so it runs with the console disabled). Start the broker, then:

```bash
cd central_server
python server_gui.py --host localhost --port 1883
```

> Windows: `cd central_server` then `python server_gui.py --host localhost --port 1883`.

A window opens with three parts:

- **arena canvas** — a top-down map in metres: each robot is a coloured **dot** with
  a **heading arrow**, each target slot is a numbered **ring**, and a dashed line
  joins each robot to its assigned slot. Dot colour = state (green arrived, blue
  moving, amber deferred). The arena rectangle uses the calibration's `arena_size`
  when calibrated, otherwise a 1 × 1 m default, and auto-expands to keep every robot
  in view.
- **formation controls** — `line` / `circle` / `triangle` radio buttons, `param`,
  and `centre x/y`, plus **apply**, **pause publishing**, and **STOP ALL**.
- **robot table** — id, slot, x, y, θ, distance, state.

**Try it:** inject the same frames as in section A (the `mosquitto_pub` lines), then
click `circle` and change `param` → **apply**. The slot rings rearrange into a circle
and each robot's dashed line re-points to its new slot. Re-inject a robot closer to a
ring and its dot turns green when it's within 5 cm.

**Pass:** robots and slots are drawn in the arena, pattern buttons reshape the slots
live, and the table/arena agree.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `ModuleNotFoundError: rich` | Dashboard dependency missing. `pip install -r central_server/requirements.txt`. |
| Dashboard looks garbled / boxes are `?` | Terminal isn't UTF-8. Use Windows Terminal / a modern emulator; the server already forces UTF-8 stdout. |
| `q` doesn't exit the dashboard | Make sure the console window has focus; press `q` (lowercase). It polls a few times a second, so allow a beat. |
| `camera start` says *no calibration found … 'demo' mode* | Expected without calibration — demo mode publishes empty robots. Calibrate (test 02) then use `aruco`. |
| `camera` shows `exited` | The publisher died (bad source URL, broker, or calibration). Check `central_server/logs/camera.log`. |
| `health`: *robots seen* is UNKNOWN | You haven't set an expectation. Run `expect <id …>`. |
| Robots never reach `arrived` | A single injected frame is static, so distance never changes — inject new poses closer to the slot, or drive a real robot. |
| `server_gui.py`: `TclError: no display` / window won't open | Tk needs a desktop session. Run it on the machine with a screen (not over a plain SSH shell). Use the terminal console (`server.py`) instead if headless. |
| GUI arena looks tiny / off to one side | The view auto-fits robots + the arena rectangle; with one robot far outside a 1 × 1 m default arena it rescales. Calibrate (test 02) so `arena_size` matches reality. |

## Next

This is the control surface for the pipeline tests — pair it with
[`03_full_end_to_end.md`](03_full_end_to_end.md) to drive a real formation while
watching convergence live.

# Full end-to-end acceptance test

The complete shakeout: **several robot markers at once**, a chosen **formation**,
and the server's Hungarian assignment driving every marker toward its slot over
successive frames. Run this once [`01_camera_and_server.md`](01_camera_and_server.md)
(plumbing) and [`02_aruco_markers.md`](02_aruco_markers.md) (single marker) both
pass — this is the acceptance test for the whole subsystem.

```
  N markers ──▶ camera_aruco.py ──▶ frames ──▶ server ──▶ N × move commands
                                            (assign N robots → N slots, optimally)
```

> **Works on macOS, Linux, and Windows.** Activate the venv per the
> [platform notes](README.md#platform-notes-macos--linux-vs-windows)
> (macOS/Linux `source .venv/bin/activate`, Windows `.venv\Scripts\Activate.ps1`),
> then use bare `python` as below.

## What "a cycle" and "a trigger" mean

The server doesn't replan every tick. Each tick the **trigger evaluator** decides
whether to act; if a trigger fires, it runs one **cycle** (assign → plan →
collision-check → publish). Triggers (see
[`../central_computer_design_overview.md`](../central_computer_design_overview.md)
§3, §4.3):

- the operator changed the pattern,
- a ~1 Hz periodic fallback (catch-all).

Robots **never expire**: once a robot is seen it stays in the active set until
the server restarts, and the ~1 Hz fallback re-plans for any newly seen robot
within one interval. Commands are body-relative `move` (`turn` + `distance`) per
the wire contract in [`../mqtt_protocol.md`](../mqtt_protocol.md).

## 1. Set up

Broker, calibration, and publisher exactly as in
[`02_aruco_markers.md`](02_aruco_markers.md) — reuse the same
`arena_calibration.json` if the camera hasn't moved. Place **2–4 robot markers**
(distinct IDs in 0–99) in the arena.

## 2. Start the server with a formation

Pick the target pattern up front (inside `central_server/`, venv active):

```bash
cd central_server
python server.py --host localhost --port 1883 \
  --pattern triangle --center 0.5 0.4 --param 0.3
```

> **Windows (PowerShell)** — backslash `cd`, and backtick `` ` `` for line
> continuation:
>
> ```powershell
> cd central_server
> python server.py --host localhost --port 1883 `
>   --pattern triangle --center 0.5 0.4 --param 0.3
> ```

- `--pattern` — `line` | `triangle` | `circle`.
- `--center X Y` — formation centre in metres (keep it inside the arena).
- `--param` — size: line spacing, triangle side, or circle radius (metres).

You can also change it live from the operator console — type `help` at the
server prompt to list commands (pattern switch, status, etc.). A pattern change
is itself a trigger, so the swarm re-plans immediately.

## 3. Run the publisher and watch

Publisher from `central_server/camera/` (see test 2), and watch all robots:

```bash
mosquitto_sub -h localhost -t 'swarm/robots/+/commands' -v
```

## 4. What passing looks like

- Each robot marker gets `move` commands on its own
  `swarm/robots/{id}/commands` topic.
- The server log shows a cycle line per replan, e.g.
  `Cycle [fallback-1hz]: 3 active, commanded [1, 2, 3], deferred []` (the first
  cycle also lists `pattern-change`).
- As you nudge markers toward the formation, each one's `distance` trends to 0
  and its commands stop within 5 cm of its slot (`SLOT_TOLERANCE`); the markers
  settle into the chosen shape.
- The assignment is **optimal** (minimises total travel): each robot is sent to
  the nearest free slot, not a fixed one. Swap two markers' positions and the
  assignment should swap with them on the next cycle.

Things to exercise:

- **Re-pattern:** switch `--pattern` from the operator console and confirm every
  robot re-targets the new shape.
- **Add a robot:** drop a new marker into the arena — within ~1 s (the fallback
  interval) it joins the active set and the formation re-solves for the new count.

> Note: robots never expire, so covering or removing a marker does **not** drop
> it from the active set — the server keeps commanding its last-known slot. Lost
> robots are no longer detected; restart the server to clear the roster.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| *'source' is not recognized* (Windows) | Activate with `.venv\Scripts\Activate.ps1`. See [platform notes §1](README.md#1-create-and-activate-the-venv-repo-root). |
| Only some markers get commands | The others aren't detected (see `robots []` row in test 2) or are already within 5 cm of a slot. Check the publisher's per-frame `robots [...]` log. |
| Robots fight over / oscillate between slots | Markers crowded tighter than the slot spacing, or the formation `--param` is smaller than the markers can resolve. Spread markers out or enlarge `--param`. |
| Two robots assigned to swap and cross | Expected — the collision arbiter defers the one with more remaining distance for a tick; it resumes next cycle. |
| Nothing replans after a marker moves | Movement alone isn't a trigger; the ~1 Hz fallback covers it. If still nothing, confirm the publisher is publishing and the server logs cycles. |

Passing this is the subsystem acceptance test: camera → poses → optimal
assignment → relative moves, end to end, with multiple robots and live
pattern/loss changes.

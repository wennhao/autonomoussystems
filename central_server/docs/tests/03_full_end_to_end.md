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

## What "a cycle" and "a trigger" mean

The server doesn't replan every tick. Each tick the **trigger evaluator** decides
whether to act; if a trigger fires, it runs one **cycle** (assign → plan →
collision-check → publish). Triggers (see
[`../central_computer_design_overview.md`](../central_computer_design_overview.md)
§3, §4.3):

- the active-robot set changed (a robot was lost or recovered),
- the operator changed the pattern,
- a ~1 Hz periodic fallback (catch-all).

Robots not seen for 500 ms are marked **lost** and dropped from assignment until
they reappear. Commands are body-relative `move` (`turn` + `distance`) per the
wire contract in [`../mqtt_protocol.md`](../mqtt_protocol.md).

## 1. Set up

Broker, calibration, and publisher exactly as in
[`02_aruco_markers.md`](02_aruco_markers.md) — reuse the same
`arena_calibration.json` if the camera hasn't moved. Place **2–4 robot markers**
(distinct IDs in 0–99) in the arena.

## 2. Start the server with a formation

Pick the target pattern up front (inside `central_server/`):

```bash
cd central_server
python3 server.py --host localhost --port 1883 \
  --pattern triangle --center 0.5 0.4 --param 0.3
```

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
  `Cycle [recovered=[1, 2, 3]]: 3 active, commanded [1, 2, 3], deferred []`.
- As you nudge markers toward the formation, each one's `distance` trends to 0
  and its commands stop within 5 cm of its slot (`SLOT_TOLERANCE`); the markers
  settle into the chosen shape.
- The assignment is **optimal** (minimises total travel): each robot is sent to
  the nearest free slot, not a fixed one. Swap two markers' positions and the
  assignment should swap with them on the next cycle.

Things to exercise:

- **Lost/recovered:** cover one marker — within ~0.5 s it drops from the active
  set (a `lost` trigger); uncover it and it rejoins (a `recovered` trigger), and
  the formation re-solves for the new count.
- **Re-pattern:** switch `--pattern` from the operator console and confirm every
  robot re-targets the new shape.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| Only some markers get commands | The others aren't detected (see `robots []` row in test 2) or are already within 5 cm of a slot. Check the publisher's per-frame `robots [...]` log. |
| Robots fight over / oscillate between slots | Markers crowded tighter than the slot spacing, or the formation `--param` is smaller than the markers can resolve. Spread markers out or enlarge `--param`. |
| Two robots assigned to swap and cross | Expected — the collision arbiter defers the one with more remaining distance for a tick; it resumes next cycle. |
| Nothing replans after a marker moves | Movement alone isn't a trigger; the ~1 Hz fallback covers it. If still nothing, confirm the publisher is publishing and the server logs cycles. |

Passing this is the subsystem acceptance test: camera → poses → optimal
assignment → relative moves, end to end, with multiple robots and live
pattern/loss changes.

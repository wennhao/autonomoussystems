# Full end-to-end acceptance test

Several robot markers at once, a chosen **formation**, and the server's
Hungarian assignment driving every marker toward its slot. Run once
[01](01_camera_and_server.md) and [02](02_aruco_markers.md) both pass — this
is the acceptance test for the whole subsystem.

```
N markers ──▶ camera_aruco.py ──▶ frames ──▶ server ──▶ N × move commands
                                       (assign N robots → N slots, optimally)
```

The server only replans on a **trigger**: a pattern change, or the ~1 Hz
periodic fallback (see [design overview](central_computer_design_overview.md)
§3–4). Robots never expire — once seen, a robot stays active until restart,
and the fallback re-plans for any newly seen robot within one interval.
Commands are body-relative `move` per [`mqtt_protocol.md`](mqtt_protocol.md).

## 1. Set up

Broker, calibration, publisher as in [02](02_aruco_markers.md) — reuse the
same `arena_calibration.json` if the camera hasn't moved. Place 2–4 robot
markers (distinct IDs 0–99).

## 2. Start the server with a formation

```bash
cd central_server
python server.py --host localhost --port 1883 --pattern triangle --center 0.5 0.4 --param 0.3
```

`--pattern` is `line`/`triangle`/`circle`, `--center X Y` the formation centre
(metres, inside the arena), `--param` its size. Also changeable live from the
operator console — a pattern change is itself a trigger.

## 3. Run the publisher and watch

```bash
mosquitto_sub -h localhost -t 'swarm/robots/+/commands' -v
```

## 4. What passing looks like

- Each marker gets `move` commands on its own topic; server logs a cycle per
  replan, e.g. `Cycle [fallback-1hz]: 3 active, commanded [1, 2, 3], deferred []`.
- Nudging markers toward the formation: `distance` trends to 0, commands stop
  within 5 cm (`SLOT_TOLERANCE`).
- Assignment is **optimal** — swap two markers' positions and the assignment swaps with them.
- **Re-pattern:** switch `--pattern` live, every robot re-targets.
- **Add a robot:** drop a new marker in — within ~1 s it joins and the formation re-solves.

Robots never expire, so covering/removing a marker doesn't drop it from the
active set — restart the server to clear the roster.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| Only some markers get commands | others undetected, or already within 5 cm of a slot |
| Robots oscillate between slots | markers crowded tighter than slot spacing — spread out or enlarge `--param` |
| Two robots cross paths | expected — collision arbiter defers the one with more remaining distance for a tick |
| Nothing replans after a marker moves | movement alone isn't a trigger; wait for the ~1 Hz fallback |

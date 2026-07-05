# Docs

Design docs plus hands-on test walkthroughs for the central server, in
increasing scope. Run the numbered tests **in order** — each builds on the last.

- [`central_computer_design_overview.md`](central_computer_design_overview.md) — component model and lifecycle (authoritative design)
- [`mqtt_protocol.md`](mqtt_protocol.md) — wire contract with camera/robot/Unity teams

0. [`00_demo_connect.md`](00_demo_connect.md) — **demo.** Shortest connection demo (broker → server → camera). No markers, no calibration.
1. [`01_camera_and_server.md`](01_camera_and_server.md) — **plumbing.** Server and camera verified independently.
2. [`02_aruco_markers.md`](02_aruco_markers.md) — **markers.** Calibrate the arena, track one marker, watch `move` commands.
3. [`03_full_end_to_end.md`](03_full_end_to_end.md) — **acceptance.** Multiple markers, a formation, optimal assignment, live re-pattern.
4. [`04_operator_console.md`](04_operator_console.md) — **console.** Drive `swarm>` and the live dashboard, or `server_gui.py`.
5. [`05_integration_checklist.md`](05_integration_checklist.md) — **integration.** Risk register for the live demo — coordinate-frame/turn-sign, ID allocation, other cross-team gotchas. Read before the first hardware/Unity run.

One broker (`mosquitto -c mosquitto.conf` from repo root), one venv, for all
tests. Server/simulators (`server.py`, `server_gui.py`, `robot_sim.py`,
`unity_bridge.py`) run from `central_server/`; camera tools (`demo_publish.py`,
`arena_calibration.py`, `camera_aruco.py`, `check_stream.py`) run from
`central_server/camera/`.

---

## Platform notes (macOS/Linux vs Windows)

Each test links back here instead of repeating this.

**Venv** (repo root, once per terminal):

```bash
# macOS/Linux
python3 -m venv .venv && source .venv/bin/activate && pip install -r central_server/requirements.txt
```

```powershell
# Windows — if activation is blocked: Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
py -m venv .venv; .venv\Scripts\Activate.ps1; pip install -r central_server/requirements.txt
```

Once active, `python` points at the venv on every platform — all tests use bare `python`.

**Mosquitto + CLI tools:**

| OS | Install |
|---|---|
| macOS | `brew install mosquitto` |
| Linux | `sudo apt install mosquitto mosquitto-clients` |
| Windows | [mosquitto.org/download](https://mosquitto.org/download/) → `C:\Program Files\mosquitto\`; add to `PATH` or call the full path |

**Find your LAN IP** (for a phone to reach you): macOS `ipconfig getifaddr en0`,
Linux `hostname -I`, Windows `ipconfig` (IPv4 Address). iPhone hotspot host is
usually `172.20.10.1` — that's the value used in the test examples.

**Firewall** — broker listens on TCP 1883, closed hotspot/LAN only (no auth):
allow `mosquitto` when your OS firewall prompts, or on Windows:
`New-NetFirewallRule -DisplayName "Mosquitto 1883" -Direction Inbound -LocalPort 1883 -Protocol TCP -Action Allow` (as Administrator).

# Test suite

Hands-on tests for the central server, in increasing scope. Run **in order** —
each builds on the last, so an earlier failure is easier to localise.

0. [`00_demo_connect.md`](00_demo_connect.md) — **demo.** Shortest end-to-end
   connection demo (broker → server → camera): start the camera, watch the
   server confirm frames arriving live. No markers, no calibration.
1. [`01_camera_and_server.md`](01_camera_and_server.md) — **plumbing.** Verify
   the server (broker + `server.py`, via a synthetic frame) and the camera
   (phone stream opens in OpenCV) *independently*. No ArUco, no calibration.
2. [`02_aruco_markers.md`](02_aruco_markers.md) — **markers.** Calibrate the
   arena, run the publisher so the phone feeds real poses to the server, track
   one marker by hand, watch `move` commands.
3. [`03_full_end_to_end.md`](03_full_end_to_end.md) — **acceptance.** Multiple
   markers, a chosen formation, optimal assignment, live re-pattern behaviour.
4. [`04_operator_console.md`](04_operator_console.md) — **console.** Drive the
   `swarm>` console and the live dashboard: launch the camera, watch robots
   converge, pick patterns, run the health check. Works with injected frames
   or a real camera.
5. [`05_integration_checklist.md`](05_integration_checklist.md) — **integration.**
   Risk register for the live demo: coordinate-frame/turn-sign agreement,
   open-loop command cadence, robot-ID allocation, other cross-team gotchas.
   Read before the first hardware/Unity run.
6. [`06_staged_integration_windows.md`](06_staged_integration_windows.md) —
   **staged demo (Windows).** Build-it-up walkthrough: GUI + camera + ArUco
   (Stage 1) → add Unity, from-zero setup (Stage 2) → everything together with
   ESP32 **simulated** (Stage 3). Uses `robot_sim.py` and `unity_bridge.py`
   from `central_server/`.

One broker (`mosquitto -c mosquitto.conf` from repo root), one venv, for all
tests. Server/simulators (`server.py`, `server_gui.py`, `robot_sim.py`,
`unity_bridge.py`) run from `central_server/`; camera tools (`demo_publish.py`,
`arena_calibration.py`, `camera_aruco.py`, `check_stream.py`) run from
`central_server/camera/`.

---

## Platform notes (macOS / Linux vs Windows)

Runs on **macOS, Linux, and Windows**. Commands differ only in the spots below
— each test links back here instead of repeating them.

### 1. Create and activate the venv (repo root)

Once per terminal session, before any `python`/`pip` command.

**macOS / Linux (bash/zsh):**

```bash
python3 -m venv .venv            # first time only
source .venv/bin/activate
pip install -r central_server/requirements.txt
```

**Windows (PowerShell):**

```powershell
py -m venv .venv                 # first time only
.venv\Scripts\Activate.ps1
pip install -r central_server/requirements.txt
```

> `source` isn't a PowerShell command — that's why `source .venv/bin/activate`
> fails on Windows. Use `.venv\Scripts\Activate.ps1`.
>
> If PowerShell refuses with *"running scripts is disabled on this system"*:
>
> ```powershell
> Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
> ```
>
> Or skip it and use `.venv\Scripts\activate.bat` instead.

### 2. Use `python`, not `python3`

Once the venv is active, `python` points at the venv interpreter on every
platform — all tests use bare `python`. (Outside a venv, macOS/Linux often
need `python3` and Windows needs `python`/`py`; activating removes that
difference.)

### 3. Install the Mosquitto broker + CLI tools

Tests use `mosquitto`, `mosquitto_pub`, `mosquitto_sub`.

| OS | Install | Notes |
|---|---|---|
| macOS | `brew install mosquitto` | Tools land on `PATH`. |
| Linux | `sudo apt install mosquitto mosquitto-clients` | `mosquitto-clients` provides `_pub`/`_sub`. |
| Windows | Installer from [mosquitto.org/download](https://mosquitto.org/download/) | Tools install to `C:\Program Files\mosquitto\`. Add to `PATH`, or call full path, e.g. `& "C:\Program Files\mosquitto\mosquitto.exe" -c mosquitto.conf -v`. |

### 4. Find your laptop's LAN IP (for the phone to reach it)

| OS | Command |
|---|---|
| macOS (Wi-Fi) | `ipconfig getifaddr en0` |
| Linux | `hostname -I` |
| Windows | `ipconfig` — **IPv4 Address** under your active Wi-Fi/Ethernet adapter |

> **Phone hotspot shortcut.** iPhone Personal Hotspot host is usually
> `172.20.10.1`; other devices get `172.20.10.2`–`172.20.10.14`. If that same
> phone runs the camera app (DroidCam, port `4747`), its stream is typically
> `http://172.20.10.1:4747/video` — the value used in the test examples.

### 5. Firewall

Broker listens on TCP **1883**. If another device can't reach it:

- **macOS:** System Settings → Network → Firewall (or allow `mosquitto` when prompted).
- **Windows:** Allow access when Defender Firewall prompts on Private networks, or add manually:
  `New-NetFirewallRule -DisplayName "Mosquitto 1883" -Direction Inbound -LocalPort 1883 -Protocol TCP -Action Allow` (run PowerShell as Administrator).
- **Linux:** `sudo ufw allow 1883/tcp` if `ufw` is active.

Keep this on a closed hotspot/LAN — the broker is anonymous, with no auth.

# Test suite

Hands-on tests for the central server, in increasing scope. Run them **in order**
— each builds on the last, so a failure earlier is easier to localise than at the
top.

0. [`00_demo_connect.md`](00_demo_connect.md) — **demo.** Shortest end-to-end
   connection demo (broker → server → camera), made for recording: start the
   camera and watch the server confirm frames are arriving live. No markers, no
   calibration, no robot detection.
1. [`01_camera_and_server.md`](01_camera_and_server.md) — **plumbing.** Verify the
   server (broker + `server.py`, via a synthetic frame) and the camera (the
   phone stream opens in OpenCV) *independently*. No ArUco markers, no calibration.
2. [`02_aruco_markers.md`](02_aruco_markers.md) — **markers.** Calibrate the arena
   and run the publisher so the phone feeds real poses to the server; track a
   single robot marker by hand and watch `move` commands.
3. [`03_full_end_to_end.md`](03_full_end_to_end.md) — **acceptance.** Multiple
   markers, a chosen formation, optimal assignment, and live re-pattern
   behaviour, end to end.
4. [`04_operator_console.md`](04_operator_console.md) — **console.** Drive the
   `swarm>` operator console and the live full-screen dashboard: launch the
   camera, watch robots converge, pick patterns, run the health check. Works with
   no hardware (inject frames) or a real camera.
5. [`05_integration_checklist.md`](05_integration_checklist.md) — **integration.**
   Not a step-by-step test but the **risk register for the live demo**: the
   coordinate-frame / turn-sign agreement, open-loop command cadence, robot-ID
   allocation, and the other cross-team gotchas to check before wiring real robots
   or Unity to the server. Read it before the first hardware/Unity run.
6. [`06_staged_integration_windows.md`](06_staged_integration_windows.md) —
   **staged demo (Windows).** One build-it-up walkthrough that adds a part at a
   time: GUI server + camera + ArUco (Stage 1) → Unity, with a from-zero Unity
   setup (Stage 2) → everything together with the ESP32 **simulated** (Stage 3).
   Uses two helper scripts in `central_server/`: `robot_sim.py` (simulated robot
   fleet) and `unity_bridge.py` (makes Unity's frames readable by the server).

They all share one broker (`mosquitto -c mosquitto.conf` from the repo root) and
the same Python venv. Server commands (`server.py`, `server_gui.py`) and the
simulators (`robot_sim.py`, `unity_bridge.py`) run from `central_server/`; camera
tools (`demo_publish.py`, `arena_calibration.py`, `camera_aruco.py`,
`check_stream.py`) run from `central_server/camera/`.

---

## Platform notes (macOS / Linux vs Windows)

Every test runs on **macOS, Linux, and Windows**. The commands differ only in a
few spots; this section is the single reference for those differences. Each test
links back here instead of repeating them.

### 1. Create and activate the venv (repo root)

Do this **once per terminal session**, before any `python` or `pip` command.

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

> **`source` is not a PowerShell command.** That bash-ism is why
> `source .venv/bin/activate` fails on Windows — use `.venv\Scripts\Activate.ps1`.
>
> If PowerShell refuses with *"running scripts is disabled on this system"*, allow
> signed local scripts once:
>
> ```powershell
> Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
> ```
>
> Or skip the policy entirely and use the batch activator: `.venv\Scripts\activate.bat`.

### 2. Use `python`, not `python3`

**Once the venv is active, `python` points at the venv interpreter on every
platform.** All tests use bare `python` so the same command works on macOS, Linux,
and Windows. (Outside a venv, macOS/Linux often need `python3` and Windows needs
`python` or `py` — activating the venv removes that difference.)

### 3. Install the Mosquitto broker + CLI tools

The tests use `mosquitto`, `mosquitto_pub`, and `mosquitto_sub`.

| OS | Install | Notes |
|---|---|---|
| macOS | `brew install mosquitto` | Tools land on `PATH`. |
| Linux | `sudo apt install mosquitto mosquitto-clients` | `mosquitto-clients` provides `_pub`/`_sub`. |
| Windows | Installer from [mosquitto.org/download](https://mosquitto.org/download/) | Tools install to `C:\Program Files\mosquitto\`. Either add that to `PATH`, or call them with the full path, e.g. `& "C:\Program Files\mosquitto\mosquitto.exe" -c mosquitto.conf -v`. |

### 4. Find your laptop's LAN IP (for the phone to reach it)

| OS | Command |
|---|---|
| macOS (Wi-Fi) | `ipconfig getifaddr en0` |
| Linux | `hostname -I` |
| Windows | `ipconfig` — read the **IPv4 Address** under your active Wi-Fi/Ethernet adapter |

> **Phone hotspot shortcut (fastest setup).** On an iPhone Personal Hotspot the
> host phone is usually `172.20.10.1` and other devices get `172.20.10.2`–
> `172.20.10.14`. If the **same phone** also runs the camera app (DroidCam,
> default port `4747`), its stream is typically `http://172.20.10.1:4747/video` —
> the value the test docs use in their examples. Substitute your own if it differs.

### 5. Firewall

The broker listens on TCP **1883**. If the phone or another machine can't reach
it, allow the port:

- **macOS:** System Settings → Network → Firewall (or allow `mosquitto` when prompted).
- **Windows:** Windows Defender Firewall may prompt the first time `mosquitto`
  runs — choose **Allow access** on Private networks. To add it manually:
  `New-NetFirewallRule -DisplayName "Mosquitto 1883" -Direction Inbound -LocalPort 1883 -Protocol TCP -Action Allow` (run PowerShell as Administrator).
- **Linux:** `sudo ufw allow 1883/tcp` if `ufw` is active.

Keep this on a closed hotspot/LAN — the broker is anonymous, with no auth.

import asyncio
import os
import subprocess
import sys

import camera_control
import calibration_status
from status_snapshot import build_status

HELP = """commands:
  line [spacing]        switch to line pattern (optional new spacing, m)
  circle [radius]       switch to circle pattern (optional new radius, m)
  triangle [side]       switch to triangle pattern (optional new side, m)
  center <x> <y>        set the pattern centre (m)

  camera                show the camera process + frame status
  camera start <src> [aruco|demo]   launch the camera publisher
  camera stop           stop the camera publisher
  camera check <url>    test a stream is reachable (no publish)
  calib                 show arena calibration status
  robots                detailed per-robot convergence table
  expect [id ...]       set/clear which robot ids you expect (for 'health')
  health                check camera / calibration / robots / convergence
  dashboard | watch     live full-screen dashboard (press q to exit)

  status                print pattern, publish state, assignment table, robots
  halt                  broadcast a halt to every active robot
  stop                  pause publishing (planning continues, no commands sent)
  start                 resume publishing
  help                  show this help
  quit                  stop the server and exit
"""

_DASHBOARD = ("dashboard", "watch")


class OperatorCli:
    """Interactive operator console for the swarm server.

    Runs as a coroutine on the server's event loop; blocking stdin reads (and
    the full-screen dashboard) are pushed to the default executor so they never
    stall the MQTT/trigger tasks.
    """

    def __init__(self, server):
        self.server = server

    async def run(self):
        loop = asyncio.get_running_loop()
        print(HELP, end="")
        while not self.server.stopping:
            try:
                line = await loop.run_in_executor(None, input, "swarm> ")
            except (EOFError, KeyboardInterrupt):
                self.server.request_shutdown()
                return
            line = line.strip()
            if not line:
                continue
            if line.split()[0].lower() in _DASHBOARD:
                # Full-screen loop blocks; run it off the event-loop thread.
                await loop.run_in_executor(None, self._run_dashboard)
                continue
            self._handle(line)

    def _handle(self, line):
        parts = line.split()
        command, args = parts[0].lower(), parts[1:]
        try:
            self._dispatch(command, args)
        except (ValueError, IndexError) as error:
            print(f"error: {error}")

    def _dispatch(self, command, args):
        server = self.server
        if command in ("line", "circle", "triangle"):
            param = float(args[0]) if args else None
            server.patterns.set(kind=command, param=param)
            print(f"pattern -> {server.patterns.kind} "
                  f"(param={server.patterns.param}, centre={server.patterns.center})")
        elif command == "center":
            server.patterns.set(center=(float(args[0]), float(args[1])))
            print(f"centre -> {server.patterns.center}")
        elif command == "camera":
            self._camera(args)
        elif command == "calib":
            self._print_calib()
        elif command == "robots":
            self._print_robots()
        elif command == "expect":
            self._expect(args)
        elif command == "health":
            self._print_health()
        elif command == "status":
            server.print_status()
        elif command == "halt":
            count = server.halt_all()
            print(f"halt broadcast to {count} active robot(s)")
        elif command == "stop":
            server.publishing = False
            print("publishing paused")
        elif command == "start":
            server.publishing = True
            print("publishing resumed")
        elif command == "help":
            print(HELP, end="")
        elif command in ("quit", "exit"):
            server.request_shutdown()
        else:
            print(f"unknown command {command!r}; type 'help'")

    # ── camera ──────────────────────────────────────────────────────────────

    def _camera(self, args):
        server = self.server
        if not args:
            self._print_camera()
            return
        sub = args[0].lower()
        if sub == "start":
            if len(args) < 2:
                print("usage: camera start <source> [aruco|demo]")
                return
            source = args[1]
            default_mode = "aruco" if os.path.exists(server.calibration_path) else "demo"
            mode = args[2].lower() if len(args) > 2 else default_mode
            if len(args) <= 2 and mode == "demo":
                print("note: no calibration found — starting in 'demo' mode (empty robots)")
            try:
                pid = server.camera.start(source, mode, server.broker_host,
                                          server.broker_port, server.calibration_path)
            except (ValueError, RuntimeError) as error:
                print(f"error: {error}")
                return
            print(f"camera started — {mode} publisher (pid {pid}), source {source}")
        elif sub == "stop":
            print("camera stopped" if server.camera.stop() else "no camera running")
        elif sub == "check":
            if len(args) < 2:
                print("usage: camera check <url>")
                return
            self._camera_check(args[1])
        else:
            print(f"unknown camera subcommand {sub!r}; try start/stop/check")

    def _camera_check(self, url):
        try:
            result = subprocess.run(
                [sys.executable, os.path.join("tests", "check_stream.py"), "--source", url, "--tries", "15"],
                cwd=camera_control.CAMERA_DIR, capture_output=True, text=True, timeout=25,
            )
        except subprocess.TimeoutExpired:
            print(f"check timed out for {url}")
            return
        print((result.stdout + result.stderr).strip() or f"no output (exit {result.returncode})")

    # ── one-shot status printers ────────────────────────────────────────────

    def _print_camera(self):
        cam = build_status(self.server)["camera"]
        proc = cam["process"]
        proc_line = proc["state"]
        if proc["pid"] is not None:
            proc_line += f" (pid {proc['pid']}, {proc['mode']}, {proc['source']})"
        if proc["returncode"] is not None:
            proc_line += f" — exited {proc['returncode']}, see {proc['log_path']}"
        print(f"camera process: {proc_line}")
        ago = cam["last_seen_ago"]
        frames = "connected" if cam["connected"] else "no recent frames"
        ago_txt = f"{ago:.1f}s ago" if ago is not None else "never"
        print(f"frames:         {frames} ({cam['fps']:.1f} fps, last {ago_txt})")
        print(f"robots in last frame: {cam['robots_in_last_frame']}")

    def _print_calib(self):
        info = calibration_status.describe(self.server.calibration_path)
        if info["calibrated"]:
            print(f"calibrated: yes  ({info['path']})")
            print(f"  created:    {info['created_at']}")
            print(f"  corner ids: {info['corner_ids']}")
            print(f"  arena size: {info['arena_size']}")
        else:
            print(f"calibrated: no  ({info['error']})  [{info['path']}]")

    def _print_robots(self):
        rows = build_status(self.server)["robots"]
        if not rows:
            print("no robots detected")
            return
        print(f"{'id':<8}{'src':<7}{'x':<7}{'y':<7}{'theta':<8}{'slot':<6}{'dist':<7}{'eta':<7}{'state'}")
        for r in sorted(rows, key=lambda r: (r.get("source", ""), r["id"])):
            dist = f"{r['distance']:.2f}" if r["distance"] is not None else "-"
            eta = f"{r['eta']:.1f}s" if r["eta"] is not None else "-"
            slot = "-" if r["slot_index"] is None else str(r["slot_index"])
            print(f"{r.get('display_id', str(r['id'])):<8}{r.get('source', '-'):<7}"
                  f"{r['x']:<7.2f}{r['y']:<7.2f}{r['theta']:<8.2f}"
                  f"{slot:<6}{dist:<7}{eta:<7}{r['state']}")

    def _print_health(self):
        health = build_status(self.server)["health"]
        labels = {"camera": "camera feed", "calibration": "arena calib",
                  "expected": "robots seen", "converging": "converging"}
        for key, (level, detail) in health.items():
            print(f"  [{level.upper():<7}] {labels.get(key, key):<13} {detail}")

    def _expect(self, args):
        if not args:
            self.server.expected_robots = None
            print("expected robots cleared")
            return
        self.server.expected_robots = {int(a) for a in args}
        print(f"expecting robots {sorted(self.server.expected_robots)}")

    # ── dashboard (runs on the executor thread) ─────────────────────────────

    def _run_dashboard(self):
        from operator_dashboard import run_dashboard
        try:
            run_dashboard(lambda: build_status(self.server))
        except Exception as error:  # never let the console die on a render glitch
            print(f"dashboard error: {error}")

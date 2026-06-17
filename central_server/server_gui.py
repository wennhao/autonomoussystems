"""Small Tkinter operator GUI for the central server.

Same controls as the text console (OperatorCli), but with a live robot table.
The MqttCentralServer runs on its own asyncio loop in a background thread; the
Tkinter event loop owns the main thread. The two only touch each other through
threadsafe handles: server.request_shutdown() (already threadsafe), paho's
client.publish (threadsafe), and plain attribute reads/writes on the server,
exactly as the existing CLI does from its executor thread.
"""

import argparse
import asyncio
import threading
import time
import tkinter as tk
from tkinter import ttk

from mqtt_receiver import MqttCentralServer
from pattern_manager import PatternManager


REFRESH_MS = 200  # robot table / status refresh interval


class ServerThread(threading.Thread):
    """Runs the server's asyncio loop off the Tkinter main thread."""

    def __init__(self, server):
        super().__init__(daemon=True)
        self.server = server
        self.error = None

    def run(self):
        try:
            asyncio.run(self.server.run())
        except Exception as error:  # surface broker/connect failures in the GUI
            self.error = error


class ServerGui:
    def __init__(self, server):
        self.server = server
        self.thread = ServerThread(server)

        self.root = tk.Tk()
        self.root.title("Swarm Central Server")
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        self._build_controls()
        self._build_table()
        self._build_statusbar()

    # ── layout ──────────────────────────────────────────────────────────────

    def _build_controls(self):
        frame = ttk.LabelFrame(self.root, text="formation")
        frame.pack(fill="x", padx=8, pady=(8, 4))

        self.kind_var = tk.StringVar(value=self.server.patterns.kind)
        for col, kind in enumerate(PatternManager.KINDS):
            ttk.Radiobutton(frame, text=kind, value=kind, variable=self.kind_var,
                            command=self._apply_pattern).grid(row=0, column=col,
                                                              padx=4, pady=4)

        ttk.Label(frame, text="param").grid(row=1, column=0, sticky="e")
        self.param_var = tk.StringVar(value=str(self.server.patterns.param))
        ttk.Entry(frame, textvariable=self.param_var, width=8).grid(row=1, column=1)

        cx, cy = self.server.patterns.center
        ttk.Label(frame, text="centre x / y").grid(row=1, column=2, sticky="e")
        self.cx_var = tk.StringVar(value=str(cx))
        self.cy_var = tk.StringVar(value=str(cy))
        ttk.Entry(frame, textvariable=self.cx_var, width=6).grid(row=1, column=3)
        ttk.Entry(frame, textvariable=self.cy_var, width=6).grid(row=1, column=4)

        ttk.Button(frame, text="apply", command=self._apply_pattern).grid(
            row=1, column=5, padx=4)

        actions = ttk.Frame(self.root)
        actions.pack(fill="x", padx=8, pady=4)
        self.pub_btn = ttk.Button(actions, text="pause publishing",
                                  command=self._toggle_publishing)
        self.pub_btn.pack(side="left")
        ttk.Button(actions, text="HALT all", command=self._halt).pack(
            side="left", padx=8)

    def _build_table(self):
        columns = ("robot", "slot", "x", "y", "theta", "lost")
        self.tree = ttk.Treeview(self.root, columns=columns, show="headings",
                                 height=8)
        for col in columns:
            self.tree.heading(col, text=col)
            self.tree.column(col, width=70, anchor="center")
        self.tree.pack(fill="both", expand=True, padx=8, pady=4)

    def _build_statusbar(self):
        self.status_var = tk.StringVar(value="starting…")
        ttk.Label(self.root, textvariable=self.status_var, relief="sunken",
                  anchor="w").pack(fill="x", side="bottom")

    # ── actions ─────────────────────────────────────────────────────────────

    def _apply_pattern(self):
        try:
            param = float(self.param_var.get())
            center = (float(self.cx_var.get()), float(self.cy_var.get()))
        except ValueError:
            self.status_var.set("invalid param/centre (must be numbers)")
            return
        self.server.patterns.set(kind=self.kind_var.get(), center=center,
                                 param=param)

    def _toggle_publishing(self):
        self.server.publishing = not self.server.publishing

    def _halt(self):
        count = self.server.halt_all()
        self.status_var.set(f"halt broadcast to {count} active robot(s)")

    # ── refresh loop ────────────────────────────────────────────────────────

    def _refresh(self):
        if self.thread.error is not None:
            self.status_var.set(f"server error: {self.thread.error}")
            self.root.after(REFRESH_MS, self._refresh)
            return

        now = time.time()
        active = self.server.store.all_active(now)

        self.tree.delete(*self.tree.get_children())
        for robot in active:
            slot = self.server.last_assignments.get(robot.robot_id, "-")
            self.tree.insert("", "end", values=(
                robot.robot_id, slot,
                f"{robot.pose.x:.2f}", f"{robot.pose.y:.2f}",
                f"{robot.pose.theta:.2f}", robot.lost))

        patterns = self.server.patterns
        pub = "publishing" if self.server.publishing else "PAUSED"
        self.pub_btn.config(
            text="resume publishing" if not self.server.publishing
            else "pause publishing")
        self.status_var.set(
            f"{patterns.kind} param={patterns.param} centre={patterns.center} "
            f"| {pub} | {len(active)} active")

        self.root.after(REFRESH_MS, self._refresh)

    # ── lifecycle ───────────────────────────────────────────────────────────

    def run(self):
        self.thread.start()
        self.root.after(REFRESH_MS, self._refresh)
        self.root.mainloop()

    def _on_close(self):
        self.server.request_shutdown()
        self.thread.join(timeout=2.0)
        self.root.destroy()


def parse_args():
    parser = argparse.ArgumentParser(description="Tkinter GUI for the central server.")
    parser.add_argument("--host", default="localhost", help="MQTT broker host")
    parser.add_argument("--port", default=1883, type=int, help="MQTT broker port")
    parser.add_argument("--pattern", default="line",
                        choices=PatternManager.KINDS, help="initial formation pattern")
    parser.add_argument("--center", nargs=2, type=float, default=(0.5, 0.5),
                        metavar=("X", "Y"), help="pattern centre in metres")
    parser.add_argument("--param", type=float, default=0.2,
                        help="pattern size: spacing (line) / radius (circle) / side (triangle)")
    parser.add_argument("--log-path", default="logs/central_server.jsonl",
                        help="JSON-lines log output path")
    return parser.parse_args()


def main():
    args = parse_args()
    patterns = PatternManager(kind=args.pattern, center=tuple(args.center),
                              param=args.param)
    server = MqttCentralServer(
        args.host, args.port,
        patterns=patterns,
        log_path=args.log_path,
        enable_cli=False,  # the GUI is the operator interface
    )
    ServerGui(server).run()


if __name__ == "__main__":
    main()

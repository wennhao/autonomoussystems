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
import math
import os
import sys
import threading
import tkinter as tk
from tkinter import ttk

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'modules'))

from assignment import assign_hungarian
from path_planning import SAFETY_MARGIN
from patterns import PatternManager
from server import DEFAULT_SIM_UNITY_BOUNDS, POSE_SOURCE_TOPICS, MqttCentralServer
from status_snapshot import build_status


REFRESH_MS = 200  # robot table / status refresh interval

# Robot dot colour by movement state (shared meaning with the CLI dashboard).
_STATE_FILL = {
    "arrived": "#2e7d32",   # green
    "move": "#1565c0",      # blue
    "deferred": "#e08a00",  # amber
    "paused": "#888888",    # grey
    "idle": "#888888",
    "display": "#6a1b9a",   # purple
}
ARENA_W, ARENA_H = 460, 320   # default canvas size (px)

# Health-check level → text colour (matches the CLI dashboard's palette).
_HEALTH_FG = {"pass": "#2e7d32", "warn": "#e08a00", "fail": "#c62828",
              "unknown": "#888888"}
_HEALTH_LABEL = {"camera": "camera feed", "calibration": "arena calib",
                 "expected": "robots seen", "converging": "converging"}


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
        self.server.publishing = False
        self._movement_armed = False
        self.thread = ServerThread(server)

        self.root = tk.Tk()
        self.root.title("Swarm Central Server")
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        self._apply_style()
        self.root.minsize(820, 760)
        self.root.geometry("820x800")
        self._build_header()
        self._build_controls()
        self._build_arena()
        self._build_health()
        self._build_table()
        self._build_marker_controls()
        self._build_statusbar()

    # ── layout ──────────────────────────────────────────────────────────────

    def _apply_style(self):
        """Light polish that works on any Tk theme: taller rows, bold headings."""
        style = ttk.Style(self.root)
        try:
            style.configure("Treeview", rowheight=22)
            style.configure("Treeview.Heading", font=("TkDefaultFont", 9, "bold"))
        except tk.TclError:
            pass

    def _build_header(self):
        """Top strip: camera / publisher / calibration / publishing / robot tally."""
        bar = tk.Frame(self.root)
        bar.pack(fill="x", padx=8, pady=(8, 0))
        self.hdr_camera = tk.Label(bar, text="camera …")
        self.hdr_proc = tk.Label(bar, text="publisher: …")
        self.hdr_calib = tk.Label(bar, text="calib …")
        self.hdr_pub = tk.Label(bar, text="publishing")
        self.hdr_robots = tk.Label(bar, text="0 robots")
        widgets = (self.hdr_camera, self.hdr_proc, self.hdr_calib,
                   self.hdr_pub, self.hdr_robots)
        for i, widget in enumerate(widgets):
            widget.pack(side="left")
            if i < len(widgets) - 1:
                ttk.Separator(bar, orient="vertical").pack(
                    side="left", fill="y", padx=8)

    def _build_controls(self):
        frame = ttk.LabelFrame(self.root, text="formation")
        frame.pack(fill="x", padx=8, pady=(8, 4))

        self.kind_var = tk.StringVar(value=self.server.patterns.kind)
        for col, kind in enumerate(PatternManager.KINDS):
            ttk.Radiobutton(frame, text=kind, value=kind, variable=self.kind_var).grid(
                row=0, column=col, padx=4, pady=4)

        ttk.Label(frame, text="spacing / size").grid(row=1, column=0, sticky="e")
        self.param_var = tk.StringVar(value=str(self.server.patterns.param))
        tk.Spinbox(frame, textvariable=self.param_var, width=8, from_=0.01,
                   to=5.0, increment=0.01, format="%.2f").grid(row=1, column=1)

        cx, cy = self.server.patterns.center
        ttk.Label(frame, text="centre x / y").grid(row=1, column=2, sticky="e")
        self.cx_var = tk.StringVar(value=str(cx))
        self.cy_var = tk.StringVar(value=str(cy))
        ttk.Entry(frame, textvariable=self.cx_var, width=6).grid(row=1, column=3)
        ttk.Entry(frame, textvariable=self.cy_var, width=6).grid(row=1, column=4)

        ttk.Button(frame, text="GO / move", command=self._go).grid(
            row=1, column=5, padx=4)

        actions = ttk.Frame(self.root)
        actions.pack(fill="x", padx=8, pady=4)
        self.pub_btn = ttk.Button(actions, text="pause publishing",
                                  command=self._toggle_publishing)
        self.pub_btn.pack(side="left")
        ttk.Button(actions, text="HALT all", command=self._halt).pack(
            side="left", padx=8)

    def _build_arena(self):
        frame = ttk.LabelFrame(self.root, text="arena (top-down, metres)")
        frame.pack(fill="both", expand=True, padx=8, pady=4)
        self.canvas = tk.Canvas(frame, width=ARENA_W, height=ARENA_H, bg="white",
                                highlightthickness=1, highlightbackground="#cccccc")
        self.canvas.pack(fill="both", expand=True, padx=4, pady=4)

    def _build_health(self):
        """A row of the four health checks, coloured by pass / warn / fail."""
        frame = ttk.LabelFrame(self.root, text="health")
        frame.pack(fill="x", padx=8, pady=4)
        self.health_labels = {}
        for i, key in enumerate(("camera", "calibration", "expected", "converging")):
            lab = tk.Label(frame, text=f"{_HEALTH_LABEL[key]}: …", anchor="w")
            lab.grid(row=0, column=i, sticky="w", padx=8, pady=4)
            frame.grid_columnconfigure(i, weight=1)
            self.health_labels[key] = lab

    def _build_table(self):
        columns = ("robot", "src", "slot", "x", "y", "theta", "dist", "eta", "conf", "state")
        self.tree = ttk.Treeview(self.root, columns=columns, show="headings",
                                 height=6)
        widths = {"state": 84, "robot": 58, "src": 54, "slot": 44, "eta": 56, "conf": 48}
        for col in columns:
            self.tree.heading(col, text=col)
            self.tree.column(col, width=widths.get(col, 60), anchor="center")
        # Colour each row by movement state (same palette as the arena dots).
        for state, color in _STATE_FILL.items():
            self.tree.tag_configure(state, foreground=color)
        self.tree.pack(fill="x", padx=8, pady=4)

    def _build_marker_controls(self):
        """Let the operator drop a wrongly-detected robot/marker id from the
        table (e.g. a false ArUco detection) and undo that later. Ignoring is
        server-side only (see StateStore.ignore) — it does not touch the
        camera process, and resets when the server restarts."""
        frame = ttk.Frame(self.root)
        frame.pack(fill="x", padx=8, pady=(0, 4))

        ttk.Button(frame, text="Remove selected", command=self._remove_selected_robots).pack(
            side="left")

        ignored_frame = ttk.LabelFrame(frame, text="ignored")
        ignored_frame.pack(side="left", padx=(12, 0), fill="x", expand=True)
        self.ignored_listbox = tk.Listbox(ignored_frame, height=2, exportselection=False)
        self.ignored_listbox.pack(side="left", fill="x", expand=True, padx=4, pady=2)
        ttk.Button(ignored_frame, text="Unignore selected",
                   command=self._unignore_selected).pack(side="left", padx=4)
        self._shown_ignored = ()

    def _build_statusbar(self):
        self.status_var = tk.StringVar(value="starting…")
        ttk.Label(self.root, textvariable=self.status_var, relief="sunken",
                  anchor="w").pack(fill="x", side="bottom")
        # A separate, persistent line for one-off action/error feedback (halt,
        # invalid pattern) so the ~5/sec refresh doesn't immediately wipe it.
        self.msg_var = tk.StringVar(value="")
        self.msg_label = tk.Label(self.root, textvariable=self.msg_var,
                                  anchor="w", fg="#555555")
        self.msg_label.pack(fill="x", side="bottom", padx=8)

    def _message(self, text, color="#555555"):
        self.msg_var.set(text)
        self.msg_label.config(fg=color)

    # ── actions ─────────────────────────────────────────────────────────────

    def _read_pattern_inputs(self, show_error=True):
        try:
            param = float(self.param_var.get())
            center = (float(self.cx_var.get()), float(self.cy_var.get()))
        except ValueError as error:
            # Bad number or a non-positive size (PatternManager rejects param <= 0).
            if show_error:
                self._message(f"invalid pattern: {error}", "#c62828")
            return None
        return self.kind_var.get(), center, param

    def _preview(self):
        pattern = self._read_pattern_inputs(show_error=False)
        if pattern is None:
            return [], {}

        kind, center, param = pattern
        active = sorted(self.server.store.all_active(), key=lambda r: r.robot_id)
        if not active:
            return [], {}

        try:
            preview_pattern = PatternManager(kind=kind, center=center, param=param)
            slots = preview_pattern.slots(len(active))
            return slots, assign_hungarian(active, slots)
        except ValueError:
            return [], {}

    def _go(self):
        pattern = self._read_pattern_inputs()
        if pattern is None:
            return

        status = build_status(self.server)
        robots = sorted(status["robots"], key=lambda r: (r.get("source", ""), r["id"]))
        control_robots = [r for r in robots if not r.get("display_only")]
        if not control_robots:
            self.server.publishing = False
            self._movement_armed = False
            self._message("GO blocked: no robots detected yet", "#c62828")
            return

        outside = self._robots_outside_arena(status, control_robots)
        if outside:
            self.server.publishing = False
            self._movement_armed = False
            ids = ", ".join(str(r["id"]) for r in outside)
            self._message(
                f"GO blocked: robot(s) outside arena [{ids}]. Recalibrate arena.",
                "#c62828",
            )
            return

        kind, center, param = pattern
        preview_slots, _ = self._preview()
        close_slots = self._close_preview_slots(preview_slots)
        if close_slots:
            self.server.publishing = False
            self._movement_armed = False
            pairs = ", ".join(f"{a}-{b}" for a, b in close_slots[:3])
            self._message(
                f"GO blocked: target slots too close [{pairs}]. Increase spacing / size.",
                "#c62828",
            )
            return

        try:
            self.server.patterns.set(kind=kind, center=center, param=param)
        except ValueError as error:
            self.server.publishing = False
            self._movement_armed = False
            self._message(f"invalid pattern: {error}", "#c62828")
            return

        self._movement_armed = True
        self.server.publishing = True
        self._message(
            f"GO: moving {len(control_robots)} robot(s) → {kind}  param={param}  centre={center}",
            "#2e7d32",
        )

    def _robots_outside_arena(self, status, robots):
        arena = status["calibration"].get("arena_size") or [1.0, 1.0]
        ax = arena[0] if len(arena) >= 1 else 1.0
        ay = arena[1] if len(arena) >= 2 else 1.0
        return [
            r for r in robots
            if r["x"] < 0.0 or r["x"] > ax or r["y"] < 0.0 or r["y"] > ay
        ]

    def _close_preview_slots(self, slots):
        close = []
        for i, slot_a in enumerate(slots):
            for j, slot_b in enumerate(slots[i + 1:], start=i + 1):
                if math.dist(slot_a, slot_b) < SAFETY_MARGIN:
                    close.append((i, j))
        return close

    def _toggle_publishing(self):
        if not self._movement_armed:
            self.server.publishing = False
            self._message("set formation and press GO / move before publishing", "#e08a00")
            return
        self.server.publishing = not self.server.publishing

    def _halt(self):
        self.server.publishing = False
        self._movement_armed = False
        count = self.server.halt_all()
        self._message(f"HALT broadcast to {count} active robot(s)", "#c62828")

    def _remove_selected_robots(self):
        selection = self.tree.selection()
        if not selection:
            self._message("select a robot row first", "#e08a00")
            return
        ids = []
        for item in selection:
            robot_id = str(self.tree.item(item, "values")[0])
            if ":" in robot_id:
                continue
            ids.append(int(robot_id))
        if not ids:
            self._message("selected rows are display-only", "#e08a00")
            return
        for robot_id in ids:
            self.server.store.ignore(robot_id)
        self._message(
            f"ignoring {', '.join(str(i) for i in ids)} — won't reappear until server restart",
            "#c62828")

    def _unignore_selected(self):
        selection = self.ignored_listbox.curselection()
        if not selection:
            self._message("select an ignored id first", "#e08a00")
            return
        robot_id = int(self.ignored_listbox.get(selection[0]))
        self.server.store.unignore(robot_id)
        self._message(f"un-ignored {robot_id} — will reappear if the camera still sees it",
                      "#2e7d32")

    def _update_ignored_list(self):
        """Repopulate the ignored-list box, but only when it actually changed —
        rebuilding on every refresh tick would wipe out a pending selection."""
        current = tuple(sorted(self.server.store.ignored))
        if current == self._shown_ignored:
            return
        self._shown_ignored = current
        self.ignored_listbox.delete(0, "end")
        for robot_id in current:
            self.ignored_listbox.insert("end", str(robot_id))

    # ── refresh loop ────────────────────────────────────────────────────────

    def _refresh(self):
        if self.thread.error is not None:
            self.status_var.set(f"server error: {self.thread.error}")
            self.root.after(REFRESH_MS, self._refresh)
            return

        status = build_status(self.server)
        robots = sorted(status["robots"], key=lambda r: (r.get("source", ""), r["id"]))
        control_robots = [r for r in robots if not r.get("display_only")]

        self._update_header(status, robots)
        self._update_health(status)

        # Item ids are recreated every tick, so selection can't survive a plain
        # delete+reinsert — remember which robot ids were selected and restore
        # the equivalent new rows afterwards.
        selected_ids = {
            str(self.tree.item(item, "values")[0]) for item in self.tree.selection()
        }
        self.tree.delete(*self.tree.get_children())
        to_reselect = []
        for r in robots:
            slot = "-" if r["slot_index"] is None else r["slot_index"]
            dist = "-" if r["distance"] is None else f"{r['distance']:.2f}"
            eta = "-" if r["eta"] is None else f"{r['eta']:.1f}s"
            conf = "-" if r["confidence"] is None else f"{r['confidence']:.2f}"
            item = self.tree.insert("", "end", tags=(r["state"],), values=(
                r.get("display_id", str(r["id"])), r.get("source", "-"), slot,
                f"{r['x']:.2f}", f"{r['y']:.2f}",
                f"{r['theta']:.2f}", dist, eta, conf, r["state"]))
            if r.get("display_id", str(r["id"])) in selected_ids:
                to_reselect.append(item)
        if to_reselect:
            self.tree.selection_set(to_reselect)

        self._update_ignored_list()

        preview_slots, preview_assignments = self._preview()
        try:
            self._draw_arena(status, robots, preview_slots, preview_assignments)
        except Exception as error:  # never let a draw glitch kill the refresh loop
            self.canvas.delete("all")
            self.canvas.create_text(8, 8, anchor="nw", fill="red",
                                    text=f"arena draw error: {error}")

        outside = self._robots_outside_arena(status, control_robots)
        warning = ""
        if outside:
            ids = ", ".join(str(r["id"]) for r in outside)
            warning = f"  |  WARNING: outside arena [{ids}] - recalibrate arena"
        elif preview_slots:
            close_slots = self._close_preview_slots(preview_slots)
            if close_slots:
                pairs = ", ".join(f"{a}-{b}" for a, b in close_slots[:3])
                warning = f"  |  WARNING: target slots too close [{pairs}]"

        preview_pattern = self._read_pattern_inputs(show_error=False)
        if preview_pattern is None:
            label = "preview invalid"
        else:
            kind, center, param = preview_pattern
            label = f"preview {kind}  spacing/size={param}  centre={center}"
        pub = "publishing" if status["publishing"] else "PAUSED"
        self.pub_btn.config(
            text="resume publishing" if not status["publishing"]
            else "pause publishing",
            state="normal" if self._movement_armed else "disabled")
        self.status_var.set(f"{label}  |  {pub}{warning}")

        self.root.after(REFRESH_MS, self._refresh)

    def _update_header(self, status, robots):
        cam = status["camera"]
        cam_ok = cam["connected"]
        self.hdr_camera.config(
            text=f"{'●' if cam_ok else '○'} camera  {cam['fps']:.1f} fps",
            fg="#2e7d32" if cam_ok else "#c62828")

        proc = cam["process"]["state"]
        self.hdr_proc.config(text=f"publisher: {proc}",
                             fg="#2e7d32" if proc == "running" else "#888888")

        cal_ok = status["calibration"]["calibrated"]
        self.hdr_calib.config(
            text=f"{'●' if cal_ok else '○'} {'calibrated' if cal_ok else 'not calibrated'}",
            fg="#2e7d32" if cal_ok else "#c62828")

        pub = status["publishing"]
        self.hdr_pub.config(text="publishing" if pub else "paused",
                            fg="#2e7d32" if pub else "#e08a00")

        control_robots = [r for r in robots if not r.get("display_only")]
        display = sum(1 for r in robots if r.get("display_only"))
        arrived = sum(1 for r in control_robots if r["state"] == "arrived")
        moving = sum(1 for r in control_robots if r["state"] == "move")
        held = sum(1 for r in control_robots if r["state"] == "deferred")
        self.hdr_robots.config(
            text=f"{len(control_robots)} robots · {display} sim · {arrived} arrived · {moving} moving · {held} held",
            fg="#333333")

    def _update_health(self, status):
        for key, lab in self.health_labels.items():
            level, detail = status["health"][key]
            lab.config(text=f"{_HEALTH_LABEL[key]}: {detail}",
                       fg=_HEALTH_FG.get(level, "#000000"))

    # ── arena drawing ───────────────────────────────────────────────────────

    def _draw_arena(self, status, robots, preview_slots=None, preview_assignments=None):
        c = self.canvas
        c.delete("all")
        preview_slots = preview_slots or []
        preview_assignments = preview_assignments or {}
        cw = c.winfo_width()
        ch = c.winfo_height()
        if cw < 10:
            cw = ARENA_W
        if ch < 10:
            ch = ARENA_H

        slots = preview_slots or (self.server.patterns.slots(len(robots)) if robots else [])
        arena = status["calibration"].get("arena_size") or [1.0, 1.0]
        ax = arena[0] if len(arena) >= 1 else 1.0
        ay = arena[1] if len(arena) >= 2 else 1.0

        # World bounds = arena rectangle expanded to include every robot/slot.
        xs = [0.0, ax] + [r["x"] for r in robots] + [s[0] for s in slots]
        ys = [0.0, ay] + [r["y"] for r in robots] + [s[1] for s in slots]
        margin = 0.1
        wx0, wx1 = min(xs) - margin, max(xs) + margin
        wy0, wy1 = min(ys) - margin, max(ys) + margin
        ww = max(wx1 - wx0, 1e-6)
        wh = max(wy1 - wy0, 1e-6)

        pad = 14
        scale = min((cw - 2 * pad) / ww, (ch - 2 * pad) / wh)
        ox = (cw - ww * scale) / 2
        oy = (ch - wh * scale) / 2

        def to_px(x, y):
            return ox + (x - wx0) * scale, ch - oy - (y - wy0) * scale  # flip y up

        # arena rectangle + 0.2 m grid
        gx0, gy0 = to_px(0, 0)
        gx1, gy1 = to_px(ax, ay)
        c.create_rectangle(gx0, gy0, gx1, gy1, outline="#dddddd")
        step = 0.2
        n = 1
        while step * n < ax:
            x, _ = to_px(step * n, 0)
            c.create_line(x, gy0, x, gy1, fill="#f0f0f0")
            n += 1
        n = 1
        while step * n < ay:
            _, y = to_px(0, step * n)
            c.create_line(gx0, y, gx1, y, fill="#f0f0f0")
            n += 1

        # target slots (rings, numbered). While editing controls these are the
        # preview slots; the server starts moving only after GO / move.
        r_slot = max(0.05 * scale, 5)
        for i, (sx, sy) in enumerate(slots):
            px, py = to_px(sx, sy)
            c.create_oval(px - r_slot, py - r_slot, px + r_slot, py + r_slot,
                          outline="#1565c0", dash=(2, 2))
            c.create_text(px, py - r_slot - 6, text=str(i), fill="#1565c0",
                          font=("TkDefaultFont", 8))

        # robots (dot + heading arrow + dashed line to assigned slot)
        for r in robots:
            px, py = to_px(r["x"], r["y"])
            slot_xy = None
            if not r.get("display_only"):
                slot_index = preview_assignments.get(r["id"])
                if slot_index is not None and 0 <= slot_index < len(slots):
                    slot_xy = slots[slot_index]
                elif r["slot_xy"] is not None:
                    slot_xy = r["slot_xy"]
            if slot_xy is not None:
                sx, sy = to_px(*slot_xy)
                c.create_line(px, py, sx, sy, fill="#bbbbbb", dash=(3, 2))
            fill = _STATE_FILL.get(r["state"], "#888888")
            rr = 7
            outside = r["x"] < 0.0 or r["x"] > ax or r["y"] < 0.0 or r["y"] > ay
            c.create_oval(px - rr, py - rr, px + rr, py + rr, fill=fill,
                          outline="#c62828" if outside else "", width=2 if outside else 1)
            hx = px + math.cos(r["theta"]) * 16
            hy = py - math.sin(r["theta"]) * 16
            c.create_line(px, py, hx, hy, fill="black", width=2, arrow="last")
            c.create_text(px + rr + 8, py, text=r.get("display_id", str(r["id"])),
                          font=("TkDefaultFont", 9, "bold"))

        if not robots:
            c.create_text(cw / 2, ch / 2, text="no robots detected", fill="#999999")
        c.create_text(8, ch - 8, anchor="sw", fill="#777777",
                      font=("TkDefaultFont", 8),
                      text="dot = robot   ring = preview target   arrow = heading")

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
    parser.add_argument("--calibration", default="camera/calibration/arena_calibration.json",
                        help="arena calibration file (its arena_size scales the canvas)")
    parser.add_argument("--sim-unity-bounds", nargs=4, type=float,
                        default=DEFAULT_SIM_UNITY_BOUNDS,
                        metavar=("MIN_X", "MAX_X", "MIN_Z", "MAX_Z"),
                        help="legacy Unity world bounds mapped onto the calibrated "
                             "arena when frames lack coordinate_frame=arena_metres")
    parser.add_argument("--pose-source", choices=POSE_SOURCE_TOPICS, default="camera",
                        help="which pose topic to ingest: camera, sim, or both")
    parser.add_argument("--physical-robot-ids", default="1,2",
                        help="comma/space separated robot ids reserved for the real camera "
                             "when pose-source includes both camera and sim; empty disables")
    parser.add_argument("--physical-turn-sign", type=float, choices=(-1.0, 1.0), default=1.0,
                        help="turn multiplier for physical robot ids; use -1 only for firmware "
                             "that turns clockwise on a positive turn command")
    parser.add_argument("--physical-turn-bias", type=float, default=0.05,
                        help="constant turn bias in radians added for physical robot ids "
                             "(positive = steer left/CCW to correct a rightward landing drift)")
    parser.add_argument("--command-interval", type=float, default=4.0,
                        help="minimum seconds between move commands per robot; higher "
                             "waits longer for a fresh camera frame before re-adjusting")
    parser.add_argument("--max-distance", type=float, default=0.0,
                        help="cap each commanded distance in metres; 0 disables")
    parser.add_argument("--turn-deadband", type=float, default=0.18,
                        help="minimum effective turn in radians during the heading phase")
    parser.add_argument("--turn-gain", type=float, default=0.8,
                        help="scale factor applied to each commanded turn; <1 steers less "
                             "aggressively, 1 disables damping")
    parser.add_argument("--heading-tolerance", type=float, default=0.20,
                        help="accepted heading error in radians: above it the robot turns "
                             "in place (no drive), within it it drives straight")
    parser.add_argument("--near-radius", type=float, default=0.15,
                        help="distance in metres under which close-in scaling applies "
                             "(smaller turns, longer delay); 0 disables")
    parser.add_argument("--drive-gain", type=float, default=0.7,
                        help="fraction of the remaining distance driven per step; <1 shrinks "
                             "each move as the robot approaches (less overshoot)")
    parser.add_argument("--first-drive-gain", type=float, default=0.5,
                        help="fraction of the remaining distance for the FIRST drive of a "
                             "journey; tempers the long opening shot against overshoot")
    parser.add_argument("--near-delay-factor", type=float, default=1.5,
                        help="command-interval multiplier reached on the slot; scales from "
                             "1x at near-radius up to this on target")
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
        calibration_path=args.calibration,
        sim_unity_bounds=args.sim_unity_bounds,
        pose_source=args.pose_source,
        physical_robot_ids=args.physical_robot_ids,
        physical_turn_sign=args.physical_turn_sign,
        physical_turn_bias=args.physical_turn_bias,
        command_interval=args.command_interval,
        max_distance=args.max_distance,
        turn_deadband=args.turn_deadband,
        turn_gain=args.turn_gain,
        heading_tolerance=args.heading_tolerance,
        near_radius=args.near_radius,
        drive_gain=args.drive_gain,
        first_drive_gain=args.first_drive_gain,
        near_delay_factor=args.near_delay_factor,
    )
    ServerGui(server).run()


if __name__ == "__main__":
    main()

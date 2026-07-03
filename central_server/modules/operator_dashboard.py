"""Live full-screen operator dashboard (rich).

`run_dashboard(status_fn)` takes over the terminal and re-renders the snapshot
from `status_fn()` about twice a second until the operator presses `q`. It is
meant to be run on a worker thread (the operator console hands it to the event
loop's executor) so it never blocks the server's asyncio loop.
"""

import os
import sys
import time

from rich.console import Console, Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

REFRESH = 0.5          # seconds between re-renders
_POLL = 0.05           # keypress poll interval (keeps 'q' responsive)

_LEVEL_COLOR = {"pass": "green", "warn": "yellow", "fail": "red", "unknown": "dim"}
_STATE_TEXT = {
    "arrived": "[green]✓ arrived[/]",
    "move": "[cyan]→ move[/]",
    "deferred": "[yellow]… held[/]",
    "paused": "[dim]paused[/]",
    "idle": "[dim]idle[/]",
    "display": "[magenta]display[/]",
}


def _fmt(value, spec, dash="-"):
    return format(value, spec) if value is not None else dash


def _header(status):
    cam = status["camera"]
    proc = cam["process"]
    cam_dot = "[green]●[/]" if cam["connected"] else "[red]○[/]"
    proc_bit = proc["state"] + (f"({proc['mode']})" if proc["mode"] else "")
    cal_dot = "[green]●[/]" if status["calibration"]["calibrated"] else "[red]○[/]"
    pub = "[green]publishing[/]" if status["publishing"] else "[yellow]PAUSED[/]"
    p = status["pattern"]

    text = Text.from_markup(
        f"camera {cam_dot} {cam['fps']:.1f} fps  proc:{proc_bit}     "
        f"calib {cal_dot}     {pub}\n"
        f"pattern: [bold]{p['kind']}[/]  param={p['param']}  centre={p['center']}"
    )
    return Panel(text, title="SWARM CONTROL", border_style="cyan")


def _robot_table(status):
    table = Table(expand=True)
    for col in ("id", "pos (x,y)", "θ", "slot", "dist", "eta", "state"):
        table.add_column(col)
    for r in sorted(status["robots"], key=lambda r: (r.get("source", ""), r["id"])):
        table.add_row(
            r.get("display_id", str(r["id"])),
            f"{_fmt(r['x'], '.2f')},{_fmt(r['y'], '.2f')}",
            _fmt(r["theta"], ".2f"),
            "-" if r["slot_index"] is None else str(r["slot_index"]),
            _fmt(r["distance"], ".2f"),
            _fmt(r["eta"], ".1f") + ("s" if r["eta"] is not None else ""),
            Text.from_markup(_STATE_TEXT.get(r["state"], r["state"])),
        )
    if not status["robots"]:
        table.add_row("[dim]no robots detected[/]", "", "", "", "", "", "")
    return Panel(table, title="robots", border_style="blue")


def _health_panel(status):
    lines = []
    for name, (level, detail) in status["health"].items():
        color = _LEVEL_COLOR.get(level, "white")
        lines.append(f"[{color}]{level.upper():<7}[/] {name:<12} {detail}")
    return Panel(Text.from_markup("\n".join(lines)), title="health",
                 border_style="magenta")


def _render(status):
    return Group(_header(status), _robot_table(status), _health_panel(status))


def run_dashboard(status_fn):
    """Render status_fn() full-screen until 'q' is pressed."""
    from rich.live import Live

    console = Console()
    with _KeyPoller() as keys, Live(_render(status_fn()), console=console,
                                    screen=True, refresh_per_second=4) as live:
        while True:
            live.update(_render(status_fn()))
            elapsed = 0.0
            while elapsed < REFRESH:        # poll for 'q' during the refresh window
                if keys.quit_pressed():
                    return
                time.sleep(_POLL)
                elapsed += _POLL


# ── cross-platform non-blocking 'q' detection ───────────────────────────────

class _KeyPoller:
    """Context manager exposing quit_pressed() — True once 'q' is typed."""

    def __init__(self):
        self._is_windows = os.name == "nt"
        self._fd = None
        self._old = None

    def __enter__(self):
        if not self._is_windows:
            try:
                import termios
                import tty
                self._fd = sys.stdin.fileno()
                self._old = termios.tcgetattr(self._fd)
                tty.setcbreak(self._fd)
            except Exception:
                self._fd = None
        return self

    def __exit__(self, *exc):
        if self._fd is not None and self._old is not None:
            import termios
            termios.tcsetattr(self._fd, termios.TCSADRAIN, self._old)

    def quit_pressed(self) -> bool:
        if self._is_windows:
            import msvcrt
            pressed = False
            while msvcrt.kbhit():
                if msvcrt.getwch().lower() == "q":
                    pressed = True
            return pressed
        if self._fd is None:
            return False
        import select
        pressed = False
        while select.select([sys.stdin], [], [], 0)[0]:
            if sys.stdin.read(1).lower() == "q":
                pressed = True
        return pressed

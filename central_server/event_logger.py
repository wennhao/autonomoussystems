import json
import logging
import os
import time
from logging.handlers import RotatingFileHandler


class EventLogger:
    """Structured JSON-lines logger for the System Test Report (STR).

    One JSON object per line. `log_cycle` writes one entry per planning cycle;
    `log_error` writes a standalone error entry. Backed by a rotating file so a
    long run cannot fill the disk.
    """

    def __init__(self, path="logs/central_server.jsonl",
                 max_bytes=5_000_000, backups=3):
        directory = os.path.dirname(path)
        if directory:
            os.makedirs(directory, exist_ok=True)

        self._log = logging.getLogger("central_server.events")
        self._log.setLevel(logging.INFO)
        self._log.propagate = False
        # Avoid stacking handlers if constructed twice in one process.
        if not self._log.handlers:
            handler = RotatingFileHandler(path, maxBytes=max_bytes,
                                          backupCount=backups)
            handler.setFormatter(logging.Formatter("%(message)s"))
            self._log.addHandler(handler)
        self._handlers = list(self._log.handlers)

    def log_cycle(self, *, now, reasons, robots, assignments,
                  commanded, deferred, errors=None):
        entry = {
            "timestamp": now,
            "triggers": reasons,
            "robots": {
                robot.robot_id: {
                    "x": robot.pose.x,
                    "y": robot.pose.y,
                    "theta": robot.pose.theta,
                    "lost": robot.lost,
                }
                for robot in robots
            },
            "assignments": assignments,
            "commanded": commanded,   # robot_ids issued a move this cycle
            "deferred": deferred,     # robot_ids held back by the collision arbiter
            "errors": errors or [],
        }
        self._log.info(json.dumps(entry))

    def log_error(self, message):
        self._log.info(json.dumps({"timestamp": time.time(), "error": message}))

    def close(self):
        for handler in self._handlers:
            handler.close()
            self._log.removeHandler(handler)

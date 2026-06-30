"""Read-only arena-calibration status for the operator console.

The calibration file is produced by `camera/arena_calibration.py` and consumed by
the camera publisher (a separate process). The server only needs to *report*
whether a valid calibration exists, so this reads the JSON directly and never
imports numpy/cv2 — keeping the server process light.

Calibration schema (see `camera/arena_calibration.py:save_calibration`):
    {"H": [[..],[..],[..]], "corner_ids": [...], "arena_size": [x, y],
     "created_at": "ISO-8601"}
"""

import json
import os


def describe(path: str) -> dict:
    """Summarise the calibration file at `path` without raising.

    Returns a dict with `calibrated` (bool) plus, when present, `created_at`,
    `corner_ids`, and `arena_size`. On any problem `calibrated` is False and
    `error` explains why.
    """
    result = {
        "calibrated": False,
        "path": path,
        "created_at": None,
        "corner_ids": None,
        "arena_size": None,
        "error": None,
    }

    if not os.path.exists(path):
        result["error"] = "file not found"
        return result

    try:
        with open(path) as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError) as error:
        result["error"] = f"unreadable: {error}"
        return result

    if not isinstance(data, dict) or "H" not in data:
        result["error"] = "missing homography ('H')"
        return result

    result["calibrated"] = True
    result["created_at"] = data.get("created_at")
    result["corner_ids"] = data.get("corner_ids")
    result["arena_size"] = data.get("arena_size")
    return result

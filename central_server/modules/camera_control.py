"""Launch and manage the camera publisher as a subprocess.

The camera is a separate process that detects markers (or just streams, in demo
mode) and publishes frames to the broker. The operator console uses this manager
to start/stop it without leaving the console. No cv2/numpy import here — it only
shells out to the existing publisher scripts in `camera/`.

    camera_aruco.py  → real ArUco pose detection (needs calibration)
    demo_publish.py  → streams frames with empty robots (no calibration)
"""

import os
import subprocess
import sys

MODES = ("aruco", "demo")

_HERE = os.path.dirname(os.path.abspath(__file__))
_CENTRAL_SERVER_DIR = os.path.dirname(_HERE)
CAMERA_DIR = os.path.join(_CENTRAL_SERVER_DIR, "camera")
LOG_DIR = os.path.join(_CENTRAL_SERVER_DIR, "logs")

_SCRIPT = {"aruco": "camera_aruco.py", "demo": os.path.join("tests", "demo_publish.py")}


class CameraProcess:
    """Owns at most one running camera publisher subprocess."""

    def __init__(self):
        self._proc = None
        self._mode = None
        self._source = None
        self._log_path = os.path.join(LOG_DIR, "camera.log")

    def start(self, source: str, mode: str, broker: str, port: int,
              calibration_path: str) -> int:
        """Spawn the publisher. Returns the child PID.

        Raises ValueError for an unknown mode and RuntimeError if a camera is
        already running. The child's stdout/stderr go to logs/camera.log.
        """
        if mode not in MODES:
            raise ValueError(f"unknown camera mode {mode!r}; choose from {MODES}")
        if self.is_running():
            raise RuntimeError(f"camera already running (pid {self._proc.pid}); stop it first")

        script = _SCRIPT[mode]
        args = [sys.executable, script, "--source", str(source),
                "--broker", str(broker), "--port", str(port)]
        if mode == "aruco":
            args += ["--calibration", calibration_path]

        os.makedirs(LOG_DIR, exist_ok=True)
        log = open(self._log_path, "ab", buffering=0)
        self._proc = subprocess.Popen(
            args, cwd=CAMERA_DIR, stdout=log, stderr=subprocess.STDOUT,
        )
        self._mode = mode
        self._source = str(source)
        return self._proc.pid

    def stop(self, timeout: float = 5.0) -> bool:
        """Terminate the publisher if running. Returns True if one was stopped."""
        if self._proc is None:
            return False
        if self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                self._proc.kill()
                self._proc.wait(timeout=timeout)
        self._proc = None
        self._mode = None
        self._source = None
        return True

    def is_running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def status(self) -> dict:
        """Snapshot of the subprocess state for the dashboard / `camera` command."""
        if self._proc is None:
            return {"state": "none", "pid": None, "mode": None,
                    "source": None, "returncode": None, "log_path": self._log_path}
        returncode = self._proc.poll()
        return {
            "state": "running" if returncode is None else "exited",
            "pid": self._proc.pid,
            "mode": self._mode,
            "source": self._source,
            "returncode": returncode,
            "log_path": self._log_path,
        }

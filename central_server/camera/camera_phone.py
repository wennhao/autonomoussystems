"""
Phone-as-camera MQTT publisher.

Hosts a tiny web page the phone browser opens — no app install needed.
The phone's rear camera streams JPEG frames over WebSocket to this script,
which runs ArUco detection and publishes robot poses to swarm/camera/frames.

Usage:
    python3 camera_phone.py --broker localhost

Then open the printed URL on your phone's browser and grant camera permission.
"""

import argparse
import asyncio
import json
import math
import os
import socket
import ssl
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import cv2
import numpy as np
import paho.mqtt.client as mqtt
import websockets

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "calibration"))

from arena_calibration import _detect_markers, _init_aruco_detector, load_calibration
from camera_aruco import compute_arena_pose, compute_confidence


CAMERA_TOPIC = "swarm/camera/frames"
DEFAULT_BROKER = "localhost"
DEFAULT_PORT = 1883
DEFAULT_HTTP_PORT = 8080
DEFAULT_WS_PORT = 8765
DEFAULT_FPS = 15.0
DEFAULT_MARKER_SIZE = 0.05
DEFAULT_DICT = "DICT_4X4_250"
DEFAULT_CALIBRATION = "calibration/arena_calibration.json"
DEFAULT_REF_ID_THRESHOLD = 100

# Embedded HTML served to the phone browser
_HTML_TEMPLATE = """\
<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>TINAS Camera</title>
  <style>
    body {{ margin: 0; background: #111; color: #eee; font-family: sans-serif;
            display: flex; flex-direction: column; align-items: center; }}
    h2  {{ margin: 12px 0 4px; font-size: 1.1em; }}
    #status {{ font-size: 0.85em; color: #aaa; margin-bottom: 8px; }}
    #status.ok  {{ color: #4c4; }}
    #status.err {{ color: #f44; }}
    video {{ width: 100%; max-width: 480px; border-radius: 8px; }}
    canvas {{ display: none; }}
  </style>
</head>
<body>
  <h2>TINAS Phone Camera</h2>
  <div id="status">connecting…</div>
  <video id="vid" autoplay playsinline muted></video>
  <canvas id="cvs"></canvas>
  <script>
    const WS_URL  = (location.protocol === "https:" ? "wss://" : "ws://") + location.hostname + ":{ws_port}";
    const FPS     = {fps};
    const QUALITY = 0.75;

    const vid    = document.getElementById("vid");
    const cvs    = document.getElementById("cvs");
    const ctx    = cvs.getContext("2d");
    const status = document.getElementById("status");

    let ws = null;
    let frameTimer = null;

    function setStatus(msg, cls) {{
      status.textContent = msg;
      status.className = cls || "";
    }}

    async function startCamera() {{
      try {{
        const stream = await navigator.mediaDevices.getUserMedia({{
          video: {{ facingMode: "environment", width: {{ ideal: 1280 }}, height: {{ ideal: 720 }} }}
        }});
        vid.srcObject = stream;
        vid.onloadedmetadata = () => {{
          cvs.width  = vid.videoWidth;
          cvs.height = vid.videoHeight;
        }};
      }} catch (e) {{
        setStatus("Camera error: " + e.message, "err");
      }}
    }}

    function sendFrame() {{
      if (!ws || ws.readyState !== WebSocket.OPEN) return;
      if (vid.readyState < 2) return;
      ctx.drawImage(vid, 0, 0, cvs.width, cvs.height);
      cvs.toBlob(blob => {{ if (blob) ws.send(blob); }}, "image/jpeg", QUALITY);
    }}

    function connect() {{
      setStatus("connecting…");
      ws = new WebSocket(WS_URL);
      ws.binaryType = "arraybuffer";

      ws.onopen  = () => {{
        setStatus("streaming", "ok");
        frameTimer = setInterval(sendFrame, 1000 / FPS);
      }};
      ws.onclose = () => {{
        setStatus("disconnected — retrying…", "err");
        clearInterval(frameTimer);
        setTimeout(connect, 2000);
      }};
      ws.onerror = () => ws.close();
    }}

    startCamera();
    connect();
  </script>
</body>
</html>
"""


def _get_lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()


def _make_html(ws_port: int, fps: float) -> bytes:
    return _HTML_TEMPLATE.format(ws_port=ws_port, fps=fps).encode()


class PhoneCameraPublisher:
    def __init__(
        self,
        broker: str,
        port: int,
        http_port: int,
        ws_port: int,
        fps: float,
        marker_size: float,
        calibration_path: str,
        dict_name: str,
        ref_id_threshold: int,
        skip_calibration: bool = False,
        ssl_cert: str = None,
        ssl_key: str = None,
    ):
        self.skip_calibration = skip_calibration
        self.ssl_ctx = self._make_ssl_ctx(ssl_cert, ssl_key)
        if skip_calibration:
            self.H = None
            print("WARNING: running without calibration — robot poses will be raw pixel coords.")
        else:
            try:
                calibration = load_calibration(calibration_path)
            except FileNotFoundError:
                print(
                    f"Calibration file '{calibration_path}' not found.\n"
                    "Run arena_calibration.py first:\n"
                    "  python3 arena_calibration.py --source 0 --corners '0,0 1,0 1,0.8 0,0.8'\n"
                    "Or use --skip-calibration to test streaming without ArUco detection."
                )
                raise SystemExit(1)
            self.H = calibration["H"]
        self.marker_size = marker_size
        self.ref_id_threshold = ref_id_threshold
        self.fps = fps
        self.http_port = http_port
        self.ws_port = ws_port
        self.frame_id = 0
        self._html = _make_html(ws_port, fps)

        dict_id = getattr(cv2.aruco, dict_name, None)
        if dict_id is None:
            print(f"Error: unknown ArUco dictionary '{dict_name}'")
            raise SystemExit(1)
        self.detector = _init_aruco_detector(dict_id)

        self.mqtt_client = self._connect_mqtt(broker, port)

    @staticmethod
    def _make_ssl_ctx(cert: str, key: str):
        if not cert or not key:
            return None
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cert, key)
        return ctx

    def _connect_mqtt(self, broker: str, port: int):
        if hasattr(mqtt, "CallbackAPIVersion"):
            client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        else:
            client = mqtt.Client()
        try:
            client.connect(broker, port)
        except ConnectionRefusedError:
            print(f"Error: cannot connect to MQTT broker at {broker}:{port}")
            raise SystemExit(1)
        client.loop_start()
        return client

    def _start_http_server(self):
        html = self._html

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html)))
                self.end_headers()
                self.wfile.write(html)

            def log_message(self, *_):
                pass  # suppress access logs

        server = HTTPServer(("0.0.0.0", self.http_port), Handler)
        if self.ssl_ctx:
            server.socket = self.ssl_ctx.wrap_socket(server.socket, server_side=True)
        Thread(target=server.serve_forever, daemon=True).start()

    def _draw_preview(self, frame: np.ndarray, corners: list, ids: list, poses: list) -> None:
        vis = frame.copy()
        for c, i in zip(corners, ids):
            pts = c[0].astype(int)
            color = (0, 255, 0) if i < self.ref_id_threshold else (0, 220, 255)
            cv2.polylines(vis, [pts], isClosed=True, color=color, thickness=2)
            label_pos = (int(pts[:, 0].mean()), int(pts[:, 1].mean()))
            cv2.putText(vis, str(i), label_pos, cv2.FONT_HERSHEY_SIMPLEX,
                        0.7, color, 2, cv2.LINE_AA)

        label = f"Frame {self.frame_id}  |  robots: {len(poses)}"
        cv2.putText(vis, label, (10, 28), cv2.FONT_HERSHEY_SIMPLEX,
                    0.7, (255, 255, 255), 2, cv2.LINE_AA)
        cv2.imshow("TINAS Camera", vis)
        cv2.waitKey(1)

    def _process_frame(self, data: bytes) -> None:
        arr = np.frombuffer(data, dtype=np.uint8)
        frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if frame is None:
            return

        if self.skip_calibration:
            self._publish([])
            cv2.imshow("TINAS Camera", frame)
            cv2.waitKey(1)
            return

        corners, ids = _detect_markers(frame, self.detector)
        if not ids:
            self._draw_preview(frame, [], [], [])
            self._publish([])
            return

        ref_corners, ref_ids, robot_corners, robot_ids = [], [], [], []
        for c, i in zip(corners, ids):
            if i >= self.ref_id_threshold:
                ref_corners.append(c)
                ref_ids.append(i)
            else:
                robot_corners.append(c)
                robot_ids.append(i)

        seen_ids: set = set()
        poses = []
        for corners_entry, robot_id in zip(robot_corners, robot_ids):
            if robot_id in seen_ids:
                continue
            seen_ids.add(robot_id)
            corners_2d = corners_entry[0]
            try:
                x, y, theta = compute_arena_pose(corners_2d, self.H)
                confidence = compute_confidence(corners_2d, self.marker_size, self.H)
            except ValueError:
                continue
            poses.append({
                "robot_id": int(robot_id),
                "x": round(x, 4),
                "y": round(y, 4),
                "theta": round(theta, 4),
                "confidence": round(confidence, 4),
            })

        self._draw_preview(frame, corners, ids, poses)
        self._publish(poses)

    def _publish(self, poses: list) -> None:
        self.frame_id += 1
        payload = {
            "timestamp": time.time(),
            "frame_id": self.frame_id,
            "robots": poses,
        }
        self.mqtt_client.publish(CAMERA_TOPIC, json.dumps(payload))
        robot_ids = [p["robot_id"] for p in poses]
        print(f"Frame {self.frame_id}: robots {robot_ids}")

    async def _ws_handler(self, websocket):
        addr = websocket.remote_address
        print(f"Phone connected from {addr}")
        try:
            async for message in websocket:
                if isinstance(message, bytes):
                    self._process_frame(message)
        except websockets.exceptions.ConnectionClosed:
            pass
        finally:
            print(f"Phone disconnected from {addr}")

    def run(self):
        self._start_http_server()
        lan_ip = _get_lan_ip()
        scheme = "https" if self.ssl_ctx else "http"
        print("Phone camera server started.")
        print(f"  Open this URL on your phone:  {scheme}://{lan_ip}:{self.http_port}")
        if self.ssl_ctx:
            print("  (self-signed cert: tap 'Advanced' → 'Proceed' in the browser)")
        print(f"  Publishing to MQTT topic:     {CAMERA_TOPIC}")
        print("Press Ctrl-C to stop.")

        async def _serve():
            async with websockets.serve(self._ws_handler, "0.0.0.0", self.ws_port,
                                        ssl=self.ssl_ctx):
                await asyncio.Future()

        try:
            asyncio.run(_serve())
        except KeyboardInterrupt:
            print("\nStopped by user.")
        finally:
            cv2.destroyAllWindows()
            self.mqtt_client.loop_stop()
            self.mqtt_client.disconnect()


def main():
    parser = argparse.ArgumentParser(
        description="Phone-as-camera ArUco publisher — streams from phone browser to MQTT."
    )
    parser.add_argument("--broker", default=DEFAULT_BROKER)
    parser.add_argument("--port", default=DEFAULT_PORT, type=int)
    parser.add_argument("--http-port", default=DEFAULT_HTTP_PORT, type=int,
                        help="Port for the page served to the phone browser")
    parser.add_argument("--ws-port", default=DEFAULT_WS_PORT, type=int,
                        help="WebSocket port for frame streaming")
    parser.add_argument("--fps", default=DEFAULT_FPS, type=float,
                        help="Target frame rate requested from the phone")
    parser.add_argument("--marker-size", default=DEFAULT_MARKER_SIZE, type=float,
                        help="Physical side length of robot markers in metres")
    parser.add_argument("--calibration", default=DEFAULT_CALIBRATION)
    parser.add_argument("--dict", default=DEFAULT_DICT)
    parser.add_argument("--ref-id-threshold", default=DEFAULT_REF_ID_THRESHOLD, type=int)
    parser.add_argument("--skip-calibration", action="store_true",
                        help="Skip ArUco detection — useful for testing the streaming pipeline")
    parser.add_argument("--cert", default=None, help="Path to SSL certificate (.pem)")
    parser.add_argument("--key", default=None, help="Path to SSL private key (.pem)")
    args = parser.parse_args()

    publisher = PhoneCameraPublisher(
        broker=args.broker,
        port=args.port,
        http_port=args.http_port,
        ws_port=args.ws_port,
        fps=args.fps,
        marker_size=args.marker_size,
        calibration_path=args.calibration,
        dict_name=args.dict,
        ref_id_threshold=args.ref_id_threshold,
        skip_calibration=args.skip_calibration,
        ssl_cert=args.cert,
        ssl_key=args.key,
    )
    publisher.run()


if __name__ == "__main__":
    main()

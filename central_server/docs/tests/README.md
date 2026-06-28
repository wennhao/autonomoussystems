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
   markers, a chosen formation, optimal assignment, and live loss/re-pattern
   behaviour, end to end.

All three share one broker (`mosquitto -c mosquitto.conf` from the repo root) and
the same Python venv (`source .venv/bin/activate`, deps from
`central_server/requirements.txt`). Server commands run from `central_server/`;
camera tools (`demo_publish.py`, `arena_calibration.py`, `camera_aruco.py`,
`check_stream.py`) run from `central_server/camera/`.

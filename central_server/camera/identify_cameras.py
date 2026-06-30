"""Show a live preview window for each available camera so you can identify which is DroidCam.
Press Q to close all windows and quit.
"""
import cv2

caps = {}
for i in range(5):
    cap = cv2.VideoCapture(i)
    if cap.isOpened():
        caps[i] = cap
        print(f"Camera {i}: opened")
    else:
        cap.release()

if not caps:
    print("No cameras found.")
    raise SystemExit(1)

print("Press Q to quit.")
while True:
    for i, cap in caps.items():
        ret, frame = cap.read()
        if ret:
            cv2.imshow(f"Camera {i}", frame)

    if cv2.waitKey(1) & 0xFF == ord('q'):
        break

for cap in caps.values():
    cap.release()
cv2.destroyAllWindows()

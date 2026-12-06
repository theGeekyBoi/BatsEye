"""Find the webcams: which indices open, with which backend, at what real fps.

    python tools/list_cameras.py

Saves one preview image per camera to data/camera_probe/ so you can tell which
index is the left camera (as seen from behind the cameras, looking out).
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from batseye.capture.camera import backend_candidates, device_names, fourcc_str, is_virtual  # noqa: E402
from batseye.config import CameraConfig  # noqa: E402

OUT = ROOT / "data" / "camera_probe"


def probe(index: int, name: str, api: int, w=1280, h=720) -> dict | None:
    cap = cv2.VideoCapture(index, api)
    if not cap.isOpened():
        return None
    cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, w)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, h)
    cap.set(cv2.CAP_PROP_FPS, 30)
    ok, frame = cap.read()
    if not ok:
        cap.release()
        return None
    t0, n = time.perf_counter(), 0
    while time.perf_counter() - t0 < 2.0:
        ok, frame = cap.read()
        n += ok
    fps = n / (time.perf_counter() - t0)
    info = {
        "index": index, "backend": name,
        "size": f"{int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))}x{int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))}",
        "fourcc": fourcc_str(cap.get(cv2.CAP_PROP_FOURCC)), "fps": fps,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    cv2.putText(frame, f"index {index}", (20, 50), cv2.FONT_HERSHEY_SIMPLEX, 1.5, (0, 255, 0), 3)
    cv2.imwrite(str(OUT / f"camera_{index}_{name}.jpg"), frame)
    cap.release()
    return info


def main():
    names = device_names()
    print(f"OpenCV {cv2.__version__}")
    if names:
        print("Cameras Windows reports (DirectShow order):")
        for i, n in enumerate(names):
            print(f"  {i}: {n}{'   <- virtual camera, skipped' if is_virtual(n) else ''}")
    print("\nTesting each camera (about 2 s each)...\n")
    found = []
    for name, api in backend_candidates(CameraConfig().backend):
        for i in range(len(names) if names else 6):
            label = names[i] if i < len(names) else ""
            if is_virtual(label):
                continue
            r = probe(i, name, api)
            if r:
                found.append(r)
                print(f"  camera {r['index']}  {label[:28]:28s} {r['size']:>10s}  {r['fourcc']:4s}  {r['fps']:5.1f} fps")
            elif label:
                print(f"  camera {i}  {label[:28]:28s} did not open (in use by another app?)")
    if not found:
        print("No cameras opened. Check the USB connections and that no other app is using the webcams.")
        return 1
    idx = sorted({f["index"] for f in found})
    print(f"\nPreviews saved in {OUT}")
    if len(idx) >= 2:
        print(f"Set left/right in the dashboard (Settings, Cameras). Likely pair: {idx[0]} and {idx[1]}"
              " (laptops often have a built-in webcam at index 0).")
    slow = [f for f in found if f["fps"] < 20]
    if slow:
        print("Some cameras are under 20 fps: try separate USB ports/controllers or 640x480.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

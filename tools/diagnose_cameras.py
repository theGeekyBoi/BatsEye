"""Camera diagnosis: writes data/logs/camera_diagnosis.txt.

    python tools/diagnose_cameras.py          (or double-click diagnose_cameras.bat)

Close BatsEye and any other app using the webcams first. Tests each camera on
its own, then the configured pair at the same time in several ways, so the
report shows exactly which step fails.
"""
from __future__ import annotations

import os
import platform
import sys
import threading
import time
import traceback
from pathlib import Path

os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")
import cv2  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from batseye.capture.camera import backend_candidates, device_names, fourcc_str, is_virtual, resolve_pair  # noqa: E402,E501
from batseye.config import ConfigStore  # noqa: E402

OUT = ROOT / "data" / "logs" / "camera_diagnosis.txt"
lines: list[str] = []


def say(msg=""):
    print(msg)
    lines.append(msg)


def open_cam(i, api, w, h, fourcc="MJPG", at_open=True):
    t0 = time.perf_counter()
    fcc = cv2.VideoWriter_fourcc(*fourcc)
    if at_open:
        cap = cv2.VideoCapture(i, api, [cv2.CAP_PROP_FOURCC, fcc, cv2.CAP_PROP_FRAME_WIDTH, w,
                                        cv2.CAP_PROP_FRAME_HEIGHT, h])
    else:
        cap = cv2.VideoCapture(i, api)
        if cap.isOpened():
            cap.set(cv2.CAP_PROP_FOURCC, fcc)
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, w)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, h)
    return cap, time.perf_counter() - t0


def describe(cap):
    if not cap.isOpened():
        return "did not open"
    return (f"{int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))}x{int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))} "
            f"{fourcc_str(cap.get(cv2.CAP_PROP_FOURCC))}")


def read_for(caps, seconds=2.0):
    n = [0] * len(caps)
    dark = [None] * len(caps)
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < seconds:
        for k, c in enumerate(caps):
            if c.isOpened():
                ok, f = c.read()
                if ok:
                    n[k] += 1
                    dark[k] = float(f[::16, ::16].mean())
    el = time.perf_counter() - t0
    return [(x / el, d) for x, d in zip(n, dark)]


def fmt(r):
    fps, mean = r
    return f"{fps:5.1f} fps, brightness {mean:.0f}" if mean is not None else "NO FRAMES"


def main():
    cfg = ConfigStore().cfg.camera
    name, api = backend_candidates(cfg.backend)[0]
    say(f"BatsEye camera diagnosis  {time.strftime('%Y-%m-%d %H:%M:%S')}")
    say(f"Python {sys.version.split()[0]}, OpenCV {cv2.__version__}, {platform.platform()}")
    say(f"Config: left={cfg.left_index} right={cfg.right_index} {cfg.width}x{cfg.height} {cfg.fourcc} "
        f"backend={cfg.backend} (testing with {name})")
    names = device_names()
    say("\nDevices (DirectShow order):")
    for i, n in enumerate(names):
        say(f"  {i}: {n}{'  [virtual, skipped]' if is_virtual(n) else ''}")
    if not names:
        say("  (names unavailable)")

    L, R, how = resolve_pair(cfg, names)
    say(f"\nPair under test: left {L}, right {R} ({how})")
    W, H = cfg.width, cfg.height

    say("\n[1] Each camera alone, MJPG set at open:")
    for i in range(len(names) if names else 4):
        if names and is_virtual(names[i]):
            continue
        cap, dt = open_cam(i, api, W, H)
        r = read_for([cap], 1.5)[0]
        say(f"  camera {i}: {describe(cap)}  open {dt:.2f}s  {fmt(r)}")
        cap.release()
        time.sleep(0.3)

    for (w, h) in ((W, H), (640, 480)):
        for at_open in (True, False):
            how = "format set at open" if at_open else "format set after open (old BatsEye)"
            say(f"\n[2] Pair {L}+{R} together at {w}x{h}, {how}:")
            cl, dl = open_cam(L, api, w, h, at_open=at_open)
            cr, dr = open_cam(R, api, w, h, at_open=at_open)
            rl, rr = read_for([cl, cr])
            say(f"  left  {L}: {describe(cl)}  open {dl:.2f}s  {fmt(rl)}")
            say(f"  right {R}: {describe(cr)}  open {dr:.2f}s  {fmt(rr)}")
            cl.release()
            cr.release()
            time.sleep(0.5)

    say(f"\n[3] Pair {L}+{R} at {W}x{H}, each opened and read on its own thread (how BatsEye runs):")
    res = {}

    def worker(i):
        try:
            cap, dt = open_cam(i, api, W, H)
            res[i] = (describe(cap), dt, read_for([cap], 2.0)[0])
            cap.release()
        except Exception:
            res[i] = (traceback.format_exc(), 0, (0, None))

    ts = [threading.Thread(target=worker, args=(i,)) for i in (L, R)]
    for t in ts:
        t.start()
        time.sleep(0.6)
    for t in ts:
        t.join()
    for i in (L, R):
        d, dt, r = res.get(i, ("no result", 0, (0, None)))
        say(f"  camera {i}: {d}  open {dt:.2f}s  {fmt(r)}")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    say(f"\nSaved {OUT}")


if __name__ == "__main__":
    main()

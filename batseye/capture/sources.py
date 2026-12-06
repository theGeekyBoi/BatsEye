"""Frame sources: live webcams, recorded sessions, and a synthetic scene.

Everything downstream of a source is identical, so tuning and evaluation can
run on recordings and on ground-truth synthetic data, not only live.
"""
from __future__ import annotations

import json
import queue
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import cv2
import numpy as np

from ..calib.model import StereoCalibration
from ..config import CameraConfig
import logging

from .camera import CameraThread, device_names, resolve_pair, size_ladder

log = logging.getLogger("batseye.source")


@dataclass
class StereoPair:
    left: np.ndarray
    right: np.ndarray
    t_left: float
    t_right: float
    index: int
    gt_depth: Optional[np.ndarray] = None  # metres, left view (synthetic only)

    @property
    def skew_ms(self) -> float:
        return abs(self.t_left - self.t_right) * 1000.0

    @property
    def size(self) -> tuple[int, int]:
        return self.left.shape[1], self.left.shape[0]


class StereoSource:
    kind = "base"
    calibration: Optional[StereoCalibration] = None  # set by sources that bring their own

    def start(self) -> None: ...
    def stop(self) -> None: ...

    def read(self, timeout: float = 1.0) -> Optional[StereoPair]:
        raise NotImplementedError

    def info(self) -> dict:
        return {"kind": self.kind}


# ---------------------------------------------------------------------- live
class LiveStereoSource(StereoSource):
    kind = "live"

    def __init__(self, cfg: CameraConfig):
        self.cfg = cfg
        names = device_names()
        li, ri, how = resolve_pair(cfg, names)
        self.names, self.resolved_by = names, how

        def nm(i):
            return names[i] if 0 <= i < len(names) else ""

        log.info("cameras: left %d (%s), right %d (%s), chosen %s", li, nm(li), ri, nm(ri), how)
        self.left = CameraThread(li, cfg, "left", nm(li))
        self.right = CameraThread(ri, cfg, "right", nm(ri))
        self._last = (0, 0)
        self._index = 0
        self.swap = cfg.swap_lr
        self.note = ""
        self.ladder = size_ladder(cfg.width, cfg.height)
        self._running = False

    def start(self):
        self._running = True
        self.left.start()
        self.right.start()
        threading.Thread(target=self._supervise, daemon=True, name="cam-supervisor").start()

    def _smaller(self, size):
        for s in self.ladder:
            if s[0] * s[1] < size[0] * size[1]:
                return s
        return None

    def _supervise(self):
        """Keep both cameras at the same size, and step both down when they
        don't fit on the USB bus together (one opens, the other keeps failing)."""
        L, R = self.left, self.right
        while self._running:
            time.sleep(1.0)
            if L.size and R.size:
                if L.size != R.size:  # e.g. one camera can't do the requested size
                    small = min(L.size, R.size, key=lambda s: s[0] * s[1])
                    big = L if L.size != small else R
                    log.info("matching sizes: camera %d -> %dx%d", big.index, *small)
                    big.request_size(small)
                continue
            ok_cam = L if L.size else R if R.size else None
            bad = R if ok_cam is L else L if ok_cam is R else None
            if ok_cam is not None and bad is not None and bad.fail_count >= 2:
                nxt = self._smaller(ok_cam.size)
                if nxt:
                    self.note = (f"Lowered both cameras to {nxt[0]}x{nxt[1]}: two webcams at "
                                 f"{ok_cam.size[0]}x{ok_cam.size[1]} don't fit on one USB controller.")
                    log.warning(self.note)
                    ok_cam.request_size(nxt)
                    bad.target, bad.fail_count = nxt, 0
            elif ok_cam is None and L.fail_count >= 2 and R.fail_count >= 2:
                nxt = self._smaller(L.target)
                if nxt:
                    log.warning("neither camera opened at %dx%d; trying %dx%d", *L.target, *nxt)
                    for c in (L, R):
                        c.target, c.fail_count = nxt, 0

    def stop(self):
        self._running = False
        self.left.stop()
        self.right.stop()
        self.left.join(timeout=2)
        self.right.join(timeout=2)

    def read(self, timeout: float = 1.0) -> Optional[StereoPair]:
        """Pair the newest frames whose timestamps are within max_skew_ms."""
        deadline = time.perf_counter() + timeout
        max_skew = self.cfg.max_skew_ms / 1000.0
        L, R = self.left, self.right
        attempts = 0
        while time.perf_counter() < deadline:
            remaining = deadline - time.perf_counter()
            if not L.wait_newer(self._last[0], remaining) or not R.wait_newer(self._last[1], remaining):
                return None
            fl, tl, sl = L.latest()
            fr, tr, sr = R.latest()
            if fl is None or fr is None:
                continue
            if abs(tl - tr) > max_skew and attempts < 3:
                attempts += 1
                older = L if tl < tr else R
                older.wait_newer(sl if older is L else sr, min(0.05, max(0.0, deadline - time.perf_counter())))
                continue
            self._last = (sl, sr)
            self._index += 1
            if self.swap:
                fl, fr, tl, tr = fr, fl, tr, tl
            return StereoPair(fl, fr, tl, tr, self._index)
        return None

    def info(self) -> dict:
        cams = [self.left.info(), self.right.info()]
        if self.swap:
            cams = cams[::-1]
        status = "ok" if all(c["opened"] and not c.get("black") for c in cams) else "error"
        errors = [c["error"] for c in cams if c.get("error")]
        errors += [f"Camera {c['index']} shows only a black image" for c in cams if c["opened"] and c.get("black")]
        return {"kind": self.kind, "status": status, "cameras": cams, "swap": self.swap,
                "error": "; ".join(errors), "note": self.note}


# -------------------------------------------------------------------- replay
class ReplaySource(StereoSource):
    """Plays a recording made by :class:`Recorder` at its original rate, looping."""

    kind = "replay"

    def __init__(self, path: Path | str, realtime: bool = True, loop: bool = True):
        self.path = Path(path)
        meta = json.loads((self.path / "meta.json").read_text())
        self.meta = meta
        self.fps = float(meta.get("fps_actual") or meta.get("fps", 30))
        self.realtime = realtime
        self.loop = loop
        calib_file = self.path / "calibration.yaml"
        self.calibration = StereoCalibration.load(calib_file) if calib_file.exists() else None
        self._open()
        self._next_t = 0.0
        self._index = 0
        self.frame_count = int(meta.get("frames", 0))

    def _open(self):
        self.cl = cv2.VideoCapture(str(self.path / "left.avi"))
        self.cr = cv2.VideoCapture(str(self.path / "right.avi"))
        if not (self.cl.isOpened() and self.cr.isOpened()):
            raise FileNotFoundError(f"cannot open recording in {self.path}")

    def read(self, timeout: float = 1.0) -> Optional[StereoPair]:
        if self.realtime:
            now = time.perf_counter()
            if self._next_t > now:
                time.sleep(self._next_t - now)
            self._next_t = max(self._next_t, time.perf_counter()) + 1.0 / self.fps
        okl, fl = self.cl.read()
        okr, fr = self.cr.read()
        if not (okl and okr):
            if not self.loop:
                return None
            self.cl.release()
            self.cr.release()
            self._open()
            okl, fl = self.cl.read()
            okr, fr = self.cr.read()
            if not (okl and okr):
                return None
        t = time.perf_counter()
        self._index += 1
        return StereoPair(fl, fr, t, t, self._index)

    def stop(self):
        self.cl.release()
        self.cr.release()

    def info(self) -> dict:
        return {"kind": self.kind, "status": "ok", "path": str(self.path), "name": self.path.name,
                "fps": self.fps, "frames": self.frame_count, "error": ""}


# ----------------------------------------------------------------- recorder
class Recorder:
    """Writes raw (unrectified) pairs to MJPG AVIs on a background thread."""

    def __init__(self, out_dir: Path, size: tuple[int, int], fps: float,
                 calibration: Optional[StereoCalibration], source_info: dict):
        self.dir = out_dir
        self.dir.mkdir(parents=True, exist_ok=True)
        fourcc = cv2.VideoWriter_fourcc(*"MJPG")
        self.wl = cv2.VideoWriter(str(self.dir / "left.avi"), fourcc, fps, size)
        self.wr = cv2.VideoWriter(str(self.dir / "right.avi"), fourcc, fps, size)
        for w in (self.wl, self.wr):
            try:
                w.set(cv2.VIDEOWRITER_PROP_QUALITY, 95)
            except cv2.error:
                pass
        if calibration is not None:
            calibration.save(self.dir / "calibration.yaml")
        self.meta = {"fps": fps, "size": list(size), "source": source_info,
                     "started": time.strftime("%Y-%m-%dT%H:%M:%S"), "frames": 0, "dropped": 0}
        self.q: queue.Queue = queue.Queue(maxsize=60)
        self.times: list[float] = []
        self.t = threading.Thread(target=self._run, daemon=True)
        self.t.start()

    def add(self, pair: StereoPair):
        try:
            self.q.put_nowait((pair.left, pair.right, time.perf_counter()))
        except queue.Full:
            self.meta["dropped"] += 1

    def _run(self):
        while True:
            item = self.q.get()
            if item is None:
                break
            left, right, t = item
            self.wl.write(left)
            self.wr.write(right)
            self.times.append(t)
            self.meta["frames"] += 1

    def close(self) -> dict:
        self.q.put(None)
        self.t.join(timeout=10)
        self.wl.release()
        self.wr.release()
        # Frames arrive at the processing rate, not the camera rate: keep the real
        # timing so replays and exports run at the speed things happened.
        if len(self.times) > 1:
            t0 = self.times[0]
            self.meta["timestamps"] = [round(t - t0, 4) for t in self.times]
            self.meta["fps_actual"] = round((len(self.times) - 1) / (self.times[-1] - t0), 2)
        (self.dir / "meta.json").write_text(json.dumps(self.meta, indent=2))
        return self.meta


def list_recordings(root: Path) -> list[dict]:
    out = []
    if not root.exists():
        return out
    for d in sorted(root.iterdir(), reverse=True):
        m = d / "meta.json"
        if m.exists():
            try:
                meta = json.loads(m.read_text())
            except json.JSONDecodeError:
                continue
            out.append({"name": d.name, "path": str(d), "frames": meta.get("frames", 0),
                        "fps": meta.get("fps", 0), "calibrated": (d / "calibration.yaml").exists()})
    return out

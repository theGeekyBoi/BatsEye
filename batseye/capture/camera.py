"""Threaded webcam capture with timestamps and best-effort control locking."""
from __future__ import annotations

import sys
import threading
import time
from collections import deque
from typing import Optional

import json
import logging
from pathlib import Path

import cv2
import numpy as np

from ..config import CameraConfig
from .host import HOST

log = logging.getLogger("batseye.camera")

BACKENDS = {
    "dshow": cv2.CAP_DSHOW,
    "msmf": cv2.CAP_MSMF,
    "v4l2": cv2.CAP_V4L2,
    "avfoundation": cv2.CAP_AVFOUNDATION,
    "any": cv2.CAP_ANY,
}


def backend_candidates(name: str) -> list[tuple[str, int]]:
    """One backend per platform. Never fall back to a second backend for the
    same index: Windows' DirectShow and Media Foundation number cameras
    differently (virtual cameras exist only in DirectShow), so index 2 on one
    can be a different device on the other."""
    if name != "auto":
        return [(name, BACKENDS[name])]
    if sys.platform.startswith("win"):
        return [("dshow", cv2.CAP_DSHOW)]
    if sys.platform == "darwin":
        return [("avfoundation", cv2.CAP_AVFOUNDATION)]
    return [("v4l2", cv2.CAP_V4L2)]


_BACKEND_MEMO = Path(__file__).resolve().parents[2] / "data" / "camera_backend.json"


def _preferred_backend() -> Optional[str]:
    try:
        return json.loads(_BACKEND_MEMO.read_text()).get("preferred")
    except (OSError, ValueError):
        return None


def _remember_backend(name: str) -> None:
    if _preferred_backend() == name:
        return
    try:
        _BACKEND_MEMO.parent.mkdir(parents=True, exist_ok=True)
        _BACKEND_MEMO.write_text(json.dumps({"preferred": name}))
        log.info("remembering %s as the camera backend that works on this machine", name)
    except OSError:
        pass


# Opening two webcams at the same moment from two threads makes DirectShow
# refuse one of them, so opens are serialised.
_OPEN_LOCK = threading.Lock()

# Virtual cameras re-publish a real webcam (and may take it over while running).
VIRTUAL_HINTS = ("nvidia broadcast", "obs virtual", "obs-camera", "snap camera", "xsplit", "manycam",
                 "virtual cam", "virtualcam", "camo", "elgato virtual", "logi capture", "streamlabs")


def is_virtual(name: str) -> bool:
    n = (name or "").lower()
    return any(h in n for h in VIRTUAL_HINTS)


def device_names() -> list[str]:
    """Camera names in DirectShow index order (Windows only, via pygrabber)."""
    if not sys.platform.startswith("win"):
        return []
    try:
        import comtypes
        try:
            comtypes.CoInitialize()  # COM must be initialised on every thread that enumerates
        except OSError:
            pass  # already initialised on this thread
        from pygrabber.dshow_graph import FilterGraph
        names = list(FilterGraph().get_input_devices())
        _NAMES_CACHE[:] = names
        return names
    except Exception:
        return list(_NAMES_CACHE)


_NAMES_CACHE: list[str] = []


def size_ladder(width: int, height: int) -> list[tuple[int, int]]:
    """Requested size, then smaller standard sizes to fall back to when two
    webcams don't fit on one USB controller together."""
    out = [(width, height)]
    for w, h in ((1280, 720), (960, 540), (640, 480), (640, 360)):
        if w * h < out[-1][0] * out[-1][1] and (w, h) not in out:
            out.append((w, h))
    return out


def _configure(cap: cv2.VideoCapture, fourcc: int, w: int, h: int, fps: int) -> None:
    # Order matters on Windows: FOURCC before size.
    cap.set(cv2.CAP_PROP_FOURCC, fourcc)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, w)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, h)
    cap.set(cv2.CAP_PROP_FPS, fps)
    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)


def msmf_index(names: list[str], dshow_index: int) -> Optional[int]:
    """Media Foundation lists only real cameras, in the same order; DirectShow
    adds virtual ones (NVIDIA Broadcast, OBS). Map by skipping virtual names."""
    if not names or dshow_index >= len(names) or is_virtual(names[dshow_index]):
        return None
    return sum(1 for n in names[:dshow_index] if not is_virtual(n))


def open_capture(index: int, cfg: CameraConfig, size: Optional[tuple[int, int]] = None,
                 attempts: int = 2, names: Optional[list[str]] = None) -> tuple[Optional[cv2.VideoCapture], str]:
    """Open one camera and set its format and size.

    The plain open-then-set sequence is the one verified on the EMEET C60E
    webcams. Passing the format to the VideoCapture constructor instead made
    DirectShow refuse to open them at all (OpenCV 5.0), so it is only tried
    as a fallback. Opens are serialised so two cameras never start together.
    """
    w, h = size or (cfg.width, cfg.height)
    fourcc = cv2.VideoWriter_fourcc(*cfg.fourcc)
    methods = ("set-after-open", "params-at-open")
    cands = [(name, api, index) for name, api in backend_candidates(cfg.backend)]
    if cfg.backend == "auto" and sys.platform.startswith("win"):
        mi = msmf_index(names if names is not None else device_names(), index)
        if mi is not None:
            cands.append(("msmf", cv2.CAP_MSMF, mi))
            if _preferred_backend() == "msmf":  # DirectShow failed on this machine before
                cands.reverse()
    for name, api, idx in cands:
        for attempt in range(attempts):
            for method in methods:
                t0 = time.perf_counter()
                with _OPEN_LOCK:
                    if method == "set-after-open":
                        cap = cv2.VideoCapture(idx, api)
                        if cap.isOpened():
                            _configure(cap, fourcc, w, h, cfg.fps)
                    else:
                        try:
                            cap = cv2.VideoCapture(idx, api, [cv2.CAP_PROP_FOURCC, fourcc,
                                                                cv2.CAP_PROP_FRAME_WIDTH, int(w),
                                                                cv2.CAP_PROP_FRAME_HEIGHT, int(h)])
                        except (cv2.error, TypeError):
                            continue
                    ok = False
                    if cap.isOpened():
                        for _ in range(10):  # first reads can fail while the stream starts
                            ok, _ = cap.read()
                            if ok:
                                break
                            time.sleep(0.05)
                    if ok:
                        aw, ah = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
                        log.info("opened camera %d via %s #%d (%s, %s thread) at %dx%d %s (asked %dx%d) in %.2fs",
                                 index, name, idx, method, threading.current_thread().name, aw, ah,
                                 fourcc_str(cap.get(cv2.CAP_PROP_FOURCC)), w, h, time.perf_counter() - t0)
                        if cfg.backend == "auto" and sys.platform.startswith("win") and len(cands) > 1:
                            _remember_backend(name)
                        return cap, name
                    log.warning("camera %d via %s #%d (%s, %s thread) at %dx%d: %s (attempt %d)", index, name, idx,
                                method, threading.current_thread().name, w, h,
                                "opened but no frames" if cap.isOpened() else "did not open", attempt + 1)
                    cap.release()
            time.sleep(0.4 * (attempt + 1))
    return None, ""


def identical_pair(names: list[str]) -> Optional[tuple[int, int]]:
    """Two real cameras with the same name are almost certainly the stereo pair."""
    seen: dict[str, int] = {}
    for i, n in enumerate(names):
        if not n or is_virtual(n):
            continue
        if n in seen:
            return seen[n], i
        seen[n] = i
    return None


def occurrence(names: list[str], index: int) -> int:
    """Which copy of its name this device is (0 = first), for identical cameras."""
    return sum(1 for n in names[:index] if n == names[index]) if 0 <= index < len(names) else 0


def find_device(names: list[str], name: Optional[str], occ: int) -> Optional[int]:
    if not name:
        return None
    idx = [i for i, n in enumerate(names) if n == name]
    return idx[occ] if occ < len(idx) else (idx[0] if idx else None)


def resolve_pair(cfg: CameraConfig, names: list[str]) -> tuple[int, int, str]:
    """Indices for the left and right cameras, found by NAME when possible.

    Windows renumbers cameras when devices are added or plugged into other
    ports, so stored indices go stale. Returns (left, right, how).
    """
    if names:
        li = find_device(names, cfg.left_name, cfg.left_occurrence)
        ri = find_device(names, cfg.right_name, cfg.right_occurrence)
        if li is not None and ri is not None and li != ri:
            return li, ri, "by name"
        if not cfg.left_name or not cfg.right_name or li is None or ri is None:
            pair = identical_pair(names)
            if pair:
                return pair[0], pair[1], "identical pair"
    return cfg.left_index, cfg.right_index, "by index"


BLACK_LEVEL = 8.0  # mean pixel value below which a camera counts as "no image"


def probe_cameras(cfg: CameraConfig, max_index: int = 6, settle_s: float = 0.8) -> list[dict]:
    """Open each index in turn and grab a frame (cameras must not be in use).

    Webcams often deliver dark frames while auto-exposure settles, so frames are
    read for ``settle_s`` before judging. Infrared (Windows Hello) sensors and
    cameras with a closed privacy shutter show up as "black".
    """
    import base64

    out = []
    names = device_names()
    for i in range(len(names) if names else max_index):
        name = names[i] if i < len(names) else ""
        if is_virtual(name):
            # Opening NVIDIA Broadcast & co. starts them, and they can then grab a real webcam.
            out.append({"index": i, "name": name, "virtual": True, "backend": "", "width": 0, "height": 0,
                        "brightness": 0.0, "black": True, "thumb": ""})
            continue
        cap, backend = open_capture(i, cfg, attempts=2)
        if cap is None:
            if name:
                out.append({"index": i, "name": name, "virtual": False, "busy": True, "backend": "", "width": 0,
                            "height": 0, "brightness": 0.0, "black": True, "thumb": ""})
            continue
        frame, t0 = None, time.perf_counter()
        while time.perf_counter() - t0 < settle_s:
            ok, f = cap.read()
            if ok:
                frame = f
        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        cap.release()
        if frame is None:
            continue
        mean = float(frame[::8, ::8].mean())
        thumb = cv2.resize(frame, (320, int(round(320 * frame.shape[0] / frame.shape[1]))), interpolation=cv2.INTER_AREA)
        ok, buf = cv2.imencode(".jpg", thumb, [cv2.IMWRITE_JPEG_QUALITY, 80])
        out.append({"index": i, "name": name, "virtual": False, "backend": backend, "width": w, "height": h,
                    "brightness": round(mean, 1),
                    "black": mean < BLACK_LEVEL,
                    "thumb": "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode() if ok else ""})
    return out


def fourcc_str(v: float) -> str:
    i = int(v)
    return "".join(chr((i >> (8 * k)) & 0xFF) for k in range(4)).strip("\x00")


class CameraThread(threading.Thread):
    def __init__(self, index: int, cfg: CameraConfig, label: str, name: str = ""):
        super().__init__(daemon=True, name=f"cam-{label}")
        self.index = index
        self.name = name
        self.cfg = cfg
        self.label = label
        self.cap: Optional[cv2.VideoCapture] = None
        self.backend = ""
        self.cond = threading.Condition()
        self.frame: Optional[np.ndarray] = None
        self.t = 0.0
        self.seq = 0
        self.running = True
        self.error = ""
        self._stamps: deque[float] = deque(maxlen=60)
        self._pending: list = []
        self._props: dict = {}
        self._props_t = 0.0
        self.brightness: float = -1.0  # mean of a sparse sample, refreshed twice a second
        self._bright_t = 0.0
        self.target: tuple[int, int] = (cfg.width, cfg.height)
        self.size: Optional[tuple[int, int]] = None  # size actually delivered
        self.fail_count = 0
        self._reopen = False

    def request_size(self, size: tuple[int, int]) -> None:
        """Reopen at another size (used to fit two webcams on one USB controller)."""
        self.target = size
        self.fail_count = 0
        self._reopen = True

    # ---------------------------------------------------------- lifecycle
    def open(self) -> bool:
        self.cap, self.backend = HOST.call(open_capture, self.index, self.cfg, self.target)
        if self.cap is None:
            self.fail_count += 1
            self.size = None
            label = f"Camera {self.index}" + (f" ({self.name})" if self.name else "")
            self.error = (f"{label} did not open. Another app may be using it "
                          "(NVIDIA Broadcast, Zoom, Teams, the Camera app) or it was unplugged.")
            return False
        self.error = ""
        self.fail_count = 0
        cap = self.cap
        self.size = HOST.call(lambda: (int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))))
        HOST.call(self.apply_controls)
        return True

    def run(self):
        backoff = 1.0
        while self.running:
            if self._reopen:
                self._reopen = False
                if self.cap is not None:
                    HOST.call(self.cap.release)
                    self.cap = None
                    time.sleep(0.3)  # let the driver hand the USB bandwidth back
            if self.cap is None and not self.open():
                time.sleep(backoff)
                backoff = min(backoff * 1.5, 5.0)
                continue
            backoff = 1.0
            for fn in self._drain():
                try:
                    HOST.call(fn, self.cap)
                except cv2.error:
                    pass
            try:
                ok, frame = HOST.call(self.cap.read)
            except RuntimeError:  # host stopped: BatsEye is shutting down
                break
            t = time.perf_counter()
            if not ok or frame is None:
                self.error = f"Camera {self.index} stopped delivering frames"
                log.warning("camera %d stopped delivering frames; reopening", self.index)
                HOST.call(self.cap.release)
                self.cap = None
                time.sleep(0.5)
                continue
            self._stamps.append(t)
            if t - self._bright_t > 0.5:
                self.brightness = float(frame[::16, ::16].mean())
                self._bright_t = t
            if t - self._props_t > 2.0:  # cap.get only on the device thread
                self._props = HOST.call(self._read_props)
                self._props_t = t
            with self.cond:
                self.frame, self.t = frame, t
                self.seq += 1
                self.cond.notify_all()
        if self.cap is not None:
            try:
                HOST.call(self.cap.release)
            except RuntimeError:
                pass

    def stop(self):
        self.running = False

    # --------------------------------------------------------- frame access
    def latest(self):
        with self.cond:
            return self.frame, self.t, self.seq

    def wait_newer(self, seq: int, timeout: float) -> bool:
        with self.cond:
            return self.cond.wait_for(lambda: self.seq > seq, timeout=timeout)

    @property
    def fps(self) -> float:
        s = self._stamps
        if len(s) < 2:
            return 0.0
        return (len(s) - 1) / max(s[-1] - s[0], 1e-6)

    # ------------------------------------------------------------- controls
    def call(self, fn):
        """Run fn(cap) on the capture thread (VideoCapture isn't thread-safe)."""
        self._pending.append(fn)

    def _drain(self):
        out, self._pending = self._pending, []
        return out

    def apply_controls(self):
        c, cap = self.cfg, self.cap
        if cap is None:
            return
        cap.set(cv2.CAP_PROP_AUTOFOCUS, 1 if c.autofocus else 0)
        if c.focus is not None:
            cap.set(cv2.CAP_PROP_FOCUS, c.focus)
        if c.exposure is not None:
            # Backends disagree on the "manual" value (V4L2 0.25, DSHOW 0); try both.
            cap.set(cv2.CAP_PROP_AUTO_EXPOSURE, 0.25)
            cap.set(cv2.CAP_PROP_AUTO_EXPOSURE, 0)
            cap.set(cv2.CAP_PROP_EXPOSURE, c.exposure)
        if c.gain is not None:
            cap.set(cv2.CAP_PROP_GAIN, c.gain)
        if c.white_balance is not None:
            cap.set(cv2.CAP_PROP_AUTO_WB, 0)
            cap.set(cv2.CAP_PROP_WB_TEMPERATURE, c.white_balance)

    def _read_props(self) -> dict:
        cap = self.cap
        if cap is None:
            return {}
        g = cap.get
        return {
            "width": int(g(cv2.CAP_PROP_FRAME_WIDTH)),
            "height": int(g(cv2.CAP_PROP_FRAME_HEIGHT)),
            "fourcc": fourcc_str(g(cv2.CAP_PROP_FOURCC)),
            "controls": self._read_controls(),
        }

    def _read_controls(self) -> dict:
        g = self.cap.get
        return {
            "exposure": g(cv2.CAP_PROP_EXPOSURE),
            "auto_exposure": g(cv2.CAP_PROP_AUTO_EXPOSURE),
            "gain": g(cv2.CAP_PROP_GAIN),
            "focus": g(cv2.CAP_PROP_FOCUS),
            "autofocus": g(cv2.CAP_PROP_AUTOFOCUS),
            "white_balance": g(cv2.CAP_PROP_WB_TEMPERATURE),
        }

    def open_driver_dialog(self):
        self.call(lambda cap: cap.set(cv2.CAP_PROP_SETTINGS, 1))

    def info(self) -> dict:
        d = {"index": self.index, "name": self.name, "label": self.label, "opened": self.cap is not None,
             "backend": self.backend, "fps": round(self.fps, 1), "error": self.error,
             "brightness": round(self.brightness, 1), "black": 0 <= self.brightness < BLACK_LEVEL}
        if self.cap is not None:
            d.update(self._props)
        return d

    def controls(self) -> dict:
        return dict(self._props.get("controls", {}))

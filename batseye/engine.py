"""Owns the pipeline and sources, and turns UI messages into actions.

The web server is a thin layer over this class, so everything here can also
be driven from scripts and tests.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from pathlib import Path
from typing import Any, Optional

import cv2
import numpy as np

from . import __version__
from .calib.model import default_calibration_path
from .capture.camera import device_names, occurrence, probe_cameras
from .capture.host import HOST
from .capture.sources import LiveStereoSource, ReplaySource, StereoSource, list_recordings
from .capture.synthetic import SyntheticSource
from .config import CALIB_DIR, PRESETS, RECORDINGS_DIR, SNAPSHOT_DIR, ConfigStore
from . import experiments as ex
from .pipeline import FrameResult, Pipeline
from .stereo.depth import lut_hex, read_point

log = logging.getLogger("batseye.engine")

CAMERA_RESTART_KEYS = {"left_index", "right_index", "backend", "width", "height", "fps", "fourcc", "max_skew_ms"}
CAMERA_CONTROL_KEYS = {"autofocus", "focus", "exposure", "gain", "white_balance"}


class ClientState:
    """Per-browser subscription: which views to stream, hover and pins."""

    def __init__(self):
        self.views: set[str] = {"stereo", "depth_bm", "depth_sgbm"}
        self.hover: Optional[tuple[float, float]] = None
        self.pins: list[dict] = []


class Engine:
    def __init__(self, store: Optional[ConfigStore] = None):
        self.store = store or ConfigStore()
        self.pipeline = Pipeline(self.store)
        self.source_error = ""
        self._live_gen = 0
        self._autopicked = False
        self._probe_lock = threading.Lock()

    # ------------------------------------------------------------ sources
    def open_source(self, kind: str, path: Optional[str] = None) -> StereoSource:
        cam = self.store.cfg.camera
        log.info("source -> %s%s", kind, f" (left {cam.left_index}, right {cam.right_index}, {cam.width}x{cam.height} "
                 f"{cam.fourcc}, backend {cam.backend})" if kind == "live" else "")
        if kind == "live":
            src: StereoSource = LiveStereoSource(self.store.cfg.camera)
        elif kind == "synthetic":
            src = SyntheticSource()
        elif kind == "synthetic-board":
            from .capture.synthetic_board import SyntheticBoardSource
            src = SyntheticBoardSource(self.store.cfg.board)
        elif kind == "replay":
            if not path:
                recs = list_recordings(RECORDINGS_DIR)
                if not recs:
                    raise FileNotFoundError("No recordings yet. Press Record while viewing a source.")
                path = recs[0]["path"]
            src = ReplaySource(path)
        else:
            raise ValueError(f"unknown source {kind!r}")
        if isinstance(src, LiveStereoSource):
            self._remember_pair(src.left.index, src.right.index, src.names)
        self.pipeline.set_source(src)
        self.source_error = ""
        self._live_gen += 1
        if kind == "live" and not self._autopicked:
            gen = self._live_gen
            threading.Thread(target=self._check_cameras, args=(gen,), daemon=True).start()
        return src

    def _remember_pair(self, li: int, ri: int, names: Optional[list] = None):
        """Store the pair's indices AND names, so a renumbering finds them again."""
        names = names if names is not None else device_names()
        patch = {"left_index": li, "right_index": ri}
        if names:
            if li < len(names):
                patch.update(left_name=names[li], left_occurrence=occurrence(names, li))
            if ri < len(names):
                patch.update(right_name=names[ri], right_occurrence=occurrence(names, ri))
        cam = self.store.cfg.camera
        if any(getattr(cam, k) != v for k, v in patch.items()):
            self.store.update({"camera": patch})

    # ------------------------------------------------------- camera choice
    def probe(self) -> list[dict]:
        """Release the cameras, list every camera with a thumbnail, then resume."""
        with self._probe_lock:
            was_live = isinstance(self.pipeline.source, LiveStereoSource)
            if was_live:
                self.pipeline.clear_source()
                time.sleep(0.3)  # let the driver release the devices
            try:
                return HOST.call(probe_cameras, self.store.cfg.camera)
            finally:
                if was_live:
                    self.open_source("live")

    def _check_cameras(self, gen: int):
        """A few seconds after the cameras open: if one failed or shows only black
        (laptop IR sensor, closed privacy shutter), pick two cameras that work."""
        time.sleep(4.0)
        src = self.pipeline.source
        if gen != self._live_gen or not isinstance(src, LiveStereoSource):
            return
        cams = src.info().get("cameras", [])
        if all(c["opened"] and not c.get("black") for c in cams):
            return
        self._autopicked = True  # once per session: never loop
        found = self.probe()
        good = [c["index"] for c in found if not c["black"] and not c.get("virtual")]
        cfg = self.store.cfg.camera
        if len(good) < 2:
            self.pipeline.emit("toast", {"level": "error", "message":
                f"Found {len(good)} camera(s) with a picture{' (' + ', '.join(map(str, good)) + ')' if good else ''}. "
                "Check both webcams are plugged in and not used by another app."})
            return
        current = [i for i in (cfg.left_index, cfg.right_index) if i in good]
        pick = (current + [i for i in good if i not in current])[:2]
        pick.sort()
        self._remember_pair(pick[0], pick[1])
        self.open_source("live")
        self.pipeline.emit("toast", {"level": "warning", "message":
            f"Switched to cameras {pick[0]} and {pick[1]}: the previous pair had a camera with no picture. "
            "Use Choose cameras to change them."})

    def start(self, kind: str = "live", path: Optional[str] = None):
        self.pipeline.start()
        try:
            self.open_source(kind, path)
        except Exception as exc:
            self.source_error = str(exc)

    def stop(self):
        self.pipeline.stop()

    # -------------------------------------------------------------- state
    def state(self) -> dict:
        p, cfg = self.pipeline, self.store.cfg
        src = p.source
        if p.calibration is not None:
            calib = p.calibration.summary()
            calib["path"] = p.calibration_path
        else:
            calib = {"loaded": False, "message": p.calib_message}
        return {
            "type": "state",
            "version": __version__,
            "config": cfg.model_dump(),
            "presets": list(PRESETS),
            "source": src.info() if src else {"kind": "none", "status": "error", "error": self.source_error},
            "source_error": self.source_error,
            "calibration": calib,
            "geometry": p.geometry(),
            "status": p.status,
            "error": p.error,
            "paused": p.paused,
            "recording": p.recorder is not None,
            "recordings": list_recordings(RECORDINGS_DIR),
            "colormap": lut_hex(cfg.display.colormap),
            "trials": ex.summarize_trials(p.eval_rows),
            "speed": ex.load_speed(),
            "figures": ex.list_figures()[:10],
            "checklist": ex.checklist(p.eval_rows, ex.load_speed(), ex.list_figures(), calib),
            "bench": ({"active": True, "step": p.bench_job.step, "steps": p.bench_job.steps,
                       "label": p.bench_job.label} if p.bench_job else {"active": False}),
            "figures_busy": p.figures_busy,
            "calibrating": p._calib_requested,
        }

    # -------------------------------------------------------------- frames
    def readings(self, res: FrameResult, x: float, y: float) -> dict:
        """Depth at a point given in full left-image coordinates (0..1).

        Uses measured pixels when the neighbourhood has enough of them, and
        otherwise the dense estimate, flagged ``estimated``.
        """
        g, cfg = res.geometry, self.store.cfg
        if not res.algos or not g:
            return {}
        full_w = g["proc_size"][0]
        crop = g.get("crop_x", 0)
        u_full = x * (full_w - 1)
        if u_full < crop:
            return {"outside": True}
        out: dict[str, Any] = {}
        win = cfg.processing.hover_window
        for algo, o in res.algos.items():
            h = o.depth.shape[0]
            u, v = u_full - crop, y * (h - 1)
            args = (g["f_px"], g["baseline_m"], g.get("cx_depth", g["cx"]), g["cy"], cfg.processing.sigma_d_px)
            r = read_point(o.depth, u, v, win, *args)
            if r is None:
                continue
            d = r.as_dict()
            if (r.valid_frac < 0.25 or not np.isfinite(r.z)) and o.depth_fill is not None:
                rf = read_point(o.depth_fill, u, v, win, *args)
                if rf is not None and np.isfinite(rf.z):
                    d = {**rf.as_dict(), "valid_frac": r.valid_frac}
                    d["estimated"] = True
            out[algo] = d
        if res.gt_depth is not None:
            h, w = res.gt_depth.shape
            uu, vv = int(round(u_full - crop)), int(round(y * (h - 1)))
            if 0 <= uu < w and 0 <= vv < h:
                out["truth"] = {"z": float(res.gt_depth[vv, uu])}
        return out

    def build_frame(self, res: FrameResult, client: ClientState) -> bytes:
        t0 = time.perf_counter()
        p, cfg = self.pipeline, self.store.cfg
        q = [cv2.IMWRITE_JPEG_QUALITY, cfg.display.jpeg_quality]
        blobs: list[tuple[str, bytes, int, int]] = []

        def add(name: str, img: np.ndarray):
            ok, buf = cv2.imencode(".jpg", img, q)
            if ok:
                blobs.append((name, buf.tobytes(), img.shape[1], img.shape[0]))

        if "stereo" in client.views or res.mode == "calibration":
            pair = np.hstack([res.left, res.right])
            tw = cfg.display.stereo_view_width * (2 if res.mode == "calibration" else 1)
            if pair.shape[1] > tw:
                th = int(round(pair.shape[0] * tw / pair.shape[1]))
                pair = cv2.resize(pair, (tw, th), interpolation=cv2.INTER_AREA)
            add("stereo", pair)
        for algo, o in res.algos.items():
            if f"depth_{algo}" in client.views:
                add(f"depth_{algo}", o.color)

        header: dict[str, Any] = {
            "type": "frame",
            "index": res.index,
            "mode": res.mode,
            "latency_ms": (time.perf_counter() - res.t_capture) * 1000.0,
            "skew_ms": res.skew_ms,
            "fps": p.timer.fps(),
            "timings": p.timer.summary(),
            "valid": {a: o.valid_frac for a, o in res.algos.items()},
            "gt": res.gt,
            "health": p.health,
            "recording": p.recorder is not None,
            "geometry": res.geometry,
            "eval": ({"active": True, "collected": p.eval_job.collected, "frames": p.eval_job.frames}
                     if p.eval_job else {"active": False}),
            "ms": {a: o.ms for a, o in res.algos.items()},
        }
        if client.hover is not None:
            header["hover"] = {"x": client.hover[0], "y": client.hover[1], **self.readings(res, *client.hover)}
        if client.pins:
            header["pins"] = [{"id": pin["id"], "x": pin["x"], "y": pin["y"], **self.readings(res, pin["x"], pin["y"])}
                              for pin in client.pins]
        if res.mode == "calibration" and p.calib_session is not None:
            header["calib"] = p.calib_session.status()
            header["calib"]["flash"] = res.calib_flash

        offset = 0
        images = []
        for name, data, w, h in blobs:
            images.append({"name": name, "offset": offset, "length": len(data), "w": w, "h": h})
            offset += len(data)
        header["images"] = images
        p.timer.add("encode", (time.perf_counter() - t0) * 1000.0)
        hb = dumps(header).encode()
        return len(hb).to_bytes(4, "little") + hb + b"".join(b[1] for b in blobs)

    # ------------------------------------------------------------ actions
    def handle(self, msg: dict, client: ClientState) -> tuple[list[dict], bool]:
        """Apply one UI message. Returns (replies for this client, state changed)."""
        t = msg.get("type")
        p, store = self.pipeline, self.store
        try:
            if t == "subscribe":
                client.views = set(msg.get("views", []))
                return [], False
            if t == "hover":
                x, y = msg.get("x"), msg.get("y")
                client.hover = None if x is None else (float(x), float(y))
                res = p.latest_result()
                if res is not None and client.hover is not None:
                    return [{"type": "hover", "x": x, "y": y, **self.readings(res, *client.hover)}], False
                return [], False
            if t == "pins":
                client.pins = [{"id": int(q["id"]), "x": float(q["x"]), "y": float(q["y"])}
                               for q in msg.get("points", [])][:5]
                return [], False
            if t == "settings":
                patch = msg.get("patch", {})
                cam = patch.get("camera", {})
                if "left_index" in cam or "right_index" in cam:
                    names = device_names()
                    for side in ("left", "right"):
                        i = cam.get(f"{side}_index")
                        if i is not None and i < len(names):
                            cam[f"{side}_name"] = names[i]
                            cam[f"{side}_occurrence"] = occurrence(names, i)
                store.update(patch)
                self._after_camera_patch(patch.get("camera", {}))
                return [], True
            if t == "preset":
                store.apply_preset(msg["name"])
                return [_toast("info", f"Preset: {msg['name'].title()}")], True
            if t == "source":
                self.open_source(msg["kind"], msg.get("path"))
                return [], True
            if t == "pause":
                p.paused = bool(msg.get("on", not p.paused))
                return [], True
            if t == "camera":
                return self._camera_action(msg), True
            if t == "record":
                if msg.get("on"):
                    out = p.start_recording()
                    return ([_toast("info", f"Recording to {Path(out).name}")] if out
                            else [_toast("warning", "Nothing to record yet")]), True
                meta = p.stop_recording()
                return ([_toast("success", f"Saved {meta['frames']} frames to recordings/{Path(meta['path']).name}")]
                        if meta else []), True
            if t == "snapshot":
                path = self.snapshot()
                return [_toast("success", f"Snapshot saved to snapshots/{path.name}")], False
            if t == "calib":
                return self._calib_action(msg), True
            if t == "eval":
                act = msg.get("action")
                if act == "capture":
                    if p.rectifier is None:
                        return [_toast("warning", "Calibrate first: trials need depth")], False
                    g = p.geometry()
                    roi = msg["roi"]
                    if ex.roi_in_depth(roi, g.get("crop_x", 0), g["proc_size"][0], g["proc_size"][1]) is None:
                        return [_toast("warning", "The target box is in the strip only the left camera sees. "
                                                  "Move the target right or draw the box again.")], False
                    p.start_eval(float(msg["true_m"]), roi, int(msg.get("frames", 60)), msg.get("lighting", ""),
                                 msg.get("surface", ""), msg.get("note", ""))
                    return [], False
                if act == "delete":
                    p.delete_trial(str(msg["trial_id"]))
                    return [_toast("info", "Trial deleted")], True
                if act == "clear":
                    p.clear_eval()
                    return [_toast("info", "Trials cleared (old file kept in data/eval)")], True
                if act == "bench":
                    if p.rectifier is None:
                        return [_toast("warning", "Calibrate first: the speed test needs depth")], False
                    p.start_bench(int(msg.get("frames", 20)))
                    return [_toast("info", "Speed test running: keep the scene still for about 20 seconds")], True
                if act == "figures":
                    if p.rectifier is None:
                        return [_toast("warning", "Calibrate first: figures need depth")], False
                    p.request_figures()
                    return [_toast("info", "Capturing the figure set")], True
            return [_toast("warning", f"Unknown message {t!r}")], False
        except Exception as exc:
            log.exception("handling %s", t)
            return [_toast("error", f"{type(exc).__name__}: {exc}")], True

    def _after_camera_patch(self, cam_patch: dict):
        src = self.pipeline.source
        if not cam_patch or not isinstance(src, LiveStereoSource):
            return
        if CAMERA_RESTART_KEYS & set(cam_patch):
            self.open_source("live")
            return
        if "swap_lr" in cam_patch:
            src.swap = bool(cam_patch["swap_lr"])
        if CAMERA_CONTROL_KEYS & set(cam_patch):
            cfg = self.store.cfg.camera
            for cam in (src.left, src.right):
                cam.cfg = cfg
                cam.call(lambda cap, c=cam: c.apply_controls())

    def _camera_action(self, msg: dict) -> list[dict]:
        src = self.pipeline.source
        action = msg.get("action")
        if action == "retry":
            self.open_source("live")
            return [_toast("info", "Reopening cameras")]
        if action == "probe":
            return [{"type": "cameras", "cameras": self.probe()}]
        if not isinstance(src, LiveStereoSource):
            return [_toast("warning", "Camera controls need the live source")]
        if action == "swap":
            src.swap = not src.swap
            self.store.update({"camera": {"swap_lr": src.swap}})
            for t in self.pipeline.temporal.values():
                t.reset()
            return [_toast("info", "Swapped left and right")]
        if action == "driver_dialog":
            cam = src.left if msg.get("which", "left") == "left" else src.right
            cam.open_driver_dialog()
            return [_toast("info", "Opening the camera driver's settings window (DirectShow only)")]
        if action == "lock":
            c = src.left.controls()
            if not c:
                return [_toast("warning", "Camera controls not readable yet; try again in a moment")]
            patch = {"exposure": c.get("exposure"), "gain": c.get("gain"), "autofocus": False}
            if c.get("white_balance", 0) > 0:
                patch["white_balance"] = c["white_balance"]
            if c.get("focus", -1) >= 0:
                patch["focus"] = c["focus"]
            self.store.update({"camera": patch})
            self._after_camera_patch(patch)
            return [_toast("success", "Locked exposure, gain, focus and white balance on both cameras")]
        if action == "unlock":
            patch = {"exposure": None, "gain": None, "white_balance": None, "focus": None}
            self.store.update({"camera": patch})
            for cam in (src.left, src.right):
                cam.cfg = self.store.cfg.camera
                cam.call(_auto_controls)
            return [_toast("info", "Exposure and white balance back on auto")]
        return [_toast("warning", f"Unknown camera action {action!r}")]

    def _calib_action(self, msg: dict) -> list[dict]:
        p = self.pipeline
        action = msg.get("action")
        if action == "start":
            p.start_calibration()
            return []
        if action == "stop":
            p.stop_calibration()
            return []
        s = p.calib_session
        if s is None:
            return [_toast("warning", "Calibration hasn't started receiving frames yet")]
        if action == "capture":
            ok = s.last_check is not None and s.add(s.last_check)
            return [] if ok else [_toast("warning", "Both cameras must see at least 10 of the same corners")]
        if action == "auto":
            s.auto = bool(msg.get("on", True))
            return []
        if action == "undo":
            s.undo()
            return []
        if action == "skip":
            s.skip()
            return []
        if action == "hold":
            s.hold = bool(msg.get("on", True))
            return []
        if action == "reset":
            s.reset()
            return []
        if action == "solve":
            res = s.solve(msg.get("ruler_baseline_mm"))
            if res.error:
                return [_toast("error", res.error)]
            return [_toast("success" if res.rank >= 2 else "warning" if res.passed else "error",
                           f"Calibration quality: {res.grade}")]
        if action == "save":
            if s.result is None or s.result.calibration is None:
                return [_toast("warning", "Solve first")]
            if not s.result.passed and not msg.get("force"):
                return [_toast("warning", "This calibration is Poor. Capture a few more poses, or use Save anyway.")]
            calib = s.result.calibration
            path = default_calibration_path(CALIB_DIR, calib.image_size)
            if path.exists():
                path.rename(path.with_name(f"{path.stem}_{time.strftime('%Y%m%d-%H%M%S')}.yaml"))
            calib.save(path)
            p.set_calibration(calib, str(path))
            p.stop_calibration()
            return [_toast("success", f"Calibration saved ({path.name}). Depth is live.")]
        return [_toast("warning", f"Unknown calibration action {action!r}")]

    def snapshot(self) -> Path:
        res = self.pipeline.latest_result()
        stamp = time.strftime("%Y%m%d-%H%M%S")
        out = SNAPSHOT_DIR / stamp
        out.mkdir(parents=True, exist_ok=True)
        if res is None:
            return out
        cv2.imwrite(str(out / "left.png"), res.left)
        cv2.imwrite(str(out / "right.png"), res.right)
        for algo, o in res.algos.items():
            cv2.imwrite(str(out / f"depth_{algo}_color.png"), o.color)
            mm = np.nan_to_num(o.depth * 1000.0, nan=0.0)
            cv2.imwrite(str(out / f"depth_{algo}_mm.png"), np.clip(mm, 0, 65535).astype(np.uint16))
        (out / "info.json").write_text(json.dumps({"geometry": res.geometry, "config": self.store.cfg.model_dump()},
                                                  indent=2, default=_json_default))
        return out


def _auto_controls(cap):
    cap.set(cv2.CAP_PROP_AUTO_EXPOSURE, 0.75)
    cap.set(cv2.CAP_PROP_AUTO_EXPOSURE, 1)
    cap.set(cv2.CAP_PROP_AUTO_WB, 1)


def clean(o):
    """Make a structure strict-JSON safe (NaN/inf -> None, numpy -> Python)."""
    if isinstance(o, dict):
        return {str(k): clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    if isinstance(o, (float, np.floating)):
        v = float(o)
        return v if np.isfinite(v) else None
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, np.bool_):
        return bool(o)
    if isinstance(o, np.ndarray):
        return clean(o.tolist())
    return o


def dumps(o) -> str:
    return json.dumps(clean(o), separators=(",", ":"), allow_nan=False, default=str)


def _toast(level: str, message: str) -> dict:
    return {"type": "toast", "level": level, "message": message}


def _json_default(o):
    if isinstance(o, (np.floating,)):
        v = float(o)
        return v if np.isfinite(v) else None
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    return str(o)

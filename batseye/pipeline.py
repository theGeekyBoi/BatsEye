"""The processing loop: source -> rectify -> match -> filter -> depth -> colorize.

Runs on one thread and publishes only the newest result, so a slow frame is
dropped instead of delaying every frame after it. In Compare mode BM and SGBM
run in parallel threads (OpenCV releases the GIL).
"""
from __future__ import annotations

import logging
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

import cv2
import numpy as np

from .calib.board import Board, draw_detection
from .calib.guide import draw_guide
from .calib.model import Rectifier, StereoCalibration, find_calibration
from .calib.session import CalibrationSession
from .capture.sources import Recorder, StereoPair, StereoSource
from .config import CALIB_DIR, RECORDINGS_DIR, AppConfig, ConfigStore, num_disparities_for
from . import experiments as ex
from .health import AlignmentMonitor
from .profiling import StageTimer
from .stereo.depth import ColorMapper, disparity_to_depth
from .stereo.filters import WLS, TemporalFilter, refine, texture_mask
from .stereo.matchers import Matcher, build_matcher

ALGOS = ("bm", "sgbm")
log = logging.getLogger("batseye.pipeline")


@dataclass
class AlgoOutput:
    disp: np.ndarray  # measured disparity, px, NaN = not backed by a real match
    depth: np.ndarray  # measured depth, metres from the camera plane (NaN = not measured)
    color: np.ndarray  # BGR picture of the dense depth
    valid_frac: float  # share of the (cropped) map that is measured
    depth_fill: Optional[np.ndarray] = None  # dense depth behind the picture (estimates included)
    ms: float = 0.0  # match + filter time for this frame


@dataclass
class FrameResult:
    index: int
    mode: str  # depth | uncalibrated | calibration
    t_capture: float
    skew_ms: float
    left: np.ndarray
    right: np.ndarray
    algos: dict[str, AlgoOutput] = field(default_factory=dict)
    geometry: dict = field(default_factory=dict)
    gt: dict = field(default_factory=dict)
    gt_depth: Optional[np.ndarray] = None
    calib_flash: bool = False
    t_done: float = 0.0


class Pipeline:
    def __init__(self, store: ConfigStore):
        self.store = store
        self.timer = StageTimer()
        self.source: Optional[StereoSource] = None
        self._src_lock = threading.Lock()
        self.calibration: Optional[StereoCalibration] = None
        self.calibration_path: Optional[str] = None
        self.calib_message = ""
        self._calib_lookup_size: Optional[tuple[int, int]] = None
        self.rectifier: Optional[Rectifier] = None
        self.matchers: dict[str, Matcher] = {}
        self.wls: dict[str, WLS] = {}
        self.temporal = {a: TemporalFilter() for a in ALGOS}
        self.num_disparities = 0
        self._built_for: tuple = ()
        self.colormapper = ColorMapper()
        self.monitor = AlignmentMonitor()
        self.health: dict = {"status": "unknown"}
        self._health_t = 0.0
        self._health_fut = None
        self._reset_temporal = False
        self.pool = ThreadPoolExecutor(max_workers=2)
        self._bg = ThreadPoolExecutor(max_workers=1, thread_name_prefix="bg")  # health check, figures
        self.latest: Optional[FrameResult] = None
        self._latest_lock = threading.Lock()
        self.on_result: list[Callable[[FrameResult], None]] = []
        self.on_event: list[Callable[[str, dict], None]] = []
        self.paused = False
        self.running = False
        self.status = "idle"
        self.error = ""
        self.calib_session: Optional[CalibrationSession] = None
        self._calib_requested = False
        self.recorder: Optional[Recorder] = None
        self.last_size: Optional[tuple[int, int]] = None
        self.eval_job: Optional[ex.TrialJob] = None
        self.bench_job: Optional[ex.BenchJob] = None
        self._figure_requested = False
        self.figures_busy = False
        self.eval_rows: list[dict] = ex.load_trials()
        self._thread: Optional[threading.Thread] = None

    # ------------------------------------------------------------ control
    def start(self):
        self.running = True
        self._thread = threading.Thread(target=self._loop, daemon=True, name="pipeline")
        self._thread.start()

    def stop(self):
        self.running = False
        if self._thread:
            self._thread.join(timeout=3)
        self.stop_recording()
        with self._src_lock:
            if self.source:
                self.source.stop()
                self.source = None

    def emit(self, kind: str, payload: dict):
        for cb in list(self.on_event):
            try:
                cb(kind, payload)
            except Exception:
                traceback.print_exc()

    def set_source(self, src: StereoSource):
        self.stop_recording()
        with self._src_lock:
            old, self.source = self.source, src
            if old is not None:
                old.stop()
            src.start()
            self.calibration = None
            self.calibration_path = None
            self._calib_lookup_size = None
            self.rectifier = None
            self._built_for = ()
            self.timer.reset()
            for t in self.temporal.values():
                t.reset()
            if src.calibration is not None:
                self.calibration = src.calibration
                self.calibration_path = f"({src.kind} source)"
        self.status = "starting"

    def clear_source(self):
        """Stop and release the current source (e.g. so cameras can be probed)."""
        self.stop_recording()
        with self._src_lock:
            old, self.source = self.source, None
            if old is not None:
                old.stop()
        self.status = "no_source"

    def set_calibration(self, calib: StereoCalibration, path: Optional[str]):
        self.calibration = self._fix_order(calib, path)
        self.calibration_path = path
        self._built_for = ()
        self.rectifier = None

    def _fix_order(self, calib: StereoCalibration, path: Optional[str]) -> StereoCalibration:
        """A calibration made with the left/right streams swapped puts the right
        camera on the left (T_x > 0): depth comes out negative and the map turns
        solid red. Exchange the cameras' roles in the calibration and swap the
        live streams to match, so each camera keeps its own lens model."""
        if not calib.swapped:
            return calib
        src = self.source
        if src is None or src.kind != "live":
            log.warning("calibration %s has left/right swapped (T_x > 0); not live, leaving it", path)
            return calib
        fixed = calib.flipped()
        src.swap = not src.swap
        self.store.update({"camera": {"swap_lr": src.swap}})
        self._reset_temporal = True
        if path:
            try:
                fixed.save(Path(path))
            except Exception:
                log.exception("re-saving corrected calibration")
        log.warning("calibration %s was made with left/right swapped: corrected (streams swapped, spacing %.1f mm)",
                    path, fixed.baseline_m * 1000)
        self.emit("toast", {"level": "warning",
                            "message": "Left and right cameras were swapped during calibration. Corrected automatically."})
        return fixed

    def start_calibration(self):
        self._calib_requested = True

    def stop_calibration(self):
        self._calib_requested = False
        self.calib_session = None

    # ----------------------------------------------------------- recording
    def start_recording(self) -> Optional[Path]:
        if self.recorder or self.last_size is None or self.source is None:
            return None
        info = self.source.info()
        fps = float(info.get("fps") or 30.0)
        if self.source.kind == "live":
            cams = info.get("cameras", [])
            fps = float(min([c.get("fps") or 30 for c in cams] or [30])) or 30.0
        out = RECORDINGS_DIR / time.strftime("%Y%m%d-%H%M%S")
        self.recorder = Recorder(out, self.last_size, round(fps) or 30, self.calibration, info)
        return out

    def stop_recording(self) -> Optional[dict]:
        rec, self.recorder = self.recorder, None
        if rec is None:
            return None
        meta = rec.close()
        meta["path"] = str(rec.dir)
        return meta

    # ---------------------------------------------------------- experiments
    def start_eval(self, true_m: float, roi, frames: int = 60, lighting: str = "", surface: str = "",
                   note: str = ""):
        """Accuracy / reliability trial. ``roi`` is normalised to the full left image."""
        x0, y0, x1, y1 = roi
        roi = (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
        self.eval_job = ex.TrialJob(float(true_m), roi, int(frames), lighting, surface, note)

    def clear_eval(self):
        ex.archive_trials()
        self.eval_rows = []

    def delete_trial(self, trial_id: str):
        self.eval_rows = ex.delete_trial(trial_id)

    def start_bench(self, frames_per: int = 20):
        self.bench_job = ex.BenchJob(frames_per=frames_per)

    def request_figures(self):
        self._figure_requested = True

    def _finish_eval(self, job: ex.TrialJob, cfg: AppConfig, res: FrameResult):
        rows = ex.finish_trial(job, cfg, res, self)
        self.eval_rows = ex.load_trials()
        self.emit("eval_done", {"rows": rows})

    # ---------------------------------------------------------------- loop
    def _loop(self):
        while self.running:
            if self.paused:
                time.sleep(0.05)
                continue
            try:
                with self._src_lock:
                    src = self.source
                    pair = src.read(timeout=0.5) if src else None
                if src is None:
                    self.status = "no_source"
                    time.sleep(0.1)
                    continue
                if pair is None:
                    self.status = "waiting"
                    continue
                self.timer.tick()
                self.last_size = pair.size
                if self.recorder:
                    self.recorder.add(pair)
                t0 = time.perf_counter()
                cfg = self.store.cfg
                if self.bench_job is not None and not self._calib_requested:
                    self._sync(cfg, pair.size)
                    if self.rectifier is None:
                        self.bench_job = None
                        self.emit("toast", {"level": "warning", "message": "Calibrate first: the speed test needs depth"})
                        continue
                    done = ex.bench_step(self, pair, cfg)
                    if done is not None:
                        self.bench_job = None
                        self.emit("bench_done", {"rows": done})
                        self.emit("toast", {"level": "success",
                                            "message": "Speed test finished: results saved to data/eval/speed.csv"})
                    else:
                        j = self.bench_job
                        self.emit("bench", {"step": j.step, "steps": j.steps, "label": j.label})
                    continue
                if self._calib_requested:
                    res = self._calibration_frame(pair, cfg)
                else:
                    self.calib_session = None
                    self._sync(cfg, pair.size)
                    res = self._depth_frame(pair, cfg) if self.rectifier else self._uncalibrated_frame(pair, cfg)
                res.t_done = time.perf_counter()
                self.timer.add("total", (res.t_done - t0) * 1000.0)
                self.status = res.mode
                self.error = ""
                with self._latest_lock:
                    self.latest = res
                for cb in list(self.on_result):
                    cb(res)
            except Exception as exc:  # keep the loop alive, surface the error
                log.exception("pipeline error")
                self.error = f"{type(exc).__name__}: {exc}"
                self.status = "error"
                time.sleep(0.2)

    # ------------------------------------------------------------ building
    def _sync(self, cfg: AppConfig, size: tuple[int, int]):
        if self.calibration is None and self._calib_lookup_size != size:
            self._calib_lookup_size = size
            path = find_calibration(CALIB_DIR, size, cfg.calibration_path)
            if path:
                try:
                    self.calibration = self._fix_order(StereoCalibration.load(path), str(path))
                    self.calibration_path = str(path)
                except Exception as exc:
                    self.calib_message = f"Could not load {path.name}: {exc}"
            else:
                self.calib_message = f"No calibration for {size[0]}x{size[1]} yet"
        if self.calibration is None:
            self.rectifier = None
            return
        if tuple(self.calibration.image_size) != tuple(size):
            self.calib_message = (f"Calibration is for {self.calibration.image_size[0]}x{self.calibration.image_size[1]}"
                                  f" but frames are {size[0]}x{size[1]}")
            self.rectifier = None
            return
        self.calib_message = ""
        fixed = self.calibration.rescaled(cfg.board.square_mm)
        if fixed is not self.calibration:
            log.info("square size changed %.2f -> %.2f mm: rescaling calibration (spacing %.1f -> %.1f mm)",
                     self.calibration.square_mm, cfg.board.square_mm, self.calibration.baseline_m * 1000,
                     fixed.baseline_m * 1000)
            self.calibration = fixed
        key = (id(self.calibration), self.store.version, cfg.processing.width)
        if key == self._built_for:
            return
        rebuild_rect = self.rectifier is None or self.rectifier.size[0] != cfg.processing.width \
            or self.rectifier.calib is not self.calibration
        if rebuild_rect:
            self.rectifier = self.calibration.rectifier(cfg.processing.width)
        r = self.rectifier
        nd = num_disparities_for(r.f, r.baseline, cfg.processing.near_limit_m, r.size[0],
                                 max(cfg.bm.block_size, cfg.sgbm.block_size), cfg.processing.max_disparity_frac)
        self.num_disparities = nd
        self.matchers = {a: build_matcher(a, cfg, nd) for a in ALGOS}
        self.wls = {a: WLS(self.matchers[a].left, cfg.filters.wls_lambda, cfg.filters.wls_sigma) for a in ALGOS}
        for t in self.temporal.values():
            t.reset()
        self._built_for = key

    def geometry(self) -> dict:
        r = self.rectifier
        if r is None:
            return {}
        g = r.info()
        g["num_disparities"] = self.num_disparities
        g["min_depth_m"] = r.f * r.baseline / max(self.num_disparities, 1)
        # Depth maps are cropped by this many columns on the left (the strip
        # only the left camera sees); cx_depth is the principal point in them.
        g["crop_x"] = self.crop_x
        g["cx_depth"] = g["cx"] - self.crop_x
        return g

    @property
    def crop_x(self) -> int:
        return self.num_disparities if (self.rectifier is not None and self.store.cfg.filters.crop_unmatched) else 0

    # -------------------------------------------------------------- frames
    def _uncalibrated_frame(self, pair: StereoPair, cfg: AppConfig) -> FrameResult:
        w = cfg.processing.width
        h = int(round(pair.left.shape[0] * w / pair.left.shape[1]))
        L = cv2.resize(pair.left, (w, h), interpolation=cv2.INTER_AREA)
        R = cv2.resize(pair.right, (w, h), interpolation=cv2.INTER_AREA)
        return FrameResult(pair.index, "uncalibrated", (pair.t_left + pair.t_right) / 2, pair.skew_ms, L, R)

    def _calibration_frame(self, pair: StereoPair, cfg: AppConfig) -> FrameResult:
        if (self.calib_session is None or self.calib_session.image_size != pair.size
                or self.calib_session.board.cfg != cfg.board):
            self.calib_session = CalibrationSession(Board(cfg.board), pair.size)
        sess = self.calib_session
        with self.timer.stage("detect"):
            chk = sess.evaluate(pair.left, pair.right)
        flash = sess.maybe_auto_capture(chk)
        L, R = pair.left.copy(), pair.right.copy()
        color = (90, 220, 120) if chk.ready else (60, 180, 255)
        draw_detection(L, chk.left, color)
        draw_detection(R, chk.right, color)
        draw_guide(L, sess.current_pose(), chk.view, sess.board, chk.matched)
        if flash:
            self.emit("calib_capture", {"captures": len(sess.captures)})
        return FrameResult(pair.index, "calibration", (pair.t_left + pair.t_right) / 2, pair.skew_ms, L, R,
                           calib_flash=flash)

    def _run_algo(self, algo: str, gl: np.ndarray, gr: np.ndarray, cfg: AppConfig,
                  textured: Optional[np.ndarray] = None) -> AlgoOutput:
        """Match, clean up (see ``refine``), stabilise over time and crop.

        The picture is dense (every surface coloured); readouts and
        evaluations use only pixels backed by a real match.
        """
        r, fc = self.rectifier, cfg.filters
        m = self.matchers[algo]
        need_right = fc.lr_check or fc.wls
        t0 = time.perf_counter()
        with self.timer.stage(f"match_{algo}"):
            raw_l, raw_r = m.compute(gl, gr, with_right=need_right)
        with self.timer.stage(f"filter_{algo}"):
            show, support = refine(raw_l, raw_r, gl, fc, self.num_disparities,
                                   self.wls[algo] if fc.wls else None, textured)
            if fc.temporal:
                show = self.temporal[algo](show, fc.temporal_alpha, fc.temporal_reset_px, fc.temporal_hold_frames)
            cx = self.crop_x
            if cx:
                show = show[:, cx:]
                support = support[:, cx:]
            meas = np.where(support, show, np.nan).astype(np.float32)
        ms = (time.perf_counter() - t0) * 1000.0
        with self.timer.stage(f"depth_{algo}"):
            depth_fill = disparity_to_depth(np.ascontiguousarray(show), r.f, r.baseline)
            depth = np.where(support, depth_fill, np.nan).astype(np.float32)
            color = self.colormapper(np.ascontiguousarray(show), r.f, r.baseline, cfg.display.z_min_m,
                                     cfg.display.z_max_m, cfg.display.colormap)
        valid_map = support if cx else support[:, self.num_disparities:]
        valid = float(np.count_nonzero(valid_map) / max(valid_map.size, 1))
        return AlgoOutput(meas, depth, color, valid, depth_fill, ms)

    def _depth_frame(self, pair: StereoPair, cfg: AppConfig) -> FrameResult:
        r = self.rectifier
        with self.timer.stage("rectify"):
            L, R = r.rectify(pair.left, pair.right)
            gl = cv2.cvtColor(L, cv2.COLOR_BGR2GRAY)
            gr = cv2.cvtColor(R, cv2.COLOR_BGR2GRAY)
        if self._reset_temporal:
            self._reset_temporal = False
            for t in self.temporal.values():
                t.reset()
        mode = cfg.processing.mode
        job = self.eval_job  # read once: a job started mid-frame waits for the next frame
        algos = list(ALGOS) if (mode == "compare" or job) else [mode]
        textured = None
        if cfg.filters.texture_min > 0:
            with self.timer.stage("texture"):
                textured = texture_mask(gl, max(cfg.sgbm.block_size, 5), cfg.filters.texture_min)
        if len(algos) == 2:
            futs = {a: self.pool.submit(self._run_algo, a, gl, gr, cfg, textured) for a in algos}
            outs = {a: f.result() for a, f in futs.items()}
        else:
            outs = {algos[0]: self._run_algo(algos[0], gl, gr, cfg, textured)}

        res = FrameResult(pair.index, "depth", (pair.t_left + pair.t_right) / 2, pair.skew_ms, L, R, outs,
                          self.geometry())

        now = time.perf_counter()
        if now - self._health_t > cfg.processing.health_interval_s and (
                self._health_fut is None or self._health_fut.done()):
            # runs off the processing thread so it can't cause a stutter
            self._health_t = now
            self._health_fut = self._bg.submit(self._health_task, gl.copy(), gr.copy(), cfg)

        if self._figure_requested and not self.figures_busy:
            self._figure_requested = False
            self.figures_busy = True
            self._bg.submit(ex.capture_figures, self, pair, L, R, gl, gr, outs, cfg)

        if pair.gt_depth is not None and r.identity:
            gt = pair.gt_depth
            if gt.shape[1] != r.size[0]:
                gt = cv2.resize(gt, r.size, interpolation=cv2.INTER_NEAREST)
            gt = gt[:, self.crop_x:]
            res.gt_depth = gt
            for a, o in outs.items():
                m = ~np.isnan(o.depth)
                if not self.crop_x:
                    m[:, : self.num_disparities] = False
                if m.any():
                    rel = np.abs(o.depth[m] - gt[m]) / gt[m]
                    res.gt[a] = {"median_rel_err": float(np.median(rel)), "bad_5pct": float((rel > 0.05).mean()),
                                 "valid_frac": o.valid_frac}

        if job is not None:
            ex.collect_trial_frame(job, outs, self.crop_x, r.size[0])
            if job.collected >= job.frames:
                self.eval_job = None
                self._finish_eval(job, cfg, res)
        return res

    def _health_task(self, gl: np.ndarray, gr: np.ndarray, cfg: AppConfig):
        try:
            self.health = self.monitor.check(gl, gr)
            src = self.source
            if (self.health.get("status") == "swapped" and cfg.processing.auto_swap
                    and src is not None and src.kind == "live"):
                src.swap = not src.swap
                self.store.update({"camera": {"swap_lr": src.swap}})
                self._reset_temporal = True
                self.emit("toast", {"level": "warning",
                                    "message": "Left and right cameras were swapped. Fixed automatically."})
        except Exception:
            log.exception("health check")

    def latest_result(self) -> Optional[FrameResult]:
        with self._latest_lock:
            return self.latest

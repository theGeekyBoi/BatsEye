"""Interactive stereo calibration: guided capture, solving and graded checks.

Capture is guided: the wizard shows one target pose at a time (see guide.py)
and captures automatically when the board matches it and is still. After the
guided poses, extra free-form captures are still accepted.

Solving grades the result (Excellent / Good / Usable / Poor) instead of a
strict pass/fail, and if the result is below Good it drops the worst views one
at a time while that improves it, so one blurry capture can't sink the run.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Optional

import cv2
import numpy as np

from .board import Board, Detection
from .guide import POSES, BoardView, Pose, board_view, match
from .model import StereoCalibration

GRID = (8, 6)  # coverage heatmap cells (x, y)
MIN_COMMON = 10  # corners both cameras must see for a stereo view
# "Still" = mean corner motion between consecutive frames below this fraction
# of the image width (2.6 px at 640, 5 px at 1280): holdable by hand, still sharp.
STILL_FRAC = 0.004
NOVEL_FRAC = 0.05  # free mode: mean corner shift vs. every earlier capture, fraction of width
AUTO_INTERVAL_S = 0.8
MIN_VIEWS = 8

GRADES = ("Poor", "Usable", "Good", "Excellent")
# thresholds for Excellent / Good / Usable
TIERS = {"px": (0.5, 1.0, 1.5), "mm": (2.0, 4.0, 8.0)}


def tier(value: float, unit: str) -> int:
    t = TIERS[unit]
    return 3 if value < t[0] else 2 if value < t[1] else 1 if value < t[2] else 0


@dataclass
class FrameCheck:
    left: Optional[Detection]
    right: Optional[Detection]
    common: int = 0
    still: bool = False
    novel: bool = False
    ready: bool = False
    hint: str = ""
    view: Optional[BoardView] = None
    matched: bool = False


@dataclass
class Capture:
    left: Detection
    right: Detection
    pose: Optional[str] = None  # guided pose key, if it was captured for one


@dataclass
class SolveResult:
    calibration: Optional[StereoCalibration]
    checks: list = field(default_factory=list)
    per_view: list = field(default_factory=list)
    used_views: int = 0
    rejected_views: int = 0
    error: str = ""
    rank: int = -1
    kept: list = field(default_factory=list)  # indices of the captures actually used
    pruned: int = 0  # views removed afterwards to improve the grade

    @property
    def passed(self) -> bool:
        """Usable or better."""
        return self.calibration is not None and self.rank >= 1

    @property
    def grade(self) -> str:
        return GRADES[self.rank] if self.rank >= 0 else "Failed"

    @property
    def score(self) -> float:
        return float(self.calibration.rms_stereo) if self.calibration is not None else 1e9

    def summary(self) -> dict:
        return {
            "ok": self.calibration is not None,
            "passed": self.passed,
            "grade": self.grade,
            "rank": self.rank,
            "error": self.error,
            "checks": self.checks,
            "used_views": self.used_views,
            "rejected_views": self.rejected_views,
            "pruned": self.pruned,
            "calibration": self.calibration.summary() if self.calibration else None,
        }


class CalibrationSession:
    def __init__(self, board: Board, image_size: tuple[int, int]):
        self.board = board
        self.image_size = image_size
        self.captures: list[Capture] = []
        self.cov_left = np.zeros((GRID[1], GRID[0]), np.int32)
        self.cov_right = np.zeros((GRID[1], GRID[0]), np.int32)
        self._prev: Optional[Detection] = None
        self._last_capture_t = 0.0
        self.auto = True
        self.last_check: Optional[FrameCheck] = None
        self.result: Optional[SolveResult] = None
        self.skipped: set[str] = set()
        self.solving = False
        self.hold = False  # no auto-capture (e.g. while the result screen is open)

    # ------------------------------------------------------------- guide
    @property
    def done_poses(self) -> set[str]:
        return {c.pose for c in self.captures if c.pose}

    def current_pose(self) -> Optional[Pose]:
        done, skipped = self.done_poses, self.skipped
        for p in POSES:
            if p.key not in done and p.key not in skipped:
                return p
        return None

    def skip(self) -> None:
        p = self.current_pose()
        if p is not None:
            self.skipped.add(p.key)

    def guide_status(self) -> dict:
        done, cur = self.done_poses, self.current_pose()
        poses = []
        for i, p in enumerate(POSES):
            state = "done" if p.key in done else "skipped" if p.key in self.skipped else \
                "current" if cur is not None and p.key == cur.key else "todo"
            poses.append({"key": p.key, "n": i + 1, "title": p.title, "state": state})
        return {
            "poses": poses,
            "total": len(POSES),
            "done": len(done),
            "complete": cur is None,
            "current": None if cur is None else {"key": cur.key, "title": cur.title, "instruction": cur.instruction,
                                                 "n": POSES.index(cur) + 1},
        }

    # ------------------------------------------------------------ capture
    def evaluate(self, left: np.ndarray, right: np.ndarray) -> FrameCheck:
        dl = self.board.detect(left)
        dr = self.board.detect(right)
        chk = FrameCheck(dl, dr)
        pose = self.current_pose()
        chk.view = board_view(dl, self.board, self.image_size) if dl is not None else None
        if pose is not None:
            chk.matched, pose_hint = match(pose, chk.view)
        still_prev, self._prev = self._prev, dl

        if dl is None and dr is None:
            chk.hint = (pose.instruction if pose else "Hold the board 30-70 cm from the cameras.") + \
                "  (Neither camera sees the board yet.)"
        elif dl is None:
            chk.hint = "Only the RIGHT camera sees the board. Move it toward the middle of the screen."
        elif pose is not None and not chk.matched:
            chk.hint = pose_hint
        elif dr is None:
            chk.hint = "In position, but the RIGHT camera can't see the board. Move it slightly toward the centre."
        else:
            chk.common = int(len(np.intersect1d(dl.ids.ravel(), dr.ids.ravel())))
            chk.still = self._motion(dl, still_prev) < STILL_FRAC * self.image_size[0]
            chk.novel = pose is not None or self._novelty(dl) > NOVEL_FRAC * self.image_size[0]
            if chk.common < MIN_COMMON:
                chk.hint = "Both cameras need to see more of the board. Move it a little toward the centre."
            elif not chk.still:
                chk.hint = "Hold still..."
            elif not chk.novel:
                chk.hint = "Already captured this pose. Move or tilt the board to a new position."
            else:
                chk.ready = True
                chk.hint = "Hold still: capturing"
        self.last_check = chk
        return chk

    def maybe_auto_capture(self, chk: FrameCheck) -> bool:
        if self.auto and not self.hold and chk.ready and time.monotonic() - self._last_capture_t > AUTO_INTERVAL_S:
            return self.add(chk)
        return False

    def add(self, chk: FrameCheck) -> bool:
        if chk.left is None or chk.right is None:
            return False
        if not chk.common:
            chk.common = int(len(np.intersect1d(chk.left.ids.ravel(), chk.right.ids.ravel())))
        if chk.common < MIN_COMMON:
            return False
        pose = self.current_pose()
        self.captures.append(Capture(chk.left, chk.right, pose.key if pose else None))
        self._accumulate(self.cov_left, chk.left)
        self._accumulate(self.cov_right, chk.right)
        self._last_capture_t = time.monotonic()
        self.result = None
        return True

    def undo(self) -> None:
        if self.captures:
            self.captures.pop()
            self._rebuild_coverage()
            self.result = None

    def reset(self) -> None:
        self.__init__(self.board, self.image_size)

    def _rebuild_coverage(self) -> None:
        self.cov_left[:] = 0
        self.cov_right[:] = 0
        for c in self.captures:
            self._accumulate(self.cov_left, c.left)
            self._accumulate(self.cov_right, c.right)

    def _accumulate(self, cov: np.ndarray, det: Detection) -> None:
        w, h = self.image_size
        pts = det.corners.reshape(-1, 2)
        gx = np.clip((pts[:, 0] / w * GRID[0]).astype(int), 0, GRID[0] - 1)
        gy = np.clip((pts[:, 1] / h * GRID[1]).astype(int), 0, GRID[1] - 1)
        np.add.at(cov, (gy, gx), 1)

    @staticmethod
    def _motion(a: Detection, b: Optional[Detection]) -> float:
        if b is None:
            return 1e9
        da, db = a.as_dict(), b.as_dict()
        shared = set(da) & set(db)
        if len(shared) < 6:
            return 1e9
        return float(np.mean([np.linalg.norm(da[i] - db[i]) for i in shared]))

    def _novelty(self, det: Detection) -> float:
        if not self.captures:
            return 1e9
        d = det.as_dict()
        best = 1e9
        for c in self.captures:
            e = c.left.as_dict()
            shared = set(d) & set(e)
            if len(shared) < 6:
                continue
            best = min(best, float(np.mean([np.linalg.norm(d[i] - e[i]) for i in shared])))
        return best

    def coverage(self) -> dict:
        def norm(c):
            m = max(1, int(c.max()))
            return (c / m).round(3).tolist()

        def frac(c):
            return float((c > 0).mean())

        return {
            "grid": list(GRID),
            "left": norm(self.cov_left),
            "right": norm(self.cov_right),
            "left_frac": frac(self.cov_left),
            "right_frac": frac(self.cov_right),
        }

    def status(self) -> dict:
        chk = self.last_check
        return {
            "captures": len(self.captures),
            "min_views": MIN_VIEWS,
            "auto": self.auto,
            "hint": chk.hint if chk else "Waiting for frames",
            "ready": bool(chk and chk.ready),
            "matched": bool(chk and chk.matched),
            "left_sees": bool(chk and chk.left),
            "right_sees": bool(chk and chk.right),
            "left_corners": chk.left.count if chk and chk.left else 0,
            "right_corners": chk.right.count if chk and chk.right else 0,
            "common": chk.common if chk else 0,
            "board_corners": self.board.n_corners,
            "coverage": self.coverage(),
            "guide": self.guide_status(),
            "solving": self.solving,
            "result": self.result.summary() if self.result else None,
        }

    # -------------------------------------------------------------- solve
    def solve(self, ruler_baseline_mm: Optional[float] = None) -> SolveResult:
        self.solving = True
        try:
            self.result = solve_best(self.board, self.captures, self.image_size, ruler_baseline_mm)
        finally:
            self.solving = False
        return self.result


def solve_best(board: Board, captures: list[Capture], size: tuple[int, int],
               ruler_baseline_mm: Optional[float] = None) -> SolveResult:
    """Solve, then while the grade is below Good, drop the single worst view
    and solve again (up to a quarter of the views). Keeps the best result."""
    current = list(range(len(captures)))
    best = solve_stereo(board, captures, size, ruler_baseline_mm, current)
    if best.calibration is None:
        return best
    max_drop = max(2, len(captures) // 4)
    dropped: list[int] = []
    trial = best
    while trial.calibration is not None and best.rank < 2 and len(dropped) < max_drop and len(current) > 10:
        worst_view = max(range(len(trial.per_view)),
                         key=lambda k: max(trial.per_view[k]["left"], trial.per_view[k]["right"]))
        drop = trial.kept[worst_view]
        current = [i for i in current if i != drop]
        dropped.append(drop)
        trial = solve_stereo(board, captures, size, ruler_baseline_mm, current)
        if trial.calibration is not None and (trial.rank > best.rank or
                                              (trial.rank == best.rank and trial.score < best.score)):
            best = trial
            best.pruned = len(dropped)
    best.rejected_views = len(captures) - best.used_views
    return best


def _mono(board: Board, dets: list[Detection], size) -> tuple[float, np.ndarray, np.ndarray, np.ndarray]:
    objs = [board.object_points(d.ids) for d in dets]
    imgs = [d.corners for d in dets]
    rms, K, D, _, _, _, _, per_view = cv2.calibrateCameraExtended(objs, imgs, size, None, None)
    return float(rms), K, D, per_view.ravel()


def solve_stereo(board: Board, captures: list[Capture], size: tuple[int, int],
                 ruler_baseline_mm: Optional[float] = None, use: Optional[list[int]] = None) -> SolveResult:
    """One solve over captures[use]. ``kept`` in the result indexes ``captures``."""
    idx = list(range(len(captures))) if use is None else list(use)
    if len(idx) < MIN_VIEWS:
        return SolveResult(None, error=f"Need at least {MIN_VIEWS} captures (have {len(idx)})")
    try:
        # 1) per-camera intrinsics, then drop outlier views and solve again
        rms_l, K1, D1, pv_l = _mono(board, [captures[i].left for i in idx], size)
        rms_r, K2, D2, pv_r = _mono(board, [captures[i].right for i in idx], size)
        worst = np.maximum(pv_l, pv_r)
        limit = max(3.0 * float(np.median(worst)), 0.75)
        keep = [i for i, e in zip(idx, worst) if e <= limit]
        if len(keep) < len(idx) and len(keep) >= MIN_VIEWS:
            idx = keep
            rms_l, K1, D1, pv_l = _mono(board, [captures[i].left for i in idx], size)
            rms_r, K2, D2, pv_r = _mono(board, [captures[i].right for i in idx], size)

        # 2) joint refinement of both cameras' intrinsics and the extrinsics from
        #    corners seen by both cameras. Fixing intrinsics at their mono
        #    estimates biased the baseline by up to ~3.5% on some pose sets in
        #    the virtual-rig tests; joint refinement stayed within 0.1 mm.
        objs, il, ir, kept, kept_pv = [], [], [], [], []
        for k, i in enumerate(idx):
            dl, dr = captures[i].left.as_dict(), captures[i].right.as_dict()
            shared = sorted(set(dl) & set(dr))
            if len(shared) < MIN_COMMON:
                continue
            ids = np.array(shared, np.int32)
            objs.append(board.object_points(ids))
            il.append(np.array([dl[j] for j in shared], np.float32).reshape(-1, 1, 2))
            ir.append(np.array([dr[j] for j in shared], np.float32).reshape(-1, 1, 2))
            kept.append(i)
            kept_pv.append({"left": float(pv_l[k]), "right": float(pv_r[k])})
        if len(objs) < MIN_VIEWS:
            return SolveResult(None, error=f"Only {len(objs)} views where both cameras saw enough of the board")
        crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 200, 1e-7)
        rms_s, K1, D1, K2, D2, R, T, _, _ = cv2.stereoCalibrate(
            objs, il, ir, K1, D1, K2, D2, size, flags=cv2.CALIB_USE_INTRINSIC_GUESS, criteria=crit
        )
        calib = StereoCalibration(size, K1, D1, K2, D2, R, T.reshape(3, 1), rms_l, rms_r, float(rms_s),
                                  n_views=len(objs), square_mm=board.cfg.square_mm)

        # 3) rectification check: matched corners must land on the same row
        R1, R2, P1, P2, *_ = cv2.stereoRectify(K1, D1, K2, D2, size, R, T, flags=cv2.CALIB_ZERO_DISPARITY, alpha=0)
        dys = []
        for a, b in zip(il, ir):
            ra = cv2.undistortPoints(a, K1, D1, R=R1, P=P1).reshape(-1, 2)
            rb = cv2.undistortPoints(b, K2, D2, R=R2, P=P2).reshape(-1, 2)
            dys.append(np.abs(ra[:, 1] - rb[:, 1]))
        row_err = float(np.mean(np.concatenate(dys)))

        def check(name, value, unit, detail="", required=True):
            r = tier(value, unit)
            t = TIERS[unit]
            return {"name": name, "value": float(value), "unit": unit, "limit": t[1], "tiers": list(t),
                    "rank": r, "grade": GRADES[r], "pass": r >= 2, "required": required, "detail": detail}

        checks = [
            check("Stereo reprojection error", rms_s, "px",
                  "How well both cameras' views of the board fit the calibrated model."),
            check("Row alignment after rectification", row_err, "px",
                  "The same point must land on the same row in both images; depth depends on it."),
            check("Left camera fit", rms_l, "px"),
            check("Right camera fit", rms_r, "px"),
        ]
        b_mm = calib.baseline_m * 1000
        if ruler_baseline_mm:
            diff = abs(b_mm - ruler_baseline_mm)
            # informational: a hand measurement between lens centres is rarely better than a few mm
            checks.append(check("Camera spacing vs ruler", diff, "mm",
                                f"computed {b_mm:.1f} mm, ruler {ruler_baseline_mm:.1f} mm", required=False))
        if not 20 <= b_mm <= 400:
            checks.append({"name": "Camera spacing looks wrong", "value": b_mm, "unit": "mm", "limit": None,
                           "rank": 0, "grade": "Poor", "pass": False, "required": True,
                           "detail": f"{b_mm:.0f} mm is unusual for a webcam pair. Check the square size on the "
                                     f"Set up screen ({board.cfg.square_mm:.2f} mm now) matches your printed board."})
        elif not ruler_baseline_mm:
            checks.append({"name": "Camera spacing (measured by calibration)", "value": b_mm, "unit": "mm",
                           "limit": None, "pass": True, "required": False, "rank": None, "grade": "info",
                           "detail": "Enter a ruler measurement to check it."})
        rank = min(c["rank"] for c in checks if c.get("required", True))
        calib.checks = checks
        return SolveResult(calib, checks, kept_pv, used_views=len(objs), rejected_views=len(captures) - len(objs),
                           rank=rank, kept=kept)
    except cv2.error as exc:
        return SolveResult(None, error=f"OpenCV could not solve: {exc.err if hasattr(exc, 'err') else exc}")

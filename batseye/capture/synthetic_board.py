"""A virtual ChArUco board seen by two virtual cameras with lens distortion.

Used by the calibration tests (calibration must recover the known baseline)
and as a "rehearsal" source to try the calibration wizard without a printed
board: ``python -m batseye --source synthetic-board``.
"""
from __future__ import annotations

import time
from typing import Optional

import cv2
import numpy as np

from ..calib.board import Board
from ..calib.guide import POSES, Pose
from ..config import CalibrationBoardConfig
from .sources import StereoPair, StereoSource

PX_PER_SQUARE = 120


def rodrigues(rx: float, ry: float, rz: float) -> np.ndarray:
    return cv2.Rodrigues(np.radians([rx, ry, rz]).reshape(3, 1))[0]


class VirtualStereoRig:
    def __init__(self, size=(1280, 720), f=900.0, baseline=0.10,
                 dist=(-0.08, 0.03, 0.0005, -0.0004, 0.0), yaw_deg=0.8, pitch_deg=-0.3):
        w, h = size
        self.size = size
        self.K1 = np.array([[f, 0, w / 2 - 3.5], [0, f * 1.002, h / 2 + 2.0], [0, 0, 1]], np.float64)
        self.K2 = np.array([[f * 0.995, 0, w / 2 + 4.0], [0, f * 0.997, h / 2 - 3.0], [0, 0, 1]], np.float64)
        self.D1 = np.array(dist, np.float64).reshape(1, 5)
        self.D2 = (np.array(dist, np.float64) * np.array([1.1, 0.9, 1, 1, 1])).reshape(1, 5)
        self.R = rodrigues(pitch_deg, yaw_deg, 0.2)  # right camera rotation relative to left
        self.T = np.array([[-baseline], [0.0012], [0.0008]])
        self._rays = [self._ray_grid(self.K1, self.D1), self._ray_grid(self.K2, self.D2)]

    def _ray_grid(self, K, D):
        w, h = self.size
        u, v = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
        pts = np.stack([u.ravel(), v.ravel()], 1).reshape(-1, 1, 2)
        und = cv2.undistortPoints(pts, K, D).reshape(h, w, 2)
        return und[..., 0], und[..., 1]

    def render(self, board_img: np.ndarray, m_per_px: float, Rb: np.ndarray, tb: np.ndarray, cam: int) -> np.ndarray:
        """Board pose (Rb, tb) is in LEFT camera coordinates."""
        if cam == 1:
            Rb = self.R @ Rb
            tb = self.R @ tb + self.T
        xr, yr = self._rays[cam]
        n = Rb[:, 2]
        denom = n[0] * xr + n[1] * yr + n[2]
        with np.errstate(divide="ignore", invalid="ignore"):
            lam = float(n @ tb.ravel()) / denom
        Pc = np.stack([lam * xr - tb[0, 0], lam * yr - tb[1, 0], lam - tb[2, 0]], -1)
        Pb = Pc @ Rb  # R^T * (P - t)
        mx = (Pb[..., 0] / m_per_px).astype(np.float32)
        my = (Pb[..., 1] / m_per_px).astype(np.float32)
        img = cv2.remap(board_img, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=110)
        img[~np.isfinite(lam) | (lam <= 0)] = 110
        return img


def random_poses(n: int, board_w: float, board_h: float, seed: int = 3):
    rng = np.random.default_rng(seed)
    poses = []
    for _ in range(n):
        z = rng.uniform(0.45, 1.1)
        rx, ry, rz = rng.uniform(-35, 35), rng.uniform(-35, 35), rng.uniform(-15, 15)
        R = rodrigues(rx, ry, rz)
        # centre the board on a random point of the field of view
        cx, cy = rng.uniform(-0.35, 0.35) * z, rng.uniform(-0.2, 0.2) * z
        centre = np.array([board_w / 2, board_h / 2, 0.0])
        t = np.array([[cx], [cy], [z]]) - (R @ centre).reshape(3, 1)
        poses.append((R, t))
    return poses


def guided_pose(pose: Pose, rig: "VirtualStereoRig", board: Board, rng=None, tilt_deg: float = 32.0):
    """Board pose (R, t in left-camera coordinates) that satisfies a guided target."""
    rng = rng or np.random.default_rng(0)
    w, h = rig.size
    W = board.cfg.squares_x * board.square_m
    Hb = board.cfg.squares_y * board.square_m
    ry = tilt_deg * pose.yaw  # +: screen-left edge further away
    rx = -tilt_deg * pose.pitch  # +pitch: top edge further away
    ry += rng.uniform(-4, 4)
    rx += rng.uniform(-4, 4)
    rz = rng.uniform(-6, 6)
    R = rodrigues(rx, ry, rz)
    size = (pose.size_lo + pose.size_hi) / 2 + rng.uniform(-0.03, 0.03)
    foreshort = np.cos(np.radians(abs(ry)))
    f = rig.K1[0, 0]
    z = f * W * foreshort / (size * w)
    u = (pose.cx + rng.uniform(-0.03, 0.03)) * w
    v = (pose.cy + rng.uniform(-0.03, 0.03)) * h
    ray = np.linalg.inv(rig.K1) @ np.array([u, v, 1.0])
    centre = ray * z
    t = centre.reshape(3, 1) - R @ np.array([[W / 2], [Hb / 2], [0.0]])
    return R, t


class SyntheticBoardSource(StereoSource):
    kind = "synthetic-board"

    def __init__(self, board_cfg: Optional[CalibrationBoardConfig] = None, fps: float = 15.0, hold_s: float = 1.6,
                 move_s: float = 0.8, realtime: bool = True):
        self.board = Board(board_cfg or CalibrationBoardConfig())
        self.img = self.board.render(PX_PER_SQUARE)
        self.m_per_px = self.board.square_m / PX_PER_SQUARE
        self.rig = VirtualStereoRig()
        bw = self.board.cfg.squares_x * self.board.square_m
        bh = self.board.cfg.squares_y * self.board.square_m
        # follow the wizard's guided targets (twice, with different jitter), then random poses
        rng = np.random.default_rng(5)
        self.poses = [guided_pose(p, self.rig, self.board, rng) for _ in range(2) for p in POSES]
        self.poses += random_poses(20, bw, bh)
        self.fps, self.hold, self.move, self.realtime = fps, hold_s, move_s, realtime
        self._index = 0
        self._next_t = 0.0

    def pose_at(self, t: float):
        period = self.hold + self.move
        k = int(t // period) % len(self.poses)
        phase = t % period
        R0, t0 = self.poses[k]
        if phase < self.hold:
            return R0, t0
        R1, t1 = self.poses[(k + 1) % len(self.poses)]
        a = (phase - self.hold) / self.move
        r0, r1 = cv2.Rodrigues(R0)[0], cv2.Rodrigues(R1)[0]
        return cv2.Rodrigues((1 - a) * r0 + a * r1)[0], (1 - a) * t0 + a * t1

    def read(self, timeout: float = 1.0) -> Optional[StereoPair]:
        if self.realtime:
            now = time.perf_counter()
            if self._next_t > now:
                time.sleep(self._next_t - now)
            self._next_t = max(self._next_t, time.perf_counter()) + 1.0 / self.fps
        R, t = self.pose_at(self._index / self.fps)
        imgs = [cv2.cvtColor(self.rig.render(self.img, self.m_per_px, R, t, c), cv2.COLOR_GRAY2BGR) for c in (0, 1)]
        self._index += 1
        ts = time.perf_counter()
        return StereoPair(imgs[0], imgs[1], ts, ts, self._index)

    def info(self) -> dict:
        return {"kind": self.kind, "status": "ok", "fps": self.fps, "error": "",
                "true_baseline_mm": float(np.linalg.norm(self.rig.T) * 1000)}

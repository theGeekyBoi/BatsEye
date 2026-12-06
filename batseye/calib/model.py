"""Stereo calibration data, persistence and rectification."""
from __future__ import annotations

import datetime as _dt
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import cv2
import numpy as np


@dataclass
class StereoCalibration:
    image_size: tuple[int, int]  # (width, height) of the camera frames
    K1: np.ndarray
    D1: np.ndarray
    K2: np.ndarray
    D2: np.ndarray
    R: np.ndarray
    T: np.ndarray  # metres, right camera relative to left
    rms_left: float = 0.0
    rms_right: float = 0.0
    rms_stereo: float = 0.0
    created: str = field(default_factory=lambda: _dt.datetime.now().isoformat(timespec="seconds"))
    source: str = "charuco"
    checks: list = field(default_factory=list)
    n_views: int = 0
    square_mm: float = 0.0  # board square size used; 0 = unknown (older files)

    @property
    def baseline_m(self) -> float:
        return float(np.linalg.norm(self.T))

    # ------------------------------------------------------------------ io
    def save(self, path: Path | str) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        fs = cv2.FileStorage(str(path), cv2.FILE_STORAGE_WRITE)
        fs.write("image_width", int(self.image_size[0]))
        fs.write("image_height", int(self.image_size[1]))
        for name in ("K1", "D1", "K2", "D2", "R", "T"):
            fs.write(name, np.asarray(getattr(self, name), dtype=np.float64))
        fs.write("rms_left", float(self.rms_left))
        fs.write("rms_right", float(self.rms_right))
        fs.write("rms_stereo", float(self.rms_stereo))
        fs.write("created", self.created)
        fs.write("source", self.source)
        fs.write("n_views", int(self.n_views))
        fs.write("square_mm", float(self.square_mm))
        fs.write("checks_json", json.dumps(self.checks))
        fs.release()
        return path

    @classmethod
    def load(cls, path: Path | str) -> "StereoCalibration":
        fs = cv2.FileStorage(str(path), cv2.FILE_STORAGE_READ)
        if not fs.isOpened():
            raise FileNotFoundError(path)

        def mat(n):
            return fs.getNode(n).mat()

        def num(n, default=0.0):
            node = fs.getNode(n)
            return default if node.empty() else node.real()

        def text(n, default=""):
            node = fs.getNode(n)
            return default if node.empty() else node.string()

        calib = cls(
            image_size=(int(num("image_width")), int(num("image_height"))),
            K1=mat("K1"), D1=mat("D1"), K2=mat("K2"), D2=mat("D2"), R=mat("R"),
            T=mat("T").reshape(3, 1),
            rms_left=num("rms_left"), rms_right=num("rms_right"), rms_stereo=num("rms_stereo"),
            created=text("created"), source=text("source", "charuco"),
            n_views=int(num("n_views")),
            square_mm=float(num("square_mm", 0.0)),
        )
        cj = text("checks_json")
        if cj:
            try:
                calib.checks = json.loads(cj)
            except json.JSONDecodeError:
                pass
        fs.release()
        return calib

    @classmethod
    def ideal(cls, size: tuple[int, int], f_px: float, baseline_m: float) -> "StereoCalibration":
        """Perfect pinhole pair (used by the synthetic source and tests)."""
        w, h = size
        K = np.array([[f_px, 0, (w - 1) / 2], [0, f_px, (h - 1) / 2], [0, 0, 1]], dtype=np.float64)
        return cls(
            image_size=size, K1=K.copy(), D1=np.zeros((1, 5)), K2=K.copy(), D2=np.zeros((1, 5)),
            R=np.eye(3), T=np.array([[-baseline_m], [0.0], [0.0]]), source="synthetic",
        )

    def summary(self) -> dict:
        return {
            "loaded": True,
            "image_size": list(self.image_size),
            "baseline_m": self.baseline_m,
            "f_px": float(self.K1[0, 0]),
            "rms_left": self.rms_left,
            "rms_right": self.rms_right,
            "rms_stereo": self.rms_stereo,
            "created": self.created,
            "source": self.source,
            "n_views": self.n_views,
            "square_mm": self.square_mm,
            "checks": self.checks,
        }

    @property
    def swapped(self) -> bool:
        """True when the "left" camera of this calibration is really on the right.

        For a correctly ordered pair the right camera sits at negative x in the
        left camera's frame (T_x < 0). A positive T_x means the two video
        streams were in swapped order while calibrating.
        """
        return float(np.asarray(self.T).reshape(-1)[0]) > 0

    def flipped(self) -> "StereoCalibration":
        """The same calibration with the roles of the two cameras exchanged."""
        import copy
        c = copy.copy(self)
        R = np.asarray(self.R, np.float64)
        T = np.asarray(self.T, np.float64).reshape(3, 1)
        c.K1, c.K2 = self.K2, self.K1
        c.D1, c.D2 = self.D2, self.D1
        c.rms_left, c.rms_right = self.rms_right, self.rms_left
        c.R = R.T.copy()
        c.T = -R.T @ T
        return c

    def rescaled(self, square_mm: float) -> "StereoCalibration":
        """Same calibration with the board square size corrected. Only the
        camera spacing (T) depends on it, linearly, so no recapture is needed."""
        import copy
        if not self.square_mm or not square_mm or abs(square_mm / self.square_mm - 1) < 1e-4:
            return self
        c = copy.copy(self)
        c.T = self.T * (square_mm / self.square_mm)
        c.square_mm = square_mm
        return c

    def rectifier(self, proc_width: int) -> "Rectifier":
        return Rectifier(self, proc_width)


class Rectifier:
    """Precomputed undistort + rectify + resize maps for one processing width.

    ``remap`` with fixed-point ``CV_16SC2`` maps does all three in one pass.
    """

    def __init__(self, calib: StereoCalibration, proc_width: int):
        self.calib = calib
        w, h = calib.image_size
        s = proc_width / float(w)
        self.scale = s
        self.size = (int(proc_width), int(round(h * s)))
        # An ideal pair (synthetic source) is already rectified: just resize.
        self.identity = calib.source == "synthetic"

        if self.identity:
            K = calib.K1
            self.f = float(K[0, 0]) * s
            self.cx = (float(K[0, 2]) + 0.5) * s - 0.5
            self.cy = (float(K[1, 2]) + 0.5) * s - 0.5
            self.baseline = calib.baseline_m
            self.maps = None
            self.valid_roi = (0, 0, w, h)
            return

        R1, R2, P1, P2, Q, roi1, roi2 = cv2.stereoRectify(
            calib.K1, calib.D1, calib.K2, calib.D2, (w, h), calib.R, calib.T,
            flags=cv2.CALIB_ZERO_DISPARITY, alpha=0,
        )
        P1s, P2s = P1.copy(), P2.copy()
        P1s[:2, :] *= s
        P2s[:2, :] *= s
        self.R1, self.R2, self.P1, self.P2 = R1, R2, P1s, P2s
        self.f = float(P1s[0, 0])
        self.cx, self.cy = float(P1s[0, 2]), float(P1s[1, 2])
        self.baseline = float(-P2s[0, 3] / P2s[0, 0])
        m1 = cv2.initUndistortRectifyMap(calib.K1, calib.D1, R1, P1s[:, :3], self.size, cv2.CV_16SC2)
        m2 = cv2.initUndistortRectifyMap(calib.K2, calib.D2, R2, P2s[:, :3], self.size, cv2.CV_16SC2)
        self.maps = (m1, m2)
        self.valid_roi = roi1

    def rectify(self, left: np.ndarray, right: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        if self.maps is None:
            if left.shape[1] != self.size[0]:
                left = cv2.resize(left, self.size, interpolation=cv2.INTER_AREA)
                right = cv2.resize(right, self.size, interpolation=cv2.INTER_AREA)
            return left, right
        (m1x, m1y), (m2x, m2y) = self.maps
        return (
            cv2.remap(left, m1x, m1y, cv2.INTER_LINEAR),
            cv2.remap(right, m2x, m2y, cv2.INTER_LINEAR),
        )

    def info(self) -> dict:
        return {
            "proc_size": list(self.size),
            "f_px": self.f,
            "baseline_m": self.baseline,
            "cx": self.cx,
            "cy": self.cy,
        }


def default_calibration_path(calib_dir: Path, size: tuple[int, int]) -> Path:
    return calib_dir / f"stereo_{size[0]}x{size[1]}.yaml"


def find_calibration(calib_dir: Path, size: tuple[int, int], override: Optional[str] = None) -> Optional[Path]:
    if override:
        p = Path(override)
        return p if p.exists() else None
    p = default_calibration_path(calib_dir, size)
    return p if p.exists() else None

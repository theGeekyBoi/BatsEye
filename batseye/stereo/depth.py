"""Depth from disparity, colourisation and point readouts."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import cv2
import numpy as np

COLORMAPS = {
    "turbo": cv2.COLORMAP_TURBO,
    "cividis": cv2.COLORMAP_CIVIDIS,
    "viridis": cv2.COLORMAP_VIRIDIS,
    "inferno": cv2.COLORMAP_INFERNO,
}
INVALID_BGR = np.array([38, 36, 34], np.uint8)
MAX_RANGE_M = 50.0


def colormap_lut(name: str) -> np.ndarray:
    """256x3 BGR lookup table."""
    ramp = np.arange(256, dtype=np.uint8).reshape(256, 1)
    return cv2.applyColorMap(ramp, COLORMAPS[name]).reshape(256, 3)


def lut_hex(name: str) -> list[str]:
    return ["#%02x%02x%02x" % (int(r), int(g), int(b)) for b, g, r in colormap_lut(name)]


def disparity_to_depth(d: np.ndarray, f: float, baseline: float) -> np.ndarray:
    """Z = f * B / d. NaN stays NaN; results beyond MAX_RANGE_M are dropped."""
    with np.errstate(divide="ignore", invalid="ignore"):
        z = (f * baseline) / d
    z[(z <= 0) | (z > MAX_RANGE_M)] = np.nan
    return z.astype(np.float32, copy=False)


def depth_to_t(z, z_min: float, z_max: float):
    """Position on the colour scale: 1 at z_min (near), 0 at z_max, log-spaced.

    Log spacing spreads a room's 0.5-5 m evenly across the colours while still
    giving more resolution up close, where stereo is most precise. A FIXED
    range means a colour always means the same distance.
    """
    return np.log(np.asarray(z, np.float64) / z_max) / np.log(z_min / z_max)


class ColorMapper:
    """Disparity -> BGR through two lookup tables (fast: no per-pixel log)."""

    STEPS = 16  # table resolution: 1/16 px, the matchers' native precision
    MAX_D = 512

    def __init__(self):
        self._key = None
        self._table: np.ndarray | None = None
        self._lut: np.ndarray | None = None

    def _build(self, f, baseline, z_min, z_max, name):
        d = np.arange(self.MAX_D * self.STEPS + 1, dtype=np.float64) / self.STEPS
        with np.errstate(divide="ignore"):
            z = (f * baseline) / d
        t = np.clip(depth_to_t(np.maximum(z, 1e-9), z_min, z_max), 0, 1)
        t[0] = 0.0
        self._table = np.round(t * 255).astype(np.uint8)
        self._lut = colormap_lut(name).reshape(256, 1, 3)
        self._key = (f, baseline, z_min, z_max, name)

    def __call__(self, d: np.ndarray, f: float, baseline: float, z_min: float, z_max: float,
                 name: str = "turbo") -> np.ndarray:
        if self._key != (f, baseline, z_min, z_max, name):
            self._build(f, baseline, z_min, z_max, name)
        invalid = np.isnan(d)
        q = np.nan_to_num(d, nan=0.0) * self.STEPS
        np.clip(q, 0, self.MAX_D * self.STEPS, out=q)
        idx = self._table[q.astype(np.int32)]
        out = cv2.applyColorMap(idx, self._lut)
        out[invalid] = INVALID_BGR
        return out


def colorize(d, f, baseline, z_min, z_max, name="turbo"):
    return ColorMapper()(d, f, baseline, z_min, z_max, name)


@dataclass
class Reading:
    x: float
    y: float
    z: float  # distance from the camera plane
    range: float  # straight-line distance
    sigma: float  # 1-sigma uncertainty in z
    valid_frac: float
    u: int
    v: int

    def as_dict(self) -> dict:
        return {k: (None if isinstance(v, float) and not np.isfinite(v) else v) for k, v in self.__dict__.items()}


def read_point(depth: np.ndarray, u: float, v: float, win: int, f: float, baseline: float,
               cx: float, cy: float, sigma_d: float) -> Optional[Reading]:
    """Robust readout at pixel (u, v): median of valid depths in a win x win patch."""
    h, w = depth.shape
    ui, vi = int(round(u)), int(round(v))
    if not (0 <= ui < w and 0 <= vi < h):
        return None
    r = win // 2
    patch = depth[max(0, vi - r): vi + r + 1, max(0, ui - r): ui + r + 1]
    good = patch[~np.isnan(patch)]
    frac = float(good.size) / float(patch.size)
    if good.size == 0:
        return Reading(np.nan, np.nan, np.nan, np.nan, np.nan, 0.0, ui, vi)
    z = float(np.median(good))
    x = (ui - cx) * z / f
    y = (vi - cy) * z / f
    rng = float(np.sqrt(x * x + y * y + z * z))
    sigma = z * z * sigma_d / (f * baseline)
    return Reading(float(x), float(y), z, rng, float(sigma), frac, ui, vi)


def roi_stats(depth: np.ndarray, roi_px: tuple[int, int, int, int]) -> tuple[float, float]:
    """(median depth, valid fraction) inside an ROI given as x0, y0, x1, y1."""
    x0, y0, x1, y1 = roi_px
    patch = depth[y0:y1, x0:x1]
    if patch.size == 0:
        return float("nan"), 0.0
    good = patch[~np.isnan(patch)]
    if good.size == 0:
        return float("nan"), 0.0
    return float(np.median(good)), float(good.size / patch.size)

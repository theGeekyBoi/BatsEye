"""BM and SGBM behind one interface, so the comparison isolates the algorithm."""
from __future__ import annotations

from typing import Optional

import cv2
import numpy as np

from ..config import BMParams, SGBMParams

SGBM_MODES = {
    "sgbm": cv2.StereoSGBM_MODE_SGBM,
    "3way": cv2.StereoSGBM_MODE_SGBM_3WAY,
    "hh": cv2.StereoSGBM_MODE_HH,
    "hh4": cv2.StereoSGBM_MODE_HH4,
}


def _odd(v: int) -> int:
    return int(v) | 1


class Matcher:
    """Wraps an OpenCV stereo matcher plus its right-view twin (for LR / WLS)."""

    name = "base"

    def __init__(self, num_disparities: int):
        self.num_disparities = num_disparities
        self.left: cv2.StereoMatcher
        self._right: Optional[cv2.StereoMatcher] = None

    def right(self) -> cv2.StereoMatcher:
        if self._right is None:
            self._right = cv2.ximgproc.createRightMatcher(self.left)
        return self._right

    def compute(self, gl: np.ndarray, gr: np.ndarray, with_right: bool = False):
        """Returns raw fixed-point disparities (int16, x16) for left [and right]."""
        raw_l = self.left.compute(gl, gr)
        raw_r = self.right().compute(gr, gl) if with_right else None
        return raw_l, raw_r


class BMMatcher(Matcher):
    name = "bm"

    def __init__(self, p: BMParams, num_disparities: int):
        super().__init__(num_disparities)
        m = cv2.StereoBM_create(numDisparities=num_disparities, blockSize=_odd(p.block_size))
        m.setPreFilterType(cv2.StereoBM_PREFILTER_XSOBEL)
        m.setPreFilterSize(_odd(p.pre_filter_size))
        m.setPreFilterCap(p.pre_filter_cap)
        m.setTextureThreshold(p.texture_threshold)
        m.setUniquenessRatio(p.uniqueness_ratio)
        m.setSpeckleWindowSize(p.speckle_window_size)
        # StereoBM applies speckleRange to the x16 fixed-point map; SGBM scales it
        # internally. Config is in pixels for both, so convert here.
        m.setSpeckleRange(int(round(p.speckle_range_px * 16)))
        m.setDisp12MaxDiff(p.disp12_max_diff)
        m.setMinDisparity(0)
        self.left = m


class SGBMMatcher(Matcher):
    name = "sgbm"

    def __init__(self, p: SGBMParams, num_disparities: int, channels: int = 1):
        super().__init__(num_disparities)
        bs = _odd(p.block_size)
        self.left = cv2.StereoSGBM_create(
            minDisparity=0,
            numDisparities=num_disparities,
            blockSize=bs,
            P1=p.p1_factor * channels * bs * bs,
            P2=max(p.p2_factor, p.p1_factor + 1) * channels * bs * bs,
            disp12MaxDiff=p.disp12_max_diff,
            preFilterCap=p.pre_filter_cap,
            uniquenessRatio=p.uniqueness_ratio,
            speckleWindowSize=p.speckle_window_size,
            speckleRange=int(round(p.speckle_range_px)),
            mode=SGBM_MODES[p.mode],
        )


def build_matcher(algo: str, cfg, num_disparities: int) -> Matcher:
    if algo == "bm":
        return BMMatcher(cfg.bm, num_disparities)
    if algo == "sgbm":
        return SGBMMatcher(cfg.sgbm, num_disparities)
    raise ValueError(algo)

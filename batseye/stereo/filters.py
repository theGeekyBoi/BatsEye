"""Disparity post-processing: left-right check, WLS smoothing, temporal filter.

Disparity arrays outside the matcher are float32 pixels with NaN = invalid.
"""
from __future__ import annotations

from typing import Optional

import cv2
import numpy as np


def raw_to_float(raw: np.ndarray, min_valid: float = 0.5) -> np.ndarray:
    """int16 x16 fixed point -> float32 px, NaN where the matcher had no match.

    Disparities below ``min_valid`` px are treated as invalid: they are either
    the matcher's "no match" code or points at (near) infinity.
    """
    d = raw.astype(np.float32) * (1.0 / 16.0)
    d[d < min_valid] = np.nan
    return d


def lr_consistency(disp_l: np.ndarray, raw_r: np.ndarray, tol_px: float, num_disparities: int = 0) -> np.ndarray:
    """Invalidate left disparities that the right view does not confirm.

    The right matcher returns negative disparities: for a correct match,
    dR(x - dL) ~= -dL. OpenCV's right matcher leaves the right-most
    ``num_disparities`` columns of the right image empty (its search window
    runs off the image), so left pixels that map there can't be verified and
    are kept rather than thrown away.
    """
    h, w = disp_l.shape
    d_r = raw_r.astype(np.float32) * (1.0 / 16.0)
    valid = ~np.isnan(disp_l)
    xs = np.arange(w, dtype=np.float32)[None, :]
    xr = np.rint(xs - np.nan_to_num(disp_l, nan=0.0)).astype(np.int32)
    inside = valid & (xr >= 0) & (xr < w)
    xr_c = np.clip(xr, 0, w - 1)
    dr_at = np.take_along_axis(d_r, xr_c, axis=1)
    ok = inside & (np.abs(disp_l + dr_at) <= tol_px)
    if num_disparities:
        # "no match" in the right map is -(num_disparities) px (or ~0 at infinity)
        r_invalid = (dr_at <= -num_disparities + 0.5) | (dr_at > -0.5)
        unverifiable = inside & r_invalid & (xr_c >= w - num_disparities)
        ok |= unverifiable
    out = disp_l.copy()
    out[~ok] = np.nan
    return out


def texture_mask(gray: np.ndarray, block: int, min_std: float) -> np.ndarray:
    """True where the local contrast is high enough to match on."""
    if min_std <= 0:
        return np.ones(gray.shape, bool)
    g = gray.astype(np.float32)
    k = (block, block)
    m = cv2.boxFilter(g, -1, k)
    m2 = cv2.boxFilter(g * g, -1, k)
    return (m2 - m * m) >= (min_std * min_std)


def near_support(valid: np.ndarray, radius: int) -> np.ndarray:
    """True within ``radius`` px of a valid pixel (where filling is allowed)."""
    if radius <= 0:
        return valid
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * radius + 1, 2 * radius + 1))
    return cv2.dilate(valid.astype(np.uint8), k).astype(bool)


class WLS:
    """Edge-aware smoothing guided by the left image (opencv-contrib ximgproc).

    Returns (display disparity with holes filled, measurement disparity in which
    low-confidence pixels stay invalid).
    """

    def __init__(self, left_matcher, lam: float, sigma: float):
        self.f = cv2.ximgproc.createDisparityWLSFilter(left_matcher)
        self.f.setLambda(lam)
        self.f.setSigmaColor(sigma)

    def __call__(self, raw_l, raw_r, guide):
        """Returns (smoothed disparity with holes filled, confidence 0..1)."""
        filt = self.f.filter(raw_l, guide, disparity_map_right=raw_r)
        conf = self.f.getConfidenceMap() * (1.0 / 255.0)
        return raw_to_float(filt), conf


class TemporalFilter:
    """Per-pixel exponential moving average with reset on real change.

    Static surfaces stop flickering; a pixel whose new value jumps by more than
    ``reset_px`` starts over immediately, so moving objects don't smear.
    Invalid pixels keep their last value for up to ``hold`` frames.
    """

    def __init__(self):
        self.avg: Optional[np.ndarray] = None
        self.age: Optional[np.ndarray] = None

    def reset(self):
        self.avg = None
        self.age = None

    def __call__(self, d: np.ndarray, alpha: float, reset_px: float, hold: int) -> np.ndarray:
        if self.avg is None or self.avg.shape != d.shape:
            self.avg = d.copy()
            self.age = np.zeros(d.shape, np.uint8)
            return d.copy()
        avg, age = self.avg, self.age
        new_valid = ~np.isnan(d)
        old_valid = ~np.isnan(avg)
        both = new_valid & old_valid
        jump = both & (np.abs(d - avg) > reset_px)
        blend = both & ~jump
        avg[blend] += alpha * (d[blend] - avg[blend])
        fresh = (new_valid & ~old_valid) | jump
        avg[fresh] = d[fresh]
        age[new_valid] = 0
        lost = ~new_valid & old_valid
        age[lost] += 1
        expired = lost & (age > hold)
        avg[expired] = np.nan
        return avg.copy()


def refine(raw_l: np.ndarray, raw_r: Optional[np.ndarray], gray_l: np.ndarray, fc, num_disparities: int,
           wls: Optional["WLS"] = None, textured: Optional[np.ndarray] = None) -> tuple[np.ndarray, np.ndarray]:
    """Raw matcher output -> (picture disparity, measured mask).

    The picture is the dense, edge-aware WLS result: every surface gets a
    colour. The mask marks pixels backed by a real match nearby (left-right
    check passed, enough texture); readouts and evaluations use only those,
    and anything else is reported as an estimate.
    """
    disp = raw_to_float(raw_l)
    if fc.lr_check and raw_r is not None:
        disp = lr_consistency(disp, raw_r, fc.lr_tolerance_px, num_disparities)
    if textured is None and fc.texture_min > 0:
        textured = texture_mask(gray_l, 5, fc.texture_min)
    matched = ~np.isnan(disp)
    if textured is not None:
        matched &= textured
    radius = int(round(fc.fill_radius_frac * gray_l.shape[1]))
    if wls is None or raw_r is None:
        out = disp.copy()
        out[~matched] = np.nan
        return out, matched
    smooth, _conf = wls(raw_l, raw_r, gray_l)
    # measured = a real match that the smoothed picture agrees with (WLS didn't
    # bleed across an edge there), plus a small radius to bridge speckle
    agree = matched & (np.abs(smooth - np.nan_to_num(disp, nan=-1e3)) <= 1.0)
    return smooth, near_support(agree, radius) & ~np.isnan(smooth)

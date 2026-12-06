"""Live sanity checks on the rectified pair.

* Alignment: after rectification, matching features must sit on the same row.
  A median vertical offset above ~1 px means the mount moved -> recalibrate.
* Order: in a correctly ordered pair a point sits further right in the left
  image (positive disparity). Mostly negative disparities mean the two cameras
  are swapped, which happens when Windows enumerates identical webcams in a
  different order.
"""
from __future__ import annotations

import cv2
import numpy as np


class AlignmentMonitor:
    def __init__(self):
        self.orb = cv2.ORB_create(nfeatures=800, fastThreshold=12)
        self.bf = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True)
        self.last: dict = {"status": "unknown", "matches": 0}
        self._history: list[float] = []

    def check(self, gl: np.ndarray, gr: np.ndarray) -> dict:
        kl, dl = self.orb.detectAndCompute(gl, None)
        kr, dr = self.orb.detectAndCompute(gr, None)
        if dl is None or dr is None or len(kl) < 20 or len(kr) < 20:
            self.last = {"status": "low_texture", "matches": 0, "message": "Not enough texture to check alignment"}
            return self.last
        matches = self.bf.match(dl, dr)
        if len(matches) < 20:
            self.last = {"status": "low_texture", "matches": len(matches), "message": "Too few feature matches"}
            return self.last
        pl = np.float32([kl[m.queryIdx].pt for m in matches])
        pr = np.float32([kr[m.trainIdx].pt for m in matches])
        dx = pl[:, 0] - pr[:, 0]
        dy = pl[:, 1] - pr[:, 1]
        w = gl.shape[1]
        plausible = (np.abs(dy) < 25) & (np.abs(dx) < 0.45 * w)
        if plausible.sum() < 15:
            self.last = {"status": "unknown", "matches": int(plausible.sum()), "message": "Too few plausible matches"}
            return self.last
        dx, dy = dx[plausible], dy[plausible]
        row = np.abs(dy) < 3
        frac_pos = float((dx[row] > 0.5).mean()) if row.any() else 0.5
        near_row = np.abs(dy) < 8  # excludes most false matches
        med_dy = float(np.median(np.abs(dy[near_row]))) if near_row.sum() >= 10 else 99.0
        self._history = (self._history + [med_dy])[-5:]
        smooth_dy = float(np.median(self._history))
        if frac_pos < 0.3 and row.sum() >= 15:
            status, msg = "swapped", "Left and right cameras look swapped"
        elif smooth_dy >= 99.0:
            status, msg = "misaligned", "Matches don't line up at all. Is the pair calibrated for this setup?"
        elif smooth_dy > 1.0:
            status, msg = "misaligned", f"Rows are {smooth_dy:.1f} px apart: the mount may have moved. Recalibrate."
        else:
            status, msg = "ok", "Rectification aligned"
        self.last = {"status": status, "matches": int(plausible.sum()), "median_dy_px": smooth_dy,
                     "positive_frac": frac_pos, "message": msg}
        return self.last

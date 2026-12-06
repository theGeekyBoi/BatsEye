"""A rendered stereo scene with exact ground-truth depth.

Ray-casts a small room (back wall, floor, side wall, boxes, one moving box)
for an ideal, already-rectified camera pair. Because the true depth of every
pixel is known, the dashboard can show live error against ground truth, tests
can check the whole pipeline, and the app runs without webcams.
"""
from __future__ import annotations

import time
from typing import Optional

import cv2
import numpy as np

from ..calib.model import StereoCalibration
from .sources import StereoPair, StereoSource

FLOOR_Y = 1.2  # camera height above the floor (Y points down)
BACK_Z = 5.0
SIDE_X = -1.6
PPM = 420.0  # texture pixels per metre
TEX = 1024


def _texture(seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    acc = np.zeros((TEX, TEX), np.float32)
    for scale, weight in ((1, 0.35), (3, 0.3), (9, 0.2), (27, 0.15)):
        n = rng.standard_normal((TEX, TEX)).astype(np.float32)
        k = scale * 6 + 1
        n = cv2.GaussianBlur(n, (k, k), scale, borderType=cv2.BORDER_REFLECT)
        acc += weight * n / (n.std() + 1e-6)
    acc = (acc - acc.mean()) / (acc.std() + 1e-6)
    return np.clip(128 + 38 * acc, 0, 255).astype(np.float32)


class SyntheticSource(StereoSource):
    kind = "synthetic"

    def __init__(self, width: int = 640, height: int = 360, f_px: Optional[float] = None,
                 baseline_m: float = 0.10, fps: float = 30.0, realtime: bool = True,
                 noise: float = 2.0, seed: int = 7):
        self.w, self.h = width, height
        self.f = f_px if f_px is not None else width / (2 * np.tan(np.radians(35)))  # ~70 deg HFOV
        self.B = baseline_m
        self.fps = fps
        self.realtime = realtime
        self.noise = noise
        self.calibration = StereoCalibration.ideal((width, height), self.f, baseline_m)
        self._index = 0
        self._next_t = 0.0
        cx, cy = (width - 1) / 2, (height - 1) / 2
        self.cx, self.cy = cx, cy
        self._static: dict = {}
        u = np.arange(width, dtype=np.float32)
        v = np.arange(height, dtype=np.float32)
        self.rx = np.broadcast_to(((u - cx) / self.f)[None, :], (height, width)).copy()
        self.ry = np.broadcast_to(((v - cy) / self.f)[:, None], (height, width)).copy()
        base = [_texture(seed + i) for i in range(4)]
        tints = [(1.0, 0.92, 0.82), (0.75, 0.85, 1.0), (0.85, 1.0, 0.85), (1.0, 0.8, 0.8)]
        self.tex = [np.dstack([b * t for t in tint]).astype(np.float32) for b, tint in zip(base, tints)]
        self._noise = np.zeros((height, width, 3), np.float32)

    # The moving box oscillates between 0.8 and 2.0 m.
    def moving_box_z(self, t: float) -> float:
        return 1.4 + 0.6 * np.sin(0.6 * t)

    STATIC_BOXES = [
        # (z, x0, x1, y0, y1, texture, gain)
        (1.5, -0.95, -0.35, -0.25, 0.55, 3, 1.05),  # box A
        (2.6, 0.35, 1.05, 0.0, FLOOR_Y, 2, 0.95),  # box B, standing on the floor
    ]
    MOVING = (-0.2, 0.2, -0.38, 0.12, 0, 1.15)

    def _sample(self, tex: np.ndarray, a: np.ndarray, b: np.ndarray, off: float) -> np.ndarray:
        a = np.nan_to_num(a, nan=0.0, posinf=0.0, neginf=0.0)
        b = np.nan_to_num(b, nan=0.0, posinf=0.0, neginf=0.0)
        mx = np.mod(a * PPM + off, TEX - 1).astype(np.float32)
        my = np.mod(b * PPM + off * 0.37, TEX - 1).astype(np.float32)
        return cv2.remap(tex, mx, my, cv2.INTER_LINEAR)

    def _static_view(self, cam_x: float) -> tuple[np.ndarray, np.ndarray]:
        key = round(cam_x, 6)
        if key not in self._static:
            self._static[key] = self._render_static(cam_x)
        return self._static[key]

    def render_view(self, cam_x: float, t: float) -> tuple[np.ndarray, np.ndarray]:
        simg, sdepth = self._static_view(cam_x)
        img, depth = simg.copy(), sdepth.copy()
        x0, x1, y0, y1, tex_id, gain = self.MOVING
        z0 = self.moving_box_z(t)
        # paint only the box's bounding rectangle
        u0 = int(np.floor(self.cx + self.f * (x0 - cam_x) / z0)) - 1
        u1 = int(np.ceil(self.cx + self.f * (x1 - cam_x) / z0)) + 2
        v0 = int(np.floor(self.cy + self.f * y0 / z0)) - 1
        v1 = int(np.ceil(self.cy + self.f * y1 / z0)) + 2
        u0, v0 = max(u0, 0), max(v0, 0)
        u1, v1 = min(u1, self.w), min(v1, self.h)
        if u1 > u0 and v1 > v0:
            rx = self.rx[v0:v1, u0:u1]
            ry = self.ry[v0:v1, u0:u1]
            x, y = cam_x + rx * z0, ry * z0
            m = (x >= x0) & (x <= x1) & (y >= y0) & (y <= y1) & (z0 < depth[v0:v1, u0:u1])
            smp = self._sample(self.tex[tex_id], x, y, 1400.0)
            sub, dsub = img[v0:v1, u0:u1], depth[v0:v1, u0:u1]
            sub[m] = smp[m] * gain
            dsub[m] = z0
        return img, depth

    def _render_static(self, cam_x: float) -> tuple[np.ndarray, np.ndarray]:
        rx, ry = self.rx, self.ry
        depth = np.full((self.h, self.w), np.inf, np.float32)
        img = np.zeros((self.h, self.w, 3), np.float32)

        def paint(z, a, b, mask, tex_id, gain, off):
            sel = mask & (z < depth)
            if not sel.any():
                return
            s = self._sample(self.tex[tex_id], a, b, off)
            img[sel] = s[sel] * gain
            depth[sel] = z[sel]

        # back wall, with a flat low-texture panel (where passive stereo fails)
        zb = np.full_like(rx, BACK_Z)
        xb, yb = cam_x + rx * BACK_Z, ry * BACK_Z
        paint(zb, xb, yb, np.ones_like(rx, bool), 1, 1.0, 0.0)
        panel = (xb > 1.0) & (xb < 2.2) & (yb > -1.1) & (yb < 0.0)
        img[panel] = (172, 176, 180)
        # floor
        with np.errstate(divide="ignore", invalid="ignore"):
            zf = np.where(ry > 1e-4, FLOOR_Y / ry, np.inf).astype(np.float32)
        paint(zf, cam_x + rx * zf, zf, (zf > 0.2) & (zf < BACK_Z), 2, 0.85, 300.0)
        # left side wall
        with np.errstate(divide="ignore", invalid="ignore"):
            zs = np.where(rx < -1e-4, (SIDE_X - cam_x) / rx, np.inf).astype(np.float32)
        ys = ry * zs
        paint(zs, zs, ys, (zs > 0.2) & (zs < BACK_Z) & (ys < FLOOR_Y) & (ys > -1.6), 3, 0.9, 600.0)
        # fronto-parallel boxes
        for i, (z0, x0, x1, y0, y1, tex_id, gain) in enumerate(self.STATIC_BOXES):
            x, y = cam_x + rx * z0, ry * z0
            m = (x >= x0) & (x <= x1) & (y >= y0) & (y <= y1)
            paint(np.full_like(rx, z0), x, y, m, tex_id, gain, 900.0 + 250 * i)
        return img, depth

    def render_pair(self, t: float):
        left, gt = self.render_view(0.0, t)
        right, _ = self.render_view(self.B, t)
        right *= 0.97  # small gain mismatch, as between real webcams
        out = []
        for im in (left, right):
            if self.noise > 0:
                cv2.randn(self._noise, 0, self.noise)
                im += self._noise
            out.append(np.clip(im, 0, 255).astype(np.uint8))
        return out[0], out[1], gt

    def read(self, timeout: float = 1.0) -> Optional[StereoPair]:
        if self.realtime:
            now = time.perf_counter()
            if self._next_t > now:
                time.sleep(self._next_t - now)
            self._next_t = max(self._next_t, time.perf_counter()) + 1.0 / self.fps
        t_scene = self._index / self.fps
        left, right, gt = self.render_pair(t_scene)
        self._index += 1
        t = time.perf_counter()
        return StereoPair(left, right, t, t, self._index, gt_depth=gt)

    def info(self) -> dict:
        return {"kind": self.kind, "status": "ok", "size": [self.w, self.h], "f_px": self.f,
                "baseline_m": self.B, "fps": self.fps, "error": "",
                "targets": [{"name": "Box A", "z": 1.5}, {"name": "Box B", "z": 2.6},
                            {"name": "Back wall", "z": BACK_Z}]}

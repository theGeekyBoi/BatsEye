"""ChArUco board definition, rendering and detection (OpenCV 4.8+ / 5.x API)."""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from ..config import CalibrationBoardConfig


@dataclass
class Detection:
    corners: np.ndarray  # (N,1,2) float32, image pixels
    ids: np.ndarray  # (N,1) int32

    @property
    def count(self) -> int:
        return 0 if self.ids is None else int(len(self.ids))

    def as_dict(self) -> dict[int, np.ndarray]:
        return {int(i): c.reshape(2) for i, c in zip(self.ids.ravel(), self.corners)}


class Board:
    def __init__(self, cfg: CalibrationBoardConfig):
        self.cfg = cfg
        self.square_m = cfg.square_mm / 1000.0
        self.marker_m = self.square_m * cfg.marker_ratio
        dict_id = getattr(cv2.aruco, cfg.dictionary)
        self.dictionary = cv2.aruco.getPredefinedDictionary(dict_id)
        self.board = cv2.aruco.CharucoBoard(
            (cfg.squares_x, cfg.squares_y), self.square_m, self.marker_m, self.dictionary
        )
        params = cv2.aruco.CharucoParameters()
        dparams = cv2.aruco.DetectorParameters()
        dparams.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
        self.detector = cv2.aruco.CharucoDetector(self.board, params, dparams)
        self.object_corners = np.asarray(self.board.getChessboardCorners(), dtype=np.float32)

    @property
    def n_corners(self) -> int:
        return (self.cfg.squares_x - 1) * (self.cfg.squares_y - 1)

    def detect(self, image: np.ndarray) -> Detection | None:
        gray = image if image.ndim == 2 else cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        corners, ids, _, _ = self.detector.detectBoard(gray)
        if ids is None or len(ids) < 6:
            return None
        return Detection(corners.astype(np.float32), ids.astype(np.int32))

    def object_points(self, ids: np.ndarray) -> np.ndarray:
        return self.object_corners[ids.ravel()].reshape(-1, 1, 3)

    def render(self, px_per_square: int = 120, margin_px: int = 0) -> np.ndarray:
        w = self.cfg.squares_x * px_per_square
        h = self.cfg.squares_y * px_per_square
        img = self.board.generateImage((w + 2 * margin_px, h + 2 * margin_px), marginSize=margin_px, borderBits=1)
        return img


def draw_detection(img: np.ndarray, det: Detection | None, color=(80, 220, 120)) -> None:
    if det is None:
        return
    for c in det.corners.reshape(-1, 2):
        cv2.circle(img, (int(c[0]), int(c[1])), 4, color, -1, cv2.LINE_AA)

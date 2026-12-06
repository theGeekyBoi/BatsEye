"""Guided calibration: a fixed sequence of board poses with on-screen targets.

Instead of asking the user to invent "varied poses", the wizard shows one
target at a time (a box on the live view plus a plain instruction). The board's
position, apparent size and tilt are measured from its detected corners; when
they match the target and the board is still, the view is captured and the
next target appears. Ten poses cover the centre, the corners, near and far,
and four tilt directions, which is what a good calibration needs.

All directions refer to the SCREEN (the unmirrored left-camera image), since
that is what the user looks at.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import cv2
import numpy as np

from .board import Board, Detection

TILT_MIN = 0.10  # relative edge-length difference that counts as "tilted"
POS_TOL = 0.12  # allowed distance of the board centre from the target centre (fraction of image size)


@dataclass(frozen=True)
class Pose:
    key: str
    title: str
    instruction: str
    cx: float  # target centre, fraction of image width
    cy: float  # target centre, fraction of image height
    size_lo: float  # board width as a fraction of image width
    size_hi: float
    yaw: int = 0  # +1: screen-left edge further away, -1: screen-right edge further away
    pitch: int = 0  # +1: top edge further away, -1: bottom edge further away


POSES: tuple[Pose, ...] = (
    Pose("center", "Centre", "Hold the board flat, facing the cameras, filling the box.", 0.5, 0.5, 0.45, 0.70),
    Pose("far", "Centre, further away", "Same, but step back so the board is smaller.", 0.5, 0.5, 0.25, 0.40),
    Pose("top_left", "Top-left", "Move the board to the top-left of the screen.", 0.33, 0.33, 0.28, 0.50),
    Pose("top_right", "Top-right", "Move the board to the top-right of the screen.", 0.67, 0.33, 0.28, 0.50),
    Pose("bottom_left", "Bottom-left", "Move the board to the bottom-left of the screen.", 0.33, 0.67, 0.28, 0.50),
    Pose("bottom_right", "Bottom-right", "Move the board to the bottom-right of the screen.", 0.67, 0.67, 0.28, 0.50),
    Pose("tilt_left", "Turn: left edge away", "Back in the centre. Turn the board so its screen-left edge is further away.",
         0.5, 0.5, 0.30, 0.65, yaw=+1),
    Pose("tilt_right", "Turn: right edge away", "Now turn it the other way: screen-right edge further away.",
         0.5, 0.5, 0.30, 0.65, yaw=-1),
    Pose("tilt_top", "Tilt: top away", "Tilt the board back so its top edge is further away.",
         0.5, 0.5, 0.30, 0.65, pitch=+1),
    Pose("tilt_bottom", "Tilt: bottom away", "Tilt it forward so its bottom edge is further away.",
         0.5, 0.5, 0.30, 0.65, pitch=-1),
)


@dataclass
class BoardView:
    quad: np.ndarray  # 4x2 board outline in image pixels
    cx: float
    cy: float
    size: float
    yaw: float
    pitch: float


def board_view(det: Detection, board: Board, image_size: tuple[int, int]) -> Optional[BoardView]:
    """Where the whole board sits in the image, from its detected corners."""
    if det is None or det.count < 6:
        return None
    obj = board.object_points(det.ids).reshape(-1, 3)[:, :2].astype(np.float32)
    H, _ = cv2.findHomography(obj, det.corners.reshape(-1, 2), cv2.RANSAC, 3.0)
    if H is None:
        return None
    W = board.cfg.squares_x * board.square_m
    Hh = board.cfg.squares_y * board.square_m
    outline = np.float32([[0, 0], [W, 0], [W, Hh], [0, Hh]]).reshape(-1, 1, 2)
    quad = cv2.perspectiveTransform(outline, H).reshape(4, 2)
    w, h = image_size
    # Board edges in its own frame: (0-1, 3-2) run along its width, (0-3, 1-2) along its height.
    pairs = [((quad[0], quad[1]), (quad[3], quad[2])), ((quad[0], quad[3]), (quad[1], quad[2]))]
    yaw = pitch = 0.0
    for (a0, a1), (b0, b1) in pairs:
        la, lb = float(np.linalg.norm(a1 - a0)), float(np.linalg.norm(b1 - b0))
        mean = (la + lb) / 2 or 1.0
        da = a1 - a0
        horizontal = abs(da[0]) > abs(da[1])
        ma, mb = (a0 + a1) / 2, (b0 + b1) / 2
        if horizontal:  # top/bottom edges: which one is lower on screen?
            top, bottom = (la, lb) if ma[1] < mb[1] else (lb, la)
            pitch = (bottom - top) / mean  # >0: top edge shorter = further away
        else:  # left/right edges: which one is further left on screen?
            left, right = (la, lb) if ma[0] < mb[0] else (lb, la)
            yaw = (right - left) / mean  # >0: left edge shorter = further away
    xs, ys = quad[:, 0], quad[:, 1]
    return BoardView(quad, float(xs.mean() / w), float(ys.mean() / h), float((xs.max() - xs.min()) / w), yaw, pitch)


def match(pose: Pose, view: Optional[BoardView]) -> tuple[bool, str]:
    """(matches, what to do next) for the current target."""
    if view is None:
        return False, pose.instruction
    dx, dy = view.cx - pose.cx, view.cy - pose.cy
    if abs(dx) > POS_TOL or abs(dy) > POS_TOL:
        moves = []
        if abs(dy) > POS_TOL:
            moves.append("up" if dy > 0 else "down")
        if abs(dx) > POS_TOL:
            moves.append("left" if dx > 0 else "right")
        return False, f"Move the board {' and '.join(moves)} on screen, into the box."
    if view.size < pose.size_lo:
        return False, "Bring the board closer to the cameras."
    if view.size > pose.size_hi:
        return False, "Move the board a little further away."
    if pose.yaw and view.yaw * pose.yaw < TILT_MIN:
        side = "left" if pose.yaw > 0 else "right"
        return False, f"Turn the board more: its screen-{side} edge further away."
    if pose.pitch and view.pitch * pose.pitch < TILT_MIN:
        edge = "top" if pose.pitch > 0 else "bottom"
        return False, f"Tilt the board more: its {edge} edge further away."
    return True, "Hold still..."


def target_box(pose: Pose, board: Board, image_size: tuple[int, int]) -> tuple[int, int, int, int]:
    """Pixel rectangle (x0, y0, x1, y1) to draw for a target."""
    w, h = image_size
    bw = (pose.size_lo + pose.size_hi) / 2 * w
    bh = bw * board.cfg.squares_y / board.cfg.squares_x
    cx, cy = pose.cx * w, pose.cy * h
    return int(cx - bw / 2), int(cy - bh / 2), int(cx + bw / 2), int(cy + bh / 2)


def draw_guide(img: np.ndarray, pose: Optional[Pose], view: Optional[BoardView], board: Board,
               matched: bool) -> None:
    """Target box (dashed) and the board's current outline on the left image."""
    h, w = img.shape[:2]
    lw = max(2, w // 400)
    if pose is not None:
        x0, y0, x1, y1 = target_box(pose, board, (w, h))
        color = (90, 220, 120) if matched else (255, 200, 90)
        _dashed_rect(img, (x0, y0), (x1, y1), color, lw)
        arrow = ""
        if pose.yaw:
            arrow = "<- turn" if pose.yaw > 0 else "turn ->"
        elif pose.pitch:
            arrow = "tilt top back" if pose.pitch > 0 else "tilt bottom back"
        if arrow:
            cv2.putText(img, arrow, (x0 + 8, y0 + int(28 * w / 1280) + 8), cv2.FONT_HERSHEY_SIMPLEX,
                        0.9 * w / 1280 + 0.3, color, lw, cv2.LINE_AA)
    if view is not None:
        cv2.polylines(img, [view.quad.astype(np.int32).reshape(-1, 1, 2)], True,
                      (90, 220, 120) if matched else (60, 180, 255), lw, cv2.LINE_AA)


def _dashed_rect(img, p0, p1, color, lw, dash=14):
    (x0, y0), (x1, y1) = p0, p1
    for xa in range(x0, x1, dash * 2):
        cv2.line(img, (xa, y0), (min(xa + dash, x1), y0), color, lw, cv2.LINE_AA)
        cv2.line(img, (xa, y1), (min(xa + dash, x1), y1), color, lw, cv2.LINE_AA)
    for ya in range(y0, y1, dash * 2):
        cv2.line(img, (x0, ya), (x0, min(ya + dash, y1)), color, lw, cv2.LINE_AA)
        cv2.line(img, (x1, ya), (x1, min(ya + dash, y1)), color, lw, cv2.LINE_AA)

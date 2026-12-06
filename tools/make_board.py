"""Write the printable ChArUco board (PDF + PNG) using the configured board size.

    python tools/make_board.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from batseye.calib.board import Board  # noqa: E402
from batseye.config import ConfigStore  # noqa: E402
from batseye.tools_board import board_pdf_bytes, board_png_bytes  # noqa: E402


def main():
    cfg = ConfigStore().cfg.board
    board = Board(cfg)
    out = ROOT / "data"
    out.mkdir(exist_ok=True)
    (out / "charuco_board.pdf").write_bytes(board_pdf_bytes(board))
    (out / "charuco_board.png").write_bytes(board_png_bytes(board))
    print(f"Wrote {out / 'charuco_board.pdf'} ({cfg.squares_x}x{cfg.squares_y}, {cfg.square_mm} mm squares).")
    print("Print at 100% / Actual size, then measure a square and enter it in the calibration wizard.")


if __name__ == "__main__":
    main()

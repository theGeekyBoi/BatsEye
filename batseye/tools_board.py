"""Printable ChArUco board at exact physical size (US Letter, landscape, 300 DPI)."""
from __future__ import annotations

import io

from PIL import Image, ImageDraw, ImageFont

from .calib.board import Board

DPI = 300
PAGE_IN = (11.0, 8.5)


def board_page(board: Board) -> Image.Image:
    cfg = board.cfg
    px_per_mm = DPI / 25.4
    sq_px = cfg.square_mm * px_per_mm
    w_px = int(round(cfg.squares_x * sq_px))
    h_px = int(round(cfg.squares_y * sq_px))
    page_w, page_h = int(PAGE_IN[0] * DPI), int(PAGE_IN[1] * DPI)
    if w_px > page_w - 150 or h_px > page_h - 250:
        raise ValueError("Board doesn't fit on a Letter page at this square size; reduce square_mm.")
    img = board.board.generateImage((w_px, h_px), marginSize=0, borderBits=1)
    page = Image.new("L", (page_w, page_h), 255)
    x0, y0 = (page_w - w_px) // 2, (page_h - h_px) // 2 - 40
    page.paste(Image.fromarray(img), (x0, y0))
    d = ImageDraw.Draw(page)
    try:
        font = ImageFont.truetype("arial.ttf", 34)
    except OSError:
        font = ImageFont.load_default()
    text = (f"BatsEye ChArUco {cfg.squares_x}x{cfg.squares_y}, {cfg.dictionary}, square {cfg.square_mm:.1f} mm, "
            f"marker {cfg.square_mm * cfg.marker_ratio:.1f} mm.  Print at 100% (Actual size). "
            "Measure a square with calipers and enter it in Settings.")
    d.text((x0, y0 + h_px + 30), text, fill=0, font=font)
    # 100 mm scale bar to check print scaling with a ruler
    bar = int(round(100 * px_per_mm))
    yb = y0 + h_px + 90
    d.rectangle([x0, yb, x0 + bar, yb + 12], fill=0)
    d.text((x0 + bar + 20, yb - 10), "100 mm: check with a ruler", fill=0, font=font)
    return page


def board_png_bytes(board: Board) -> bytes:
    buf = io.BytesIO()
    board_page(board).save(buf, format="PNG", dpi=(DPI, DPI))
    return buf.getvalue()


def board_pdf_bytes(board: Board) -> bytes:
    buf = io.BytesIO()
    board_page(board).convert("RGB").save(buf, format="PDF", resolution=DPI)
    return buf.getvalue()

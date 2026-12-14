"""Render the layered SVG to real PNG and PDF previews.

Backends are tried in order; the chosen backend is reported so result.json can
record exactly how the preview was produced:

  1. cairosvg  (best fidelity; embeds fonts in PDF)
  2. svglib + reportlab (pure-Python SVG -> PDF/PNG)

If neither backend is importable, the script exits non-zero with a clear
message instead of fabricating a blank file.

Usage:
    python render.py figure.svg --png figure.png --pdf figure.pdf --dpi 300
"""

from __future__ import annotations

import argparse
import os
import sys
from typing import List, Optional, Tuple


def _try_cairosvg(svg_path: str, png_path: Optional[str], pdf_path: Optional[str], dpi: float) -> Tuple[bool, str]:
    try:
        import cairosvg  # noqa: F401
    except Exception:
        return False, "cairosvg not importable"

    try:
        if png_path:
            cairosvg.svg2png(url=svg_path, write_to=png_path, dpi=96, scale=dpi/96, background_color="#ffffff")
        if pdf_path:
            cairosvg.svg2pdf(url=svg_path, write_to=pdf_path)
        return True, "cairosvg"
    except Exception as exc:
        return False, "cairosvg failed: %s" % exc


def _try_svglib(svg_path: str, png_path: Optional[str], pdf_path: Optional[str]) -> Tuple[bool, str]:
    try:
        from svglib.svglib import svg2rlg
        from reportlab.graphics import renderPDF, renderPM
    except Exception:
        return False, "svglib/reportlab not importable"

    try:
        drawing = svg2rlg(svg_path)
        if drawing is None:
            return False, "svglib could not parse SVG"
        if pdf_path:
            renderPDF.drawToFile(drawing, pdf_path)
        if png_path:
            renderPM.drawToFile(drawing, png_path, fmt="PNG", bg=0xFFFFFF)
        return True, "svglib+reportlab"
    except Exception as exc:
        return False, "svglib+reportlab failed: %s" % exc


def render_svg(svg_path: str, png_path: Optional[str] = None, pdf_path: Optional[str] = None, dpi: float = 300.0) -> str:
    if not os.path.exists(svg_path):
        raise FileNotFoundError("SVG not found: %s" % svg_path)

    ok, note = _try_cairosvg(svg_path, png_path, pdf_path, dpi)
    if ok:
        return note

    first_note = note
    ok, note = _try_svglib(svg_path, png_path, pdf_path)
    if ok:
        return note

    try:
        import resvg_py
        from PIL import Image
        import io
        data = resvg_py.svg_to_bytes(svg_path=svg_path, background="#ffffff", zoom=dpi/96)
        with Image.open(io.BytesIO(data)) as im:
            rgb = im.convert("RGB")
            if png_path:
                rgb.save(png_path, dpi=(dpi,dpi))
            if pdf_path:
                rgb.save(pdf_path, resolution=dpi, quality=98, subsampling=0)
        return "resvg+pillow (raster PDF)"
    except Exception as exc:
        note += "; resvg fallback: " + str(exc)
    raise RuntimeError(
        "no SVG renderer available (%s; %s). Install cairosvg or svglib+reportlab, "
        "or render PNG/PDF with matplotlib from the model." % (first_note, note)
    )


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Render SVG to PNG/PDF")
    ap.add_argument("svg", help="input SVG path")
    ap.add_argument("--png", help="output PNG path")
    ap.add_argument("--pdf", help="output PDF path")
    ap.add_argument("--dpi", type=float, default=300.0, help="raster DPI (default 300)")
    args = ap.parse_args(argv)

    if not args.png and not args.pdf:
        print("ERROR: provide --png and/or --pdf", file=sys.stderr)
        return 2

    try:
        backend = render_svg(args.svg, args.png, args.pdf, args.dpi)
    except Exception as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 1

    for p in (args.png, args.pdf):
        if p and os.path.exists(p):
            print("rendered %s (%d bytes)" % (p, os.path.getsize(p)))
    print("backend=%s" % backend)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

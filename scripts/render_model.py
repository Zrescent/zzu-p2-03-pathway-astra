"""Model-based PNG/PDF fallback renderer using matplotlib.

Used when no SVG rasterizer (cairosvg / svglib+reportlab) is importable, so a
real PNG and PDF preview can still be delivered.  It draws from the same
model.json as the SVG builder and reuses its layout and visual mapping, so the
preview stays consistent with the editable SVG.  The chosen backend is recorded
as "matplotlib-model".

Usage:
    python render_model.py MODEL.json --png figure.png --pdf figure.pdf --dpi 300
"""

from __future__ import annotations

import argparse
import os
import sys
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from schema import load_model  # noqa: E402
from svg_builder import (  # noqa: E402
    MOLECULE_LABEL,
    MOLECULE_STYLE,
    RELATION_LABEL,
    TYPE_STYLE,
    _boundary_point,
    _distinct_species,
    _node_box,
    _resolve_positions,
)


def _arrowstyle(endpoint: str) -> str:
    if endpoint == "bar":
        return "-["
    if endpoint in ("arrow", "open_arrow"):
        return "-|>"
    return "-"


def render_model(
    model: Dict[str, Any], png_path: Optional[str], pdf_path: Optional[str], dpi: float = 300.0
) -> str:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Circle, Ellipse, FancyBboxPatch, Polygon, Rectangle
    from matplotlib.patches import FancyArrowPatch

    canvas = model.get("canvas", {})
    W = float(canvas.get("width", 1200))
    H = float(canvas.get("height", 900))
    positions = _resolve_positions(model)
    ents = {e["id"]: e for e in model.get("entities", [])}
    show_species = len(_distinct_species(model)) >= 2

    fig = plt.figure(figsize=(W / dpi, H / dpi), dpi=dpi)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, W)
    ax.set_ylim(H, 0)  # SVG y-axis points down
    ax.axis("off")

    # compartments
    for comp in model.get("compartments", []):
        b = comp.get("bounds")
        if not b or not all(isinstance(b.get(k), (int, float)) for k in ("x", "y", "w", "h")):
            continue
        rect = Rectangle(
            (b["x"], b["y"]), b["w"], b["h"], fill=False, edgecolor="#9E9E9E",
            linestyle=(0, (5, 4)), linewidth=1.2,
        )
        ax.add_patch(rect)
        ax.text(b["x"] + 10, b["y"] + 18, comp.get("label", ""), ha="left", va="top",
                fontsize=13, fontweight="bold", color="#333333")

    # relations
    for rel in model.get("relations", []):
        if rel.get("from") not in positions or rel.get("to") not in positions:
            continue
        (x1, y1) = positions[rel["from"]]
        (x2, y2) = positions[rel["to"]]
        dx, dy = x2 - x1, y2 - y1
        dist = (dx * dx + dy * dy) ** 0.5 or 1.0
        ux, uy = dx / dist, dy / dist
        hw1, hh1 = _node_box(ents[rel["from"]])
        hw2, hh2 = _node_box(ents[rel["to"]])
        sx, sy = _boundary_point(x1, y1, ux, uy, hw1, hh1)
        tx, ty = _boundary_point(x2, y2, -ux, -uy, hw2, hh2)

        rtype = rel.get("type", "binding")
        style = TYPE_STYLE.get(rtype, TYPE_STYLE["binding"])
        linestyle = (0, (7, 5)) if style["line"] == "dashed" else "-"
        if rel.get("uncertainty", "none") not in ("none",):
            linestyle = (0, (2, 3))
        arrow = FancyArrowPatch(
            (sx, sy), (tx, ty), arrowstyle=_arrowstyle(style["endpoint"]),
            mutation_scale=14, color=style["stroke"], linewidth=1.8,
            linestyle=linestyle, shrinkA=0, shrinkB=0,
        )
        ax.add_patch(arrow)
        if rel.get("uncertainty", "none") not in ("none",):
            ax.text((sx + tx) / 2, (sy + ty) / 2, "?", ha="center", va="center",
                    fontsize=12, color="#B2182B")
        if rel.get("label"):
            ax.text((sx + tx) / 2 + uy * 8, (sy + ty) / 2 - ux * 8, rel["label"],
                    ha="center", va="center", fontsize=9, color="#333333")

    # entities
    for ent in model.get("entities", []):
        if ent["id"] not in positions:
            continue
        cx, cy = positions[ent["id"]]
        hw, hh = _node_box(ent)
        mtype = ent.get("molecule_type", "other")
        st = MOLECULE_STYLE.get(mtype, MOLECULE_STYLE["other"])
        if st["shape"] == "ellipse":
            patch = Ellipse((cx, cy), hw * 2, hh * 2, facecolor=st["fill"], edgecolor=st["stroke"], linewidth=1.6)
        elif st["shape"] == "hexagon":
            patch = Polygon(
                [(cx + hw * 0.98 * _cos(i * 60 - 30), cy + hh * _sin(i * 60 - 30)) for i in range(6)],
                closed=True, facecolor=st["fill"], edgecolor=st["stroke"], linewidth=1.6,
            )
        elif st["shape"] == "round_rect":
            patch = FancyBboxPatch(
                (cx - hw, cy - hh), hw * 2, hh * 2,
                boxstyle="round,pad=0,rounding_size=%.1f" % min(10.0, hh),
                facecolor=st["fill"], edgecolor=st["stroke"], linewidth=1.6,
            )
        else:
            patch = Rectangle((cx - hw, cy - hh), hw * 2, hh * 2, facecolor=st["fill"],
                              edgecolor=st["stroke"], linewidth=1.6)
        ax.add_patch(patch)
        style = "italic" if st["italic"] else "normal"
        ax.text(cx, cy, ent.get("label", ""), ha="center", va="center",
                fontsize=13, style=style, color="#111111")
        if show_species and ent.get("species", "").strip():
            ax.text(cx, cy + hh + 9, ent.get("species", ""), ha="center", va="top",
                    fontsize=8, color="#555555")

    # legend (text block, consistent with used types)
    lines = ["Legend"]
    for rt in [r["type"] for r in model.get("relations", [])]:
        if rt in TYPE_STYLE:
            lines.append("%s: %s" % (RELATION_LABEL[rt], rt))
    for mt in [e.get("molecule_type") for e in model.get("entities", [])]:
        if mt in MOLECULE_STYLE:
            lines.append("%s: %s" % (MOLECULE_LABEL.get(mt, mt), mt))
    # de-dup while keeping order
    seen, unique = set(), []
    for ln in lines:
        if ln not in seen:
            seen.add(ln)
            unique.append(ln)
    ax.text(W - 12, 12, "\n".join(unique), ha="right", va="top", fontsize=9,
            color="#222222", bbox=dict(boxstyle="round,pad=0.4", fc="white", ec="#bbbbbb"))

    for p in (png_path, pdf_path):
        if p:
            os.makedirs(os.path.dirname(os.path.abspath(p)), exist_ok=True)
    if png_path:
        fig.savefig(png_path, dpi=dpi, facecolor="white")
    if pdf_path:
        fig.savefig(pdf_path, facecolor="white")
    plt.close(fig)
    return "matplotlib-model"


def _cos(x: float) -> float:
    import math

    return math.cos(x)


def _sin(x: float) -> float:
    import math

    return math.sin(x)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Render pathway model with matplotlib")
    ap.add_argument("model", help="model JSON path")
    ap.add_argument("--png", help="output PNG path")
    ap.add_argument("--pdf", help="output PDF path")
    ap.add_argument("--dpi", type=float, default=300.0)
    args = ap.parse_args(argv)

    if not args.png and not args.pdf:
        print("ERROR: provide --png and/or --pdf", file=sys.stderr)
        return 2
    model = load_model(args.model)
    backend = render_model(model, args.png, args.pdf, args.dpi)
    print("backend=%s" % backend)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

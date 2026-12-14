"""Build a layered, editable SVG mechanism/pathway figure from a model.

Usage:
    python svg_builder.py MODEL.json --out figure.svg

The builder is deterministic and depends only on the model content.  It never
invents entities or relations: it draws exactly the nodes and edges present in
the model, and auto-generates the legend from the types actually used so the
legend cannot drift from the drawing.

Layers (top-level <g> elements, togglable in any SVG editor):
  layer-compartments, layer-relations, layer-entities, layer-legend,
  layer-annotations.

Every node and edge carries data-* attributes with its id, scientific type,
species, compartment and source locator so the figure can be independently
traced back to the literature.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any, Dict, List, Optional, Tuple

from schema import (
    MOLECULE_TYPES,
    RELATION_PROFILE,
    RELATION_TYPES,
    SCHEMA_VERSION,
    ModelError,
    load_model,
    used_molecule_types,
    used_relation_types,
)

FONT_FAMILY = "Arial, Helvetica, 'Noto Sans', 'Noto Sans CJK SC', 'Source Han Sans SC', sans-serif"
FONT_SIZE = 13
COMPARTMENT_FONT_SIZE = 13
NODE_PAD_X = 10
NODE_PAD_Y = 7
LINE_HEIGHT = 1.25

TYPE_STYLE = {
    "activation": {"stroke": "#1B7837", "line": "solid", "endpoint": "arrow"},
    "inhibition": {"stroke": "#B2182B", "line": "solid", "endpoint": "bar"},
    "binding": {"stroke": "#4D4D4D", "line": "dashed", "endpoint": "none"},
    "modification": {"stroke": "#2166AC", "line": "dashed", "endpoint": "arrow"},
    "transport": {"stroke": "#762A83", "line": "solid", "endpoint": "open_arrow"},
}

MOLECULE_STYLE = {
    "gene": {"fill": "#FFF7E6", "stroke": "#B45309", "shape": "rect", "italic": True},
    "protein": {"fill": "#EAF2FB", "stroke": "#2166AC", "shape": "ellipse", "italic": False},
    "family": {"fill": "#F3EEFB", "stroke": "#762A83", "shape": "round_rect", "italic": False},
    "complex": {"fill": "#ECECEC", "stroke": "#333333", "shape": "round_rect", "italic": False},
    "compound": {"fill": "#FDF6E3", "stroke": "#B8860B", "shape": "hexagon", "italic": False},
    "rna": {"fill": "#EAF7EC", "stroke": "#1B7837", "shape": "round_rect", "italic": False},
    "other": {"fill": "#F5F5F5", "stroke": "#666666", "shape": "round_rect", "italic": False},
}

MOLECULE_LABEL = {
    "gene": "Gene",
    "protein": "Protein",
    "family": "Family",
    "complex": "Complex",
    "compound": "Compound",
    "rna": "RNA",
    "species": "Species",
    "compartment": "Compartment",
    "other": "Other",
}

RELATION_LABEL = {
    "activation": "Activation",
    "inhibition": "Inhibition",
    "binding": "Binding",
    "modification": "Modification",
    "transport": "Transport",
}


def esc(text: str) -> str:
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )


def _char_width(ch: str) -> float:
    return 1.0 if ord(ch) > 0x2E7F else 0.6  # CJK and wide symbols get full width


def text_lines(text: str, max_width: float) -> List[str]:
    """Wrap text into lines whose estimated pixel width <= max_width."""
    if not text:
        return [""]
    words: List[str] = []
    current = ""
    for ch in text:
        if ch == " " or ch == "\n":
            if current:
                words.append(current)
                current = ""
            if ch == "\n":
                words.append("\n")
            continue
        current += ch
    if current:
        words.append(current)

    lines: List[str] = []
    line = ""
    for w in words:
        if w == "\n":
            lines.append(line)
            line = ""
            continue
        candidate = (line + (" " if line else "") + w).strip()
        if _est_width(candidate) <= max_width or not line:
            line = candidate
        else:
            lines.append(line)
            line = w
    if line:
        lines.append(line)
    return lines or [""]


def _est_width(text: str) -> float:
    return sum(_char_width(c) for c in text) * FONT_SIZE


def _distinct_species(model: Dict[str, Any]) -> set:
    return {
        e.get("species", "").strip()
        for e in model.get("entities", [])
        if e.get("species", "").strip()
    }


def _node_lines(entity: Dict[str, Any], max_width: float = 150.0) -> List[str]:
    return text_lines(entity.get("label", ""), max_width)


def _node_box(entity: Dict[str, Any]) -> Tuple[float, float]:
    """Return (half_width, half_height) of the node shape."""
    lines = _node_lines(entity)
    text_w = max(_est_width(l) for l in lines)
    half_w = text_w / 2.0 + NODE_PAD_X
    half_h = (len(lines) * FONT_SIZE * LINE_HEIGHT) / 2.0 + NODE_PAD_Y
    return half_w, half_h


def _attr(**kw: Any) -> str:
    parts = []
    for k, v in kw.items():
        if v is None:
            continue
        if isinstance(v, bool):
            v = "true" if v else "false"
        parts.append('%s="%s"' % (k.replace("_", "-"), esc(v)))
    return " ".join(parts)


def _data_attrs(prefix: str, item: Dict[str, Any]) -> str:
    src = item.get("source") or {}
    return _attr(
        **{
            "data_id": item.get("id"),
            "data_" + prefix + "_label": item.get("label"),
            "data_source_doc": src.get("doc"),
            "data_source_locator": src.get("locator"),
        }
    )


def _resolve_positions(model: Dict[str, Any]) -> Dict[str, Tuple[float, float]]:
    """Return {entity_id: (cx, cy)} with deterministic auto-layout for missing
    or invalid positions."""
    canvas = model.get("canvas", {})
    W = float(canvas.get("width", 1200))
    H = float(canvas.get("height", 900))
    margin = 60.0
    show_species = len(_distinct_species(model)) >= 2

    compartments = model.get("compartments", [])
    entities = model.get("entities", [])
    by_comp: Dict[str, List[Dict[str, Any]]] = {}
    unplaced: List[Dict[str, Any]] = []
    for ent in entities:
        comp = ent.get("compartment")
        if comp:
            by_comp.setdefault(comp, []).append(ent)
        else:
            unplaced.append(ent)

    comp_order = [c["id"] for c in compartments]
    for cid, ents in by_comp.items():
        ents.sort(key=lambda e: (e.get("order", 1 << 30), entities.index(e)))

    # Assign compartment bounds when absent (single row left -> right).
    n_comps = len(compartments)
    comp_bounds: Dict[str, Dict[str, float]] = {}
    comp_gap = 30.0
    if n_comps:
        total_w = W - 2 * margin - (n_comps - 1) * comp_gap
        comp_w = max(120.0, total_w / max(1, n_comps))
        comp_h = H - 2 * margin
        for i, comp in enumerate(compartments):
            b = comp.get("bounds")
            if b and all(isinstance(b.get(k), (int, float)) for k in ("x", "y", "w", "h")):
                comp_bounds[comp["id"]] = {
                    "x": float(b["x"]),
                    "y": float(b["y"]),
                    "w": float(b["w"]),
                    "h": float(b["h"]),
                }
            else:
                comp_bounds[comp["id"]] = {
                    "x": margin + i * (comp_w + comp_gap),
                    "y": margin,
                    "w": comp_w,
                    "h": comp_h,
                }

    positions: Dict[str, Tuple[float, float]] = {}
    used: List[Tuple[float, float]] = []

    def _place_stack(ents: List[Dict[str, Any]], cx: float, top: float, bottom: float):
        # vertical stack, centered on cx
        if not ents:
            return
        heights = [
            _node_box(e)[1] * 2.0 + (18.0 if (show_species and e.get("species", "").strip()) else 0.0)
            for e in ents
        ]
        gaps = [14.0] * max(0, len(ents) - 1)
        total = sum(heights) + sum(gaps)
        y = top + (bottom - top - total) / 2.0
        for e, hh in zip(ents, heights):
            y = y + _node_box(e)[1]
            positions[e["id"]] = (cx, y)
            used.append((cx, y))
            y = y + _node_box(e)[1] + 14.0
            if show_species and e.get("species", "").strip():
                y = y + 18.0

    for cid, ents in by_comp.items():
        b = comp_bounds.get(cid)
        if not b:
            continue
        cx = b["x"] + b["w"] / 2.0
        _place_stack(ents, cx, b["y"] + 28.0, b["y"] + b["h"] - 24.0)

    if unplaced:
        cx = W / 2.0
        _place_stack(unplaced, cx, margin, H - margin)

    # Explicit positions (already valid) override the stack only when provided
    # by the agent; auto-layout above is the fallback.
    for ent in entities:
        pos = ent.get("position")
        if pos and isinstance(pos.get("x"), (int, float)) and isinstance(pos.get("y"), (int, float)):
            positions[ent["id"]] = (float(pos["x"]), float(pos["y"]))

    return positions


def _boundary_point(
    cx: float, cy: float, dx: float, dy: float, half_w: float, half_h: float
) -> Tuple[float, float]:
    """Point on the node's bounding ellipse in direction (dx, dy)."""
    if dx == 0 and dy == 0:
        return cx, cy
    a = half_w + 3.0
    b = half_h + 3.0
    t = 1.0 / (((dx / a) ** 2 + (dy / b) ** 2) ** 0.5)
    return cx + dx * t, cy + dy * t


def _node_shape(entity: Dict[str, Any], cx: float, cy: float) -> str:
    mtype = entity.get("molecule_type", "other")
    style = MOLECULE_STYLE.get(mtype, MOLECULE_STYLE["other"])
    half_w, half_h = _node_box(entity)
    x, y = cx - half_w, cy - half_h
    w, h = half_w * 2.0, half_h * 2.0
    shape = style["shape"]
    fill = style["fill"]
    stroke = style["stroke"]
    if shape == "ellipse":
        return '<ellipse cx="%.1f" cy="%.1f" rx="%.1f" ry="%.1f" fill="%s" stroke="%s" stroke-width="1.6"/>' % (
            cx, cy, half_w, half_h, fill, stroke,
        )
    if shape == "hexagon":
        pts = []
        for i in range(6):
            ang = 3.141592653589793 / 180.0 * (60 * i - 30)
            pts.append("%.1f,%.1f" % (cx + half_w * 0.98 * _cos(ang), cy + half_h * _sin(ang)))
        return '<polygon points="%s" fill="%s" stroke="%s" stroke-width="1.6"/>' % (
            " ".join(pts), fill, stroke,
        )
    if shape == "round_rect":
        rx = min(10.0, half_h)
        extra = ' stroke-dasharray="6 4"' if mtype == "family" else ""
        sw = 2.4 if mtype == "complex" else 1.6
        return (
            '<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="%.1f" '
            'fill="%s" stroke="%s" stroke-width="%.1f"%s/>'
            % (x, y, w, h, rx, fill, stroke, sw, extra)
        )
    # rect (gene / rna / other)
    rx = min(6.0, half_h) if mtype in ("rna", "other") else 0.0
    return (
        '<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="%.1f" '
        'fill="%s" stroke="%s" stroke-width="1.6"/>'
        % (x, y, w, h, rx, fill, stroke)
    )


def _cos(x: float) -> float:
    import math

    return math.cos(x)


def _sin(x: float) -> float:
    import math

    return math.sin(x)


def _node_text(entity: Dict[str, Any], cx: float, cy: float, suffix: str, show_species: bool) -> str:
    mtype = entity.get("molecule_type", "other")
    style = MOLECULE_STYLE.get(mtype, MOLECULE_STYLE["other"])
    lines = _node_lines(entity)
    label = lines[0] if lines else ""
    italic = " font-style='italic'" if style["italic"] else ""
    species = entity.get("species", "").strip()
    fs = FONT_SIZE
    total_lines = len(lines) + (1 if (show_species and species) else 0)
    line_h = fs * LINE_HEIGHT
    y0 = cy - (total_lines - 1) * line_h / 2.0
    out = []
    for i, ln in enumerate(lines):
        disp = ln + suffix if i == 0 else ln
        out.append(
            '<text x="%.1f" y="%.1f" text-anchor="middle" font-family="%s" '
            'font-size="%d"%s id="label-%s-%d">%s</text>'
            % (cx, y0 + i * line_h + fs * 0.8, FONT_FAMILY, fs, italic, esc(entity['id']), i, esc(disp))
        )
    if show_species and species:
        out.append(
            '<text x="%.1f" y="%.1f" text-anchor="middle" font-family="%s" '
            'font-size="9" fill="#555555">%s</text>'
            % (cx, y0 + len(lines) * line_h + 9.0, FONT_FAMILY, esc(species))
        )
    return "".join(out)


def _markers(model: Dict[str, Any]) -> str:
    parts = []
    for rtype in RELATION_TYPES:
        style = TYPE_STYLE[rtype]
        color = style["stroke"]
        ep = style["endpoint"]
        if ep == "arrow":
            parts.append(
                '<marker id="m-%s" viewBox="0 0 10 10" refX="9" refY="5" '
                'markerWidth="8" markerHeight="8" orient="auto"><path d="M0,0 L10,5 L0,10 z" '
                'fill="%s"/></marker>' % (rtype, color)
            )
        elif ep == "open_arrow":
            parts.append(
                '<marker id="m-%s" viewBox="0 0 10 10" refX="9" refY="5" '
                'markerWidth="8" markerHeight="8" orient="auto"><path d="M0,0 L10,5 L0,10 z" '
                'fill="#ffffff" stroke="%s" stroke-width="1.3"/></marker>' % (rtype, color)
            )
        elif ep == "bar":
            parts.append(
                '<marker id="m-%s" viewBox="0 0 10 10" refX="1.5" refY="5" '
                'markerWidth="10" markerHeight="10" orient="auto"><path d="M1,1 L1,9" '
                'stroke="%s" stroke-width="2.6"/></marker>' % (rtype, color)
            )
    return "".join(parts)


def _edge_svg(
    rel: Dict[str, Any],
    ents: Dict[str, Dict[str, Any]],
    positions: Dict[str, Tuple[float, float]],
) -> str:
    src = rel.get("from")
    dst = rel.get("to")
    (x1, y1) = positions[src]
    (x2, y2) = positions[dst]
    dx = x2 - x1
    dy = y2 - y1
    dist = (dx * dx + dy * dy) ** 0.5 or 1.0
    ux, uy = dx / dist, dy / dist

    hw1, hh1 = _node_box(ents[src])
    hw2, hh2 = _node_box(ents[dst])
    sx, sy = _boundary_point(x1, y1, ux, uy, hw1, hh1)
    tx, ty = _boundary_point(x2, y2, -ux, -uy, hw2, hh2)

    rtype = rel.get("type", "binding")
    style = TYPE_STYLE.get(rtype, TYPE_STYLE["binding"])
    color = style["stroke"]
    dash = ' stroke-dasharray="7 5"' if style["line"] == "dashed" else ""
    uncertain = rel.get("uncertainty", "none") not in ("none",)
    if uncertain:
        dash = ' stroke-dasharray="2 3"'
    marker_end = (' marker-end="url(#m-%s)"' % rtype) if style["endpoint"] != "none" else ""

    curve = rel.get("curve", 0)
    if curve:
        # perpendicular control point for feedback/parallel edges
        px = (x1 + x2) / 2.0 - uy * curve * 60.0
        py = (y1 + y2) / 2.0 + ux * curve * 60.0
        d = "M%.1f,%.1f Q%.1f,%.1f %.1f,%.1f" % (sx, sy, px, py, tx, ty)
        line_el = '<path d="%s" fill="none" stroke="%s" stroke-width="1.8"%s%s/>' % (
            d, color, dash, marker_end,
        )
    else:
        line_el = (
            '<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="%s" '
            'stroke-width="1.8"%s%s/>' % (sx, sy, tx, ty, color, dash, marker_end)
        )

    extra = ""
    if uncertain:
        mx, my = (sx + tx) / 2.0, (sy + ty) / 2.0
        extra = (
            '<text x="%.1f" y="%.1f" text-anchor="middle" font-family="%s" '
            'font-size="12" fill="#B2182B">?</text>' % (mx, my+15, FONT_FAMILY)
        )
    label = rel.get("label")
    if label:
        mx, my = (sx + tx) / 2.0 + uy * 8.0, (sy + ty) / 2.0 - ux * 8.0
        extra += (
            '<text x="%.1f" y="%.1f" text-anchor="middle" font-family="%s" '
            'font-size="10" fill="#333333">%s</text>' % (mx, my, FONT_FAMILY, esc(label))
        )
    return line_el + extra


def _legend_svg(model: Dict[str, Any], W: float, H: float) -> str:
    rel_types = used_relation_types(model)
    mol_types = used_molecule_types(model)
    rows = []
    for rtype in rel_types:
        style = TYPE_STYLE[rtype]
        dash = ' stroke-dasharray="7 5"' if style["line"] == "dashed" else ""
        sample = '<line x1="0" y1="6" x2="26" y2="6" stroke="%s" stroke-width="1.8"%s/>' % (
            style["stroke"], dash,
        )
        if style["endpoint"] == "arrow":
            sample += '<path d="M20,1 L26,6 L20,11 z" fill="%s"/>' % style["stroke"]
        elif style["endpoint"] == "open_arrow":
            sample += '<path d="M20,1 L26,6 L20,11 z" fill="#ffffff" stroke="%s" stroke-width="1.2"/>' % style[
                "stroke"
            ]
        elif style["endpoint"] == "bar":
            sample += '<line x1="26" y1="1" x2="26" y2="11" stroke="%s" stroke-width="2.2"/>' % style[
                "stroke"
            ]
        rows.append((sample, RELATION_LABEL[rtype]))

    if any(r.get("uncertainty","none") != "none" for r in model.get("relations",[])):
        rows.append(('<line x1="0" y1="6" x2="26" y2="6" stroke="#333" stroke-width="1.8" stroke-dasharray="2 3"/>', "Uncertain"))
    for mtype in mol_types:
        st = MOLECULE_STYLE.get(mtype, MOLECULE_STYLE["other"])
        if st["shape"] == "ellipse":
            shp = '<ellipse cx="13" cy="6" rx="10" ry="5" fill="%s" stroke="%s" stroke-width="1.2"/>' % (
                st["fill"], st["stroke"],
            )
        else:
            shp = '<rect x="3" y="1" width="20" height="10" rx="3" fill="%s" stroke="%s" stroke-width="1.2"/>' % (
                st["fill"], st["stroke"],
            )
        rows.append((shp, MOLECULE_LABEL.get(mtype, mtype)))

    if not rows:
        return ""

    n = len(rows)
    panel_w = 190.0
    row_h = 20.0
    panel_h = 34.0 + n * row_h + 8.0
    px = W - panel_w - 20.0
    py = 20.0
    parts = [
        '<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="8" fill="#ffffff" '
        'stroke="#bbbbbb" stroke-width="1"/>' % (px, py, panel_w, panel_h),
        '<text x="%.1f" y="%.1f" font-family="%s" font-size="12" font-weight="bold" '
        'fill="#111111">Legend</text>' % (px + 12.0, py + 18.0, FONT_FAMILY),
    ]
    for i, (sample, label) in enumerate(rows):
        yy = py + 34.0 + i * row_h
        parts.append(
            '<g transform="translate(%.1f,%.1f)">%s</g>' % (px + 12.0, yy, sample)
        )
        parts.append(
            '<text x="%.1f" y="%.1f" font-family="%s" font-size="11" '
            'fill="#222222">%s</text>' % (px + 46.0, yy + 10.0, FONT_FAMILY, esc(label))
        )
    return "".join(parts)


def _disambiguation_suffix(entity: Dict[str, Any], model: Dict[str, Any]) -> str:
    """Return a disambiguating suffix when the same label is used by multiple
    entities of different type/species."""
    label = entity.get("label", "")
    collisions = [
        e for e in model.get("entities", [])
        if e.get("label") == label and e.get("id") != entity.get("id")
    ]
    if not collisions:
        return ""
    distinct = {
        (e.get("molecule_type", "other"), e.get("species", "")) for e in collisions
    }
    distinct.add((entity.get("molecule_type", "other"), entity.get("species", "")))
    if len(distinct) < 2:
        return ""
    mtype = entity.get("molecule_type", "other")
    if any(e.get("molecule_type") != mtype for e in collisions):
        return " (%s)" % MOLECULE_LABEL.get(mtype, mtype)
    if any(e.get("species") != entity.get("species") for e in collisions):
        sp = entity.get("species", "").strip()
        return " (%s)" % sp if sp else " (%s)" % MOLECULE_LABEL.get(mtype, mtype)
    return ""


def build_svg(model: Dict[str, Any]) -> str:
    canvas = model.get("canvas", {})
    W = float(canvas.get("width", 1200))
    H = float(canvas.get("height", 900))
    bg = canvas.get("background", "#ffffff")

    positions = _resolve_positions(model)
    ents = {e["id"]: e for e in model.get("entities", [])}
    show_species = len(_distinct_species(model)) >= 2

    parts: List[str] = []
    parts.append(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" '
        'viewBox="0 0 %d %d" font-family="%s">\n'
        % (int(W), int(H), int(W), int(H), FONT_FAMILY)
    )
    parts.append(
        "<!-- biological_mechanism_pathway SVG. Editable layers below. "
        "Every node/edge carries data-id and data-source-* attributes. -->\n"
    )
    parts.append("<defs>%s</defs>\n" % _markers(model))
    parts.append('<rect width="100%%" height="100%%" fill="%s"/>\n' % bg)

    # compartments
    parts.append('<g id="layer-compartments">\n')
    for comp in model.get("compartments", []):
        b = comp.get("bounds")
        if b and all(isinstance(b.get(k), (int, float)) for k in ("x", "y", "w", "h")):
            x, y, w, h = float(b["x"]), float(b["y"]), float(b["w"]), float(b["h"])
        else:
            continue
        parts.append(
            '<g id="compartment-%s" %s>\n'
            '<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="12" fill="#FAFAFA" '
            'stroke="#9E9E9E" stroke-width="1.2" stroke-dasharray="5 4"/>\n'
            '<text x="%.1f" y="%.1f" font-family="%s" font-size="%d" font-weight="bold" '
            'fill="#333333">%s</text>\n</g>\n'
            % (
                comp.get("id"),
                _data_attrs("compartment", comp),
                x, y, w, h,
                x + 10.0, y + COMPARTMENT_FONT_SIZE + 6.0,
                FONT_FAMILY, COMPARTMENT_FONT_SIZE, esc(comp.get("label", "")),
            )
        )
    parts.append("</g>\n")

    # relations
    parts.append('<g id="layer-relations">\n')
    for rel in model.get("relations", []):
        if rel.get("from") in positions and rel.get("to") in positions:
            parts.append(
                '<g id="relation-%s" %s>\n%s\n</g>\n'
                % (
                    rel.get("id"),
                    _attr(
                        **{
                            "data_type": rel.get("type"),
                            "data_from": rel.get("from"),
                            "data_to": rel.get("to"),
                            "data_source_doc": (rel.get("source") or {}).get("doc"),
                            "data_source_locator": (rel.get("source") or {}).get("locator"),
                        }
                    ),
                    _edge_svg(rel, ents, positions),
                )
            )
    parts.append("</g>\n")

    # entities
    parts.append('<g id="layer-entities">\n')
    for ent in model.get("entities", []):
        if ent["id"] not in positions:
            continue
        cx, cy = positions[ent["id"]]
        suffix = _disambiguation_suffix(ent, model)
        attrs = _attr(
            **{
                "data_molecule_type": ent.get("molecule_type"),
                "data_species": ent.get("species"),
                "data_compartment": ent.get("compartment"),
                "data_source_doc": (ent.get("source") or {}).get("doc"),
                "data_source_locator": (ent.get("source") or {}).get("locator"),
            }
        )
        parts.append(
            '<g id="entity-%s" %s>\n%s\n%s\n</g>\n'
            % (
                ent.get("id"), attrs,
                _node_shape(ent, cx, cy),
                _node_text(ent, cx, cy, suffix, show_species),
            )
        )
    parts.append("</g>\n")

    # legend
    parts.append('<g id="layer-legend">\n%s</g>\n' % _legend_svg(model, W, H))

    # annotations
    parts.append('<g id="layer-annotations">\n')
    if model.get("show_title",False):
        parts.append('<text id="figure-title" x="20" y="30" font-size="18" font-weight="bold" font-family="%s">%s</text>' % (FONT_FAMILY, esc(model["title"])))
    notes = model.get("uncertainty_notes", [])
    if notes:
        parts.append(
            '<text x="20" y="%.1f" font-family="%s" font-size="10" fill="#B2182B">'
            "Uncertainty notes: %d</text>\n" % (H - 16.0, FONT_FAMILY, len(notes))
        )
    loops = model.get("feedback_loops", [])
    for i, loop in enumerate(loops):
        parts.append(
            '<text x="20" y="%.1f" font-family="%s" font-size="10" fill="#762A83">%s</text>\n'
            % (H - 30.0 - i * 12.0, FONT_FAMILY, esc("Feedback: " + loop.get("kind", "feedback")))
        )
    parts.append("</g>\n")

    parts.append("</svg>\n")
    return "".join(parts)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Build layered SVG from a pathway model")
    ap.add_argument("model", help="path to model JSON")
    ap.add_argument("--out", required=True, help="output SVG path")
    args = ap.parse_args(argv)

    try:
        model = load_model(args.model)
    except ModelError as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 2

    svg = build_svg(model)
    out_dir = os.path.dirname(os.path.abspath(args.out))
    os.makedirs(out_dir, exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        fh.write(svg)
    print("wrote %s (%d bytes)" % (args.out, len(svg.encode("utf-8"))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

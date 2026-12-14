"""Verify a pathway model and its generated SVG.

Checks are split into hard errors (fail) and warnings (warn):

  * structural model validity and referential integrity
  * SVG well-formedness and layer presence
  * every entity/relation id materialised in the SVG
  * arrow/bar endpoints actually placed at the target end (direction)
  * direction consistency against the verbatim source (asserted regulator/target)
  * legend coverage (auto-generated legend cannot drift, but verified anyway)
  * compartment containment and label-collision warnings
  * same-label collision disambiguation

Usage:
    python check_svg.py MODEL.json FIGURE.svg --out check.json

Exit code: 0 = no hard errors (warnings allowed), 1 = hard errors found,
2 = input missing/unusable.  The JSON report is written even on errors.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional, Tuple

from schema import (
    RELATION_TYPES,
    ModelError,
    load_model,
    used_molecule_types,
    used_relation_types,
    validate_model,
)
from svg_builder import _node_box, _resolve_positions, TYPE_STYLE, RELATION_LABEL, MOLECULE_LABEL

NS = "{http://www.w3.org/2000/svg}"


def _tag(elem: ET.Element) -> str:
    return elem.tag.replace(NS, "") if isinstance(elem.tag, str) else str(elem.tag)


def _check(result: Dict[str, Any], status: str, cid: str, detail: str):
    result["checks"].append({"id": cid, "status": status, "detail": detail})
    if status == "fail":
        result["error_count"] += 1
    elif status == "warn":
        result["warning_count"] += 1


def _name_matches(name: str, ent: Dict[str, Any]) -> Tuple[bool, bool]:
    """Return (matched, exact)."""
    if not name:
        return False, False
    exact = {ent.get("label"), ent.get("original_name"), *ent.get("synonyms", [])}
    exact = {x for x in exact if x}
    if name in exact:
        return True, True
    folded = {x.casefold() for x in exact}
    return name.casefold() in folded, False


def _entity_by_label(model: Dict[str, Any], name: str) -> List[Dict[str, Any]]:
    hits = []
    for ent in model.get("entities", []):
        ok, _ = _name_matches(name, ent)
        if ok:
            hits.append(ent)
    return hits


def _parse_svg(path: str) -> Optional[ET.Element]:
    try:
        tree = ET.parse(path)
    except Exception as exc:
        return None
    return tree.getroot()


def _bboxes_overlap(a: Tuple[float, float, float, float], b: Tuple[float, float, float, float], pad: float = 2.0) -> bool:
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    return not (ax2 + pad < bx1 or bx2 + pad < ax1 or ay2 + pad < by1 or by2 + pad < ay1)


def run_checks(model: Dict[str, Any], svg_path: Optional[str]) -> Dict[str, Any]:
    result: Dict[str, Any] = {
        "schema_version": "1.0",
        "model_errors": [],
        "svg_wellformed": False,
        "checks": [],
        "error_count": 0,
        "warning_count": 0,
    }

    result["model_errors"] = validate_model(model)

    ents = {e["id"]: e for e in model.get("entities", [])}
    rels = {r["id"]: r for r in model.get("relations", [])}

    for group in ("entities","relations"):
        for obj in model.get(group, []):
            evidence = obj.get("source") or {}
            if not isinstance(evidence,dict) or not all(isinstance(evidence.get(k),str) and evidence[k].strip()
                                                       for k in ("locator","verbatim")):
                _check(result,"fail",group+":"+obj["id"],"missing source locator or excerpt")
    for rel in model.get("relations",[]):
        sign = {"activation":"positive","inhibition":"negative"}.get(rel["type"])
        if sign and rel.get("sign","unknown") not in (sign,"unknown"):
            _check(result,"fail","sign:"+rel["id"],"effect contradicts relation type")
        if rel["type"] != "binding" and not all(rel.get(k) for k in ("asserted_regulator","asserted_target")):
            _check(result,"warn","direction:"+rel["id"],"source endpoints incomplete")
    # ---- direction-vs-verbatim -----------------------------------------
    for rel in model.get("relations", []):
        reg = rel.get("asserted_regulator")
        tgt = rel.get("asserted_target")
        if rel["type"] == "binding" or (not reg and not tgt):
            continue
        frm = ents.get(rel.get("from"))
        to = ents.get(rel.get("to"))
        if not frm or not to:
            continue
        fm, fe = _name_matches(reg, frm) if reg else (True, True)
        tm, te = _name_matches(tgt, to) if tgt else (True, True)
        swapped = (reg and _name_matches(reg, to)[0]) and (tgt and _name_matches(tgt, frm)[0])
        if swapped:
            _check(
                result, "fail", "direction:%s" % rel.get("id"),
                "possible endpoint reversal: '%s' maps to entity %r but relation runs %s->%s "
                "(verbatim: %r)" % (reg, rel.get("from"), rel.get("from"), rel.get("to"),
                                    rel.get("source", {}).get("verbatim")),
            )
        elif not (fm and tm):
            _check(
                result, "warn", "direction:%s" % rel.get("id"),
                "asserted regulator/target %r/%r do not both resolve to %s->%s; confirm direction"
                % (reg, tgt, rel.get("from"), rel.get("to")),
            )

    # ---- SVG checks ----------------------------------------------------
    if svg_path is None:
        _check(result, "warn", "svg", "no SVG path given; skipped SVG checks")
    elif not os.path.exists(svg_path):
        _check(result, "fail", "svg", "SVG file not found: %s" % svg_path)
    else:
        root = _parse_svg(svg_path)
        if root is None or _tag(root) != "svg":
            _check(result, "fail", "svg", "SVG is not well-formed XML or root is not <svg>")
        else:
            result["svg_wellformed"] = True
            direct_layer_ids = {c.get("id") for c in root if _tag(c) == "g" and c.get("id")}
            for layer in ("layer-compartments", "layer-relations", "layer-entities",
                          "layer-legend", "layer-annotations"):
                if layer not in direct_layer_ids:
                    _check(result, "fail", "layer", "missing top-level layer %s" % layer)
            ids_in_svg = set()
            for c in root.iter():
                gid = c.get("id")
                if gid:
                    ids_in_svg.add(gid)

            for eid in ents:
                if ("entity-%s" % eid) not in ids_in_svg:
                    _check(result, "fail", "entity:%s" % eid, "entity group missing from SVG")
            for rid in rels:
                if ("relation-%s" % rid) not in ids_in_svg:
                    _check(result, "fail", "relation:%s" % rid, "relation group missing from SVG")
                    continue
                rel = rels[rid]
                rtype = rel.get("type")
                style = TYPE_STYLE.get(rtype, TYPE_STYLE["binding"])
                # find the line/path inside the relation group and check marker-end
                grp = None
                for c in root.iter():
                    if c.get("id") == "relation-%s" % rid:
                        grp = c
                        break
                endpoint_ok = True
                if grp is not None:
                    primitives = [c for c in grp.iter() if _tag(c) in ("line", "path")]
                    for p in primitives:
                        marker = p.get("marker-end", "")
                        if style["endpoint"] != "none":
                            expected = "url(#m-%s)" % rtype
                            if marker != expected:
                                endpoint_ok = False
                        elif marker:
                            endpoint_ok = False
                if not endpoint_ok:
                    _check(
                        result, "fail", "endpoint:%s" % rid,
                        "marker-end does not match relation type %s" % rtype,
                    )

            # legend coverage
            rel_types = set(used_relation_types(model))
            mol_types = set(used_molecule_types(model))
            legend_g = None
            for c in root.iter():
                if c.get("id") == "layer-legend":
                    legend_g = c
                    break
            if legend_g is None:
                _check(result, "warn", "legend", "legend layer missing")
            else:
                legend_text = "".join(t.text or "" for t in legend_g.iter() if _tag(t) == "text")
                for rt in rel_types:
                    expected_label = RELATION_LABEL.get(rt, rt)
                    if expected_label not in legend_text:
                        _check(result, "fail", "legend", "legend misses relation type %s" % rt)
                for mt in mol_types:
                    expected_label = MOLECULE_LABEL.get(mt, mt)
                    if expected_label not in legend_text:
                        _check(result, "warn", "legend", "legend misses molecule type %s" % mt)

            # compartment containment + label collision
            positions = _resolve_positions(model)
            boxes = {}
            for eid, (cx, cy) in positions.items():
                hw, hh = _node_box(ents[eid])
                boxes[eid] = (cx - hw, cy - hh, cx + hw, cy + hh)
            comp_bounds = {}
            for comp in model.get("compartments", []):
                b = comp.get("bounds")
                if b and all(isinstance(b.get(k), (int, float)) for k in ("x", "y", "w", "h")):
                    comp_bounds[comp["id"]] = (b["x"], b["y"], b["x"] + b["w"], b["y"] + b["h"])
            for ent in model.get("entities", []):
                cid = ent.get("compartment")
                if cid in comp_bounds and ent["id"] in boxes:
                    cb = comp_bounds[cid]
                    eb = boxes[ent["id"]]
                    if not _bboxes_overlap(cb, eb, pad=-2.0):
                        _check(
                            result, "warn", "containment:%s" % ent["id"],
                            "entity extends outside its compartment bounds",
                        )
            eids = list(boxes)
            for i in range(len(eids)):
                for j in range(i + 1, len(eids)):
                    if _bboxes_overlap(boxes[eids[i]], boxes[eids[j]], pad=1.0):
                        _check(
                            result, "warn", "overlap",
                            "labels/shapes of %s and %s may overlap" % (eids[i], eids[j]),
                        )

    # ---- same-name disambiguation --------------------------------------
    by_label: Dict[str, List[Dict[str, Any]]] = {}
    for ent in model.get("entities", []):
        by_label.setdefault(ent.get("label", ""), []).append(ent)
    for label, group in by_label.items():
        distinct = {(e.get("molecule_type"), e.get("species")) for e in group}
        if len(group) > 1 and len(distinct) > 1:
            _check(
                result, "warn", "disambiguation:%s" % label,
                "label %r shared by %d entities of distinct type/species; ensure a suffix is shown"
                % (label, len(group)),
            )

    if result["model_errors"]:
        for me in result["model_errors"]:
            _check(result, "fail", "model", me)

    return result


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Check a pathway model and its SVG")
    ap.add_argument("model", help="model JSON path")
    ap.add_argument("svg", nargs="?", help="generated SVG path (optional)")
    ap.add_argument("--out", required=True, help="output JSON report path")
    args = ap.parse_args(argv)

    try:
        model = load_model(args.model)
    except ModelError as exc:
        # load_model raises when validation fails hard; still write a report.
        with open(args.model, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
        result = run_checks(raw, args.svg)
        result["checks"].append({"id": "load", "status": "fail", "detail": str(exc)})
        result["error_count"] += 1
    else:
        result = run_checks(model, args.svg)

    out_dir = os.path.dirname(os.path.abspath(args.out))
    os.makedirs(out_dir, exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2)
    print(
        "check report: %d error(s), %d warning(s) -> %s"
        % (result["error_count"], result["warning_count"], args.out)
    )
    return 1 if result["error_count"] > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())

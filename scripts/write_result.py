"""Assemble result.json preserving case_id and the full output_contract.

The evaluator requires result.json to carry the original case_id and every
field of output_contract unchanged, plus honest status, sources, uncertainty,
limitations and change records.  This script copies those fields verbatim from
case.json and appends the run record.

Usage:
    python write_result.py --case case.json --model model.json --check check.json
        --svg figure.svg --png figure.png --pdf figure.pdf
        --backend cairosvg --out result.json
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import sys
from typing import Any, Dict, List, Optional


def _read_json(path: str) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _role_for(path: str) -> str:
    base = os.path.basename(path)
    if base == "model.json":
        return "model_source_of_truth"
    if base == "check.json":
        return "verification_report"
    if base == "result.json":
        return "result"
    ext = os.path.splitext(path)[1].lower()
    return {
        ".svg": "editable_source",
        ".png": "raster_preview",
        ".pdf": "vector_preview",
        ".txt": "note",
        ".md": "note",
    }.get(ext, "artifact")


def build_result(
    case_path: str,
    model: Dict[str, Any],
    check: Dict[str, Any],
    artifacts: List[str],
    backend: str,
    status: Optional[str] = None,
    changes: Optional[List[Dict[str, Any]]] = None,
    limitations: Optional[List[str]] = None,
) -> Dict[str, Any]:
    case = _read_json(case_path)
    case_id = case.get("case_id", "")
    contract = case.get("output_contract", {})

    if status is None:
        if check.get("error_count", 0) > 0:
            status = "partial"
        else:
            status = "completed"

    art_list = []
    for p in artifacts:
        art_list.append(
            {
                "path": os.path.basename(p),
                "role": _role_for(p),
                "mime": {
                    ".svg": "image/svg+xml",
                    ".png": "image/png",
                    ".pdf": "application/pdf",
                }.get(os.path.splitext(p)[1].lower(), "application/octet-stream"),
            }
        )

    result: Dict[str, Any] = {
        "case_id": case_id,
        "output_contract": contract,
        "status": status,
        "title": model.get("title", ""),
        "schema_version": model.get("schema_version", ""),
        "artifacts": art_list,
        "sources": model.get("source", {}),
        "evidence": _summarise_evidence(model),
        "uncertainty": model.get("uncertainty_notes", []),
        "feedback_loops": model.get("feedback_loops", []),
        "checks": {
            "errors": check.get("error_count", 0),
            "warnings": check.get("warning_count", 0),
            "report_file": "check.json",
        },
        "render_backend": backend,
        "changes": changes if changes is not None else [],
        "limitations": limitations if limitations is not None else [],
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }
    return result


def _summarise_evidence(model: Dict[str, Any]) -> Dict[str, Any]:
    """Count entities/relations by type and keep their source locators."""
    ent_evidence = []
    for e in model.get("entities", []):
        src = e.get("source") or {}
        ent_evidence.append(
            {
                "id": e.get("id"),
                "label": e.get("label"),
                "molecule_type": e.get("molecule_type"),
                "species": e.get("species"),
                "locator": src.get("locator"),
                "verbatim": src.get("verbatim"),
            }
        )
    rel_evidence = []
    for r in model.get("relations", []):
        src = r.get("source") or {}
        rel_evidence.append(
            {
                "id": r.get("id"),
                "from": r.get("from"),
                "to": r.get("to"),
                "type": r.get("type"),
                "sign": r.get("sign"),
                "uncertainty": r.get("uncertainty"),
                "locator": src.get("locator"),
                "verbatim": src.get("verbatim"),
            }
        )
    return {"entities": ent_evidence, "relations": rel_evidence}


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Write result.json")
    ap.add_argument("--case", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--check", required=True)
    ap.add_argument("--backend", default="unknown")
    ap.add_argument("--status", default=None)
    ap.add_argument("--artifact", action="append", default=[], help="repeatable output file path")
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)

    for p in [args.case, args.model, args.check]:
        if not os.path.exists(p):
            print("ERROR: missing input %s" % p, file=sys.stderr)
            return 2

    model = _read_json(args.model)
    check = _read_json(args.check)
    result = build_result(
        args.case, model, check, args.artifact, args.backend, status=args.status
    )

    out_dir = os.path.dirname(os.path.abspath(args.out))
    os.makedirs(out_dir, exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2)
    print("wrote %s" % args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

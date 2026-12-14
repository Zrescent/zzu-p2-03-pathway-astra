"""End-to-end orchestrator for one pathway case.

After the agent has read the primary literature and written the model at
<work>/model.json, this script performs the deterministic steps:

    model.json -> figure.svg (layered, editable)
                -> figure.png + figure.pdf (real previews)
                -> check.json   (verification report)
                -> result.json  (preserves case_id + output_contract)

It saves an honest partial result.json even when the model or a renderer is
missing, so a gap is never silently reported as success.

Runtime defaults match the evaluator (/input, /app/work, /app/output); every
path can be overridden for local self-tests.

Usage:
    python pipeline.py --input /input --work /app/work --output /app/output
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any, Dict, List, Optional

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from schema import ModelError, load_model  # noqa: E402
from svg_builder import build_svg  # noqa: E402
from check_svg import run_checks  # noqa: E402
import render as render_mod  # noqa: E402
import render_model as render_model_mod  # noqa: E402
import write_result as write_result_mod  # noqa: E402


def _inventory(input_dir: str) -> Dict[str, Any]:
    case_path = os.path.join(input_dir, "case.json")
    task_path = os.path.join(input_dir, "task.md")
    case = {}
    if os.path.exists(case_path):
        try:
            with open(case_path, "r", encoding="utf-8") as fh:
                case = json.load(fh)
        except Exception:
            case = {}
    materials = []
    for root, _dirs, files in os.walk(input_dir):
        for fn in files:
            if fn in ("case.json", "task.md"):
                continue
            materials.append(os.path.relpath(os.path.join(root, fn), input_dir))
    return {
        "case_id": case.get("case_id", ""),
        "output_contract": case.get("output_contract", {}),
        "task_exists": os.path.exists(task_path),
        "materials": materials,
    }


def _write_partial_result(
    output_dir: str, case_path: str, status: str, reason: str, artifacts: List[str]
) -> None:
    os.makedirs(output_dir, exist_ok=True)
    case = {}
    if os.path.exists(case_path):
        try:
            with open(case_path, "r", encoding="utf-8") as fh:
                case = json.load(fh)
        except Exception:
            pass
    result = {
        "case_id": case.get("case_id", ""),
        "output_contract": case.get("output_contract", {}),
        "status": status,
        "limitations": [reason],
        "artifacts": [
            {"path": os.path.basename(p), "role": "artifact"} for p in artifacts
        ],
    }
    out = os.path.join(output_dir, "result.json")
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2)
    print("wrote partial %s (status=%s)" % (out, status))


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Run the pathway figure pipeline")
    ap.add_argument("--input", default="/input")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--output", default="/app/output")
    ap.add_argument("--model", default=None, help="model path (default <work>/model.json)")
    ap.add_argument("--dpi", type=float, default=300.0)
    args = ap.parse_args(argv)

    inv = _inventory(args.input)
    print("case_id=%s" % inv["case_id"])
    print("contract type=%s" % type(inv["output_contract"]).__name__)
    print("task.md present=%s" % inv["task_exists"])
    print("materials (%d): %s" % (len(inv["materials"]), inv["materials"]))

    os.makedirs(args.work, exist_ok=True)
    os.makedirs(args.output, exist_ok=True)

    model_path = args.model or os.path.join(args.work, "model.json")
    case_path = os.path.join(args.input, "case.json")

    if not os.path.exists(model_path):
        _write_partial_result(
            args.output, case_path, "incomplete",
            "model.json not found at %s; the agent must extract entities/relations "
            "from the source material first" % model_path, [],
        )
        print("ERROR: model.json missing at %s" % model_path, file=sys.stderr)
        return 1

    try:
        model = load_model(model_path)
    except ModelError as exc:
        _write_partial_result(
            args.output, case_path, "incomplete", "model invalid: %s" % exc, []
        )
        print("ERROR: %s" % exc, file=sys.stderr)
        return 1

    svg_path = os.path.join(args.output, "figure.svg")
    png_path = os.path.join(args.output, "figure.png")
    pdf_path = os.path.join(args.output, "figure.pdf")
    check_path = os.path.join(args.output, "check.json")
    out_model = os.path.join(args.output, "model.json")

    svg = build_svg(model)
    with open(svg_path, "w", encoding="utf-8") as fh:
        fh.write(svg)

    backend = "unavailable"
    render_limitation = None
    try:
        backend = render_mod.render_svg(svg_path, png_path, pdf_path, args.dpi)
    except Exception as exc:
        # Last-resort: render the same model with matplotlib so a real PNG/PDF
        # preview still exists even without an SVG rasterizer.
        try:
            backend = render_model_mod.render_model(model, png_path, pdf_path, args.dpi)
            render_limitation = (
                "SVG rasterizer unavailable (%s); PNG/PDF rendered from model via %s"
                % (exc, backend)
            )
            print("WARN: %s" % render_limitation, file=sys.stderr)
        except Exception as exc2:
            render_limitation = "PNG/PDF render failed: %s; fallback failed: %s" % (exc, exc2)
            print("WARN: %s" % render_limitation, file=sys.stderr)

    check = run_checks(model, svg_path)
    with open(check_path, "w", encoding="utf-8") as fh:
        json.dump(check, fh, ensure_ascii=False, indent=2)

    # Copy the model into output so the figure can always be traced to source.
    with open(out_model, "w", encoding="utf-8") as fh:
        json.dump(model, fh, ensure_ascii=False, indent=2)

    artifacts = [svg_path, out_model, check_path]
    if os.path.exists(png_path):
        artifacts.append(png_path)
    if os.path.exists(pdf_path):
        artifacts.append(pdf_path)

    limitations = list(model.get("limitations", []))
    if not inv["task_exists"] or not inv["case_id"]:
        limitations.append("Missing task.md or case ID")
    if not inv["materials"] and not model.get("embedded_evidence"):
        limitations.append("No standalone material; verify any evidence embedded in task or case")
    if check.get("warning_count"):
        limitations.append("Review unresolved warnings in check.json")
    if backend != "unavailable":
        from edit import inspect_exports
        from pathlib import Path
        try:
            check["export"] = inspect_exports(Path(args.output))
            check["export"]["requested_dpi"] = args.dpi
            Path(check_path).write_text(json.dumps(check,ensure_ascii=False,indent=2),encoding="utf8")
        except Exception as exc:
            limitations.append("Export verification failed: "+str(exc))
    if render_limitation:
        limitations.append(render_limitation)
    if check.get("error_count", 0) > 0:
        limitations.append(
            "verification found %d hard error(s); see check.json" % check["error_count"]
        )

    result = write_result_mod.build_result(
        case_path, model, check, artifacts, backend,
        status="partial" if limitations else "completed",
        limitations=limitations, changes=model.get("changes",[]),
    )
    result_path = os.path.join(args.output, "result.json")
    with open(result_path, "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2)

    print("pipeline done; status=%s; backend=%s; errors=%d warnings=%d" % (
        result["status"], backend, check["error_count"], check["warning_count"],
    ))
    print("outputs in %s" % args.output)
    return 1 if check["error_count"] > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())

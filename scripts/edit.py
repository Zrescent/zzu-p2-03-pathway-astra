"""Fail closed on ambiguous SVG text edits. Use a fresh output directory."""
import hashlib
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from render import render_svg

NS = "{http://www.w3.org/2000/svg}"
ET.register_namespace("", NS[1:-1])
ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")


def apply(raw, edits):
    text = raw.decode("utf-8-sig")
    if re.search(r'<!DOCTYPE|<!ENTITY|@import|\\|<\?(?!xml\s)', text, re.I):
        raise ValueError("unsupported declarations or CSS escapes")
    root = ET.fromstring(text)
    if root.tag != NS+"svg" or not edits:
        raise ValueError("expected SVG and a nonempty patch list")
    by_id = {}
    for el in root.iter():
        if el.tag.split("}")[-1].lower() in ("script","foreignobject","image","animate","set","style"):
            raise ValueError("use a static, self-contained SVG with inline attributes")
        for k,v in el.attrib.items():
            key = k.split("}")[-1].lower()
            if key.startswith("on") or (key=="href" and not v.startswith("#")) or key=="base":
                raise ValueError("active or external reference")
            if re.search(r'url\s*\(', re.sub(r'url\(#[\w.:-]+\)', '', v), re.I):
                raise ValueError("unsupported URL")
        uid = el.get("id")
        if uid:
            if uid in by_id:
                raise ValueError("duplicate id "+uid)
            by_id[uid] = el
    seen = set()
    for item in edits:
        if not all(isinstance(item.get(k),str) and item[k].strip()
                   for k in ("id","before","after","reason","locator")):
            raise ValueError("missing edit fields")
        uid = item["id"]
        node = by_id.get(uid)
        if uid in seen or node is None or node.tag not in (NS+"text", NS+"tspan") or len(node):
            raise ValueError("expected unique leaf text/tspan: "+uid)
        if node.text != item["before"] or node.text == item["after"]:
            raise ValueError("stale or redundant edit: "+uid)
        node.text = item["after"]
        seen.add(uid)
    output = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    ET.fromstring(output)
    return output


def main(folder, patch, out):
    out.mkdir(parents=True,exist_ok=True)
    if any(out.iterdir()):
        raise ValueError("choose an empty output directory")
    case = json.loads((folder/"case.json").read_text(encoding="utf-8-sig"))
    report = dict(case_id=case["case_id"], output_contract=case["output_contract"],
                  status="partial", limitations=[], changes=[], artifacts=[], uncertainty=[])
    try:
        task = (folder/"task.md").read_text(encoding="utf-8-sig")
        spec = json.loads(patch.read_text(encoding="utf-8-sig"))
        src = (folder/spec["file"]).resolve()
        src.relative_to(folder.resolve())
        raw = src.read_bytes()
        edited = apply(raw,spec["edits"])
        (out/"original.svg").write_bytes(raw)
        (out/"figure.svg").write_bytes(edited)
        report.update(changes=spec["edits"], sources=[spec["file"],"task.md"],
                      task_sha256=hashlib.sha256(task.encode()).hexdigest(),
                      rollback="Restore original.svg byte for byte",
                      review="Inspect label bounds, font substitution and evidence before acceptance")
        report["render_backend"] = render_svg(*[str(out/("figure."+ext)) for ext in ("svg","png","pdf")])
        report["export"] = inspect_exports(out)
        report["status"]="completed"
    except Exception as exc:
        report["limitations"].append(str(exc))
        raise
    finally:
        for f in sorted(out.iterdir()):
            report["artifacts"].append(dict(path=f.name, sha256=hashlib.sha256(f.read_bytes()).hexdigest()))
        (out/"result.json").write_text(json.dumps(report,ensure_ascii=False,indent=2), encoding="utf-8")


def inspect_exports(out):
    import struct
    png = (out/"figure.png").read_bytes()
    pdf = (out/"figure.pdf").read_bytes()
    if not (png.startswith(b"\x89PNG\r\n\x1a\n") and b"IEND" in png[-12:]
            and pdf.startswith(b"%PDF-") and pdf.rstrip().endswith(b"%%EOF")):
        raise ValueError("truncated export")
    return dict(pixels=struct.unpack(">II",png[16:24]),pdf_bytes=len(pdf),check="headers and trailers")


if __name__ == "__main__":
    main(*map(Path,sys.argv[1:]))

"""Schema and validation for the biological mechanism/pathway figure model.

The model is the single source of truth shared by the SVG builder, the
renderer, the checker and result.json.  It is produced by the agent after
reading the primary literature (see SKILL.md and references/); the scripts in
this package only validate, lay out, draw and export what the model states.

This module has no third-party dependencies and runs on Python >= 3.8.
"""

from __future__ import annotations

import copy
import json
import os
from typing import Any, Dict, List, Optional, Tuple

SCHEMA_VERSION = "1.0"

MOLECULE_TYPES = (
    "gene",
    "protein",
    "family",
    "complex",
    "compound",
    "rna",
    "species",
    "compartment",
    "other",
)

RELATION_TYPES = ("activation", "inhibition", "binding", "modification", "transport")

SIGNS = ("positive", "negative", "neutral", "unknown")

UNCERTAINTY_LEVELS = ("none", "stated", "inferred")

CONFIDENCE_LEVELS = ("high", "medium", "low", "unknown")

# Relation type -> (sign semantics, line style, endpoint, default label)
RELATION_PROFILE = {
    "activation": ("positive", "solid", "arrow", "activates"),
    "inhibition": ("negative", "solid", "bar", "inhibits"),
    "binding": ("neutral", "dashed", "none", "binds"),
    "modification": ("unknown", "dashed", "arrow", "modifies"),
    "transport": ("neutral", "solid", "open_arrow", "transports"),
}


class ModelError(Exception):
    """A model defect that must be fixed before drawing."""


def _require_dict(obj: Any, where: str) -> Dict[str, Any]:
    if not isinstance(obj, dict):
        raise ModelError("%s must be an object" % where)
    return obj


def _require_str(obj: Any, where: str, allow_empty: bool = False) -> str:
    if not isinstance(obj, str) or (not allow_empty and not obj.strip()):
        raise ModelError("%s must be a non-empty string" % where)
    return obj


def _require_list(obj: Any, where: str) -> List[Any]:
    if not isinstance(obj, list):
        raise ModelError("%s must be a list" % where)
    return obj


def _require_enum(value: Any, allowed: Tuple[str, ...], where: str) -> str:
    if value not in allowed:
        raise ModelError("%s must be one of %s, got %r" % (where, allowed, value))
    return value


def validate_model(model: Any) -> List[str]:
    """Return a list of human-readable problems.

    Empty list means the model is structurally valid.  The function raises
    ModelError only for a non-dict top level; structural issues are returned
    as strings so the caller can aggregate them with semantic warnings.
    """
    problems: List[str] = []
    if not isinstance(model, dict):
        raise ModelError("model root must be an object")

    if model.get("schema_version") != SCHEMA_VERSION:
        problems.append(
            "schema_version must be %r (got %r)" % (SCHEMA_VERSION, model.get("schema_version"))
        )

    title = model.get("title", "")
    if not isinstance(title, str) or not title.strip():
        problems.append("title must be a non-empty string")

    canvas = model.get("canvas")
    if not isinstance(canvas, dict):
        problems.append("canvas must be an object")
    else:
        for key in ("width", "height"):
            v = canvas.get(key)
            if not isinstance(v, (int, float)) or v <= 0:
                problems.append("canvas.%s must be a positive number" % key)

    # -- compartments -----------------------------------------------------
    compartments = _require_list(model.get("compartments", []), "compartments")
    comp_ids: set = set()
    for i, comp in enumerate(compartments):
        where = "compartments[%d]" % i
        if not isinstance(comp, dict):
            problems.append("%s must be an object" % where)
            continue
        cid = comp.get("id")
        if not isinstance(cid, str) or not cid.strip():
            problems.append("%s.id is required" % where)
        elif cid in comp_ids:
            problems.append("duplicate compartment id %r" % cid)
        else:
            comp_ids.add(cid)
        if not isinstance(comp.get("label", ""), str) or not comp["label"].strip():
            problems.append("%s.label is required" % where)
        b = comp.get("bounds")
        if b is not None:
            if not isinstance(b, dict):
                problems.append("%s.bounds must be an object" % where)
            else:
                for key in ("x", "y", "w", "h"):
                    v = b.get(key)
                    if not isinstance(v, (int, float)) or v < 0:
                        problems.append("%s.bounds.%s must be a non-negative number" % (where, key))

    # -- entities ---------------------------------------------------------
    entities = _require_list(model.get("entities", []), "entities")
    ent_ids: set = set()
    for i, ent in enumerate(entities):
        where = "entities[%d]" % i
        if not isinstance(ent, dict):
            problems.append("%s must be an object" % where)
            continue
        eid = ent.get("id")
        if not isinstance(eid, str) or not eid.strip():
            problems.append("%s.id is required" % where)
        elif eid in ent_ids:
            problems.append("duplicate entity id %r" % eid)
        else:
            ent_ids.add(eid)
        label = ent.get("label")
        if not isinstance(label, str) or not label.strip():
            problems.append("%s.label is required" % where)
        mtype = ent.get("molecule_type", "other")
        if mtype not in MOLECULE_TYPES:
            problems.append("%s.molecule_type must be one of %s" % (where, MOLECULE_TYPES))
        comp = ent.get("compartment")
        if comp is not None:
            if comp not in comp_ids:
                problems.append("%s.compartment %r does not match any compartment" % (where, comp))
        if not isinstance(ent.get("species", ""), str):
            problems.append("%s.species must be a string" % where)
        pos = ent.get("position")
        if pos is not None:
            if not isinstance(pos, dict):
                problems.append("%s.position must be an object" % where)
            else:
                for key in ("x", "y"):
                    if not isinstance(pos.get(key), (int, float)):
                        problems.append("%s.position.%s must be a number" % (where, key))
        if not isinstance(ent.get("synonyms", []), list):
            problems.append("%s.synonyms must be a list" % where)
        for j, syn in enumerate(ent.get("synonyms", [])):
            if not isinstance(syn, str):
                problems.append("%s.synonyms[%d] must be a string" % (where, j))

    # -- relations --------------------------------------------------------
    relations = _require_list(model.get("relations", []), "relations")
    rel_ids: set = set()
    for i, rel in enumerate(relations):
        where = "relations[%d]" % i
        if not isinstance(rel, dict):
            problems.append("%s must be an object" % where)
            continue
        rid = rel.get("id")
        if not isinstance(rid, str) or not rid.strip():
            problems.append("%s.id is required" % where)
        elif rid in rel_ids:
            problems.append("duplicate relation id %r" % rid)
        else:
            rel_ids.add(rid)
        for key in ("from", "to"):
            v = rel.get(key)
            if v not in ent_ids:
                problems.append("%s.%s %r does not match any entity" % (where, key, v))
        if rel.get("from") == rel.get("to") and rel.get("from") is not None:
            problems.append("%s: self-loop from==to (%r)" % (where, rel.get("from")))
        rtype = rel.get("type", "")
        if rtype not in RELATION_TYPES:
            problems.append("%s.type must be one of %s" % (where, RELATION_TYPES))
        sign = rel.get("sign", "unknown")
        if sign not in SIGNS:
            problems.append("%s.sign must be one of %s" % (where, SIGNS))
        unc = rel.get("uncertainty", "none")
        if unc not in UNCERTAINTY_LEVELS:
            problems.append("%s.uncertainty must be one of %s" % (where, UNCERTAINTY_LEVELS))
        if rel.get("confidence", "unknown") not in CONFIDENCE_LEVELS:
            problems.append("%s.confidence must be one of %s" % (where, CONFIDENCE_LEVELS))

    # -- feedback loops ---------------------------------------------------
    loops = _require_list(model.get("feedback_loops", []), "feedback_loops")
    for i, loop in enumerate(loops):
        where = "feedback_loops[%d]" % i
        if not isinstance(loop, dict):
            problems.append("%s must be an object" % where)
            continue
        rids = loop.get("relation_ids", [])
        if not isinstance(rids, list) or not rids:
            problems.append("%s.relation_ids must be a non-empty list" % where)
        for rid in rids:
            if rid not in rel_ids:
                problems.append("%s references unknown relation %r" % (where, rid))
        kind = loop.get("kind")
        if kind not in ("negative_feedback", "positive_feedback", "feedback", "feedforward"):
            problems.append(
                "%s.kind must be one of negative_feedback/positive_feedback/feedback/feedforward"
                % where
            )

    # -- legend (optional; if present must be a list of objects) ----------
    legend = model.get("legend")
    if legend is not None and not isinstance(legend, list):
        problems.append("legend must be a list")

    return problems


def load_model(path: str) -> Dict[str, Any]:
    """Load and validate a model JSON file, raising ModelError on failure."""
    if not os.path.exists(path):
        raise ModelError("model file not found: %s" % path)
    with open(path, "r", encoding="utf-8") as fh:
        try:
            model = json.load(fh)
        except json.JSONDecodeError as exc:
            raise ModelError("invalid JSON in %s: %s" % (path, exc))
    problems = validate_model(model)
    if problems:
        raise ModelError("model failed validation:\n- " + "\n- ".join(problems))
    return model


def entity_lookup(model: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    return {ent["id"]: ent for ent in model.get("entities", [])}


def relation_lookup(model: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    return {rel["id"]: rel for rel in model.get("relations", [])}


def used_relation_types(model: Dict[str, Any]) -> List[str]:
    seen: List[str] = []
    for rel in model.get("relations", []):
        if rel.get("type") in RELATION_TYPES and rel["type"] not in seen:
            seen.append(rel["type"])
    return seen


def used_molecule_types(model: Dict[str, Any]) -> List[str]:
    seen: List[str] = []
    for ent in model.get("entities", []):
        t = ent.get("molecule_type", "other")
        if t in MOLECULE_TYPES and t not in seen:
            seen.append(t)
    return seen


def deep_copy(model: Dict[str, Any]) -> Dict[str, Any]:
    return copy.deepcopy(model)

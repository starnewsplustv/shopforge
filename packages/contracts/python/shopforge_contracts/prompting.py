"""Prompt-driven editing: turn a shop-floor sentence into a typed proposal.

The deterministic parser here is the offline/CI provider and the fallback when no model provider is
configured. It understands a small, explicit command set and asks a question whenever a sentence
could mean more than one edit. It never reads capture-note text as commands: notes are evidence, and
only a measurement named by its id ("use m.spacing") can supply a value.
"""
from __future__ import annotations

import re

from .model import features_by_id, holes, locks
from .schemas import schema_errors
from .units import UnitError, to_mm

PERMITTED_OPS = ["resize_base", "set_hole_diameter", "move_hole", "set_flange_height", "set_bend_recipe"]
FORBIDDEN = re.compile(r"\b(release|approve|publish|sign[- ]?off|delete|unlock|ship it|send to (the )?(cutter|waterjet))\b")
_NUM = r"-?\d+(?:[- ]\d+/\d+)|-?\d+/\d+|-?\d*\.\d+|-?\d+"
_UNIT = r"mm|millimet(?:er|re)s?|cm|in(?:ch(?:es)?)?\b|\"|''|”|m\b"
LEN = re.compile(rf"(?P<num>{_NUM})\s*(?P<unit>{_UNIT})?", re.I)
MEAS = re.compile(r"\b(m\.[a-z0-9._-]+|meas\.[a-z0-9._-]+)", re.I)
SIDE_WORDS = {"-x": ["left", "-x", "drain end", "datum side"], "+x": ["right", "+x"], "-y": ["front", "-y", "near"], "+y": ["back", "rear", "+y", "far"]}
HOLE_WORDS = {"ll": ["lower left", "bottom left", "front left"], "lr": ["lower right", "bottom right", "front right"],
              "ul": ["upper left", "top left", "back left", "rear left"], "ur": ["upper right", "top right", "back right", "rear right"]}


def _unit(u: str | None) -> str | None:
    if not u:
        return None
    u = u.lower()
    if u.startswith("mil") or u == "mm":
        return "mm"
    if u in ('"', "''", "”") or u.startswith("in"):
        return "in"
    return {"cm": "cm", "m": "m"}.get(u)


def _length(text: str, after: int = 0):
    """First length at/after position `after`: ({value, unit} | None, unit_missing)."""
    m = LEN.search(text, after)
    if not m:
        return None, False
    num = m.group("num").strip()
    u = _unit(m.group("unit"))
    return ({"value": num if not re.fullmatch(r"-?\d+(\.\d+)?", num) else float(num) if "." in num else int(num), "unit": u} if u else
            {"value": num, "unit": None}), u is None


def _proposal(status, ops=(), explanation="", question=None, warnings=(), errors=(), used=(), provider="deterministic"):
    p = {"status": status, "operations": list(ops), "explanation": explanation, "provider": provider}
    if question:
        p["question"] = question
    if warnings:
        p["warnings"] = list(warnings)
    if errors:
        p["errors"] = list(errors)
    if used:
        p["measurements_used"] = list(used)
    return p


def context_for(defn: dict, measurements: list[dict], notes: list[dict], selected: str | None) -> dict:
    """The only things a provider gets to see: feature ids and dims, locks, permitted ops, units, measurements, notes as data."""
    feats = []
    for f in defn["features"]:
        keep = {k: v for k, v in f.items() if k in ("id", "type", "label", "edge", "x_min_mm", "y_min_mm", "width_mm", "height_mm", "x_mm", "y_mm", "diameter_mm", "angle_deg")}
        feats.append(keep)
    return {"part_id": defn["part_id"], "units": "mm (inputs may use mm, cm, m or in; keep the unit the user said)", "features": feats,
            "locked_features": sorted(locks(defn)), "permitted_operations": PERMITTED_OPS, "selected_feature_id": selected,
            "material": defn.get("material"), "bend_recipe": defn.get("bend_recipe"),
            "measurements": [{k: m.get(k) for k in ("id", "label", "entered_text", "entered_unit", "verification_status")} for m in measurements],
            "capture_notes": [{"note_id": n["note_id"], "text": n.get("text") or n.get("transcript") or ""} for n in notes]}


def _resolve_measurement(text, measurements):
    m = MEAS.search(text)
    if not m:
        return None, None
    mid = m.group(1).rstrip(".")
    for x in measurements:
        if x["id"].lower() == mid.lower():
            return {"value": x["entered_text"], "unit": x["entered_unit"]}, x["id"]
    return "missing", mid


def _side(text, sides=("-x", "+x", "-y", "+y")):
    found = [s for s in sides if any(re.search(rf"(?<![a-z]){re.escape(w)}(?![a-z])", text) for w in SIDE_WORDS[s])]
    return found


def parse_command(text: str, defn: dict, selected: str | None = None, measurements: list[dict] | None = None,
                  notes: list[dict] | None = None) -> dict:
    measurements = measurements or []
    t = " " + re.sub(r"\s+", " ", text.strip().lower()).replace("ø", " diameter ").replace("⌀", " diameter ") + " "
    feats = features_by_id(defn)
    base = next(f for f in defn["features"] if f["type"] == "rectangular_base")
    hole_ids = [h["id"] for h in holes(defn)]
    flange_ids = [f["id"] for f in defn["features"] if f["type"] == "edge_flange"]
    locked = locks(defn)
    if FORBIDDEN.search(t):
        return _proposal("rejected", explanation="Commands can only propose geometry edits. Review, release and unlocking are separate signed-in actions in the release card.")

    # value: an explicit measurement id wins, else the first length in the sentence
    used = []
    mval, mid = _resolve_measurement(t, measurements)
    if mval == "missing":
        return _proposal("rejected", explanation=f"No measurement {mid} on this job.")

    def value_after(keyword_pos=0):
        if mval:
            used.append(mid)
            return mval, False
        return _length(t, keyword_pos)

    def need_unit(val):
        if isinstance(val, dict) and val["unit"] is None:
            return {"text": f"Is {val['value']} in millimetres or inches?", "choices": None}
        return None

    def ask_unit(build):
        v, missing = value_after()
        if v is None:
            return None
        if missing:
            return _proposal("question", explanation="The sentence gives a number without a unit.",
                             question={"text": f"Is {v['value']} millimetres or inches?",
                                       "choices": [{"label": f"{v['value']} {u}", "operations": build({"value": v["value"], "unit": u})} for u in ("mm", "in")]},
                             used=used)
        return v

    # ---------------------------------------------------------------- holes
    if re.search(r"\bholes?\b", t):
        named = [f"hole.{k}" for k, ws in HOLE_WORDS.items() if any(w in t for w in ws) and f"hole.{k}" in hole_ids]
        named += [h for h in hole_ids if h in t and h not in named]
        all_holes = bool(re.search(r"\b(all|every|each)\b[^.]*\bholes?\b|\bholes\b", t)) and not named
        if " move " in t or t.startswith(" move"):
            targets = named or ([selected] if selected in hole_ids else [])
            if len(targets) != 1:
                return _proposal("question", explanation="Which hole should move?",
                                 question={"text": "Which hole do you mean?" + (f" ({selected} is selected and is not a hole.)" if selected and selected not in hole_ids else ""),
                                           "choices": [{"label": h, "operations": []} for h in hole_ids]})
            m = re.search(rf"to\s*\(?\s*({_NUM})\s*({_UNIT})?\s*,\s*({_NUM})\s*({_UNIT})?", t, re.I)
            if not m:
                return _proposal("rejected", explanation="Say where to move it, e.g. 'move hole.ll to 50, 40 mm'.")
            ux, uy = _unit(m.group(2)) or _unit(m.group(4)), _unit(m.group(4)) or _unit(m.group(2))
            if not ux:
                return _proposal("rejected", explanation="Give a unit for the new position (mm or in).")
            op = {"op": "move_hole", "feature_id": targets[0], "x": {"value": m.group(1), "unit": ux}, "y": {"value": m.group(3), "unit": uy}}
            warn = [f"{targets[0]} is locked to its mounting datum; the preview will refuse to move it."] if targets[0] in locked else []
            return _proposal("proposal", [op], f"Move {targets[0]} to ({m.group(1)}, {m.group(3)}) {ux} from the part datum.", warnings=warn)
        if mval or LEN.search(t):
            if named:
                targets = named
            elif all_holes:
                targets = hole_ids
            elif selected in hole_ids:
                targets = [selected]
            else:
                lead = f"{selected} is selected, which is not a hole. " if selected else ""
                v, _ = value_after()
                vv = v if v and v.get("unit") else None
                ch = ([{"label": "all holes", "operations": [{"op": "set_hole_diameter", "feature_id": h, "diameter": vv} for h in hole_ids]}] +
                      [{"label": h, "operations": [{"op": "set_hole_diameter", "feature_id": h, "diameter": vv}]} for h in hole_ids]) if vv else \
                     [{"label": h, "operations": []} for h in hole_ids]
                return _proposal("question", explanation="The command names a hole but not which one.", question={"text": lead + "Which hole?", "choices": ch}, used=used)
            build = lambda L: [{"op": "set_hole_diameter", "feature_id": h, "diameter": L} for h in targets]
            v = ask_unit(build)
            if v is None:
                return _proposal("rejected", explanation="No diameter found in the command.")
            if v.get("status"):
                return v
            ops = build(v)
            return _proposal("proposal", ops, f"Set {'all holes' if len(targets) > 1 else targets[0]} to diameter {v['value']} {v['unit']}. Hole centres stay where they are.", used=used)

    # ---------------------------------------------------------------- flanges
    if re.search(r"\bflanges?\b|\blip\b|\bside wall", t) and flange_ids:
        sides = _side(t)
        targets = [f["id"] for f in defn["features"] if f["type"] == "edge_flange" and f["edge"] in sides]
        if re.search(r"\ball (the |four )?flanges\b|\bevery flange|\bflanges\b", t) and not targets:
            targets = flange_ids
        if not targets and selected in flange_ids:
            targets = [selected]
        if not targets:
            lead = f"{selected} is selected, which is not a flange. " if selected else ""
            return _proposal("question", explanation="Which flange?", question={"text": lead + "Which flange do you mean?",
                             "choices": [{"label": f"{f['id']} ({f['edge']} edge)", "operations": []} for f in defn["features"] if f["type"] == "edge_flange"]})
        rel = re.search(r"\b(raise|lower|up|down|increase|decrease|taller|shorter)\b.*\bby\b", t)
        v = ask_unit(lambda L: [{"op": "set_flange_height", "feature_id": f, "height": L} for f in targets])
        if v is None:
            return _proposal("rejected", explanation="No flange height found in the command.")
        if v.get("status"):
            return v
        if rel:
            try:
                d = to_mm(v["value"], v["unit"]) * (-1 if re.search(r"\b(lower|down|decrease|shorter)\b", t) else 1)
            except UnitError as e:
                return _proposal("rejected", explanation=str(e))
            ops = [{"op": "set_flange_height", "feature_id": f, "height": {"value": round(feats[f]["height_mm"] + d, 6), "unit": "mm"}} for f in targets]
            return _proposal("proposal", ops, f"Change {', '.join(targets)} by {'+' if d >= 0 else ''}{v['value']} {v['unit']} ({d:+.3f} mm), outside height.", used=used)
        ops = [{"op": "set_flange_height", "feature_id": f, "height": v} for f in targets]
        return _proposal("proposal", ops, f"Set {', '.join(targets)} to {v['value']} {v['unit']} outside height.", used=used)

    # ---------------------------------------------------------------- base size
    m = re.search(r"\b(wider|widen|narrower|narrow|width|wide|longer|lengthen|shorter|shorten|length|long|deeper|shallower|depth|deep|taller|height)\b", t)
    if m:
        word = m.group(1)
        axis = "x" if word in ("wider", "widen", "narrower", "narrow", "width", "wide", "longer", "lengthen", "shorter", "shorten", "length", "long") else "y"
        key = "width_mm" if axis == "x" else "height_mm"
        cur = base[key]
        rel = re.search(r"\bby\b", t)
        grows = [s for s in _side(t, (f"-{axis}", f"+{axis}"))]
        keep = re.search(r"\b(keep|hold|fix|leave)\b", t)
        if len(grows) == 1:
            fixed = grows[0] if keep or "datum" in t else ("-" if grows[0][0] == "+" else "+") + axis
        elif re.search(r"from the datum|datum stays|datum fixed", t):
            fixed = f"-{axis}"
        else:
            fixed = None

        def build(L):
            return [{"op": "resize_base", "feature_id": base["id"], "axis": axis, "size": L, "fixed_edge": fixed or f"-{axis}"}]
        v = ask_unit(build)
        if v is None:
            return _proposal("rejected", explanation=f"No {'width' if axis == 'x' else 'depth'} value found in the command.")
        if v.get("status"):
            return v
        size = v
        if rel:
            try:
                d = to_mm(v["value"], v["unit"]) * (-1 if word in ("narrower", "narrow", "shorter", "shorten", "shallower") else 1)
            except UnitError as e:
                return _proposal("rejected", explanation=str(e))
            size = {"value": round(cur + d, 6), "unit": "mm"}
        if fixed is None:
            choices = [{"label": f"grow at the {'+' if e[0] == '-' else '-'}{axis.upper()} edge ({'right' if axis == 'x' and e == '-x' else 'left' if axis == 'x' else 'back' if e == '-y' else 'front'}), keep the {e} edge",
                        "operations": [{"op": "resize_base", "feature_id": base["id"], "axis": axis, "size": size, "fixed_edge": e}]} for e in (f"-{axis}", f"+{axis}")]
            return _proposal("question", explanation="The base can change on either side.",
                             question={"text": f"Which edge stays put? Locked holes keep their datum coordinates either way.", "choices": choices}, used=used)
        return _proposal("proposal", [{"op": "resize_base", "feature_id": base["id"], "axis": axis, "size": size, "fixed_edge": fixed}],
                         f"Resize the base {axis.upper()} to {size['value']} {size['unit']}, keeping the {fixed} edge fixed. Locked holes keep their coordinates.", used=used)

    return _proposal("rejected", explanation="I couldn't map that to an edit. Try e.g. 'make it 360 mm wide, keep the left edge', 'holes 12 mm', "
                                             "'raise the right flange to 60 mm', or use the numeric editor.")


def validate_proposal(p: dict, defn: dict) -> list[dict]:
    """Same schema as direct edits, plus every feature id must exist. Used on every provider's output."""
    errs = schema_errors("prompt_proposal.v1.json", p)
    if errs:
        return errs
    feats = features_by_id(defn)
    ops = list(p["operations"]) + [o for c in (p.get("question") or {}).get("choices", []) for o in c["operations"]]
    for o in ops:
        if o.get("feature_id") not in feats:
            errs.append({"code": "UNKNOWN_FEATURE", "message": f"proposal references unknown feature {o.get('feature_id')!r}"})
    if p["status"] == "proposal" and not p["operations"]:
        errs.append({"code": "EMPTY_PROPOSAL", "message": "a proposal must contain operations"})
    return errs

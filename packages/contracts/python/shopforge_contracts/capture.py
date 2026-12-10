"""Semantic checks on a capture manifest (beyond the JSON schema).

The schema checks shapes. This checks that every reference resolves, ids are
unique, and every entered length parses with the shared unit parser. Free text
(notes, transcripts, labels) is stored as data and never interpreted.
"""
from __future__ import annotations

from .schemas import schema_errors
from .units import UnitError, to_mm

EXT = {"image/jpeg": "jpg", "audio/wav": "wav", "audio/mp4": "m4a", "application/octet-stream": "bin", "model/gltf-binary": "glb"}


def _err(code: str, path: str, message: str) -> dict:
    return {"code": code, "path": path, "message": message}


def capture_problems(m: dict) -> list[dict]:
    errs = [{"code": "SCHEMA", **e} for e in schema_errors("capture_manifest.v1.json", m)]
    if errs:
        return errs
    out: list[dict] = []
    blobs = {}
    for i, b in enumerate(m["blobs"]):
        if b["blob_id"] in blobs:
            out.append(_err("DUPLICATE_ID", f"/blobs/{i}", f"blob {b['blob_id']} listed twice"))
        blobs[b["blob_id"]] = b
    photos = {}
    for i, p in enumerate(m["photos"]):
        if p["photo_id"] in photos:
            out.append(_err("DUPLICATE_ID", f"/photos/{i}", f"photo {p['photo_id']} listed twice"))
        photos[p["photo_id"]] = p
        b = blobs.get(p["blob_id"])
        if not b or b["kind"] != "photo" or b["media_type"] != "image/jpeg":
            out.append(_err("BAD_REFERENCE", f"/photos/{i}/blob_id", f"photo {p['photo_id']} needs a JPEG photo blob"))

    def anchor_ok(a, path):
        if a is not None and a["photo_id"] not in photos:
            out.append(_err("BAD_REFERENCE", path, f"anchor photo {a['photo_id']} is not in this capture"))

    marks = set()
    for i, k in enumerate(m["marked_features"]):
        if k["mark_id"] in marks:
            out.append(_err("DUPLICATE_ID", f"/marked_features/{i}", f"mark {k['mark_id']} listed twice"))
        marks.add(k["mark_id"])
        anchor_ok(k["anchor"], f"/marked_features/{i}/anchor")
    notes = set()
    for i, n in enumerate(m["notes"]):
        if n["note_id"] in notes:
            out.append(_err("DUPLICATE_ID", f"/notes/{i}", f"note {n['note_id']} listed twice"))
        notes.add(n["note_id"])
        anchor_ok(n.get("anchor"), f"/notes/{i}/anchor")
        if n["kind"] == "voice":
            b = blobs.get(n["audio_blob_id"])
            if not b or b["kind"] != "audio":
                out.append(_err("BAD_REFERENCE", f"/notes/{i}/audio_blob_id", "voice note needs an audio blob"))
    meas = set()
    for i, x in enumerate(m["measurements"]):
        if x["measurement_id"] in meas:
            out.append(_err("DUPLICATE_ID", f"/measurements/{i}", f"measurement {x['measurement_id']} listed twice"))
        meas.add(x["measurement_id"])
        anchor_ok(x.get("anchor"), f"/measurements/{i}/anchor")
        for mk in x.get("mark_ids", []):
            if mk not in marks:
                out.append(_err("BAD_REFERENCE", f"/measurements/{i}/mark_ids", f"mark {mk} is not in this capture"))
        try:
            if to_mm(x["entered_text"], x["entered_unit"]) <= 0:
                out.append(_err("INVALID_LENGTH", f"/measurements/{i}/entered_text", "length must be positive"))
            if "tolerance_text" in x and to_mm(x["tolerance_text"], x["entered_unit"]) < 0:
                out.append(_err("INVALID_LENGTH", f"/measurements/{i}/tolerance_text", "tolerance must not be negative"))
        except UnitError as e:
            out.append(_err(e.code, f"/measurements/{i}", str(e)))
    return out


def normalized_measurements(m: dict) -> list[dict]:
    rows = []
    for x in m["measurements"]:
        rows.append({**x, "normalized_mm": to_mm(x["entered_text"], x["entered_unit"]),
                     "tolerance_mm": to_mm(x["tolerance_text"], x["entered_unit"]) if "tolerance_text" in x else None})
    return rows


def manifest_from_script(script: dict, files: dict[str, bytes], *, job_id: str, capture_id: str, started_at: str,
                         platform: str = "replay") -> tuple[dict, dict[str, bytes]]:
    """Build a manifest and its blobs from a recorded capture script (fixtures/captures/*/script.json).

    files maps script file names to the bytes the phone will upload (already stripped).
    Used by the Python tests and the acceptance demo; the Kotlin replay builds the same thing.
    """
    import hashlib

    blobs, data = [], {}

    def add(blob_id, name, media_type, kind):
        b = files[name]
        blobs.append({"blob_id": blob_id, "sha256": hashlib.sha256(b).hexdigest(), "bytes": len(b), "media_type": media_type, "kind": kind})
        data[blob_id] = b

    photos = []
    for p in script["photos"]:
        add(f"b.{p['photo_id']}", p["file"], "image/jpeg", "photo")
        photos.append({"photo_id": p["photo_id"], "blob_id": f"b.{p['photo_id']}", "width": p["width"], "height": p["height"], "taken_at": started_at})
    notes = []
    for n in script["notes"]:
        note = {"note_id": n["note_id"], "kind": n["kind"], "created_at": started_at}
        if n["kind"] == "voice":
            add(f"b.{n['note_id']}", n["audio_file"], "audio/wav", "audio")
            note["audio_blob_id"] = f"b.{n['note_id']}"
            note["transcript"] = n["transcript"]
        else:
            note["text"] = n["text"]
        if "anchor" in n:
            note["anchor"] = n["anchor"]
        notes.append(note)
    dev = {k: v for k, v in script["device"].items() if k in ("model", "os_version", "app_version", "capabilities")}
    manifest = {"schema": "shopforge.capture_manifest/1", "capture_id": capture_id, "job_id": job_id,
                "device": {"platform": platform, **dev}, "started_at": started_at,
                "coordinate_convention": "shopforge.job_frame/1", "location_recorded": False,
                "blobs": blobs, "photos": photos, "notes": notes, "marked_features": script["marked_features"],
                "measurements": [{**x, "created_at": started_at} for x in script["measurements"]]}
    return manifest, data

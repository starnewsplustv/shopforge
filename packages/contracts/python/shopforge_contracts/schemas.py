"""Load and validate the versioned JSON Schemas in packages/contracts/schemas."""
from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

SCHEMA_DIR = Path(os.environ.get("SHOPFORGE_SCHEMA_DIR", Path(__file__).resolve().parents[2] / "schemas"))


@lru_cache
def _registry() -> Registry:
    resources = []
    for p in sorted(SCHEMA_DIR.glob("*.json")):
        doc = json.loads(p.read_text())
        res = Resource.from_contents(doc)
        resources.append((doc["$id"], res))
        resources.append((p.name, res))
    return Registry().with_resources(resources)


@lru_cache
def validator(name: str) -> Draft202012Validator:
    doc = json.loads((SCHEMA_DIR / name).read_text())
    return Draft202012Validator(doc, registry=_registry())


def schema_errors(name: str, instance) -> list[dict]:
    errs = sorted(validator(name).iter_errors(instance), key=lambda e: list(e.absolute_path))
    return [{"code": "SCHEMA_INVALID", "path": "/" + "/".join(map(str, e.absolute_path)), "message": e.message} for e in errs]

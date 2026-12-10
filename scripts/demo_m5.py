#!/usr/bin/env python3
"""Milestone 5 acceptance demo: replay the recorded shop commands through the prompt API and the normal
preview path, with the deterministic provider (no network). Needs a fresh stack and the replay jar
(a field capture is synced first so commands can reference m.spacing and the injection note exists).

    SHOPFORGE_RESET=1 scripts/up.sh
    .venv/bin/python scripts/demo_m5.py
"""
from __future__ import annotations

import datetime as dt
import json
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
JAR = ROOT / "apps/android/core/build/libs/shopforge-replay.jar"
H = lambda u: {"Authorization": f"Bearer dev-{u}"}
LABELS = {"plate": "SYNTHETIC conveyor pan mounting plate", "pan": "SYNTHETIC conveyor drip pan"}


class Demo:
    def __init__(self, base):
        self.c, self.base, self.steps, self.ms = httpx.Client(base_url=base, timeout=120), base, [], []

    def check(self, step, ok, **d):
        self.steps.append({"step": step, "passed": bool(ok), **d})
        print(f"[{'PASS' if ok else 'FAIL'}] {step}" + (f"  {json.dumps(d, default=str)[:200]}" if d else ""))

    def job(self, key):
        jid = next(j["id"] for j in self.c.get("/api/jobs", headers=H("fabricator")).json() if j["asset_label"] == LABELS[key])
        return self.c.get(f"/api/jobs/{jid}", headers=H("fabricator")).json()

    def prompt(self, jid, base, text, selected=None, user="fabricator"):
        t = time.perf_counter()
        r = self.c.post(f"/api/jobs/{jid}/prompt", json={"base_revision_id": base, "text": text, "selected_feature_id": selected}, headers=H(user))
        self.ms.append((time.perf_counter() - t) * 1000)
        return r

    def preview(self, jid, base, ops, user="fabricator"):
        r = self.c.post(f"/api/jobs/{jid}/previews", json={"base_revision_id": base, "operations": ops, "source": "prompt"}, headers=H(user))
        if r.status_code != 201:
            return r.json()
        p = r.json()
        while p["status"] in ("queued", "running"):
            time.sleep(0.1)
            p = self.c.get(f"/api/previews/{p['id']}", headers=H(user)).json()
        return p


def main(base="http://127.0.0.1:8000"):
    d = Demo(base)
    prov = d.c.get("/api/prompt-provider", headers=H("fabricator")).json()
    d.check("prompt provider is the offline deterministic parser (no network in CI)", prov == {"provider": "deterministic", "enabled": True}, provider=prov)

    # a field capture on the pan, so commands can cite m.spacing and the injection-style note is on the job
    pan = d.job("pan")
    store = tempfile.mkdtemp(prefix="sf-m5-")
    subprocess.run(["java", "-jar", str(JAR), "capture", "--store", store, "--script", str(ROOT / "fixtures/captures/pan_visit_1/script.json"),
                    "--job", pan["id"]], capture_output=True, check=True)
    s = subprocess.run(["java", "-jar", str(JAR), "sync", "--store", store, "--api", base, "--token", "dev-tech"], capture_output=True, text=True)
    d.check("field capture synced (note with prompt-like text is on the job)", s.returncode == 0)

    cases = json.loads((ROOT / "fixtures/prompts/shop_commands.json").read_text())["cases"]
    for case in cases:
        j = d.job(case["job"])
        user = "shop-lead" if case.get("capture") else "fabricator"  # fabricator is not a member of... (both are; shop-lead sees captures too)
        e = case["expect"]
        r = d.prompt(j["id"], j["current_revision_id"], case["text"], case.get("selected"), user)
        p = r.json()
        ok = r.status_code == 200 and p["status"] == e["status"]
        detail = {"status": p.get("status"), "q": (p.get("question") or {}).get("text", "")[:70]}
        if ok and "question_contains" in e:
            ok = e["question_contains"] in p["question"]["text"]
        if ok and "warning_contains" in e:
            ok = any(e["warning_contains"] in w for w in p.get("warnings", []))
        if ok and "measurements_used" in e:
            ok = p.get("measurements_used") == e["measurements_used"]
        if ok and e.get("preview"):
            ops = p["question"]["choices"][e.get("pick", 0)]["operations"] if p["status"] == "question" else p["operations"]
            pv = d.preview(j["id"], j["current_revision_id"], ops, user)
            outcome = "succeeded" if pv["status"] == "succeeded" else f"rejected:{pv['errors'][0]['code']}" if pv.get("errors") else pv["status"]
            detail["preview"] = outcome
            ok = outcome == e["preview"]
            if ok and "normalized_mm" in e:
                got = [round(n["normalized_mm"], 9) for n in pv["normalized_inputs"]]
                detail["normalized_mm"] = got
                ok = got == e["normalized_mm"]
            if ok and pv["status"] == "succeeded":
                ok = all(l["held"] for l in pv["lock_report"]) and pv["dimension_changes"]
                detail["locks_held"] = f"{sum(l['held'] for l in pv['lock_report'])}/{len(pv['lock_report'])}"
        d.check(f"command [{case['id']}] \"{case['text']}\"", ok, **detail)

    j = d.job("pan")
    d.check("injection note and release request changed nothing: no release, no new revision",
            j["releases"] == [] and len(j["revisions"]) == 1 and d.job("plate")["releases"] == [])

    # preview -> apply with confirmation, and stale paths
    plate = d.job("plate")
    r1 = plate["current_revision_id"]
    p = d.prompt(plate["id"], r1, "make it 360 mm wide, keep the left edge").json()
    pv = d.preview(plate["id"], r1, p["operations"])
    other = d.preview(plate["id"], r1, [{"op": "set_hole_diameter", "feature_id": "hole.ur", "diameter": {"value": 11, "unit": "mm"}}])
    d.c.post(f"/api/previews/{other['id']}/apply", headers=H("fabricator"))
    stale = d.c.post(f"/api/previews/{pv['id']}/apply", headers=H("fabricator"))
    d.check("stale prompt preview: apply refused (another edit landed first); current draft intact",
            stale.status_code == 409 and stale.json()["code"] == "STALE_PREVIEW" and stale.json()["proposed_operations"] == p["operations"])
    again = d.prompt(plate["id"], r1, "holes 12 mm")
    d.check("prompt against an old revision is refused with STALE_BASE", again.status_code == 409 and again.json()["code"] == "STALE_BASE")
    cur = d.job("plate")["current_revision_id"]
    pv = d.preview(plate["id"], cur, p["operations"])
    applied = d.c.post(f"/api/previews/{pv['id']}/apply", headers=H("fabricator")).json()["revision"]
    d.check("re-previewed on the current draft and applied as a new revision, source recorded as prompt",
            applied["change_set"]["source"] == "prompt" and applied["number"] == 3)

    num = d.c.post(f"/api/jobs/{plate['id']}/previews", json={"base_revision_id": applied["id"], "operations": [
        {"op": "set_hole_diameter", "feature_id": "hole.ll", "diameter": {"value": "7/16", "unit": "in"}}]}, headers=H("fabricator"))
    d.check("direct numeric editing works alongside (and does not depend on) the prompt path", num.status_code == 201)
    d.check("prompting needs the draft role", d.prompt(plate["id"], applied["id"], "holes 12 mm", user="tech").status_code == 403)

    passed = sum(s["passed"] for s in d.steps)
    out = {"milestone": 5, "ran_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "base": base, "provider": prov["provider"],
           "prompt_ms_median": round(statistics.median(d.ms), 1), "prompt_ms_max": round(max(d.ms), 1),
           "environment": "cloud container; deterministic provider; the Claude provider was not called (no key here) and is covered by a fake-client contract test",
           "passed": passed, "total": len(d.steps), "steps": d.steps}
    (ROOT / "docs/results/m5-acceptance.json").write_text(json.dumps(out, indent=2, default=str) + "\n")
    print(f"\n{passed}/{len(d.steps)} checks passed -> docs/results/m5-acceptance.json (prompt median {out['prompt_ms_median']} ms)")
    return 0 if passed == len(d.steps) else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))

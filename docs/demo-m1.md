# Milestone 1 acceptance demo

Start a fresh stack, then run the scripted demo and the browser test:

```bash
SHOPFORGE_RESET=1 scripts/up.sh           # shell 1
make demo                                 # shell 2: HTTP acceptance demo
SHOPFORGE_RESET=1 scripts/up.sh && make e2e   # restart fresh, then the browser run
```

| # | Step | Expected output |
|---|---|---|
| 1 | Open the seeded job | r1: 300 × 140 × 3 mm, four Ø10 holes at (25,25) (275,25) (25,115) (275,115), each `🔒 held`, linked to synthetic caliper/tape measurements |
| 2 | Click the lower-left hole in 3D | the `hole.ll` row highlights; evidence shows "locked at (25, 25)" and its source measurements |
| 3 | Resize base, axis X, fixed edge −X, 360 mm → Preview | `succeeded`; diff `width_mm 300 → 360`; "Locked holes: 4/4 held"; orange proposed mesh spans X 0…360 |
| 4 | Apply | r2, 360 mm × 140 mm × 3 mm |
| 5 | Reload the page | still r2; mesh box 0…360 × 0…140 × 0…3 mm; hole centres unchanged |
| 6 | Download STEP and DXF 1:1 | `conveyor-pan-mount-plate-r2-draft.step/.dxf`; `tools/verify_exports.py` passes: STEP in mm, one solid, extents 0,0,0–360,140,3, four Ø10 circles at the original centres, four r=5 cylinders; DXF R2000, `$INSUNITS=4`, one closed perimeter 360×140 (area 50400 mm²), four circles r=5 (area 78.539816 mm² each), all on `CUT`, no duplicates |
| 7 | Preview width 270 mm | `rejected`: `HOLE_OUTSIDE_BOUNDARY` for `hole.lr` and `hole.ur` (10 mm past the +X edge); Apply disabled; r2 stays current |
| 8 | Axis Y, `5-1/2` in (browser) / `6` in (scripted) | "= 139.7 mm" / 152.4 mm recorded next to the entered value |
| 9 | Another user applies a different edit first, then Apply the stale preview | `409 STALE_PREVIEW`, conflict banner with the proposed operation, current revision unchanged |

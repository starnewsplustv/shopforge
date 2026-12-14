# Standalone 3D model viewer

One HTML page that draws ShopForge parts in the browser with three.js, with no API or CAD worker. It reads a part definition (`shopforge.part_definition/1`), rebuilds the formed part or its flat blank as you edit sizes, bends and holes, and runs the same shop-rule checks as `shopforge_contracts.model.check_definition` (ligament, hole spacing, hole to bend, flange length, locks).

- `src/core.js`: part state, bend layout, blank, checks (port of `sheetmetal.py` and `model.py`; no three.js).
- `src/main.js`: three.js scene, orbit/touch controls, picking, dimensions, panel.
- `src/fixtures.json`: the synthetic plate, pan and bend recipe from `fixtures/`.
- `python3 -I build.py` writes `index.html` (one self-contained page; three.js 0.170.0 loads from jsDelivr).
- `node core.test.js` checks the pan blank against `fixtures/conveyor/pan_400x250/expected_blank.md`.

This page makes no cutting files. STEP, DXF and PDF still come from the CAD worker; "Copy part definition" carries edits back to the app.

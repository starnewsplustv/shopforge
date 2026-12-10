# Units and coordinate conventions

**One convention everywhere:** CAD model values are millimetres in a right-handed, Z-up frame. The part datum is the origin. For the synthetic plate the datum is the lower-left corner; the plate occupies `x ∈ [x_min, x_min+width]`, `y ∈ [y_min, y_min+height]`, `z ∈ [0, thickness]`.

## Input

Lengths are entered as `{value, unit}` with unit `mm | cm | m | in`. `value` may be a number or a string such as `5-1/2`, `5 1/2`, `-3/8`, `12.5`. Conversion is exact (1 in = 25.4 mm) and rounded to 1e-9 mm. The entered value and unit are stored next to the normalized millimetres (`previews.normalized_inputs`, `revisions.change_set`, `measurements`). Signs are preserved. Exponents, NaN and infinity are rejected. The same golden cases (`fixtures/contracts/units_cases.json`) run through the Python and TypeScript decoders; the Swift/Kotlin decoder is not written yet.

## Platform conversions

| Boundary | Conversion | Tested by |
|---|---|---|
| CAD → STEP | identity; STEP length unit `SI_UNIT(.MILLI.,.METRE.)` | independent STEP reader (extents, unit) |
| CAD → DXF | top-face profile, X/Y identity, Z dropped; `$INSUNITS=4` (mm) | independent DXF reader, ezdxf audit |
| CAD → GLB (glTF) | glTF is Y-up metres: `(x, y, z)mm → (x, z, −y)/1000` | `test_glb_frame_known_100mm_and_asymmetric_part` |
| GLB → browser scene | one root transform: rotate +90° about X, then scale ×1000. The scene is then Z-up job mm | e2e: world bounding box and hole centres match CAD to 0.01 mm |
| CAD → mobile AR (ARCore/ARKit, metres, Y-up, camera frame) | not built; milestone 4. `T_session_from_job = T_session_from_marker × T_marker_from_job`, column vectors, mm→m at the boundary | pending |

The known-length test uses a 100 × 40 × 3 mm plate with one off-centre Ø6 hole at (20, 30): a mirror flips the hole, a missed unit change gives 0.1 or 100000.

## Dimension references

Plate width and height are outside dimensions of the blank. Hole positions are centre coordinates from the part datum. Pans: base length/width and flange heights are OUTSIDE (mold-line) dimensions. Inside bend radius comes from the recipe. Bend lines in the DXF and PDF are the centre of the bend allowance zone. Outside setback OSSB = R + T for 90 deg.

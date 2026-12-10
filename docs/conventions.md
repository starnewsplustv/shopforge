# Units and coordinate conventions

**One convention everywhere:** CAD model values are millimetres in a right-handed, Z-up frame. The part datum is the origin. For the synthetic plate the datum is the lower-left corner; the plate occupies `x ∈ [x_min, x_min+width]`, `y ∈ [y_min, y_min+height]`, `z ∈ [0, thickness]`.

## Input

Lengths are entered as `{value, unit}` with unit `mm | cm | m | in`. `value` may be a number or a string such as `5-1/2`, `5 1/2`, `-3/8`, `12.5`. Conversion is exact (1 in = 25.4 mm) and rounded to 1e-9 mm. The entered value and unit are stored next to the normalized millimetres (`previews.normalized_inputs`, `revisions.change_set`, `measurements`). Signs are preserved. Exponents, NaN and infinity are rejected. The same golden cases (`fixtures/contracts/units_cases.json`) run through the Python, TypeScript and Kotlin decoders (Swift is not written; no Mac).

## Platform conversions

| Boundary | Conversion | Tested by |
|---|---|---|
| CAD → STEP | identity; STEP length unit `SI_UNIT(.MILLI.,.METRE.)` | independent STEP reader (extents, unit) |
| CAD → DXF | top-face profile, X/Y identity, Z dropped; `$INSUNITS=4` (mm) | independent DXF reader, ezdxf audit |
| CAD → GLB (glTF) | glTF is Y-up metres: `(x, y, z)mm → (x, z, −y)/1000` | `test_glb_frame_known_100mm_and_asymmetric_part` |
| GLB → browser scene | one root transform: rotate +90° about X, then scale ×1000. The scene is then Z-up job mm | e2e: world bounding box and hole centres match CAD to 0.01 mm |
| Job → ARCore session (metres, Y-up) | `T_session_from_job = T_session_from_image × C × T_marker_from_job` with `C: (x, y, z)mm → (x, z, −y)m`. `T_session_from_image` is ARCore's AugmentedImage centre pose (X right, Y = image normal, Z toward image bottom); our marker frame M is mm with X right, Y to the marker top, Z out of the face, so `C` maps M to that image frame. Column vectors, column-major storage, translation in the target frame's unit | `fixtures/contracts/transform_cases.json` (hand cases + composites, 100 mm length, asymmetric hole) in Python, TypeScript and Kotlin |
| GLB → AR session | GLB vertices are already `C × p_job`, so the GLB model matrix is `T_session_from_job × C⁻¹` | Kotlin `glbModelMatrixPlacesGlbVerticesLikeJobPoints`; TS checks the browser root transform is exactly `C⁻¹` (×1000 included) |

The known-length test uses a 100 × 40 × 3 mm plate with one off-centre Ø6 hole at (20, 30): a mirror flips the hole, a missed unit change gives 0.1 or 100000.

## Dimension references

Plate width and height are outside dimensions of the blank. Hole positions are centre coordinates from the part datum. Pans: base length/width and flange heights are OUTSIDE (mold-line) dimensions. Inside bend radius comes from the recipe. Bend lines in the DXF and PDF are the centre of the bend allowance zone. Outside setback OSSB = R + T for 90 deg.

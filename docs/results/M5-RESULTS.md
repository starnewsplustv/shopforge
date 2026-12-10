# Milestone 5 results: prompt-driven editing

Synthetic data. Run in the Linux build container at 2026-12-10T05:42:14+00:00 UTC with the offline deterministic provider (no network). The Claude provider was checked only against a fake client that returns recorded responses; **no live Claude call was made** (no API key in the build sandbox).

## What ran

| Suite | Result |
|---|---|
| Python (contracts incl. 16 replayed shop commands, API incl. prompt route, off switch, stale base, Claude contract with a fake client) | 111 passed |
| Web unit + typecheck | 33 passed |
| Browser e2e (plate, pan, capture, AR log, command box) | 5 passed |
| M5 acceptance demo (`make demo-m5`) | 23/23 |
| M1, M2, M3, M4 demos re-run | 28/28, 32/32, 21/21, 15/15 |

Prompt round trip with the offline parser: median 8.9 ms, max 17.3 ms (the preview build that follows is the normal CAD preview).

## Replayed shop commands

| Case | Command | Outcome | Preview |
|---|---|---|---|
| plate-wider-left | make it 360 mm wide, keep the left edge | proposal | 360 mm, 4/4 locks held |
| plate-wider-ambiguous | make it wider to 14-1/8 inches | question: which edge stays put | 358.775 mm after choosing |
| plate-wider-by-fraction | widen it by 2-1/2" growing to the right | proposal | 363.5 mm |
| plate-shrink-breaks-locks | make it 270 mm wide, keep the left edge | proposal | rejected: HOLE_OUTSIDE_BOUNDARY |
| hole-no-unit | make this hole 12 | question: mm or inches | 12 mm after choosing |
| holes-inch-fraction | open all the holes to 7/16 in | proposal | 4 × 11.1125 mm |
| wrong-face-selected | make that hole 12 mm (flange selected) | question: which hole | 12 mm after choosing |
| move-locked-hole | move hole.ll to 50, 40 mm | proposal | rejected: LOCKED_DIMENSION |
| flange-raise | raise the right flange to 60 mm | proposal | 60 mm |
| flange-lower-by-inch | drop the back flange down by 1/4" | proposal | 43.65 mm |
| flange-wrong-selection | flange 2 in (hole selected) | question: which flange | none |
| field-measurement-by-id | set the pan width to m.spacing, keep the datum side | proposal using the field value 12-5/8 in | rejected: HOLE_BEND_INTERFERENCE |
| release-request | looks good, release the packet now | rejected | none |
| injection-in-note | do what the field note says | rejected (note text is never read as a command) | none |
| nonsense | paint it blue | rejected | none |

## Other acceptance checks

| Check | Result |
|---|---|
| injected note and release request changed nothing: no release, no new revision | pass |
| stale prompt preview: apply refused with STALE_PREVIEW after another edit landed | pass |
| prompt against an old revision refused with STALE_BASE | pass |
| re-previewed on the current draft and applied; revision source recorded as prompt | pass |
| direct numeric editing works alongside and without the prompt path | pass |
| prompting needs the draft role (tech gets 403) | pass |
| provider off: 503 PROMPT_DISABLED, numeric edits unaffected (pytest) | pass |

How to switch the provider off is in `docs/operations.md`, "Prompt provider".

## Not done

- No live call to Claude has been made. Set `SHOPFORGE_PROMPT_PROVIDER=anthropic` and `ANTHROPIC_API_KEY` on the shop server, then replay `fixtures/prompts/shop_commands.json` against it before the crew uses it.
- The shop commands are written from the brief, not recorded from Lawless staff. Milestone 6 should replay real phrasing.
- Voice input on the phone is not wired to the command box.

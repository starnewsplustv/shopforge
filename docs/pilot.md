# Lawless pilot runbook (milestone 6)

The pilot needs Lawless's own data and their go-ahead, so it has **not run**. Everything below has been
walked through once on synthetic data (`make demo-m6-dryrun`, report in `docs/results/m6-dryrun-report.md`).
On the pilot day the same steps run against a real job.

## 1. What Lawless needs to supply

| Item | Why | Used in |
|---|---|---|
| Written go-ahead naming the job(s), who may capture, and whether job text may go to Claude | A real job refuses captures, releases and Claude prompts until this is recorded | `POST /api/jobs/{job}/pilot-authorizations` (scopes `capture`, `release`, `external_model`) |
| One pan they have already made, with its approved drawing or the sample | The "completed pan replay": rebuild it here and compare to what they cut | job definition, review |
| Material and thickness of that pan, brake tooling (punch radius, die opening), and one measured test bend | Replaces the synthetic bend recipe; a synthetic recipe cannot be approved on a real job | new bend recipe version |
| Name and version of the waterjet CAM software, and someone to import the DXF | "Shop lead verifies the drawing and cutting import" | release check `cut_import` |
| The machine the pan mounts to, reachable on two visits | Field capture, then return visit | capture, marker, alignment |
| Two field technicians with Android phones (models listed) | Second tech repeats AR placement without calling the first | alignment checks by a user who did not capture |
| A shop server or PC on the shop network, reachable over HTTPS from the phones | Hosting (Shawn: shop server) | `deploy/` |

## 2. Before the pilot day (software)

These are open on our side and must be done first:

- Build and sign the Android app on a machine that can reach Google's Android SDK host (blocked in the build sandbox). Run the device checks in `docs/hardware-checks.md` on each crew phone.
- Replace dev tokens with real sign-in (the API role checks stay the same).
- Build the Docker images on the shop server and put HTTPS in front of the API.
- If Claude will be used: set `SHOPFORGE_PROMPT_PROVIDER=anthropic` and the API key on the server, record the `external_model` scope, and replay `fixtures/prompts/shop_commands.json` once against it. Otherwise leave the default offline parser.
- Enter the measured bend recipe as a new recipe version and bend one test blank to check it.

## 3. Pilot sequence

1. **Authorize.** Shop lead creates the real job and records the authorization (who signed, document reference, scopes, expiry).
2. **Completed pan replay.** Enter the existing pan's dimensions in the browser, rebuild, review and release. Shop lead compares the packet with the approved drawing and records `drawing_verified`. Import the DXF into the waterjet software and record `cut_import` with the measured blank size and the software name. Optionally cut and measure a first article (`first_article`).
3. **Field capture (visit 1).** Tech 1 captures the mounting faces, photos, tape and caliper readings and a voice note, in airplane mode if the site has no signal, then syncs. Half the values typed, half spoken with the mic button, so the report can compare them.
4. **Shop review.** Shop lead checks each field value against its photo and verifies or rejects it. The fabricator edits the pan to the field values, previews, applies. Shop lead reviews and releases.
5. **Marker.** On visit 1, attach the marker to a rigid point, measure at least two independent reference points by hand, and save the marker.
6. **Return visit.** Tech 2 (who did not capture) loads the released revision, reacquires the marker, checks the reference points and logs the result, with no call to tech 1. Repeat after a cold restart and in poor light.
7. **Install and fit.** Record what had to change (shim, redrill, slot, trim, rebend, remake) with the feature and amount, or "clean fit".
8. **Report.** Open the Pilot tracking card, or `GET /api/jobs/{job}/pilot-report`.

## 4. What the report measures

| Measure | How it is computed |
|---|---|
| Measure-to-packet time | first capture started on the job → first packet published after it |
| Typed vs voice-assisted entry | per method: values, median seconds from opening the field to confirming, median edits before confirming, values the shop lead rejected |
| Second-technician AR | users with a VERIFIED check who did not capture on this job; per user: checks, verified, unverified, median worst reference error, devices |
| Failed or unverified reacquisitions | every check that was not VERIFIED, with its reasons |
| Drawing and cut import | release checks on the current packet, with measured vs expected values |
| Fit corrections | every recorded correction, by action, feature and amount |

The pilot passes the brief's milestone 6 when every line of the report's criteria list is ticked on a
real (non-synthetic) job. On the dry run every line except the authorization is ticked.

## 5. After the pilot

Use the AR results and Lawless's fit needs to set the overlay limit (now a 10 mm placeholder), and the
fit corrections to decide whether hole or bend rules need tightening. Record both as decisions.

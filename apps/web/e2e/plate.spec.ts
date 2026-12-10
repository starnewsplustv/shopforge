import { expect, test, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { mkdirSync } from "node:fs";
import { fileURLToPath } from "node:url";

const repo = fileURLToPath(new URL("../../..", import.meta.url));
const outDir = `${repo}/var/e2e`;
const HOLES = "25,25,10;275,25,10;25,115,10;275,115,10";

const near = (a: number[] | null, b: number[], tol = 0.01) => {
  expect(a).not.toBeNull();
  a!.forEach((v, i) => expect(Math.abs(v - b[i]), `component ${i}: ${v} vs ${b[i]}`).toBeLessThan(tol));
};
const sf = (page: Page, fn: string, ...args: unknown[]) =>
  page.evaluate(([fn, args]) => (window as any).__shopforge[fn as string](...(args as unknown[])), [fn, args] as const);

async function open(page: Page, token = "dev-fabricator") {
  await page.addInitScript((t) => localStorage.setItem("shopforge.token", t), token);
  await page.goto("/");
  await page.waitForFunction(() => document.body.dataset.meshLoaded);
}

async function downloadAndVerify(page: Page, label: string, rev: string, extents: string) {
  mkdirSync(outDir, { recursive: true });
  const files: Record<string, string> = {};
  for (const [button, ext] of [["STEP", "step"], ["DXF 1:1", "dxf"]] as const) {
    const [dl] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: button, exact: true }).click()]);
    expect(dl.suggestedFilename()).toBe(`conveyor-pan-mount-plate-${rev}-draft.${ext}`);
    files[ext] = `${outDir}/${label}.${ext}`;
    await dl.saveAs(files[ext]);
  }
  const out = execFileSync("python3", ["-I", `${repo}/tools/verify_exports.py`, "--step", files.step, "--dxf", files.dxf, "--extents", extents, "--holes", HOLES], { encoding: "utf8" });
  const report = JSON.parse(out);
  expect(report.passed, out).toBe(true);
  return report;
}

test("numeric edit with locked holes, reload, download, verify, reject, conflict", async ({ page, request }) => {
  await open(page);
  await expect(page.getByTestId("rev-number")).toHaveText("r1");
  // Mesh is in the job frame: Z-up mm, not mirrored, not scaled by 1000.
  near(await sf(page, "worldBox"), [0, 0, 0, 300, 140, 3]);
  near(await sf(page, "featureCenter", "hole.ll"), [25, 25, 1.5]);
  near(await sf(page, "featureCenter", "hole.ur"), [275, 115, 1.5]);

  // Click the lower-left bore in the 3D view; it resolves to the editable CAD feature.
  const [px, py] = (await sf(page, "pickAt", 25, 29.6, 2.2)) as number[];
  await page.mouse.click(px, py);
  await expect(page.locator('tr[data-feature="hole.ll"]')).toHaveClass(/sel/);
  await expect(page.getByTestId("evidence")).toContainText("locked at (25, 25)");
  await expect(page.getByTestId("holes")).toContainText("🔒 held");

  // Enlarge +X edge to X=360 with the -X datum edge fixed.
  await page.getByLabel("Operation").selectOption("resize_base");
  await page.getByLabel("Axis").selectOption("x");
  await page.getByLabel("Fixed edge").selectOption("-x");
  await page.getByLabel("Value").fill("360");
  await page.getByLabel("Unit").selectOption("mm");
  await page.getByRole("button", { name: "Preview" }).click();
  await expect(page.getByTestId("preview-status")).toHaveText("succeeded", { timeout: 60_000 });
  await expect(page.getByTestId("diff")).toContainText("width_mm");
  await expect(page.getByTestId("diff")).toContainText("360");
  await expect(page.getByTestId("locks-held")).toContainText("4/4 held");
  await page.waitForFunction(() => document.body.dataset.previewLoaded);
  near(await sf(page, "worldBox", "preview"), [0, 0, 0.02, 360, 140, 3.02]);
  mkdirSync(outDir, { recursive: true });
  await page.screenshot({ path: `${outDir}/preview-360.png` });
  await page.getByRole("button", { name: /Apply as r2/ }).click();
  await expect(page.getByTestId("rev-number")).toHaveText("r2");
  await expect(page.getByTestId("base-dims")).toHaveText("360 mm × 140 mm × 3 mm");

  // Reload the job: the revision persists and holes have not moved.
  await page.reload();
  await page.waitForFunction(() => document.body.dataset.meshLoaded);
  await expect(page.getByTestId("rev-number")).toHaveText("r2");
  near(await sf(page, "worldBox"), [0, 0, 0, 360, 140, 3]);
  for (const [h, x, y] of [["hole.ll", 25, 25], ["hole.lr", 275, 25], ["hole.ul", 25, 115], ["hole.ur", 275, 115]] as const)
    near(await sf(page, "featureCenter", h), [x, y, 1.5]);
  await downloadAndVerify(page, "browser-r2", "r2", "0,0,0,360,140,3");

  // Shrinking to 270 mm must fail: the right-hand holes would fall outside the plate.
  await page.getByLabel("Value").fill("270");
  await page.getByRole("button", { name: "Preview" }).click();
  await expect(page.getByTestId("preview-status")).toHaveText("rejected");
  await expect(page.getByTestId("preview-errors")).toContainText("HOLE_OUTSIDE_BOUNDARY");
  await expect(page.getByTestId("preview-errors")).toContainText("hole.lr");
  await expect(page.getByRole("button", { name: /Apply as/ })).toBeDisabled();

  // Inch entry: 5-1/2 in normalizes to 139.7 mm.
  await page.getByLabel("Axis").selectOption("y");
  await page.getByLabel("Value").fill("5-1/2");
  await page.getByLabel("Unit").selectOption("in");
  await expect(page.getByTestId("normalized")).toHaveText("= 139.7 mm");
  await page.getByRole("button", { name: "Preview" }).click();
  await expect(page.getByTestId("preview-status")).toHaveText("succeeded", { timeout: 60_000 });
  await expect(page.getByTestId("preview")).toContainText("Entered 5-1/2 in → 139.7 mm");

  // Meanwhile the shop lead applies a different edit to r2 -> r3.
  const jobId = (await (await request.get("/api/jobs", { headers: { Authorization: "Bearer dev-shop-lead" } })).json())[0].id;
  const job = await (await request.get(`/api/jobs/${jobId}`, { headers: { Authorization: "Bearer dev-shop-lead" } })).json();
  const other = await (await request.post(`/api/jobs/${jobId}/previews`, {
    headers: { Authorization: "Bearer dev-shop-lead" },
    data: { base_revision_id: job.current_revision_id, operations: [{ op: "resize_base", feature_id: "base", axis: "y", size: { value: 150, unit: "mm" }, fixed_edge: "-y" }] },
  })).json();
  for (let i = 0; i < 200; i++) {
    const p = await (await request.get(`/api/previews/${other.id}`, { headers: { Authorization: "Bearer dev-shop-lead" } })).json();
    if (p.status === "succeeded") break;
    await new Promise((r) => setTimeout(r, 150));
  }
  const applied = await request.post(`/api/previews/${other.id}/apply`, { headers: { Authorization: "Bearer dev-shop-lead" } });
  expect(applied.status()).toBe(201);

  // The fabricator's stale preview cannot overwrite r3.
  await page.getByRole("button", { name: /Apply as r3/ }).click();
  await expect(page.getByTestId("conflict")).toContainText("current draft is r3");
  await expect(page.getByTestId("rev-number")).toHaveText("r3");
  await expect(page.getByTestId("base-dims")).toHaveText("360 mm × 150 mm × 3 mm");
  await page.screenshot({ path: `${outDir}/after-conflict.png` });
});

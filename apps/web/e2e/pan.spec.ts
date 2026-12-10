import { expect, test, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { mkdirSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const repo = fileURLToPath(new URL("../../..", import.meta.url));
const outDir = `${repo}/var/e2e`;
const HOLES = "40,40,10;360,40,10;40,210,10;360,210,10";

// Independent hand calculation (outside setback + bend deduction), synthetic recipe v1: T=2, R=2, K=0.44.
const T = 2, R = 2, K = 0.44, OSSB = R + T, BA = (Math.PI / 2) * (R + K * T), BD = 2 * OSSB - BA;

const sf = (page: Page, fn: string, ...args: unknown[]) =>
  page.evaluate(([fn, args]) => (window as any).__shopforge[fn as string](...(args as unknown[])), [fn, args] as const);

async function as(page: Page, token: string, jobLabel: string) {
  await page.addInitScript((t) => localStorage.setItem("shopforge.token", t), token);
  await page.goto("/");
  await page.waitForFunction(() => document.body.dataset.meshLoaded);
  await page.getByLabel("Job").selectOption({ label: jobLabel });
  await expect(page.getByTestId("flat-view")).toBeVisible();
  await page.waitForFunction(() => document.body.dataset.meshLoaded);
}

test("pan: flange edit, review, release packet, recipe change needs re-review", async ({ browser }) => {
  mkdirSync(outDir, { recursive: true });
  const fab = await (await browser.newContext()).newPage();
  await as(fab, "dev-fabricator", "SYNTHETIC conveyor drip pan");
  await expect(fab.getByTestId("flat-info")).toContainText(`Blank ${(400 + 100 - 2 * BD).toFixed(2)} × ${(250 + 100 - 2 * BD).toFixed(2)} mm`);
  await expect.poll(async () => (await sf(fab, "worldBox")) as number[]).toEqual([0, 0, 0, 400, 250, 50].map((v) => expect.closeTo(v, 2)));

  // Raise the +X flange to 60 mm outside.
  await fab.locator('tr[data-feature="flange.px"]').click();
  await fab.getByLabel("Value").fill("60");
  await fab.getByLabel("Unit").selectOption("mm");
  await fab.getByRole("button", { name: "Preview" }).click();
  await expect(fab.getByTestId("preview-status")).toHaveText("succeeded", { timeout: 60_000 });
  await expect(fab.getByTestId("preview-flat")).toContainText(`${(400 + 50 + 60 - 2 * BD).toFixed(2)} ×`);
  await fab.getByRole("button", { name: /Apply as r2/ }).click();
  await expect(fab.getByTestId("rev-number")).toHaveText("r2");
  await expect(fab.getByTestId("rev-state")).toHaveText("draft");
  await expect(fab.getByRole("button", { name: /Approve/ })).toHaveCount(0);   // drafting role cannot approve

  // Shop lead approves the exact revision and releases it.
  const lead = await (await browser.newContext({ acceptDownloads: true })).newPage();
  await as(lead, "dev-shop-lead", "SYNTHETIC conveyor drip pan");
  await expect(lead.getByTestId("rev-number")).toHaveText("r2");
  await lead.getByRole("button", { name: "Approve r2 for release" }).click();
  await expect(lead.getByTestId("rev-state")).toHaveText("reviewed");
  await lead.getByRole("button", { name: "Release r2" }).click();
  await expect(lead.getByTestId("current-release")).toContainText("Released packet: r2", { timeout: 90_000 });
  await expect(lead.getByTestId("rev-state")).toHaveText("released");

  const files: Record<string, string> = {};
  for (const k of ["pdf", "dxf", "step", "manifest"]) {
    const [dl] = await Promise.all([lead.waitForEvent("download"), lead.getByTestId("current-release").getByRole("button", { name: k.toUpperCase(), exact: true }).click()]);
    files[k] = `${outDir}/pan-r2.${k === "manifest" ? "manifest.json" : k}`;
    await dl.saveAs(files[k]);
  }
  expect(readFileSync(files.pdf).subarray(0, 4).toString()).toBe("%PDF");
  const manifest = JSON.parse(readFileSync(files.manifest, "utf8"));
  for (const k of ["pdf", "dxf", "step"]) {
    const sha = createHash("sha256").update(readFileSync(files[k])).digest("hex");
    expect(manifest.files.find((f: any) => f.kind === k).sha256).toBe(sha);
  }
  expect(manifest.revision.number).toBe(2);
  expect(manifest.bend_recipe).toMatchObject({ id: "synthetic-a36-2mm", version: 1 });

  // Independent reader against the hand calculation (+X flange 60, others 50).
  const g50 = 50 - BD, g60 = 60 - BD, notch = (g: number) => OSSB + g;
  const blank = [-g50, -g50, 400 + g60, 250 + g50];
  const area = (blank[2] - blank[0]) * (blank[3] - blank[1]) - 2 * notch(g50) ** 2 - 2 * notch(g50) * notch(g60);
  const L = (x0: number, y0: number, x1: number, y1: number) => `${x0},${y0},${x1},${y1}`;
  const bends = [L(400 - OSSB + BA / 2, OSSB, 400 - OSSB + BA / 2, 250 - OSSB), L(OSSB - BA / 2, OSSB, OSSB - BA / 2, 250 - OSSB),
    L(OSSB, 250 - OSSB + BA / 2, 400 - OSSB, 250 - OSSB + BA / 2), L(OSSB, OSSB - BA / 2, 400 - OSSB, OSSB - BA / 2)].join(";");
  const out = execFileSync("python3", ["-I", `${repo}/tools/verify_exports.py`, "--step", files.step, "--dxf", files.dxf, "--extents", "0,0,0,400,250,60",
    "--holes", HOLES, `--blank=${blank.join(",")}`, `--blank-area=${area}`, `--bend-lines=${bends}`], { encoding: "utf8" });
  expect(JSON.parse(out).passed, out).toBe(true);

  // A recipe change makes a new draft revision; the r2 packet stays current until r3 is approved and released.
  await fab.reload();
  await fab.getByLabel("Job").selectOption({ label: "SYNTHETIC conveyor drip pan" });
  await expect(fab.getByTestId("rev-number")).toHaveText("r2");
  await fab.getByLabel("Operation").selectOption("set_bend_recipe");
  await fab.getByLabel("Recipe").selectOption("synthetic-a36-2mm@2");
  await fab.getByRole("button", { name: "Preview" }).click();
  await expect(fab.getByTestId("preview-status")).toHaveText("succeeded", { timeout: 60_000 });
  await fab.getByRole("button", { name: /Apply as r3/ }).click();
  await expect(fab.getByTestId("rev-state")).toHaveText("draft");

  await lead.reload();
  await lead.getByLabel("Job").selectOption({ label: "SYNTHETIC conveyor drip pan" });
  await expect(lead.getByTestId("rev-number")).toHaveText("r3");
  await expect(lead.getByRole("button", { name: /Release r3/ })).toHaveCount(0);
  await expect(lead.getByRole("button", { name: "Approve r3 for release" })).toBeVisible();
  await expect(lead.getByTestId("current-release")).toContainText("Released packet: r2");
  await lead.screenshot({ path: `${outDir}/pan-recipe-change.png` });
});

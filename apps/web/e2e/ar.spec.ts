import { expect, test } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const repo = fileURLToPath(new URL("../../..", import.meta.url));
const jar = `${repo}/apps/android/core/build/libs/shopforge-replay.jar`;
const base = process.env.SHOPFORGE_BASE_URL ?? "http://127.0.0.1:8000";
const LABEL = "SYNTHETIC conveyor pan mounting plate";
// column-major rigid: rotate +90 deg about X, marker at job (150, 0, 80)
const MARKER_FROM_JOB = [1, 0, 0, 0, 0, 0, 1, 0, 0, -1, 0, 0, -150, -80, 0, 1];

test("AR: alignment checks from two phones show in the browser with server-derived status", async ({ page, request }) => {
  const H = { Authorization: "Bearer dev-tech" };
  const job = (await (await request.get("/api/jobs", { headers: H })).json()).find((j: any) => j.asset_label === LABEL);
  const put = await request.put(`/api/jobs/${job.id}/markers/M1`, { headers: H, data: {
    type: "apriltag_36h11", size_mm: 100, marker_from_job: MARKER_FROM_JOB, placement_note: "e2e marker on the mounting bracket",
    reference_points: [{ id: "R1", label: "bracket corner", job_mm: [0, 0, 0] }, { id: "R2", label: "far bolt", job_mm: [300, 140, 0] }] } });
  expect(put.status()).toBe(201);
  const align = (...extra: string[]) => JSON.parse(execFileSync("java", ["-jar", jar, "align", "--api", base, "--job", job.id, ...extra]).toString().trim().split("\n").pop()!);
  expect(align("--token", "dev-tech", "--device", "phone-A", "--seed", "5").server.status).toBe("VERIFIED");
  expect(align("--token", "dev-shop-lead", "--device", "phone-B", "--seed", "6", "--bump-mm", "15").server.status).toBe("UNVERIFIED");

  await page.addInitScript(() => localStorage.setItem("shopforge.token", "dev-fabricator"));
  await page.goto("/");
  await page.getByLabel("Job").selectOption({ label: LABEL });
  const panel = page.getByTestId("alignment-panel");
  await expect(panel.getByTestId("marker")).toContainText("e2e marker on the mounting bracket");
  const rows = panel.getByTestId("alignment-row");
  await expect(rows).toHaveCount(2);
  await expect(rows.nth(0)).toContainText("phone-A");
  await expect(rows.nth(0)).toContainText("verified");
  await expect(rows.nth(1)).toContainText("phone-B");
  await expect(rows.nth(1)).toContainText("unverified");
  await expect(rows.nth(1)).toContainText("off by");
  await panel.screenshot({ path: `${repo}/docs/results/m4-alignment-panel.png` });
});

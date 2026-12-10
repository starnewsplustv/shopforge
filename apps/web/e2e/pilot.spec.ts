import { expect, test } from "@playwright/test";
import { fileURLToPath } from "node:url";

const repo = fileURLToPath(new URL("../../..", import.meta.url));
const LABEL = "SYNTHETIC conveyor drip pan";

test("pilot: tracking panel lists the pilot criteria; synthetic jobs are labelled a dry run", async ({ page, request }) => {
  const H = { Authorization: "Bearer dev-shop-lead" };
  const job = (await (await request.get("/api/jobs", { headers: H })).json()).find((j: any) => j.asset_label === LABEL);
  const rep = await (await request.get(`/api/jobs/${job.id}/pilot-report`, { headers: H })).json();
  expect(rep.job.kind).toBe("SYNTHETIC DRY RUN");

  await page.addInitScript(() => localStorage.setItem("shopforge.token", "dev-shop-lead"));
  await page.goto("/");
  await page.getByLabel("Job").selectOption({ label: LABEL });
  const panel = page.getByTestId("pilot-panel");
  await expect(panel).toContainText("SYNTHETIC DRY RUN");
  await expect(panel.getByTestId("pilot-criteria").locator("li")).toHaveCount(10);
  await expect(panel.getByTestId("pilot-criteria")).toContainText("Lawless authorization on file");
  await panel.screenshot({ path: `${repo}/docs/results/m6-pilot-panel.png` });
});

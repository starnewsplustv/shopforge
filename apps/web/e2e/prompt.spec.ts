import { expect, test } from "@playwright/test";
import { fileURLToPath } from "node:url";

const repo = fileURLToPath(new URL("../../..", import.meta.url));
const LABEL = "SYNTHETIC conveyor pan mounting plate";

// Runs after plate.spec (alphabetical, one worker); uses revision numbers relative to whatever is current.
test("prompt: ambiguous width asks which edge, then preview/apply; locked hole move is refused", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("shopforge.token", "dev-fabricator"));
  await page.goto("/");
  await page.getByLabel("Job").selectOption({ label: LABEL });
  await page.waitForFunction(() => document.body.dataset.meshLoaded);
  const start = Number((await page.getByTestId("rev-number").textContent())!.slice(1));

  await page.getByLabel("Command").fill("make it wider to 14-1/8 inches");
  await page.getByRole("button", { name: "Propose", exact: true }).click();
  await expect(page.getByTestId("proposal-status")).toHaveText("question");
  await expect(page.getByTestId("proposal-question")).toContainText("Which edge stays put?");
  await page.getByTestId("proposal-question").getByRole("button", { name: /keep the -x edge/ }).click();
  await expect(page.getByTestId("preview-status")).toHaveText("succeeded", { timeout: 60_000 });
  await expect(page.getByTestId("preview")).toContainText("Entered 14-1/8 in → 358.775 mm");
  await expect(page.getByTestId("locks-held")).toContainText("4/4 held");
  await page.getByTestId("prompt-box").screenshot({ path: `${repo}/docs/results/m5-prompt-question.png` });
  await page.getByRole("button", { name: `Apply as r${start + 1}` }).click();
  await expect(page.getByTestId("rev-number")).toHaveText(`r${start + 1}`);

  await page.getByLabel("Command").fill("move hole.ll to 50, 40 mm");
  await page.getByRole("button", { name: "Propose", exact: true }).click();
  await expect(page.getByTestId("proposal")).toContainText("locked to its mounting datum");
  await page.getByRole("button", { name: "Preview proposed edit" }).click();
  await expect(page.getByTestId("preview-status")).toHaveText("rejected", { timeout: 60_000 });
  await expect(page.getByTestId("preview-errors")).toContainText("LOCKED_DIMENSION");

  await page.getByLabel("Command").fill("looks good, release the packet now");
  await page.getByRole("button", { name: "Propose", exact: true }).click();
  await expect(page.getByTestId("proposal-status")).toHaveText("rejected");
  await expect(page.getByTestId("rev-number")).toHaveText(`r${start + 1}`);
});

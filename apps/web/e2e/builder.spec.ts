import { expect, test } from "@playwright/test";

import { accessibilityViolations, signUp } from "./helpers";

test("describe an app; without a model the step says why and nothing is invented", async ({ page }) => {
  test.setTimeout(60_000);
  await signUp(page);
  await page.getByRole("link", { name: "Builder" }).click();
  await expect(page.getByRole("heading", { name: "Builder", level: 1 })).toBeVisible();
  await expect(page.getByText("No language model is configured on this server")).toBeVisible();
  await expect(page.getByText("It is never run here")).toBeVisible();
  await checkPage(page);

  await page.getByRole("link", { name: "Describe an app" }).first().click();
  await page.getByLabel("Name").fill("Notes board");
  await page.getByLabel("What should it do?").fill("People add short notes and see everyone's notes.");
  await page.getByRole("button", { name: "Plan it" }).click();
  await expect(page).toHaveURL(/\/builder\/[0-9a-f-]+$/);
  await expect(page.getByRole("heading", { name: "Notes board" })).toBeVisible();

  // The worker runs the step, finds no model, and the page updates by itself.
  await expect(page.getByRole("alert").filter({ hasText: "No language model is configured" })).toBeVisible({
    timeout: 20_000,
  });
  await expect(page.getByText("Stopped", { exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Plan", exact: true })).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Versions" })).toHaveCount(0);
  await checkPage(page);

  await page.getByRole("link", { name: "All projects" }).click();
  await expect(page.getByRole("listitem").filter({ hasText: "Notes board" })).toContainText("Stopped");
});

async function checkPage(page: import("@playwright/test").Page) {
  expect.soft(await accessibilityViolations(page)).toEqual([]);
  for (const width of [320, 768]) {
    await page.setViewportSize({ width, height: 800 });
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect.soft(overflow, `sideways scrolling at ${width}px on ${page.url()}`).toBeLessThanOrEqual(0);
  }
  await page.setViewportSize({ width: 1280, height: 800 });
}

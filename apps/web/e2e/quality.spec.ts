import { expect, test, type Page } from "@playwright/test";

import { accessibilityViolations, createApplication, signUp } from "./helpers";

async function check(page: Page, name: string) {
  // A title that depends on loaded data is replaced after a refresh, and is missing for a moment.
  await expect(page).toHaveTitle(/Vibe Audit AI/);
  expect.soft(await accessibilityViolations(page), `${name}: accessibility`).toEqual([]);

  for (const width of [320, 768]) {
    await page.setViewportSize({ width, height: 800 });
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect.soft(overflow, `${name}: sideways scrolling at ${width}px`).toBeLessThanOrEqual(0);
  }
  await page.setViewportSize({ width: 1280, height: 800 });
}

test("public pages", async ({ page }) => {
  for (const path of ["/", "/roadmap", "/sign-in", "/sign-up", "/forgot-password", "/verify-email", "/reset-password", "/invitation"]) {
    await page.goto(path);
    await check(page, path);
  }
});

test("signed-in pages", async ({ page }) => {
  await signUp(page);
  await createApplication(page, "AnApplicationWithOneExtremelyLongUnbrokenNameToTestWrapping");
  await page.getByLabel("Public URL").fill("https://shop.example.com/a-long-path-to-wrap/on-small-screens");
  await page.getByRole("button", { name: "Add URL" }).click();
  await expect(page.getByText("not visited yet")).toBeVisible();
  await check(page, "application");
  for (const path of ["/dashboard", "/applications", "/applications/new", "/activity", "/workspace", "/account"]) {
    await page.goto(path);
    await check(page, path);
  }
});

test("roadmap shows planned work as planned", async ({ page }) => {
  await page.goto("/roadmap");
  await expect(page.getByRole("listitem").filter({ hasText: "Security agent" })).toContainText("Available");
  await expect(page.getByRole("listitem").filter({ hasText: "Functional agent" })).toContainText("Available");
  await expect(page.getByRole("listitem").filter({ hasText: "Product agent" })).toContainText("Available");
  await expect(page.getByRole("listitem").filter({ hasText: "Sandbox runner" })).toContainText("Planned");
  await expect(page.getByRole("listitem").filter({ hasText: "Activity log" })).toContainText("Available");
});

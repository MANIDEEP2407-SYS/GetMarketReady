import { expect, type Page, test } from "@playwright/test";

import { accessibilityViolations, createApplication, signUp, zip } from "./helpers";

const source = zip({
  "shop/package.json": JSON.stringify({ name: "shop-api", dependencies: { express: "4", cors: "2", pg: "8" } }, null, 2),
  "shop/index.js": [
    'const express = require("express");',
    'const cors = require("cors");',
    'const { Pool } = require("pg");',
    "const app = express();",
    "app.use(cors({ origin: true, credentials: true }));",
    'app.get("/orders", async (req, res) => {',
    '  const rates = await fetch("http://rates.partner.example.com/today");',
    "  res.json(await rates.json());",
    "});",
  ].join("\n"),
});

test("run an audit and trace a finding to its source line", async ({ page }) => {
  test.setTimeout(90_000);
  await signUp(page);
  await createApplication(page);
  await page.getByRole("tab", { name: "ZIP" }).click();
  await page.getByLabel("Source code as a ZIP file").setInputFiles({
    name: "shop.zip",
    mimeType: "application/zip",
    buffer: source,
  });
  await page.getByRole("button", { name: "Upload ZIP" }).click();
  await expect(page.getByRole("button", { name: "Remove shop.zip" })).toBeVisible();

  await page.getByRole("button", { name: "Run an audit" }).click();
  await expect(page).toHaveURL(/\/audits\//);
  // The worker picks the job up and the page follows it without a reload.
  await expect(page.getByRole("heading", { name: "Architecture map" })).toBeVisible({ timeout: 45_000 });
  await expect(page.getByText("Four agents ran, and the Chief agent reconciled and scored")).toHaveCount(2);
  // Without a live host most checks did not run, so the dimensions that depend on one have no score.
  const readiness = page.locator("section").filter({ has: page.getByRole("heading", { name: "Readiness" }) });
  await expect(readiness).toContainText("Provisional");
  await expect(readiness.getByRole("listitem").filter({ hasText: "User and product" })).toContainText("Not scored");

  // The map and the table say the same thing, and both lead to the line that shows it. The single
  // wrapping folder (shop/) is removed from paths.
  await page.getByRole("group", { name: "Endpoint GET /orders" }).click();
  const selected = page.getByRole("complementary", { name: "Selected item" });
  await expect(selected).toContainText("index.js:6");
  await expect(selected).toContainText('app.get("/orders"');
  await expect(page.getByRole("region", { name: "Third parties" })).toContainText("rates.partner.example.com");

  const finding = page.getByRole("listitem").filter({ hasText: "CORS accepts any origin with credentials" });
  await expect(finding).toContainText("Confirmed");
  await expect(finding).toContainText("it was not observed on a running server");
  await finding.getByText("Evidence").click();
  await expect(finding).toContainText("index.js:5");

  await expect(page.getByRole("listitem").filter({ hasText: "Runtime traffic capture" })).toContainText(
    "Not checked",
  );
  // The Product agent ran, but with no live host there was nothing it could measure.
  await expect(page.getByRole("listitem").filter({ hasText: "User and product" }).first()).toContainText("complete");
  // Only source code was submitted: no browser opened, and the audit says so instead of passing anything.
  await expect(page.getByRole("listitem").filter({ hasText: "nothing can be opened in a browser" })).toContainText(
    "Not checked",
  );
  await expect(page.getByRole("heading", { name: "Requirements" })).toBeVisible();
  await expect(page.getByText("No journeys ran.")).toBeVisible();
  await expect(page.getByText("No page was measured. The coverage list below says why.")).toBeVisible();
  // No lockfile in the upload, so the dependency check says it did not run rather than passing.
  await expect(
    page.getByRole("listitem").filter({ hasText: "Known vulnerabilities in exactly pinned dependencies" }),
  ).toContainText("Not checked");

  await checkPage(page);

  // The report lists the same finding, with the factors of its priority, and downloads as PDF.
  await page.getByRole("link", { name: "Open the report" }).click();
  await expect(page.getByRole("heading", { name: /^Report: / })).toBeVisible();
  const reported = page.getByRole("listitem").filter({ hasText: "CORS accepts any origin with credentials" });
  await expect(reported).toContainText(/Priority [\d.]+ = impact \d+ × likelihood/);
  await expect(page.getByText("There is no other completed audit of this application yet.")).toBeVisible();
  const download = page.waitForEvent("download");
  await page.getByRole("link", { name: "Download PDF" }).click();
  expect((await download).suggestedFilename()).toMatch(/^audit-.+\.pdf$/);
  await page.setViewportSize({ width: 1280, height: 800 });
  await checkPage(page);
});

async function checkPage(page: Page) {
  expect.soft(await accessibilityViolations(page)).toEqual([]);
  for (const width of [320, 768]) {
    await page.setViewportSize({ width, height: 800 });
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect.soft(overflow, `sideways scrolling at ${width}px on ${page.url()}`).toBeLessThanOrEqual(0);
  }
}

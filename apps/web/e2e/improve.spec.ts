import { expect, test, type Page } from "@playwright/test";

import { accessibilityViolations, createApplication, signUp, zip } from "./helpers";

const server = (body: string) =>
  `const express = require("express");\nconst app = express();\napp.get("/calc", (req, res) => res.json(${body}));\napp.listen(3000);\n`;
const before = zip({ "package.json": '{"name":"calc"}', "server.js": server("eval(req.query.x)") });
const after = zip({ "package.json": '{"name":"calc"}', "server.js": server("Number(req.query.x)") });

async function upload(page: Page, name: string, buffer: Buffer) {
  await page.getByRole("tab", { name: "ZIP" }).click();
  await page.getByLabel("Source code as a ZIP file").setInputFiles({ name, mimeType: "application/zip", buffer });
  await page.getByRole("button", { name: "Upload ZIP" }).click();
  await expect(page.getByRole("button", { name: `Remove ${name}` })).toBeVisible();
}

test("choose a finding, fix it, re-audit, and see it resolved with what that rests on", async ({ page }) => {
  test.setTimeout(150_000);
  await signUp(page);
  await createApplication(page, "Calculator");
  await upload(page, "before.zip", before);
  await page.getByRole("button", { name: "Run an audit" }).click();
  await expect(page.getByRole("heading", { name: "Architecture map" })).toBeVisible({ timeout: 45_000 });

  await page.getByRole("link", { name: "Choose findings to fix" }).click();
  await expect(page.getByRole("heading", { name: "Choose findings to fix" })).toBeVisible();
  await page.getByRole("checkbox", { name: "Dynamic code evaluation" }).check();
  expect.soft(await accessibilityViolations(page)).toEqual([]);
  await page.getByRole("button", { name: "Start a cycle with 1 finding" }).click();
  await expect(page.getByRole("heading", { name: "Improvement cycle 1" })).toBeVisible();
  await expect(page.getByText("Waiting for the re-audit")).toBeVisible();
  await expect(page.getByText("Change your code yourself")).toBeVisible();
  expect.soft(await accessibilityViolations(page)).toEqual([]);

  // The owner fixes the code and replaces the source, then asks for the re-audit.
  await page.getByRole("link", { name: "Calculator" }).click();
  await upload(page, "after.zip", after);
  await page.getByRole("button", { name: "Remove before.zip" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Remove source" }).click();
  await expect(page.getByRole("button", { name: "Remove before.zip" })).toHaveCount(0);
  await page.getByRole("link", { name: /Cycle 1/ }).click();
  await page.getByRole("button", { name: "Re-audit the application as it is now" }).click();

  await expect(page.getByText("Resolved", { exact: true })).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText("Complete", { exact: true })).toBeVisible();
  await page.getByText("What this rests on").click();
  await expect(page.getByText("Re-audited source: after.zip")).toBeVisible();
  expect.soft(await accessibilityViolations(page)).toEqual([]);
  for (const width of [320, 768]) {
    await page.setViewportSize({ width, height: 800 });
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect.soft(overflow, `sideways scrolling at ${width}px`).toBeLessThanOrEqual(0);
  }
});

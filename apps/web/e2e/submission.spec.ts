import { randomBytes } from "node:crypto";

import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

import { createApplication, signUp, zip } from "./helpers";

test("submit a URL, authorize testing, then remove the URL", async ({ page }) => {
  await signUp(page);
  await createApplication(page);
  await expect(page.getByRole("listitem").filter({ hasText: /^Checkout$/ })).toBeVisible();
  await expect(page.getByText("Add a URL source first.")).toBeVisible();

  const url = page.getByLabel("Public URL");
  await url.fill("http://localhost:3000");
  await page.getByRole("button", { name: "Add URL" }).click();
  await expect(url).toHaveAccessibleDescription(/not public/);
  await url.fill("https://shop.example.com/start");
  await page.getByRole("button", { name: "Add URL" }).click();
  await expect(page.getByText("https://shop.example.com/start · not visited yet")).toBeVisible();

  const authorize = page.getByRole("button", { name: "Authorize testing" });
  await authorize.click();
  await expect(page.getByRole("checkbox")).toHaveAttribute("aria-invalid", "true");
  await page.getByRole("checkbox").check();
  await authorize.click();
  await expect(page.getByText("Every submitted host is authorized.")).toBeVisible();

  // Authorization alone does not start live checks: the owner must also prove control of the host.
  await page.getByRole("button", { name: "Get a verification file for shop.example.com" }).click();
  await expect(page.getByText("Not proven yet")).toBeVisible();
  await expect(page.getByText("https://shop.example.com/.well-known/vibe-audit.txt")).toBeVisible();
  await expect(page.locator("pre code")).toHaveText(/^vibe-audit-verification=[0-9a-f]{32}$/);
  await expect(page.getByRole("button", { name: "Check now" })).toBeVisible();
  const { violations } = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
    .analyze();
  expect.soft(violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target).join(", ")}`)).toEqual([]);

  await page.getByRole("button", { name: "Remove shop.example.com" }).click();
  await page.getByRole("button", { name: "Remove source" }).click();
  await expect(page.getByText("Add a URL source first.")).toBeVisible();

  await page.goto("/activity");
  await expect(page.getByText("Ended testing authorization for shop.example.com")).toBeVisible();
});

test("upload an archive close to the size limit", async ({ page }) => {
  await signUp(page);
  await createApplication(page);
  await page.getByRole("tab", { name: "ZIP" }).click();
  const file = page.getByLabel("Source code as a ZIP file");
  const upload = page.getByRole("button", { name: "Upload ZIP" });

  await file.setInputFiles({ name: "fake.zip", mimeType: "application/zip", buffer: Buffer.from("no") });
  await upload.click();
  await expect(file).toHaveAccessibleDescription(/not a readable ZIP/);

  const buffer = zip({ "assets/data.bin": randomBytes(48 * 1024 * 1024) });
  await file.setInputFiles({ name: "code.zip", mimeType: "application/zip", buffer });
  await upload.click();
  await expect(page.getByText(/1 file · 48\.0 MB compressed · 1 \.bin/)).toBeVisible();
});

test("an oversized document is refused before it is sent", async ({ page }) => {
  await signUp(page);
  await createApplication(page);
  await page.getByRole("tab", { name: "Document" }).click();
  const file = page.getByLabel("Requirements, design or API specification");
  const buffer = Buffer.alloc(10 * 1024 * 1024 + 1);
  await file.setInputFiles({ name: "prd.md", mimeType: "text/markdown", buffer });
  let sent = false;
  page.on("request", (request) => (sent ||= request.url().includes("/upload")));
  await page.getByRole("button", { name: "Upload document" }).click();
  await expect(file).toHaveAccessibleDescription(/limit is 10 MB/);
  expect(sent).toBe(false);
});

test("edit, then delete after confirming", async ({ page }) => {
  await signUp(page);
  await createApplication(page);
  await page.getByRole("link", { name: "Edit" }).click();
  await expect(page.getByLabel(/Expected features/)).toHaveValue("Search\nCheckout");
  await page.getByLabel("Name").fill("Corner Shop 2");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Corner Shop 2" })).toBeVisible();

  await page.getByRole("button", { name: "Delete" }).click();
  await page.getByRole("button", { name: "Cancel" }).click();
  await expect(page.getByRole("dialog")).toBeHidden();
  await page.getByRole("button", { name: "Delete" }).click();
  await page.getByRole("button", { name: "Delete application" }).click();
  await expect(page).toHaveURL("/applications");
  await expect(page.getByText("No applications yet")).toBeVisible();
});

test("write a journey for a requirement", async ({ page }) => {
  await signUp(page);
  await createApplication(page);
  await expect(page.getByText(/No journeys yet/)).toBeVisible();

  await page.getByRole("button", { name: "Add a journey" }).click();
  await page.getByLabel("Name").fill("Check out a basket");
  await page.getByLabel("Checks requirement").selectOption({ label: "Checkout" });
  const steps = page.getByLabel("Steps");
  await steps.fill('go to /checkout\nfly to the moon\nexpect text "Order confirmed"');
  await page.getByRole("button", { name: "Add journey" }).click();
  // The API names the line it could not read, on the field itself.
  await expect(steps).toHaveAccessibleDescription(/Line 2: not understood/);

  await steps.fill('go to /checkout\nclick "Place order"\nexpect text "Order confirmed"');
  await page.getByRole("button", { name: "Add journey" }).click();
  const journey = page.getByRole("listitem").filter({ hasText: "Check out a basket" });
  await expect(journey).toContainText("Approved");
  await expect(journey).toContainText("Types or submits");
  await expect(journey).toContainText("Checks: Checkout");
  await expect(page.getByRole("listitem").filter({ hasText: "Journeys written for the live site" })).toContainText(
    "Done",
  );

  const { violations } = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
    .analyze();
  expect.soft(violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target).join(", ")}`)).toEqual([]);

  await page.getByRole("button", { name: "Delete Check out a basket" }).click();
  await page.getByRole("button", { name: "Delete journey" }).click();
  await expect(page.getByText(/No journeys yet/)).toBeVisible();
});

import { randomUUID } from "node:crypto";

import { expect, type Page } from "@playwright/test";

export const PASSWORD = "correct horse battery";

export async function signUp(page: Page): Promise<string> {
  const email = `e2e-${randomUUID()}@example.com`;
  await page.goto("/sign-up");
  await page.getByLabel("Name").fill("Tester");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page).toHaveURL("/dashboard");
  return email;
}

export async function createApplication(page: Page, name = "Corner Shop") {
  await page.goto("/applications/new");
  await page.getByLabel("Name").fill(name);
  await page.getByLabel("Description").fill("Sells groceries online");
  await page.getByLabel(/Expected features/).fill("Search\n\n  Checkout  ");
  await page.getByRole("button", { name: "Save and add a source" }).click();
  await expect(page.getByRole("heading", { level: 1, name })).toBeVisible();
}

import { expect, test } from "@playwright/test";

import { PASSWORD, signUp } from "./helpers";

test("empty submit explains each field and focuses the first", async ({ page }) => {
  await page.goto("/sign-up");
  await expect(page.getByLabel("Name")).toHaveAttribute("aria-invalid", "false");
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByLabel("Name")).toBeFocused();
  for (const label of ["Name", "Email"]) {
    await expect(page.getByLabel(label)).toHaveAttribute("aria-invalid", "true");
    await expect(page.getByLabel(label)).toHaveAccessibleDescription(/fill/i);
  }
});

test("signing out ends access, and signing in restores it", async ({ page }) => {
  const email = await signUp(page);
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL("/");
  await page.goto("/applications");
  await expect(page).toHaveURL("/sign-in");

  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password", { exact: true }).fill("wrong password");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByText("Email or password is incorrect.")).toBeVisible();
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL("/dashboard");
});

test("a server-side error lands on its field", async ({ page, browser }) => {
  const email = await signUp(page);
  const other = await (await browser.newContext()).newPage();
  await other.goto("/sign-up");
  await other.getByLabel("Name").fill("Copy");
  await other.getByLabel("Email").fill(email);
  await other.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await other.getByRole("button", { name: "Create account" }).click();
  await expect(other.getByLabel("Email")).toHaveAccessibleDescription(/already exists/);
  await expect(other.getByLabel("Email")).toBeFocused();
});

test("another account cannot open an application by its address", async ({ page, browser }) => {
  const { createApplication } = await import("./helpers");
  await signUp(page);
  await createApplication(page, "Private app");
  const outsider = await (await browser.newContext()).newPage();
  await signUp(outsider);
  await outsider.goto(page.url());
  await expect(outsider.getByRole("heading", { name: "Page not found" })).toBeVisible();
  await expect(outsider.getByText("Private app")).toHaveCount(0);
});

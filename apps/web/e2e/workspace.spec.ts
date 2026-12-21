import { randomUUID } from "node:crypto";

import { expect, test } from "@playwright/test";

import { accessibilityViolations, createApplication, emailedLink, PASSWORD, signUp } from "./helpers";

test("invite someone, who joins, switches workspaces and is then removed", async ({ page, browser }) => {
  test.setTimeout(90_000);
  await signUp(page);
  await createApplication(page, "Shared Shop");
  await page.goto("/workspace");
  await page.getByLabel("Workspace name").fill("The Team");
  await page.getByRole("button", { name: "Rename" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "The Team" })).toBeVisible();

  const guestEmail = `guest-${randomUUID()}@example.com`;
  await page.getByLabel("Email").fill(guestEmail);
  await page.getByLabel("Role", { exact: true }).selectOption("viewer");
  await page.getByRole("button", { name: "Invite", exact: true }).click();
  await expect(page.getByText(`Invitation sent to ${guestEmail}.`)).toBeVisible();
  await expect(page.getByText(`${guestEmail} as viewer`)).toBeVisible();
  expect.soft(await accessibilityViolations(page)).toEqual([]);

  // Someone new, in their own browser: from the email, through creating an account, to joining.
  const context = await browser.newContext();
  const guest = await context.newPage();
  await guest.goto(await emailedLink(guestEmail, "invitation"));
  await expect(guest.getByText(`${guestEmail} is invited to join The Team as viewer.`)).toBeVisible();
  await guest.getByRole("link", { name: "Create an account" }).click();
  await guest.getByLabel("Name").fill("Guest");
  await guest.getByLabel("Email").fill(guestEmail);
  await guest.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await guest.getByRole("button", { name: "Create account" }).click();
  await guest.getByRole("button", { name: "Join the workspace" }).click();
  await expect(guest).toHaveURL("/dashboard");
  await guest.goto("/applications");
  await expect(guest.getByRole("link", { name: "Shared Shop" })).toBeVisible();
  await expect(guest.getByRole("link", { name: "New application" })).toHaveCount(0);

  const switcher = guest.getByRole("combobox", { name: "Workspace" }).filter({ visible: true });
  await switcher.selectOption({ label: "Guest's workspace" });
  await expect(guest).toHaveURL("/dashboard");
  await expect(switcher.locator("option:checked")).toHaveText("Guest's workspace");
  await guest.goto("/applications");
  await expect(guest.getByRole("link", { name: "Shared Shop" })).toHaveCount(0);
  await switcher.selectOption({ label: "The Team" });
  await expect(switcher.locator("option:checked")).toHaveText("The Team");
  expect.soft(await accessibilityViolations(guest)).toEqual([]);

  await page.reload();
  await page.getByLabel(`Role of Guest, ${guestEmail}`).selectOption("member");
  await expect
    .poll(async () => {
      await guest.goto("/workspace");
      return guest.getByText("You are member here.").count();
    })
    .toBe(1);

  await page.getByRole("button", { name: `Remove Guest, ${guestEmail}` }).click();
  await page.getByRole("button", { name: "Remove them" }).click();
  await expect(page.getByLabel(`Role of Guest, ${guestEmail}`)).toHaveCount(0);
  await guest.goto("/workspace");
  await expect(guest.getByRole("heading", { level: 1, name: "Guest's workspace" })).toBeVisible();
  await context.close();
});

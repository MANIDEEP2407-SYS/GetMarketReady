import { createHmac } from "node:crypto";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";

import { expect, test } from "@playwright/test";

import { accessibilityViolations, PASSWORD, signUp } from "./helpers";

// The development server writes mail here instead of sending it (vibe_audit/dev.py).
const MAIL = process.env.VIBE_MAIL_FOLDER ?? join(__dirname, "../../api/.data/mail");

/** The newest emailed link to one page, waiting for the message to be written. */
async function emailedLink(to: string, page: string): Promise<string> {
  let found = "";
  await expect
    .poll(() => {
      const newest = readdirSync(MAIL)
        .map((name) => join(MAIL, name))
        .sort((a, b) => statSync(b).mtimeMs - statSync(a).mtimeMs)
        .slice(0, 200)
        // Undo quoted-printable: soft line breaks and "=3D".
        .map((path) => readFileSync(path, "utf8").replace(/=\r?\n/g, "").replace(/=3D/g, "="))
        .find((text) => text.includes(`To: ${to}`) && text.includes(`/${page}#`));
      found = newest?.match(new RegExp(`/${page}#\\S+`))?.[0] ?? "";
      return found;
    })
    .not.toBe("");
  return found;
}

function code(secret: string, step: number): string {
  const bits = [...secret].map((c) => "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567".indexOf(c).toString(2).padStart(5, "0")).join("");
  const key = Buffer.from(bits.match(/.{8}/g)!.map((b) => parseInt(b, 2)));
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(step));
  const mac = createHmac("sha1", key).update(counter).digest();
  return String((mac.readUInt32BE(mac[19] & 15) & 0x7fffffff) % 1_000_000).padStart(6, "0");
}
const step = () => Math.floor(Date.now() / 30_000);

test("confirm the address, turn on two-step sign-in, and sign in with a code", async ({ page }) => {
  test.setTimeout(90_000);
  const email = await signUp(page);
  await page.goto("/account");
  await expect(page.getByText("Not confirmed")).toBeVisible();
  await page.goto(await emailedLink(email, "verify-email"));
  await page.getByRole("button", { name: "Confirm this address" }).click();
  await page.getByRole("link", { name: "Continue" }).click();
  await page.goto("/account");
  await expect(page.getByText("Confirmed", { exact: true })).toBeVisible();

  const twoStep = page.locator("section").filter({ has: page.getByRole("heading", { name: "Two-step sign-in" }) });
  await twoStep.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await twoStep.getByRole("button", { name: "Set up two-step sign-in" }).click();
  await expect(twoStep.getByRole("img", { name: "QR code for your authenticator app" })).toBeVisible();
  const secret = (await twoStep.locator("code").textContent())!;
  expect.soft(await accessibilityViolations(page)).toEqual([]);
  const used = step();
  await twoStep.getByLabel("Code").fill(code(secret, used));
  await twoStep.getByRole("button", { name: "Turn on two-step sign-in" }).click();
  const recovery = twoStep.getByRole("list", { name: "Recovery codes" }).getByRole("listitem");
  await expect(recovery).toHaveCount(10);
  const spare = (await recovery.first().textContent())!;
  await twoStep.getByRole("button", { name: "I have saved them" }).click();
  await expect(twoStep.getByText("On. 10 recovery codes left.")).toBeVisible();

  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL("/");
  await page.goto("/sign-in");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByLabel("Code")).toBeFocused();
  // The code just used does not work again; a recovery code does.
  await page.getByLabel("Code").fill(code(secret, used));
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByText("That code is not right, or was already used.")).toBeVisible();
  await page.getByLabel("Code").fill(spare);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL("/dashboard");
  await page.goto("/account");
  await expect(page.getByText("On. 9 recovery codes left.")).toBeVisible();
});

test("a forgotten password is replaced through the emailed link", async ({ page }) => {
  const email = await signUp(page);
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL("/");
  await page.goto("/sign-in");
  await page.getByRole("link", { name: "Forgot your password?" }).click();
  await expect(page.getByRole("heading", { name: "Forgot your password?" })).toBeVisible();
  await page.getByLabel("Email").fill(email);
  await page.getByRole("button", { name: "Send the link" }).click();
  await expect(page.getByText("If that address has an account")).toBeVisible();

  await page.goto(await emailedLink(email, "reset-password"));
  await page.getByLabel("New password").fill("another long password");
  await page.getByRole("button", { name: "Save the new password" }).click();
  await page.getByRole("link", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password", { exact: true }).fill("another long password");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL("/dashboard");
});

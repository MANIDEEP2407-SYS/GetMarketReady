import { randomUUID } from "node:crypto";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";

import AxeBuilder from "@axe-core/playwright";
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

// The development server writes mail here instead of sending it (vibe_audit/dev.py).
const MAIL = process.env.VIBE_MAIL_FOLDER ?? join(__dirname, "../../api/.data/mail");

/** The newest emailed link to one page, waiting for the message to be written. */
export async function emailedLink(to: string, page: string): Promise<string> {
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

export async function createApplication(page: Page, name = "Corner Shop") {
  await page.goto("/applications/new");
  await page.getByLabel("Name").fill(name);
  await page.getByLabel("Description").fill("Sells groceries online");
  await page.getByLabel(/Expected features/).fill("Search\n\n  Checkout  ");
  await page.getByRole("button", { name: "Save and add a source" }).click();
  await expect(page.getByRole("heading", { level: 1, name })).toBeVisible();
}

function crc32(content: Buffer): number {
  let crc = ~0;
  for (const byte of content) {
    crc ^= byte;
    for (let bit = 0; bit < 8; bit++) crc = (crc >>> 1) ^ (crc & 1 ? 0xedb88320 : 0);
  }
  return ~crc >>> 0;
}

/** A ZIP of uncompressed files, built by hand to avoid a dependency. */
export function zip(files: Record<string, Buffer | string>): Buffer {
  const locals: Buffer[] = [];
  const centrals: Buffer[] = [];
  let offset = 0;
  for (const [name, value] of Object.entries(files)) {
    const content = Buffer.isBuffer(value) ? value : Buffer.from(value);
    const meta = Buffer.alloc(26);
    meta.writeUInt16LE(20, 0);
    meta.writeUInt32LE(crc32(content), 10);
    meta.writeUInt32LE(content.length, 14);
    meta.writeUInt32LE(content.length, 18);
    meta.writeUInt16LE(Buffer.byteLength(name), 22);
    const local = Buffer.concat([Buffer.from("PK\x03\x04"), meta, Buffer.from(name), content]);
    const position = Buffer.alloc(14);
    position.writeUInt32LE(offset, 10);
    centrals.push(Buffer.concat([Buffer.from("PK\x01\x02\x14\x00"), meta, position, Buffer.from(name)]));
    locals.push(local);
    offset += local.length;
  }
  const central = Buffer.concat(centrals);
  const end = Buffer.alloc(22);
  end.write("PK\x05\x06");
  end.writeUInt16LE(centrals.length, 8);
  end.writeUInt16LE(centrals.length, 10);
  end.writeUInt32LE(central.length, 12);
  end.writeUInt32LE(offset, 16);
  return Buffer.concat([...locals, central, end]);
}

/** WCAG A and AA violations on the page, as "rule: targets". */
export async function accessibilityViolations(page: Page): Promise<string[]> {
  // The dev server streams <title> into the page, so a cold first render can lack it for a moment.
  await expect(page).toHaveTitle(/\S/);
  const { violations } = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
    .analyze();
  return violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target).join(", ")}`);
}

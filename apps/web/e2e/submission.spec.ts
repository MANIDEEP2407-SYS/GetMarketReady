import { randomBytes } from "node:crypto";

import { expect, test } from "@playwright/test";

import { createApplication, signUp } from "./helpers";

/** A ZIP with one uncompressed file, built by hand to avoid a dependency. */
function zip(name: string, content: Buffer): Buffer {
  let crc = ~0;
  for (const byte of content) {
    crc ^= byte;
    for (let bit = 0; bit < 8; bit++) crc = (crc >>> 1) ^ (crc & 1 ? 0xedb88320 : 0);
  }
  const meta = Buffer.alloc(26);
  meta.writeUInt16LE(20, 0);
  meta.writeUInt32LE(~crc >>> 0, 10);
  meta.writeUInt32LE(content.length, 14);
  meta.writeUInt32LE(content.length, 18);
  meta.writeUInt16LE(name.length, 22);
  const local = Buffer.concat([Buffer.from("PK\x03\x04"), meta, Buffer.from(name)]);
  const central = Buffer.concat([
    Buffer.from("PK\x01\x02\x14\x00"),
    meta,
    Buffer.alloc(14),
    Buffer.from(name),
  ]);
  const end = Buffer.alloc(22);
  end.write("PK\x05\x06");
  end.writeUInt16LE(1, 8);
  end.writeUInt16LE(1, 10);
  end.writeUInt32LE(central.length, 12);
  end.writeUInt32LE(local.length + content.length, 16);
  return Buffer.concat([local, content, central, end]);
}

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

  const buffer = zip("assets/data.bin", randomBytes(48 * 1024 * 1024));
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

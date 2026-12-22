import { execFileSync, spawn } from "node:child_process";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { expect, test } from "@playwright/test";

import { accessibilityViolations, createApplication, signUp } from "./helpers";

const GATE = join(__dirname, "../../../ci-gate/gate.py");

test("make a token, run the gate as a build would, then revoke it", async ({ page, baseURL }) => {
  test.setTimeout(120_000);
  await signUp(page);
  await createApplication(page, "Gated Shop");
  const address = page.url();
  const panel = page.locator("section").filter({ has: page.getByRole("heading", { name: "CI gate" }) });
  await panel.getByLabel("Token name").fill("Build");
  await panel.getByRole("button", { name: "Make a token" }).click();
  const token = (await panel.getByText(/^vibe_ci_/).textContent())!;
  expect.soft(await accessibilityViolations(page)).toEqual([]);

  const repository = mkdtempSync(join(tmpdir(), "vibe-gate-"));
  const git = (...args: string[]) =>
    execFileSync("git", ["-c", "user.name=t", "-c", "user.email=t@example.com", ...args], { cwd: repository });
  const gate = (extra: Record<string, string>) =>
    new Promise<{ status: number | null; out: string }>((resolve) => {
      let out = "";
      const child = spawn(process.platform === "win32" ? "python" : "python3", [GATE], {
        env: { ...process.env, VIBE_SERVER: baseURL!, VIBE_TOKEN: token, VIBE_PATH: repository, ...extra, VIBE_POLL_SECONDS: "0.5" },
      });
      child.stdout.on("data", (d) => (out += d));
      child.stderr.on("data", (d) => (out += d));
      child.on("close", (status) => resolve({ status, out }));
    });

  git("init", "-q");
  writeFileSync(join(repository, "a.js"), "export const ok = 1;\n");
  git("add", "-A");
  git("commit", "-qm", "clean");
  const baseline = await gate({ VIBE_BRANCH: "main" });
  expect(baseline.out).toContain("Recorded as the baseline of main.");
  expect(baseline.status).toBe(0);

  writeFileSync(join(repository, "b.js"), "jwt.verify(t, k, { algorithms: ['none'] });\n");
  git("add", "-A");
  git("commit", "-qm", "unsafe");
  const change = await gate({ VIBE_BRANCH: "feature", VIBE_BASE_BRANCH: "main" });
  expect(change.out).toContain("Blocked: this change adds verified findings at or above high.");
  expect(change.status).toBe(1);

  await page.goto(address);
  await expect(panel.getByText("compared with main")).toBeVisible();
  await panel.getByRole("button", { name: "Revoke the token Build" }).click();
  await page.getByRole("button", { name: "Revoke it" }).click();
  await expect(panel.getByRole("button", { name: "Revoke the token Build" })).toHaveCount(0);
  expect((await gate({ VIBE_BRANCH: "main" })).status).toBe(2);
});

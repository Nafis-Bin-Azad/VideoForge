import { type Page, expect } from "@playwright/test";

export async function waitForBackendOnline(page: Page, timeoutMs = 20_000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const res = await page.request.get("/api/start-backend");
      const data = await res.json();
      if (data.running) return true;
    } catch {
      // Not ready yet
    }
    await page.waitForTimeout(1_000);
  }
  return false;
}

export async function navigateTo(page: Page, path: string) {
  await page.goto(path, { waitUntil: "networkidle" });
}

export async function expectServiceStatus(
  page: Page,
  service: string,
  status: "ok" | "degraded" | "offline",
) {
  const statusBar = page.locator("text=System Status");
  if (await statusBar.isVisible()) {
    const dot = page.locator(`text=${service}`).locator("..").locator("span").first();
    if (status === "ok") {
      await expect(dot).toHaveClass(/bg-green/);
    } else if (status === "degraded") {
      await expect(dot).toHaveClass(/bg-yellow/);
    } else {
      await expect(dot).toHaveClass(/bg-red/);
    }
  }
}

export async function getBackendStatus(page: Page): Promise<string> {
  const indicator = page.getByText("Online").or(page.getByText("Offline")).or(page.getByText("Checking"));
  const text = await indicator.first().textContent();
  return text?.trim().toLowerCase() ?? "unknown";
}

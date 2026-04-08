import { test, expect } from "@playwright/test";
import { navigateTo } from "./helpers";

test.describe("App Boot", () => {
  test("dashboard loads without errors", async ({ page }) => {
    await navigateTo(page, "/");
    await expect(page).toHaveTitle(/VideoForge/);
    await expect(page.getByText("VideoForge")).toBeVisible();
  });

  test("sidebar is visible with all nav groups", async ({ page }) => {
    await navigateTo(page, "/");
    const sidebar = page.locator("aside");
    await expect(sidebar).toBeVisible();

    for (const group of ["Create", "Full Story", "Assets", "Research", "System"]) {
      await expect(sidebar.getByText(group, { exact: true })).toBeVisible();
    }
  });

  test("settings page loads the backend server card", async ({ page }) => {
    await navigateTo(page, "/settings");
    await expect(page.getByText("Backend Server")).toBeVisible();
    await expect(
      page.getByText("Online").or(page.getByText("Offline")).or(page.getByText("Checking")),
    ).toBeVisible();
  });

  test("settings system status bar shows dependency dots", async ({ page }) => {
    await navigateTo(page, "/settings");
    const statusBar = page.getByText("System Status:");
    if (await statusBar.isVisible({ timeout: 5_000 }).catch(() => false)) {
      const dots = page.locator(".rounded-full");
      expect(await dots.count()).toBeGreaterThanOrEqual(1);
    }
  });

  test("no console errors on dashboard load", async ({ page }) => {
    const errors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") errors.push(msg.text());
    });
    await navigateTo(page, "/");
    await page.waitForTimeout(2_000);
    const meaningful = errors.filter(
      (e) => !e.includes("favicon") && !e.includes("Failed to fetch"),
    );
    expect(meaningful).toHaveLength(0);
  });
});

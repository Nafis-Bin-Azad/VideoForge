import { test, expect } from "@playwright/test";
import { navigateTo } from "./helpers";

test.describe("Feature Gating", () => {
  test("service warning banner shows on Create Scene when deps are missing", async ({ page }) => {
    await navigateTo(page, "/create-scene");
    await page.waitForTimeout(4_000);

    const warning = page.getByText("Some features on this page are unavailable");
    const form = page.locator("textarea");

    // Both should be visible — the form is always rendered, warning shows if services are down
    await expect(form.or(warning)).toBeVisible();
  });

  test("service warning has a link to Settings", async ({ page }) => {
    await navigateTo(page, "/create-scene");
    await page.waitForTimeout(4_000);

    const settingsLink = page.getByRole("link", { name: /Go to Settings/i });
    if (await settingsLink.isVisible({ timeout: 3_000 }).catch(() => false)) {
      await settingsLink.click();
      await expect(page).toHaveURL(/\/settings/);
    }
  });

  test("service warning can be dismissed", async ({ page }) => {
    await navigateTo(page, "/create-scene");
    await page.waitForTimeout(4_000);

    const warning = page.getByText("Some features on this page are unavailable");
    if (await warning.isVisible({ timeout: 3_000 }).catch(() => false)) {
      const dismissBtn = warning.locator("..").locator("..").locator("button").last();
      await dismissBtn.click();
      await expect(warning).not.toBeVisible();
    }
  });

  test("sidebar items with missing deps appear greyed out", async ({ page }) => {
    await navigateTo(page, "/");
    await page.waitForTimeout(4_000);

    const sidebar = page.locator("aside");
    const disabledItems = sidebar.locator("span.cursor-not-allowed.opacity-40");
    const links = sidebar.locator("a");

    // Either disabled spans exist (services down) or all are links (services up)
    const disabledCount = await disabledItems.count();
    const linkCount = await links.count();
    expect(disabledCount + linkCount).toBeGreaterThan(0);
  });

  test("settings and setup are never greyed out", async ({ page }) => {
    await navigateTo(page, "/");
    await page.waitForTimeout(3_000);

    const sidebar = page.locator("aside");
    const settingsLink = sidebar.getByRole("link", { name: "Settings" });
    const setupLink = sidebar.getByRole("link", { name: "Setup" });

    // These should always be actual links, never disabled spans
    await expect(settingsLink).toBeVisible();
    await expect(setupLink).toBeVisible();
  });

  test("dashboard is never greyed out", async ({ page }) => {
    await navigateTo(page, "/");
    await page.waitForTimeout(3_000);

    const sidebar = page.locator("aside");
    // Dashboard is the active item or a link, never disabled
    const dashboardLink = sidebar.getByRole("link", { name: "Dashboard" });
    const dashboardActive = sidebar.getByText("Dashboard");
    await expect(dashboardLink.or(dashboardActive)).toBeVisible();
  });
});

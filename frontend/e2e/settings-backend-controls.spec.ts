import { test, expect } from "@playwright/test";
import { navigateTo, waitForBackendOnline } from "./helpers";

test.describe("Settings: Backend Controls", () => {
  test.beforeEach(async ({ page }) => {
    await navigateTo(page, "/settings");
  });

  test("backend server card is visible", async ({ page }) => {
    await expect(page.getByText("Backend Server")).toBeVisible();
    await expect(page.getByRole("button", { name: /Start/ })).toBeVisible();
    await expect(page.getByRole("button", { name: /Restart/ })).toBeVisible();
    await expect(page.getByRole("button", { name: /Shutdown/ })).toBeVisible();
    await expect(page.getByRole("button", { name: /Refresh status/ })).toBeVisible();
  });

  test("refresh status button updates the indicator", async ({ page }) => {
    const refreshBtn = page.getByRole("button", { name: /Refresh status/ });
    await refreshBtn.click();
    await page.waitForTimeout(2_000);
    const indicator = page.getByText("Online").or(page.getByText("Offline"));
    await expect(indicator.first()).toBeVisible();
  });

  test("shutdown button shows shutting down state", async ({ page }) => {
    const online = await waitForBackendOnline(page);
    if (!online) {
      test.skip();
      return;
    }

    const shutdownBtn = page.getByRole("button", { name: /Shutdown/ });
    await shutdownBtn.click();
    // Should show a toast or the button text changes
    await expect(
      page.getByText("Shutting down").or(page.getByText("Backend shutting down")),
    ).toBeVisible({ timeout: 5_000 });
  });

  test("start button is disabled when online", async ({ page }) => {
    const online = await waitForBackendOnline(page);
    if (!online) {
      test.skip();
      return;
    }

    const startBtn = page.getByRole("button", { name: /^Start$/ });
    await expect(startBtn).toBeDisabled();
  });
});

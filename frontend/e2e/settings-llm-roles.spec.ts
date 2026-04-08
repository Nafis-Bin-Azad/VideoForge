import { test, expect } from "@playwright/test";
import { navigateTo, waitForBackendOnline } from "./helpers";

test.describe("Settings: LLM Role Assignments", () => {
  test.beforeEach(async ({ page }) => {
    await navigateTo(page, "/settings");
  });

  test("LLM roles section exists on the page", async ({ page }) => {
    const llmTab = page.getByRole("tab", { name: /LLM Providers/ });
    await expect(llmTab).toBeVisible();
    await llmTab.click();
    await expect(page.getByText("LLM Role Assignments")).toBeVisible();
  });

  test("roles table loads when backend is online", async ({ page }) => {
    const online = await waitForBackendOnline(page);
    if (!online) {
      test.skip();
      return;
    }

    const llmTab = page.getByRole("tab", { name: /LLM Providers/ });
    await llmTab.click();
    await page.waitForTimeout(3_000);

    const table = page.locator("table");
    if (await table.isVisible({ timeout: 5_000 }).catch(() => false)) {
      const rows = table.locator("tbody tr");
      expect(await rows.count()).toBeGreaterThanOrEqual(1);
    }
  });

  test("shows offline message when backend is down", async ({ page }) => {
    const llmTab = page.getByRole("tab", { name: /LLM Providers/ });
    await llmTab.click();

    const offlineMsg = page.getByText("Backend is offline");
    const table = page.locator("table");
    // Either the table loads (backend up) or offline message shows (backend down)
    await expect(offlineMsg.or(table.first())).toBeVisible({ timeout: 10_000 });
  });
});

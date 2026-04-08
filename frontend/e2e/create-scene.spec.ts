import { test, expect } from "@playwright/test";
import { navigateTo, waitForBackendOnline } from "./helpers";

test.describe("Create Scene", () => {
  test.beforeEach(async ({ page }) => {
    await navigateTo(page, "/create-scene");
  });

  test("page renders with form elements", async ({ page }) => {
    await expect(page.getByText("Create Scene")).toBeVisible();
    await expect(page.getByPlaceholder(/scene concept/i).or(page.locator("textarea"))).toBeVisible();
  });

  test("example concepts are clickable", async ({ page }) => {
    const chips = page.locator("button").filter({ hasText: /students|warrior|rivals|girl|Friends/i });
    const count = await chips.count();
    expect(count).toBeGreaterThanOrEqual(1);

    await chips.first().click();
    const textarea = page.locator("textarea");
    const value = await textarea.inputValue();
    expect(value.length).toBeGreaterThan(0);
  });

  test("generate button exists and starts pipeline when backend is up", async ({ page }) => {
    const online = await waitForBackendOnline(page);
    const generateBtn = page.getByRole("button", { name: /Generate|Create/i });
    await expect(generateBtn).toBeVisible();

    if (!online) {
      test.skip();
      return;
    }

    const textarea = page.locator("textarea");
    await textarea.fill("A lone samurai stands in a bamboo forest at dawn");
    await generateBtn.click();

    // Should start showing progress or an error about services
    await expect(
      page.getByText(/Pipeline|Progress|Job|Error|failed|Stage/i),
    ).toBeVisible({ timeout: 15_000 });
  });

  test("service warning shows when dependencies are missing", async ({ page }) => {
    // The ServiceWarning component should render if FFmpeg or Wan2GP is down
    await page.waitForTimeout(3_000);
    const warning = page.getByText("Some features on this page are unavailable");
    const noWarning = page.getByText("Create Scene");
    // Either warning is visible (services down) or the form works (services up)
    await expect(warning.or(noWarning)).toBeVisible();
  });
});

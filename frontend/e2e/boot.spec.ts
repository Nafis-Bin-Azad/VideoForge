import { test, expect } from "@playwright/test";
import { navigateTo } from "./helpers";
import { pretend } from "./fake-engine";

test.describe("App Boot", () => {
  test("studio loads without errors", async ({ page }) => {
    await pretend(page);
    await navigateTo(page, "/");
    await expect(page).toHaveTitle(/VideoForge/);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  });

  test("unused earlier tools are gone", async ({ page }) => {
    await navigateTo(page, "/create-scene");
    await expect(page.getByText("Create Scene")).toHaveCount(0);
    await navigateTo(page, "/settings");
    await expect(page.getByText("Backend Server")).toHaveCount(0);
  });
});

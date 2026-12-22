import { test, expect } from "@playwright/test";
import { navigateTo } from "./helpers";

const PLACES = [
  { label: "Your films", path: "/studio" },
  { label: "Characters", path: "/studio?p=characters" },
  { label: "Make a picture", path: "/studio?p=tools" },
  { label: "Settings", path: "/studio?p=settings" },
];

test.describe("Navigation", () => {
  test("studio home has the working tools", async ({ page }) => {
    await navigateTo(page, "/");
    await expect(page.getByRole("heading", { name: "Your films" })).toBeVisible();
    await expect(page.getByText("Earlier tools")).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Characters" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Make a picture" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Settings" })).toBeVisible();
  });

  for (const { label, path } of PLACES) {
    test(`navigating to ${label} (${path}) loads without crash`, async ({ page }) => {
      await navigateTo(page, path);
      const errorOverlay = page.locator("#__next-build-error, [data-nextjs-dialog]");
      expect(await errorOverlay.count()).toBe(0);
    });
  }
});

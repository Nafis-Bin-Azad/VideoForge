import { test, expect } from "@playwright/test";
import { navigateTo } from "./helpers";

const SIDEBAR_LINKS = [
  { label: "Create Scene", path: "/create-scene" },
  { label: "Dashboard", path: "/" },
  { label: "Story Lab", path: "/story-lab" },
  { label: "Ideas", path: "/ideas" },
  { label: "Projects", path: "/projects" },
  { label: "Characters", path: "/characters" },
  { label: "Style Packs", path: "/style-packs" },
  { label: "LoRAs", path: "/loras" },
  { label: "Trends", path: "/trends" },
  { label: "Research", path: "/research" },
  { label: "Jobs", path: "/jobs" },
  { label: "Templates", path: "/templates" },
  { label: "Audio", path: "/audio" },
  { label: "Automation", path: "/automation" },
  { label: "OpenClaw", path: "/openclaw" },
  { label: "Reports", path: "/reports" },
  { label: "Setup", path: "/setup" },
  { label: "Settings", path: "/settings" },
];

test.describe("Navigation", () => {
  test("sidebar renders all nav links", async ({ page }) => {
    await navigateTo(page, "/");
    const sidebar = page.locator("aside");

    for (const { label } of SIDEBAR_LINKS) {
      await expect(sidebar.getByText(label, { exact: true })).toBeVisible();
    }
  });

  for (const { label, path } of SIDEBAR_LINKS) {
    test(`navigating to ${label} (${path}) loads without crash`, async ({ page }) => {
      await navigateTo(page, path);
      // Page should not show a Next.js error overlay
      const errorOverlay = page.locator("#__next-build-error, [data-nextjs-dialog]");
      expect(await errorOverlay.count()).toBe(0);
    });
  }

  test("disabled nav items show tooltip on hover", async ({ page }) => {
    await navigateTo(page, "/");
    await page.waitForTimeout(3_000);

    // Find any disabled nav items (opacity-40 cursor-not-allowed spans)
    const disabledItems = page.locator("aside span.cursor-not-allowed");
    const count = await disabledItems.count();

    if (count > 0) {
      await disabledItems.first().hover();
      // Tooltip should appear with explanation
      const tooltip = page.locator("[data-radix-popper-content-wrapper]");
      await expect(tooltip).toBeVisible({ timeout: 3_000 });
    }
  });
});

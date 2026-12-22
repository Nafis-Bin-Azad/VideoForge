import { test, expect } from "@playwright/test";
import { pretend } from "./fake-engine";

const PLACES = [["Dashboard", ""], ["Picture studio", "pictures"], ["Video studio", "video"], ["Characters", "characters"], ["Asset library", "assets"], ["Models", "models"], ["Queue", "queue"], ["Settings", "settings"]];

test("the rail opens every place", async ({ page }) => {
  await pretend(page);
  await page.goto("/studio");
  const rail = page.locator(".rail-nav");
  for (const [name, p] of [...PLACES.slice(1), PLACES[0]]) {
    await rail.getByRole("link", { name: new RegExp("^" + name.split(" ")[0]) }).click();
    await expect(page).toHaveURL(p ? new RegExp(`p=${p}`) : /\/studio$/);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(rail.locator("[aria-current]")).toHaveCount(1);
  }
  expect(await page.locator("#__next-build-error, [data-nextjs-dialog]").count()).toBe(0);
});
test("nothing covers Settings, also in a low window", async ({ page }) => {
  await pretend(page);
  await page.goto("/studio");
  const settings = page.locator(".rail-nav").getByRole("link", { name: "Settings" });
  for (const [width, height] of [[1280, 720], [1100, 420], [1280, 360], [600, 700]]) {
    await page.setViewportSize({ width, height });
    await page.mouse.move(width / 2, height / 2);
    // The development badge arrives a moment after the page.
    await page.waitForTimeout(700);
    await settings.scrollIntoViewIfNeeded();
    const reached = await settings.evaluate((a) => {
      const r = a.getBoundingClientRect(), at = (x: number, y: number) => a.contains(document.elementFromPoint(x, y));
      return [at(r.left + r.width / 2, r.top + r.height / 2), at(r.left + 6, r.bottom - 6), at(r.right - 6, r.top + 6)];
    });
    expect(reached, `${width} x ${height}`).toEqual([true, true, true]);
  }
});
test("the old address of the picture tool still works", async ({ page }) => {
  await pretend(page);
  await page.goto("/studio?p=tools");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(/Picture studio/);
});
test("a picture card shows its own words, not the shared style", async ({ page }) => {
  await pretend(page);
  await page.goto("/studio?p=assets");
  await expect(page.locator(".tile .line").first()).toHaveText("A small fire in a cave, version 1.");
  await page.getByRole("button", { name: /^Open picture. A small fire in a cave, version 1\.$/ }).click();
  await expect(page.getByRole("dialog").locator(".prompt")).toHaveText(/^Flat 2D cartoon.*version 1\.$/);
});

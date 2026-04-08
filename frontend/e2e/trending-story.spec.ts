import { test, expect } from "@playwright/test";
import { navigateTo, waitForBackendOnline } from "./helpers";

test.describe("Trending Story Concept Generator", () => {
  test.beforeEach(async ({ page }) => {
    await navigateTo(page, "/create-scene");
  });

  test("trending concept card is visible on create-scene page", async ({ page }) => {
    const card = page.getByTestId("trending-concept-card");
    await expect(card).toBeVisible();
    await expect(card.getByText(/generate from today/i)).toBeVisible();
    await expect(
      card.getByText(/scans the internet/i).or(card.getByText(/trending/i)),
    ).toBeVisible();
  });

  test("generate trending button is present and labelled correctly", async ({ page }) => {
    const btn = page.getByTestId("generate-trending-btn");
    await expect(btn).toBeVisible();
    await expect(btn).toHaveText(/generate story idea/i);
    // Should NOT be disabled on page load (not loading, no blocker)
    await expect(btn).toBeEnabled();
  });

  test("generates a concept and auto-fills the textarea when backend is online", async ({
    page,
  }) => {
    // Trend scan + LLM can take a while — allow up to 90 s for this test
    test.setTimeout(100_000);

    const online = await waitForBackendOnline(page);
    if (!online) {
      test.skip();
      return;
    }

    const btn = page.getByTestId("generate-trending-btn");
    await btn.click();

    // Button should enter loading state
    await expect(
      page.getByText(/scanning trending topics/i).or(page.getByText(/crafting story concept/i)),
    ).toBeVisible({ timeout: 10_000 });

    // Wait for loading to finish and concept to appear (up to 90 s total)
    await expect(page.getByTestId("generate-trending-btn")).not.toBeVisible({
      timeout: 85_000,
    });

    // Textarea should be populated
    const textarea = page.locator("textarea").first();
    const value = await textarea.inputValue();
    expect(value.length).toBeGreaterThan(40);

    // Inspired-by chips should appear
    const chips = page.getByTestId("inspired-by-chips");
    await expect(chips).toBeVisible({ timeout: 5_000 });
    const chipCount = await chips.locator("span, div").count();
    expect(chipCount).toBeGreaterThanOrEqual(1);

    // Success confirmation text
    await expect(
      page.getByText(/concept generated/i).or(page.getByText(/edit below/i)),
    ).toBeVisible({ timeout: 5_000 });
  });
});

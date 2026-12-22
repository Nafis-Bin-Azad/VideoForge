import { expect, test, type Page } from "@playwright/test";
import { film, pid, pretend } from "./fake-engine";

const SPACES = ["Research", "Script", "Storyboard", "Characters", "Audio", "Timeline", "YouTube", "History", "Look"];
const PLACES = ["", "pictures", "videos", "characters", "assets", "models", "queue", "settings", "new"];
const SHOTS = process.env.VIDEOFORGE_SHOTS;

/** No page may scroll sideways, and none may throw. */
async function calm(page: Page, name: string, errors: string[]) {
  await page.waitForLoadState("networkidle");
  const wide = await page.evaluate(() => {
    const w = document.documentElement.clientWidth;
    const page_ = [document.documentElement, ...document.querySelectorAll(".vf,.stageview,.scrollpage,.pane")].filter((n) => n.scrollWidth > n.clientWidth + 1).map((n) => n.className || n.tagName);
    const out = page_.length ? [...document.querySelectorAll(".vf *")].filter((n) => n.getBoundingClientRect().right > w + 1).slice(0, 4).map((n) => `${n.tagName}.${String(n.className)}`) : [];
    return [...page_, ...out];
  });
  if (SHOTS) {
    // Pictures off screen load late on purpose.
    await page.waitForTimeout(150);
    await page.screenshot({ path: `${SHOTS}/${name}.png` });
  }
  expect.soft(wide, `${name} scrolls sideways`).toEqual([]);
  expect.soft(errors.splice(0), `${name} has errors`).toEqual([]);
}
for (const [label, width, height] of [["desk", 1280, 720], ["phone", 390, 844]] as const)
  test(`every place and workspace fits at ${width} x ${height}`, async ({ page }) => {
    const errors: string[] = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
    await page.setViewportSize({ width, height });
    await page.emulateMedia({ reducedMotion: "reduce" });
    await pretend(page);
    for (const p of PLACES) {
      await page.goto(p ? `/studio?p=${p}` : "/studio");
      await expect(page.getByRole("heading").first()).toBeVisible();
      await calm(page, `${label}-${p || "home"}`, errors);
    }
    await page.goto(`/studio?p=${pid}`);
    for (const s of SPACES) {
      await page.getByRole("tab", { name: new RegExp("^" + s) }).click();
      await expect(page.getByRole("tab", { name: new RegExp("^" + s) })).toHaveAttribute("aria-selected", "true");
      await calm(page, `${label}-film-${s.toLowerCase()}`, errors);
    }
  });

test("an effect can be dragged and a shot trimmed at both edges", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 720 });
  const db = await pretend(page);
  db.cut.shots[3].audio_offset = 1;
  await page.goto(`/studio?p=${pid}&w=Timeline`);
  const pull = async (box: { x: number; y: number; width: number; height: number }, by: number) => {
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await page.mouse.down();
    await page.mouse.move(box.x + box.width / 2 + by, box.y + box.height / 2, { steps: 5 });
    await page.mouse.up();
  };
  const chip = page.locator(".effect").first();
  const before = db.cut.shots[3].sounds[0].at;
  await pull((await chip.boundingBox())!, 12);
  await expect.poll(() => db.cut.shots[3].sounds[0].at).toBeGreaterThan(before);
  const segment = page.locator(".segment").nth(3), length = db.cut.shots[3].duration;
  await segment.hover();
  await pull((await segment.locator(".edge[data-side=back]").boundingBox())!, 20);
  await expect.poll(() => db.cut.shots[3].duration).toBeGreaterThan(length);
  const longer = db.cut.shots[3].duration;
  await pull((await segment.locator(".edge[data-side=front]").boundingBox())!, 10);
  await expect.poll(() => db.cut.shots[3].duration).toBeLessThan(longer);
  expect(db.cut.shots[3].audio_offset).toBeGreaterThan(1);
});

test("300 shots stay quick", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 720 });
  await pretend(page, film(300));
  await page.goto(`/studio?p=${pid}&w=Timeline`);
  await expect(page.locator(".segment").first()).toBeVisible();
  await page.getByRole("tab", { name: /^Storyboard/ }).click();
  const box = page.getByLabel("What the picture shows");
  // Typing must not fall behind. The limit is generous, because test machines differ.
  const slowest = await box.evaluate(async (el: HTMLTextAreaElement) => {
    const set = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!;
    let worst = 0;
    for (let i = 0; i < 20; i++) {
      const t = performance.now();
      set.call(el, el.value + "x");
      el.dispatchEvent(new Event("input", { bubbles: true }));
      await new Promise((r) => requestAnimationFrame(() => setTimeout(r)));
      worst = Math.max(worst, performance.now() - t);
    }
    return worst;
  });
  console.log(`Slowest key with 300 shots: ${Math.round(slowest)} ms`);
  expect(slowest).toBeLessThan(200);
});

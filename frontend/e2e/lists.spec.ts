import { type Locator, type Page, expect, test } from "@playwright/test";

// Playwright stays at the version whose Chromium is the one of Qt WebEngine: a
// more recent one places these lists well where the window of KVM Studio does not.

/** Opens a list, checks that it is right under its field (or above it), closes it. */
async function expectListByItsField(page: Page, field: Locator) {
  await field.click();
  const option = field.locator("option").first();
  await expect(option).toBeVisible();
  const box = await field.boundingBox();
  const boxes = await field.locator("option").evaluateAll((all) =>
    all.map((o) => {
      const { left, top, bottom } = o.getBoundingClientRect();
      return { left, top, bottom };
    }),
  );
  if (!box) throw new Error("no field");
  const top = Math.min(...boxes.map((b) => b.top));
  const bottom = Math.max(...boxes.map((b) => b.bottom));
  expect(Math.abs((boxes[0]?.left ?? 0) - box.x)).toBeLessThan(8);
  const under = Math.abs(top - (box.y + box.height));
  const above = Math.abs(box.y - bottom);
  expect(Math.min(under, above)).toBeLessThan(8);
  await page.keyboard.press("Escape");
  await expect(option).toBeHidden();
}

test("a list opens by its field, in a window that was moved too", async ({ page }) => {
  await page.goto("/#token=e2e");
  await page.getByRole("menuitem", { name: "Edit" }).click();
  await page.getByRole("menuitem", { name: "Preferences…" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("tab", { name: "Workspace" }).click();
  const field = dialog.locator("select").first();
  await expectListByItsField(page, field);
  const bar = await dialog.locator(".dialog-titlebar").boundingBox();
  if (!bar) throw new Error("no title bar");
  await page.mouse.move(bar.x + 100, bar.y + 10);
  await page.mouse.down();
  await page.mouse.move(bar.x + 220, bar.y + 70, { steps: 4 });
  await page.mouse.up();
  expect((await dialog.locator(".dialog-titlebar").boundingBox())?.x).toBe(bar.x + 120);
  await expectListByItsField(page, field);
});

test("a choice made with the mouse is taken", async ({ page }) => {
  await page.goto("/#token=e2e");
  await page.getByRole("menuitem", { name: "Edit" }).click();
  await page.getByRole("menuitem", { name: "Preferences…" }).click();
  const field = page.getByRole("dialog").locator("select").first();
  const before = await field.inputValue();
  await field.click();
  const other = field.locator(`option:not([value="${before}"])`).first();
  const wanted = await other.getAttribute("value");
  await other.click();
  expect(await field.inputValue()).toBe(wanted);
});

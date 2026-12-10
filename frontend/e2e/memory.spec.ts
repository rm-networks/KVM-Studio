import { expect, test } from "@playwright/test";

// Nothing is applied: the dialog is closed with Cancel, so the VM is untouched.
test("the memory slider steps through the usual sizes", async ({ page }) => {
  await page.goto("/#token=e2e");
  await page.getByText("test", { exact: true }).click();
  await page.getByRole("menuitem", { name: "VM" }).click();
  await page.getByRole("menuitem", { name: /Settings/ }).click();

  const dialog = page.getByRole("dialog", { name: /Settings/ });
  const slider = dialog.getByRole("slider", { name: /Memory/ });
  const exact = dialog.getByRole("spinbutton", { name: "Exact value" });
  // The test VM carries 8 GiB on a host that reports 3 GiB: its size is a stop.
  await expect(slider).toHaveAttribute("aria-valuetext", "8 GiB");
  await expect(exact).toHaveValue("8192");

  // One stop down lands on a common size, not on an arbitrary number.
  await slider.press("ArrowLeft");
  await expect(exact).toHaveValue("3072");
  await slider.press("ArrowLeft");
  await expect(exact).toHaveValue("2048");

  // The field takes a size between two stops, and the handle follows.
  await exact.fill("5000");
  await expect(slider).toHaveAttribute("aria-valuetext", "5000 MiB");

  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(dialog).toBeHidden();
});

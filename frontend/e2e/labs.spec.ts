import { expect, test } from "@playwright/test";

const LAB = {
  title: "Two sites",
  networks: [
    { name: "wan", kind: "nat", subnet: "10.91.0.0/24", x: 30, y: 150,
      dhcp: { start: "10.91.0.100", end: "10.91.0.200" } },
    { name: "lan", kind: "host_only", host_adapter: false, vlans: true, x: 560, y: 150 },
  ],
  vms: [
    { name: "router", profile: "linux", memory_mib: 256, vcpus: 1, disk_gib: 1, x: 300, y: 150,
      nics: [{ network: "wan" }, { network: "lan", vlans: [10, 20] }] },
    { name: "pc-10", profile: "linux", memory_mib: 256, vcpus: 1, disk_gib: 1, x: 560, y: 30,
      nics: [{ network: "lan", vlans: [10] }] },
    { name: "pc-20", profile: "linux", memory_mib: 256, vcpus: 1, disk_gib: 1, x: 560, y: 300,
      nics: [] },
  ],
}; // prettier-ignore

const withoutVlans = (lab: typeof LAB) => ({
  ...lab,
  networks: lab.networks.map((n) => ({ ...n, vlans: false })),
  vms: lab.vms.map((vm) => ({ ...vm, nics: vm.nics.map(({ network }) => ({ network })) })),
});

test.setTimeout(20_000);

test("a lab is imported, then a cable is pulled with the mouse", async ({ page }) => {
  const tutorials = page.waitForResponse("**/api/tutorials");
  await page.goto("/#token=e2e");
  await tutorials;
  // Older versions of libvirt have no VLANs on their networks: the same lab without them.
  const info = await page.request.get("/api/info", { headers: { Authorization: "Bearer e2e" } });
  const { vlans } = ((await info.json()) as { features: { vlans: boolean } }).features;
  const lab = vlans ? LAB : withoutVlans(LAB);
  await page.getByRole("menuitem", { name: "Tools" }).click();
  await page.getByRole("menuitem", { name: "Network Lab Designer" }).click();
  const designer = page.getByRole("region", { name: "Network Lab Designer" });
  await expect(designer).toBeVisible();
  // The bar of the tabs is off by default, and stays so.
  await expect(page.getByRole("tab")).toHaveCount(0);
  // Its tutorial, the first time only; the steps are done along the way.
  await expect(designer.getByText("Step 1 of 5.")).toBeVisible();
  await designer.locator('input[type="file"]').setInputFiles({
    name: "lab.json",
    mimeType: "application/json",
    buffer: Buffer.from(JSON.stringify(lab)),
  });
  const importing = page.getByRole("dialog", { name: "Import Two sites" });
  await importing.getByRole("button", { name: "Import", exact: true }).click();
  await expect(importing).toBeHidden();
  await designer.getByRole("combobox", { name: "Lab" }).selectOption({ label: "Two sites" });
  const router = designer.getByRole("button", { name: "router, Powered off" });
  await expect(router).toBeVisible();
  await expect(designer.getByText("pc-20 has no network adapter.")).toBeVisible();

  const drag = async (from: { x: number; y: number }, to: { x: number; y: number }) => {
    await page.mouse.move(from.x, from.y);
    await page.mouse.down();
    await page.mouse.move((from.x + to.x) / 2, (from.y + to.y) / 2, { steps: 4 });
    await page.mouse.move(to.x, to.y, { steps: 4 });
    await page.mouse.up();
  };
  const box = async (name: RegExp) => {
    const found = await designer.getByRole("button", { name }).locator("rect").boundingBox();
    if (!found) throw new Error(`no ${name.source}`);
    return found;
  };

  // From the dot of the machine to the network.
  const alone = await box(/^pc-20, Powered/);
  const lan = await box(/^lan, /);
  await drag(
    { x: alone.x + alone.width / 2, y: alone.y + alone.height },
    { x: lan.x + 60, y: lan.y + 20 },
  );
  await expect(designer.getByRole("button", { name: /^pc-20, lan, / })).toBeAttached();
  if (vlans) await expect(designer.getByText(/a single adapter is in VLAN 20/)).toBeVisible();

  // The tutorial followed: a cable was pulled, but no network was added yet.
  await expect(designer.getByText("Step 1 of 5.")).toBeVisible();

  if (vlans) {
    // The VLAN of the new cable.
    await designer.getByRole("button", { name: /^pc-20, lan, / }).focus();
    await designer.getByRole("textbox", { name: "VLAN" }).fill("20");
    await designer.getByRole("button", { name: "Apply" }).click();
    await expect(designer.getByText(/a single adapter is in VLAN/)).toBeHidden();
  }

  // Moved, and still there once the window is opened again.
  const before = await box(/^wan, /);
  await drag({ x: before.x + 50, y: before.y + 15 }, { x: before.x + 70, y: before.y + 105 });
  await expect.poll(async () => Math.abs((await box(/^wan, /)).y - before.y - 90)).toBeLessThan(2);

  // A network from the palette.
  await designer
    .getByRole("button", { name: "Host-only", exact: true })
    .dragTo(designer.locator("svg[aria-label='Network Lab Designer']"), {
      targetPosition: { x: 400, y: 360 },
    });
  await expect(designer.getByRole("heading", { name: /^kvmnet/ })).toBeVisible();
  await expect(designer.getByText("Step 2 of 5.")).toBeVisible();
  await page.getByRole("menuitem", { name: "File" }).click();
  await page.getByRole("menuitem", { name: /^Close Tab/ }).click();
  await expect(designer).toBeHidden();
  if (process.env.SHOT) await page.screenshot({ path: process.env.SHOT });
});

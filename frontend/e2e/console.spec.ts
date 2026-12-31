import { type Page, type WebSocketRoute, expect, test } from "@playwright/test";

// Lengths of the messages of a VNC client, by type.
const LENGTHS: Record<number, (data: Buffer) => number> = {
  0: () => 20,
  2: (data) => 4 + 4 * data.readUInt16BE(2),
  3: () => 10,
  5: () => 6,
  255: () => 12,
};

/** A VNC server that shows nothing and notes the keys it is given, as QEMU reads them. */
function keysReaching(ws: WebSocketRoute, keys: string[]) {
  let step = 0;
  let data = Buffer.alloc(0);
  const send = (...parts: (string | number[])[]) =>
    ws.send(Buffer.concat(parts.map((p) => Buffer.from(p as string))));
  send("RFB 003.008\n");
  ws.onMessage((message) => {
    data = Buffer.concat([data, Buffer.from(message as Buffer)]);
    while (data.length > 0) {
      const length = step < 3 ? ([12, 1, 1][step] ?? 0) : (LENGTHS[data[0] ?? 0]?.(data) ?? 0);
      if (length === 0 || data.length < length) return;
      const read = data.subarray(0, length);
      data = data.subarray(length);
      step += 1;
      if (step === 1) send([1, 1]);
      else if (step === 2) send([0, 0, 0, 0]);
      else if (step === 3) {
        const format = [32, 24, 0, 1, 0, 255, 0, 255, 0, 255, 16, 8, 0, 0, 0, 0];
        send([2, 128, 1, 224], format, [0, 0, 0, 2], "VM");
      } else if (read[0] === 2) {
        // Physical keys, as QEMU offers them (pseudo-encoding -258).
        send([0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 255, 255, 254, 254]);
      } else if (read[0] === 255 && read.readUInt32BE(8) === 0) {
        // The release of no key, which QEMU drops: it only has the picture come sooner.
        expect(read.readUInt16BE(2)).toBe(0);
      } else if (read[0] === 255) {
        keys.push(`${read.readUInt16BE(2) ? "+" : "-"}${read.readUInt32BE(8).toString(16)}`);
      }
    }
  });
}

async function openConsole(page: Page): Promise<string[]> {
  const keys: string[] = [];
  await page.route("**/api/vms/*/display", (route) =>
    route.fulfill({
      json: {
        live: ["vnc"],
        config: ["vnc"],
        clipboard: true,
        clipboard_config: true,
        active: true,
      },
    }),
  );
  await page.routeWebSocket(/\/console$/, (ws) => keysReaching(ws, keys));
  // noVNC wants to find these on the socket itself, or one step above.
  await page.addInitScript(() => {
    const Routed = window.WebSocket;
    const NEEDED: (keyof WebSocket)[] = [
      ...(["send", "close", "binaryType", "protocol", "readyState"] as const),
      ...(["onopen", "onmessage", "onerror", "onclose"] as const),
    ];
    window.WebSocket = new Proxy(Routed, {
      construct(target, args: [string, string[]]) {
        const socket = new target(...args);
        for (const name of NEEDED) expose(socket, name);
        return socket;
      },
    });
    function expose(socket: WebSocket, name: keyof WebSocket) {
      let owner: object | null = socket;
      while (owner && !Object.hasOwn(owner, name)) owner = Object.getPrototypeOf(owner) as object;
      const found = owner && Object.getOwnPropertyDescriptor(owner, name);
      if (found) Object.defineProperty(socket, name, { ...found, enumerable: true });
    }
  });
  await page.goto("/#token=e2e");
  await page.getByRole("menuitem", { name: "Tabs" }).waitFor();
  const labs = page.getByRole("treeitem", { name: "Labs" });
  const vm = page.getByRole("treeitem", { name: "test" });
  await labs.or(vm).first().waitFor(); // the library is loaded
  if ((await vm.count()) === 0) await labs.getByText("Labs").dblclick();
  await vm.click();
  await page.locator(".console-screen canvas").click();
  return keys;
}

test("the keys Windows and the interface use for themselves reach the guest", async ({ page }) => {
  const keys = await openConsole(page);
  await page.keyboard.press("F10");
  await page.keyboard.press("Shift+F10");
  await page.keyboard.press("Alt+F4");
  await page.keyboard.press("Meta");
  const [f10, shift, alt, f4, win] = ["44", "2a", "38", "3e", "db"];
  await expect(() =>
    expect(keys).toEqual([
      ...[`+${f10}`, `-${f10}`],
      ...[`+${shift}`, `+${f10}`, `-${f10}`, `-${shift}`],
      ...[`+${alt}`, `+${f4}`, `-${f4}`, `-${alt}`],
      ...[`+${win}`, `-${win}`],
    ]),
  ).toPass();
});

test("no key stays down in the guest once the console has let the keyboard go", async ({
  page,
}) => {
  const keys = await openConsole(page);
  // Ctrl+Alt alone gives the keyboard back: the second release comes after.
  await page.keyboard.down("Control");
  await page.keyboard.down("Alt");
  await page.keyboard.up("Control");
  await page.keyboard.up("Alt");
  await expect(() => expect([...keys].sort()).toEqual(["+1d", "+38", "-1d", "-38"])).toPass();

  // The focus goes to the page while a key is held.
  keys.length = 0;
  await page.locator(".console-screen canvas").click();
  await page.keyboard.down("Shift");
  await page.getByRole("searchbox").click();
  await expect(() => expect(keys).toEqual(["+2a", "-2a"])).toPass();
  await page.keyboard.up("Shift");
});

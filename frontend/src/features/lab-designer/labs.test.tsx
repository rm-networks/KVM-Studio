import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeAll, beforeEach, expect, it, vi } from "vitest";

import { api, ApiError, type LabMap, type LabPlan, type Network } from "../../api/client";
import { NotificationProvider } from "../../components/Notifications";
import i18n from "../../i18n";
import { arranged, BOX, boxAt, cables, fitting, heights, parseVlans, placed } from "./geometry";
import { LabDesigner } from "./LabDesigner";
import { LabImportDialog } from "./LabImportDialog";
import { LabLibraryDialog } from "./LabLibraryDialog";
import { readLab } from "./readLab";

const lan = {
  name: "lan",
  kind: "nat",
  forward_mode: "nat",
  bridge: "kvmnet5",
  managed: true,
  active: true,
  autostart: true,
  persistent: true,
  subnet: "10.1.0.0/24",
  host_ip: "10.1.0.1",
  dhcp: { start: "10.1.0.100", end: "10.1.0.200" },
  gateway: "host",
  gateway_ip: null,
  interface: null,
  vlans: true,
} as Network;
const nic = {
  mac: "52:54:00:00:00:01",
  network: "lan",
  model: "virtio",
  connected: true,
  vlans: [10],
  address: "10.1.0.100",
  reserved: "",
};
const vm = (name: string, nics: LabMap["vms"][number]["nics"]) => ({
  uuid: `u-${name}`,
  name,
  state: "shutoff" as const,
  folder: "Site",
  memory_mib: 1024,
  vcpus: 1,
  nics,
});
const MAP: LabMap = {
  networks: [lan, { ...lan, name: "dmz", vlans: false }],
  vms: [vm("web", [nic]), vm("alone", [])],
  reservations: { lan: [] },
  places: {},
};

beforeAll(() => i18n.changeLanguage("en"));
beforeEach(() => {
  vi.spyOn(api, "labMap").mockResolvedValue(MAP);
  vi.spyOn(api, "checkLab").mockResolvedValue([
    { status: "warn", code: "vlan_alone", about: "lan", detail: "10" },
  ]);
  vi.spyOn(api, "networks").mockResolvedValue([lan]);
  vi.spyOn(api, "easyRegions").mockResolvedValue(["en-US", "fr-FR"]);
});
afterEach(() => vi.restoreAllMocks());

const show = (node: React.ReactNode) => render(<NotificationProvider>{node}</NotificationProvider>);
const designer = () =>
  show(<LabDesigner folders={["Site"]} onNewVm={vi.fn()} onOpenVm={vi.fn()} active />);

it("puts every box somewhere, and never one on another", () => {
  const router = vm("router", [nic, { ...nic, mac: "52:54:00:00:00:02", network: "dmz" }]);
  const usual = arranged({ ...MAP, vms: [...MAP.vms, router] });
  expect(usual["v:u-router"]?.x).toBeLessThan(usual["n:lan"]?.x ?? 0);
  expect(usual["v:u-web"]?.x).toBeGreaterThan(usual["n:lan"]?.x ?? 0);
  // One was put right where the other would go.
  const at = usual["n:dmz"] ?? { x: 0, y: 0 };
  const found = Object.values(placed({ ...MAP, places: { "n:lan": at } }));
  for (const [i, a] of found.entries()) {
    for (const b of found.slice(i + 1)) {
      const apart = Math.abs(a.x - b.x) >= BOX.width || Math.abs(a.y - b.y) >= BOX.height;
      expect(apart).toBe(true);
    }
  }
  expect(boxAt({ a: { x: 0, y: 0 } }, {}, { x: 5, y: 5 })).toBe("a");
  expect(boxAt({ a: { x: 0, y: 0 } }, {}, { x: 5, y: 500 })).toBeNull();
});

it("gives each end of a cable a port of its own", () => {
  const cards = [1, 2, 3, 4, 5, 6].map((n) => ({ ...nic, mac: `52:54:00:00:00:0${n}` }));
  const map = { ...MAP, vms: [vm("router", cards), vm("web", [nic])] };
  const places = placed(map);
  const drawn = [...cables(map, places).values()];
  expect(drawn).toHaveLength(7);
  const ports = drawn.flatMap(({ from, to }) => [from, to]).map(({ x, y }) => `${x} ${y}`);
  expect(new Set(ports).size).toBe(14);
  // All on the edge of a box that is tall enough for them.
  const lan = places["n:lan"] ?? { x: 0, y: 0 };
  const tall = heights(map)["n:lan"] ?? 0;
  for (const { to } of drawn) {
    expect([lan.x, lan.x + BOX.width]).toContain(to.x);
    expect(to.y).toBeGreaterThan(lan.y);
    expect(to.y).toBeLessThan(lan.y + tall);
  }
});

it("says on one line which networks have no DHCP server", async () => {
  vi.spyOn(api, "checkLab").mockResolvedValue([
    { status: "info", code: "no_dhcp", about: "lan", detail: "" },
    { status: "info", code: "no_dhcp", about: "dmz", detail: "" },
  ]);
  designer();
  expect(await screen.findByText("No DHCP server: lan, dmz.")).toBeTruthy();
  expect(
    within(screen.getByRole("list", { name: /Lab check/ })).getAllByRole("listitem"),
  ).toHaveLength(1);
});

it("reads VLANs as people write them", () => {
  expect(parseVlans("20, 10;10")).toEqual([10, 20]);
  expect(parseVlans("")).toEqual([]);
  for (const bad of ["a", "0", "4095", "1.5", "-3"]) expect(parseVlans(bad)).toBeNull();
});

it("reduces a wide drawing to the window, down to three quarters", () => {
  expect(fitting(1000, null)).toBe(1);
  expect(fitting(1000, 1400)).toBe(1);
  expect(fitting(1000, 900)).toBe(0.9);
  expect(fitting(1000, 300)).toBe(0.75);
});

it("joins a machine to a network by pulling a cable", async () => {
  const add = vi.spyOn(api, "addNic").mockResolvedValue({} as never);
  designer();
  const port = within(await screen.findByRole("button", { name: /^alone,/ })).getByText(
    "Drag to connect",
  ).parentElement as Element;
  const places = placed(MAP);
  const to = places["n:dmz"] ?? { x: 0, y: 0 };
  const drawing = screen.getByRole("group", { name: "Network Lab Designer" });
  fireEvent.pointerDown(port, { button: 0, clientX: 1, clientY: 1 });
  fireEvent.pointerUp(drawing, { clientX: to.x + 5, clientY: to.y + 5 });
  await waitFor(() => expect(add).toHaveBeenCalledWith("u-alone", "dmz", "virtio"));
});

it("remembers where a box is moved, and does not take a click for a move", async () => {
  const keep = vi.spyOn(api, "setLabLayout").mockResolvedValue(undefined);
  designer();
  const box = await screen.findByRole("button", { name: /^web, (?!lan)/ });
  const drawing = screen.getByRole("group", { name: "Network Lab Designer" });
  const at = placed(MAP)["v:u-web"] ?? { x: 0, y: 0 };
  const grab = { button: 0, clientX: at.x + 10, clientY: at.y + 10 };
  fireEvent.pointerDown(box, grab);
  fireEvent.pointerUp(drawing, grab);
  expect(keep).not.toHaveBeenCalled();
  fireEvent.pointerDown(box, grab);
  fireEvent.pointerMove(drawing, { clientX: grab.clientX + 40, clientY: grab.clientY + 20 });
  fireEvent.pointerUp(drawing, { clientX: grab.clientX + 40, clientY: grab.clientY + 20 });
  expect(keep.mock.calls[0]?.[0]["v:u-web"]).toEqual({ x: at.x + 40, y: at.y + 20 });
});

it("changes the VLAN and the address of a card", async () => {
  const change = vi.spyOn(api, "changeNic").mockResolvedValue({ restart_required: false });
  const reserve = vi.spyOn(api, "setReservations").mockResolvedValue(undefined);
  designer();
  fireEvent.pointerDown(await screen.findByRole("button", { name: /^web, lan/ }));
  fireEvent.change(await screen.findByLabelText("VLAN"), { target: { value: "x" } });
  const apply = screen.getByRole<HTMLButtonElement>("button", { name: "Apply" });
  expect(apply.disabled).toBe(true);
  fireEvent.change(screen.getByLabelText("VLAN"), { target: { value: "20, 10" } });
  fireEvent.change(screen.getByLabelText("DHCP reservation"), {
    target: { value: "10.1.0.5" },
  });
  fireEvent.click(apply);
  await waitFor(() =>
    expect(reserve).toHaveBeenCalledWith("lan", [{ mac: nic.mac, ip: "10.1.0.5", name: "web" }]),
  );
  expect(change).toHaveBeenCalledWith("u-web", nic.mac, { vlans: [10, 20] });
});

it("asks before a card is removed, and says what does not hold together", async () => {
  const remove = vi.spyOn(api, "removeNic").mockResolvedValue(undefined);
  designer();
  expect(await screen.findByText(/a single adapter is in VLAN 10/)).toBeTruthy();
  fireEvent.pointerDown(await screen.findByRole("button", { name: /^web, lan/ }));
  fireEvent.click(await screen.findByRole("button", { name: "Remove Network Adapter" }));
  expect(remove).not.toHaveBeenCalled();
  fireEvent.click(
    (await screen.findAllByRole("button", { name: "Remove Network Adapter" })).at(-1) as Element,
  );
  await waitFor(() => expect(remove).toHaveBeenCalledWith("u-web", nic.mac));
});

const PLAN: LabPlan = {
  lab: {
    title: "Two sites",
    fr: { title: "Deux sites", summary: "", description: "" },
    networks: [{ name: "wan", kind: "nat", subnet: "10.9.0.0/24" }],
    vms: [
      { name: "web", profile: "linux", memory_mib: 1024, vcpus: 1, disk_gib: 10 },
      { name: "db", profile: "linux", memory_mib: 1024, vcpus: 1, disk_gib: 10 },
    ],
    scripts: [{ name: "Hello", language: "sh", body: "echo hello" }],
  } as LabPlan["lab"],
  networks: [{ name: "wan", action: "subnet", here: "wan", detail: "office" }],
  vms: [
    { name: "web", here: "web-2" },
    { name: "db", here: "db" },
  ],
};

vi.mock("../iso-picker/IsoPicker", () => ({
  IsoPicker: ({ onPick }: { onPick: (path: string) => void }) => (
    <button type="button" onClick={() => onPick("/iso/debian.iso")}>
      pick
    </button>
  ),
}));

it("imports a lab once its networks have a place and its account is known", async () => {
  vi.spyOn(api, "easyMedia").mockResolvedValue({
    system: "debian",
    name: "Debian",
    editions: [],
    guest_tools: true,
  });
  const start = vi.spyOn(api, "importLab").mockResolvedValue({ id: "t" } as never);
  const started = vi.fn();
  show(<LabImportDialog plan={PLAN} onStarted={started} onClose={vi.fn()} />);
  const go = screen.getByRole<HTMLButtonElement>("button", { name: "Import" });
  expect(screen.getByText(/Addresses already used by office/)).toBeTruthy();
  expect(go.disabled).toBe(true);
  await screen.findByRole("option", { name: /lan/ });
  fireEvent.change(screen.getByLabelText("Network instead of wan"), { target: { value: "lan" } });
  expect(go.disabled).toBe(false);

  // What a script does is read before it is there.
  fireEvent.click(screen.getByRole("button", { name: "Hello" }));
  expect(screen.getByText("echo hello")).toBeTruthy();

  // One image for all the machines of the same system.
  fireEvent.click(screen.getAllByRole("button", { name: "Choose…" })[0] as Element);
  fireEvent.click(screen.getByText("pick"));
  await screen.findByText(/Starts at once, on web, db/);
  expect(go.disabled).toBe(true);
  fireEvent.change(screen.getByLabelText("Account to create"), { target: { value: "lab" } });
  fireEvent.change(screen.getByLabelText("Password"), { target: { value: "secret" } });
  fireEvent.click(go);
  await waitFor(() => expect(started).toHaveBeenCalledWith("Two sites"));
  expect(start.mock.calls[0]?.[0]).toMatchObject({
    folder: "Two sites",
    networks: { wan: "lan" },
    images: { web: "/iso/debian.iso", db: "/iso/debian.iso" },
    unattended: ["web", "db"],
    scripts: true,
  });
});

it("lists the labs of the community, or says why it cannot", async () => {
  const list = vi.spyOn(api, "labCatalogue").mockResolvedValue({
    labs: [
      {
        id: "two-sites",
        title: "Two sites",
        summary: "",
        author: "",
        vms: 2,
        memory_mib: 2048,
        disk_gib: 20,
      },
    ],
  });
  vi.spyOn(api, "sharedLab").mockResolvedValue(PLAN);
  const first = show(<LabLibraryDialog onClose={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: "Import Two sites" }));
  expect(await screen.findByText("web-2")).toBeTruthy();
  first.unmount();
  list.mockRejectedValue(new ApiError(502, "lab.library_silent", "no answer"));
  show(<LabLibraryDialog onClose={vi.fn()} />);
  expect(await screen.findByText(/library cannot be read now/)).toBeTruthy();
});

it("refuses a file that is no lab without asking the server", async () => {
  const plan = vi.spyOn(api, "planLab");
  for (const text of ["{", "[]", "3"]) {
    await expect(readLab(new File([text], "lab.json"))).rejects.toMatchObject({
      code: "lab.bad_file",
    });
  }
  expect(plan).not.toHaveBeenCalled();
});

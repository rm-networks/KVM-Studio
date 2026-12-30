import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeAll, beforeEach, expect, it, vi } from "vitest";

import {
  ApiError,
  api,
  isPluginId,
  pluginOf,
  type PluginInfo,
  type PveServer,
} from "../../api/client";
import { NotificationProvider } from "../../components/Notifications";
import i18n from "../../i18n";
import { ConnectDialog } from "../pve/ConnectDialog";
import type { PveActions, RemoteVm } from "../pve/pveContext";
import { remoteAllows, remoteMenu, serverMenu } from "../pve/pveMenu";
import { PluginsDialog } from "./PluginsDialog";
import {
  openPluginWindow,
  pluginOffers,
  serverDoes,
  serverWindows,
  setPlugins,
  vmWindows,
} from "./pluginStore";
import { PluginWindow } from "./PluginWindow";

beforeAll(() => i18n.changeLanguage("en"));
beforeEach(() => vi.spyOn(api, "keyring").mockResolvedValue({ available: false } as never));
afterEach(() => {
  vi.restoreAllMocks();
  setPlugins([]);
  act(() => openPluginWindow(null));
});

const HOSTS: PluginInfo = {
  id: "libvirt_ssh",
  name: "KVM over SSH",
  version: "1.0",
  description: "",
  author: "rm-networks",
  status: "on",
  error: "",
  digest: "d".repeat(64),
  server_type: {
    name: "KVM host over SSH",
    port: 22,
    username: "root",
    actions: ["start", "shutdown"],
    password: false,
  },
  vm_actions: [],
  server_actions: [],
  windows: [],
};
const SERVER: PveServer = {
  id: "plug-libvirt_ssh-0a1b2c",
  host: "kvm2",
  port: 22,
  username: "root",
  name: "",
  connected: true,
  saved: false,
  manager: "",
  hosts: [],
  through: "",
};

it("asks before a plugin runs, with the files that were shown", async () => {
  const off = { ...HOSTS, status: "off" as const };
  vi.spyOn(api, "plugins").mockResolvedValue({ folder: "/home/a/plugins", plugins: [off] });
  const allow = vi.spyOn(api, "allowPlugin").mockResolvedValue(HOSTS);
  render(
    <NotificationProvider>
      <PluginsDialog onClose={vi.fn()} />
    </NotificationProvider>,
  );
  fireEvent.click(await screen.findByRole("checkbox", { name: "Turn on KVM over SSH" }));
  expect(allow).not.toHaveBeenCalled();
  expect(screen.getByText(/runs with all your rights/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Turn On" }));
  await waitFor(() => expect(allow).toHaveBeenCalledWith("libvirt_ssh", HOSTS.digest));
});

it("connects to the kind of server a plugin brings, without a password if it has no use", async () => {
  setPlugins([HOSTS]);
  const connect = vi.spyOn(api, "pluginConnect").mockResolvedValue(SERVER);
  const done = vi.fn();
  render(
    <NotificationProvider>
      <ConnectDialog onConnected={done} onPeer={vi.fn()} onClose={vi.fn()} />
    </NotificationProvider>,
  );
  fireEvent.click(await screen.findByLabelText("KVM host over SSH"));
  expect(screen.queryByLabelText("Password")).toBeNull();
  fireEvent.change(screen.getByLabelText("Server"), { target: { value: "kvm2" } });
  fireEvent.click(screen.getByRole("button", { name: "Connect" }));
  await waitFor(() => expect(done).toHaveBeenCalled());
  expect(connect.mock.calls[0]?.[0]).toMatchObject({
    plugin: "libvirt_ssh",
    host: "kvm2",
    port: 22,
    username: "root",
    password: "",
  });
});

it("only offers what the plugin can do", () => {
  setPlugins([HOSTS]);
  expect([isPluginId(SERVER.id), pluginOf(SERVER.id)]).toEqual([true, "libvirt_ssh"]);
  expect([serverDoes(SERVER.id, "reset"), serverDoes("esxi-1", "reset")]).toEqual([false, true]);
  const vm = { vmid: 7, name: "web", state: "running", template: false } as RemoteVm["vm"];
  const remote = { server: SERVER, vm };
  expect(remoteAllows(remote, "shutdown")).toBe(true);
  expect(remoteAllows(remote, "poweroff")).toBe(false);
  const pve = { servers: [SERVER], away: new Map() } as unknown as PveActions;
  const labels = (entries: ReturnType<typeof remoteMenu>) =>
    entries.flatMap((e) => ("label" in e ? [e.label] : []));
  const t = ((key: string) => key) as never;
  expect(labels(remoteMenu(remote, pve, t))).toEqual(["menu.openTab", "menu.power"]);
  expect(labels(serverMenu(SERVER, pve, t))).not.toContain("menu.newVm");
});

it("offers the actions of a plugin where it says", () => {
  const action = {
    name: "Wake Up",
    on: "server" as const,
    kinds: ["proxmox"],
    servers: ["lab"],
    states: ["disconnected"],
    confirm: "Sure?",
    button: false,
  };
  const everywhere = { kinds: [], servers: [], states: [], confirm: "" };
  setPlugins([
    {
      ...HOSTS,
      server_actions: [
        action,
        { ...action, ...everywhere, name: "Greet" },
        { ...action, ...everywhere, name: "Look", on: "vm", states: ["running"] },
      ],
    },
  ]);
  const names = (server: typeof SERVER, silent = false, vm: { state: string } | null = null) =>
    pluginOffers(server, silent, vm).map((o) => o.name);
  const pve = { ...SERVER, id: "a1", name: "lab" };
  expect(names({ ...pve, connected: false } as never)).toEqual(["Wake Up", "Greet"]);
  expect(names(pve)).toEqual(["Greet"]);
  expect(names({ ...pve, name: "", connected: false } as never)).toEqual(["Greet"]);
  expect(names({ ...pve, id: "esxi-1", connected: false } as never)).toEqual(["Greet"]);
  expect(names(pve, false, { state: "running" })).toEqual(["Look"]);
  expect(names(pve, false, { state: "shutoff" })).toEqual([]);
  // Its place in the plugin, not in what is shown.
  expect(pluginOffers(pve, false, null)[0]?.number).toBe(1);
});

const WINDOW: PluginInfo["windows"][number] = {
  name: "Notes",
  on: "app",
  menu: "",
  button: false,
  width: 400,
  height: 300,
  kinds: [],
  servers: [],
  states: [],
};

it("offers the windows of a plugin where it says", () => {
  const windows = [
    WINDOW,
    { ...WINDOW, name: "Of a VM", on: "vm" as const, states: ["running"] },
    { ...WINDOW, name: "Of a server", on: "server" as const, kinds: ["proxmox"] },
  ];
  setPlugins([{ ...HOSTS, windows }]);
  expect(vmWindows("running").map((w) => [w.name, w.number])).toEqual([["Of a VM", 1]]);
  expect(vmWindows("shutoff")).toEqual([]);
  expect(serverWindows(SERVER, false, null)).toEqual([]);
  const node = { ...SERVER, id: "0a1b2c3d" };
  expect(serverWindows(node, false, null).map((w) => w.name)).toEqual(["Of a server"]);
  expect(serverWindows(node, false, { state: "running" })).toEqual([]);
  setPlugins([{ ...HOSTS, status: "off", windows }]);
  expect(vmWindows("running")).toEqual([]);
});

it("answers the page of its window, and nobody else", async () => {
  vi.spyOn(api, "openPluginWindow").mockResolvedValue({ path: "/plugin-pages/k/notes.html" });
  const ask = vi.spyOn(api, "askPlugin").mockResolvedValue({ answer: ["kept"] });
  render(<PluginWindow />);
  const place = { uuid: "u-1" };
  act(() =>
    openPluginWindow({ plugin: "notes", number: 0, name: "Notes", width: 400, height: 300, place }),
  );
  const frame = await screen.findByTitle<HTMLIFrameElement>("Notes");
  expect(frame.getAttribute("sandbox")).not.toContain("allow-same-origin");
  const page = frame.contentWindow as Window;
  const heard = vi.spyOn(page, "postMessage").mockImplementation(() => undefined);
  const say = (source: Window, message: object) =>
    act(() => {
      const data = { kvmstudio: true, ...message };
      window.dispatchEvent(new MessageEvent("message", { source, data }));
    });

  say(window, { kind: "ask", id: 1, data: "from elsewhere" });
  expect(ask).not.toHaveBeenCalled();
  say(page, { kind: "ask", id: 2, data: { do: "list" } });
  await waitFor(() =>
    expect(heard).toHaveBeenCalledWith(
      { kvmstudio: true, kind: "answer", id: 2, answer: ["kept"] },
      "*",
    ),
  );
  expect(ask).toHaveBeenCalledWith("notes", 0, place, { do: "list" });
  ask.mockRejectedValue(new ApiError(502, "plugin.failed", "no disk"));
  say(page, { kind: "ask", id: 3, data: null });
  await waitFor(() =>
    expect(heard).toHaveBeenCalledWith(
      { kvmstudio: true, kind: "answer", id: 3, error: "no disk" },
      "*",
    ),
  );
  say(page, { kind: "title", title: "Notes about web" });
  expect(screen.getByRole("dialog", { name: "Notes about web" })).toBeTruthy();
  say(page, { kind: "close" });
  expect(screen.queryByRole("dialog")).toBeNull();
});

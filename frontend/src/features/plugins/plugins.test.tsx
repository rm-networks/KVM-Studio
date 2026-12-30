import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeAll, beforeEach, expect, it, vi } from "vitest";

import { api, isPluginId, pluginOf, type PluginInfo, type PveServer } from "../../api/client";
import { NotificationProvider } from "../../components/Notifications";
import i18n from "../../i18n";
import { ConnectDialog } from "../pve/ConnectDialog";
import type { PveActions, RemoteVm } from "../pve/pveContext";
import { remoteAllows, remoteMenu, serverMenu } from "../pve/pveMenu";
import { PluginsDialog } from "./PluginsDialog";
import { pluginOffers, serverDoes, setPlugins } from "./pluginStore";

beforeAll(() => i18n.changeLanguage("en"));
beforeEach(() => vi.spyOn(api, "keyring").mockResolvedValue({ available: false } as never));
afterEach(() => {
  vi.restoreAllMocks();
  setPlugins([]);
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

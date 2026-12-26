import { render, screen } from "@testing-library/react";
import { beforeAll, expect, it } from "vitest";

import type { AppInfo, PeerInfo, PveServer, PveVm, VmSummary } from "../api/client";
import { NotificationProvider } from "../components/Notifications";
import { TaskTrackerProvider } from "../components/TaskTracker";
import type { PeersActions } from "../features/peers/peersContext";
import type { PveActions } from "../features/pve/pveContext";
import i18n from "../i18n";
import { connectionOf } from "./connection";
import { StatusBar } from "./StatusBar";

const server = { id: "ab12", host: "192.0.2.10", port: 8006, username: "root@pam", name: "pve1" };
const pve = {
  servers: [
    { ...server, connected: true, saved: true },
    { ...server, id: "esxi-1", host: "192.0.2.11", name: "", username: "root", connected: true },
    { ...server, id: "cd34", name: "old", connected: false },
  ] as PveServer[],
  vms: new Map([
    [
      "ab12",
      [
        { vmid: 100, state: "running", template: false },
        { vmid: 101, state: "shutoff", template: false },
        { vmid: 900, state: "shutoff", template: true },
      ] as PveVm[],
    ],
  ]),
  away: new Map([["esxi-1", null]]),
} as unknown as PveActions;
const peers = {
  peers: [
    { id: "0a1b2c3d", host: "192.0.2.20", port: 8080, user: "anna", name: "", connected: true },
  ] as PeerInfo[],
  vms: new Map(),
  away: new Map(),
} as unknown as PeersActions;
const info = {
  libvirt: {
    uri: "qemu:///system",
    libvirt_version: "12.0.0",
    driver: "QEMU",
    hypervisor_version: "11.0",
  },
} as AppInfo;

beforeAll(() => i18n.changeLanguage("en"));

const show = (tab: string) =>
  render(
    <NotificationProvider>
      <TaskTrackerProvider>
        <StatusBar
          info={info}
          vms={[{ state: "running" }] as VmSummary[]}
          libvirtLost={false}
          connection={connectionOf(tab, pve, peers)}
          vmConsole={null}
        />
      </TaskTrackerProvider>
    </NotificationProvider>,
  );

it("is about this computer on its own tabs", () => {
  show("home");
  expect(screen.getByText("Connected to qemu:///system")).toBeTruthy();
  expect(screen.getByText("1 virtual machine, 1 running")).toBeTruthy();
});

it.each(["pve:ab12", "pve:ab12:100"])("is about the server on %s", (tab) => {
  show(tab);
  expect(screen.getByText("Connected to pve1")).toBeTruthy();
  expect(screen.getByText("Proxmox VE, root@pam, 192.0.2.10")).toBeTruthy();
  expect(screen.getByText("2 virtual machines, 1 running")).toBeTruthy();
  expect(screen.queryByText(/qemu:/)).toBeNull();
});

it("says when a server does not answer or is not connected", () => {
  show("pve:esxi-1");
  expect(screen.getByText("192.0.2.11 does not answer, retrying…")).toBeTruthy();
  expect(screen.queryByText(/virtual machine/)).toBeNull();
  show("pve:cd34:7");
  expect(screen.getByText("Not connected to old")).toBeTruthy();
});

it("is about the other KVM Studio on the tab of one of its machines", () => {
  show("kvm:0a1b2c3d:11111111-2222-3333-4444-555555555555");
  expect(screen.getByText("KVM Studio, anna")).toBeTruthy();
});

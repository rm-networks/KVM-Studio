import { fireEvent, render, screen } from "@testing-library/react";
import { beforeAll, expect, it, vi } from "vitest";

import type { AppInfo, TaskInfo, PeerInfo, PveServer, PveVm, VmSummary } from "../api/client";
import { type TaskTracker, TaskTrackerContext } from "../components/taskContext";
import { NotificationProvider } from "../components/Notifications";
import { TaskTrackerProvider } from "../components/TaskTracker";
import { TasksDialog } from "../features/activity/TasksDialog";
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

const task = (id: string, progress: number) => ({
  info: { id, state: "running", progress, phase: "" } as unknown as TaskInfo,
  label: `Copy of ${id}`,
  doneTitle: "",
  cancelling: false,
});
const withTasks = (tracker: Partial<TaskTracker>, children: React.ReactNode) =>
  render(
    <TaskTrackerContext.Provider
      value={{ tasks: [], overall: null, track: () => {}, cancel: () => {}, ...tracker }}
    >
      {children}
    </TaskTrackerContext.Provider>,
  );

it("sums up several operations, and opens their list", () => {
  const onTasks = vi.fn();
  withTasks(
    { tasks: [task("web", 0.2), task("db", 0.6)], overall: 0.4 },
    <StatusBar info={info} vms={[]} libvirtLost={false} vmConsole={null} onTasks={onTasks} />,
  );
  expect(screen.queryByText(/Copy of/)).toBeNull();
  fireEvent.click(screen.getByText("2 operations in progress: 40 %"));
  expect(onTasks).toHaveBeenCalled();
});

it("stops one operation, or all of them", () => {
  const cancel = vi.fn();
  withTasks(
    { tasks: [task("web", 0.2), task("db", 0.6)], overall: 0.4, cancel },
    <TasksDialog onClose={() => {}} />,
  );
  expect(screen.getByRole("progressbar", { name: "Copy of db" }).ariaValueNow).toBe("60");
  fireEvent.click(screen.getAllByRole("button", { name: "Cancel" })[1] as HTMLElement);
  expect(cancel.mock.calls).toEqual([["db"]]);
  fireEvent.click(screen.getByRole("button", { name: "Stop All" }));
  expect(cancel.mock.calls.slice(1)).toEqual([["web"], ["db"]]);
});

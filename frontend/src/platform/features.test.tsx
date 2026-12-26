import { render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { NotificationProvider } from "../components/Notifications";
import { NetworkEditor } from "../features/network-editor/NetworkEditor";
import { TakeSnapshotDialog } from "../features/snapshots/TakeSnapshotDialog";
import i18n from "../i18n";
import { makeVm } from "../test/fixtures";
import { type Features, features, setFeatures } from "./features";

const linux = features();
const windows: Features = {
  engine: "qemu",
  usb: false,
  pci: false,
  shared_folders: false,
  suspend: false,
  snapshots_with_memory: false,
  network_addressing: false,
  bridged_network: false,
  routed_network: false,
  vlans: false,
  easy_install: false,
  dhcp_reservations: false,
  live_backup: false,
  remote_disk_copy: false,
};

describe("on Windows", () => {
  beforeEach(() => setFeatures(windows));
  afterEach(() => {
    setFeatures(linux);
    vi.unstubAllGlobals();
  });

  it("speaks of the hypervisor of Windows, not of libvirt", () => {
    expect(i18n.t("firstRun.step.group")).toBe("Hyperviseur de Windows");
    expect(i18n.t("close.why")).not.toContain("libvirt");
    expect(i18n.t("firstRun.check.kvm.fail")).toBe("KVM n'est pas disponible"); // the others stay
  });

  it("asks to power the VM off, without offering its memory", async () => {
    const body = { running: true, raw_disks: [], raw_nvram: false, tpm: false };
    vi.stubGlobal("fetch", () => Promise.resolve(Response.json(body)));
    render(
      <TakeSnapshotDialog
        vm={makeVm({ name: "FW", state: "running" })}
        existing={[]}
        onTake={vi.fn()}
        onClose={vi.fn()}
      />,
    );
    expect(await screen.findByText(/éteignez-la pour prendre un instantané/)).toBeTruthy();
    expect(screen.queryByRole("checkbox")).toBeNull();
    const take = screen.getByRole("button", { name: "Prendre l'instantané" });
    expect(take).toHaveProperty("disabled", true);
  });

  it("shows the address of the host on a network, and a NAT keeps its DHCP", async () => {
    const network = {
      name: "kvmnet8",
      kind: "nat",
      forward_mode: "nat",
      number: 8,
      bridge: "kvmnet8",
      subnet: "192.168.80.0/24",
      host_ip: "192.168.80.1",
      dhcp: { start: "192.168.80.2", end: "192.168.80.17" },
      gateway: "host",
      gateway_ip: null,
      active: true,
      autostart: true,
      persistent: true,
      managed: true,
      used_by: [],
    };
    vi.stubGlobal("fetch", () => Promise.resolve(Response.json([network])));
    render(
      <NotificationProvider>
        <NetworkEditor onClose={() => undefined} />
      </NotificationProvider>,
    );
    expect(await screen.findByLabelText(/DHCP/)).toHaveProperty("disabled", true);
    expect(screen.getByText("Adresse de l'hôte")).toBeTruthy();
    expect(screen.queryByLabelText(/carte virtuelle de l'hôte/)).toBeNull();
  });
});

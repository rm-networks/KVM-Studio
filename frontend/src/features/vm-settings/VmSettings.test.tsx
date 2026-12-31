import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Passthrough, PciGroup } from "../../api/client";
import { NotificationProvider } from "../../components/Notifications";
import i18n from "../../i18n";
import { makeVm } from "../../test/fixtures";
import { VmSettings } from "./VmSettings";

const hardware = {
  memory_mib: 2048,
  vcpus: 2,
  threads: 1,
  active: true,
  disks: [{ target: "vda", bus: "virtio", path: "/data/FW/FW.qcow2", format: "qcow2" }],
  cdroms: [{ target: "sda", bus: "sata", path: null, format: "raw" }],
  nics: [
    {
      mac: "52:54:00:aa:bb:cc",
      network: "kvmnet8",
      model: "virtio",
      target: "ks-abc123-0",
      connected: true,
    },
  ],
};
const host = {
  cpus: 8,
  cores: 4,
  memory_mib: 32768,
  disk_buses: ["virtio"],
  nic_models: ["virtio", "e1000e"],
  uefi: true,
  secure_boot: true,
  tpm: true,
};
const options = {
  name: "FW-OPN",
  profile: "firewall",
  active: false,
  installed: true,
  autostart: false,
  on_reboot: "restart",
  on_crash: "destroy",
  firmware: "uefi",
  secure_boot: false,
  tpm: true,
  boot_menu: true,
  boot: [
    { kind: "disk", id: "vda", detail: "FW.qcow2", enabled: true },
    { kind: "cdrom", id: "sda", detail: "", enabled: true },
    { kind: "nic", id: "52:54:00:aa:bb:cc", detail: "kvmnet8", enabled: false },
  ],
  clipboard: true,
  video_models: ["virtio", "bochs", "qxl", "none"],
  serial: false,
  nested: null as boolean | null,
  video: "bochs",
  reset_nvram_pending: false,
  notes: "",
};
const networks = [
  { name: "kvmnet8", kind: "nat" },
  { name: "LAN-1", kind: "host_only" },
];

function mockApi(given: Passthrough = { pci: [], folders: [] }, groups: PciGroup[] = []) {
  const calls: { method: string; path: string; body: unknown }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((path: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      if (method !== "GET") {
        calls.push({ method, path, body: init?.body ? JSON.parse(init.body as string) : null });
        return Promise.resolve(
          new Response(JSON.stringify({ restart_required: method === "PUT" })),
        );
      }
      const body = path.endsWith("/hardware")
        ? hardware
        : path.endsWith("/options")
          ? options
          : path.endsWith("/passthrough")
            ? given
            : path === "/api/pci"
              ? groups
              : path === "/api/host"
                ? host
                : networks;
      return Promise.resolve(new Response(JSON.stringify(body)));
    }),
  );
  return calls;
}

afterEach(() => vi.unstubAllGlobals());

describe("VmSettings", () => {
  it("changes memory and moves a card to another network", async () => {
    const calls = mockApi();
    render(
      <NotificationProvider>
        <VmSettings
          vm={makeVm({ uuid: "u1", name: "FW-OPN", state: "running" })}
          onClose={() => undefined}
        />
      </NotificationProvider>,
    );
    fireEvent.change(await screen.findByDisplayValue("2048"), { target: { value: "4096" } });
    fireEvent.click(screen.getByText("CPU"));
    expect(screen.getByText("L'hôte a 4 cœurs et 8 threads.")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Threads par cœur"), { target: { value: "2" } });
    expect(screen.getByText("2 cœurs, 4 threads")).toBeTruthy();
    fireEvent.click(screen.getByText("Carte réseau 1"));
    fireEvent.change(screen.getByDisplayValue("kvmnet8 (NAT)"), { target: { value: "LAN-1" } });
    fireEvent.click(screen.getByLabelText("Connectée"));
    fireEvent.click(screen.getByRole("button", { name: "Appliquer" }));

    await waitFor(() => expect(calls).toHaveLength(2));
    expect(calls[0]).toEqual({
      method: "PUT",
      path: "/api/vms/u1/hardware/cpu-memory",
      body: { memory_mib: 4096, vcpus: 4, threads: 2 },
    });
    expect(calls[1]).toEqual({
      method: "PATCH",
      path: "/api/vms/u1/nics/52%3A54%3A00%3Aaa%3Abb%3Acc",
      body: { network: "LAN-1", connected: false },
    });
    expect(await screen.findByText(/prochain démarrage de la machine virtuelle/)).toBeTruthy();
  });

  it("keeps the changes in progress when the preferences are saved elsewhere", async () => {
    mockApi();
    render(
      <NotificationProvider>
        <VmSettings vm={makeVm({ uuid: "u1", name: "FW-OPN" })} onClose={() => undefined} />
      </NotificationProvider>,
    );
    fireEvent.change(await screen.findByDisplayValue("2048"), { target: { value: "4096" } });
    // Saving the preferences applies the language again, which renews the texts.
    try {
      await act(() => i18n.changeLanguage("en"));
      await act(() => i18n.changeLanguage("fr"));
      expect(screen.getByDisplayValue("4096")).toBeTruthy();
      const loads = vi
        .mocked(fetch)
        .mock.calls.filter(([path]) => String(path).endsWith("/hardware"));
      expect(loads).toHaveLength(1);
    } finally {
      await i18n.changeLanguage("fr");
    }
  });

  it("saves the notes into the VM description", async () => {
    const calls = mockApi();
    render(
      <NotificationProvider>
        <VmSettings vm={makeVm({ uuid: "u1", name: "FW-OPN" })} onClose={() => undefined} />
      </NotificationProvider>,
    );
    fireEvent.click(await screen.findByRole("tab", { name: "Options" }));
    fireEvent.change(screen.getByLabelText("Notes"), { target: { value: "WAN on LAN-1" } });
    fireEvent.click(screen.getByRole("button", { name: "Appliquer" }));
    await waitFor(() =>
      expect(calls).toEqual([
        { method: "PUT", path: "/api/vms/u1/notes", body: { notes: "WAN on LAN-1" } },
      ]),
    );
  });

  it("adds a serial port and picks one of the graphics cards of this computer", async () => {
    const calls = mockApi();
    render(
      <NotificationProvider>
        <VmSettings vm={makeVm({ uuid: "u1", name: "FW-OPN" })} onClose={() => undefined} />
      </NotificationProvider>,
    );
    fireEvent.click(await screen.findByRole("tab", { name: "Options" }));
    const card = await screen.findByLabelText("Carte graphique");
    expect([...card.querySelectorAll("option")].map((o) => o.value)).toEqual([
      "virtio",
      "bochs",
      "qxl",
      "none",
    ]);
    fireEvent.change(card, { target: { value: "none" } });
    expect(screen.getByText(/console reste noire/)).toBeTruthy();
    fireEvent.click(screen.getByLabelText("Port série"));
    fireEvent.click(screen.getByRole("button", { name: "OK" }));
    await waitFor(() =>
      expect(calls.find((c) => c.path.endsWith("/options"))?.body).toMatchObject({
        video: "none",
        serial: true,
      }),
    );
  });

  it("offers virtualization in the guest only where it is a setting", async () => {
    const calls = mockApi();
    const settings = () => (
      <NotificationProvider>
        <VmSettings vm={makeVm({ uuid: "u1", name: "FW-OPN" })} onClose={() => undefined} />
      </NotificationProvider>
    );
    const name = "Machines virtuelles dans celle-ci (VT-x, AMD-V)";
    const linux = render(settings());
    fireEvent.click(await screen.findByRole("tab", { name: "Options" }));
    expect(screen.queryByRole("checkbox", { name })).toBeNull();
    linux.unmount();
    const before = options.nested;
    options.nested = false;
    render(settings());
    fireEvent.click(await screen.findByRole("tab", { name: "Options" }));
    fireEvent.click(screen.getByRole("checkbox", { name }));
    fireEvent.click(screen.getByRole("button", { name: "Appliquer" }));
    await waitFor(() =>
      expect(calls).toEqual([
        { method: "PUT", path: "/api/vms/u1/options", body: { nested: true, confirmed: false } },
      ]),
    );
    options.nested = before;
  });

  it("generates a new MAC address only when the VM is off", async () => {
    const calls = mockApi();
    const { unmount } = render(
      <NotificationProvider>
        <VmSettings vm={makeVm({ uuid: "u1", name: "FW-OPN" })} onClose={() => undefined} />
      </NotificationProvider>,
    );
    fireEvent.click(await screen.findByText("Carte réseau 1"));
    expect(screen.getByRole("button", { name: "Générer" }).hasAttribute("disabled")).toBe(true);
    unmount();
    hardware.active = false;
    render(
      <NotificationProvider>
        <VmSettings vm={makeVm({ uuid: "u1", name: "FW-OPN" })} onClose={() => undefined} />
      </NotificationProvider>,
    );
    fireEvent.click(await screen.findByText("Carte réseau 1"));
    fireEvent.click(screen.getByRole("button", { name: "Générer" }));
    hardware.active = true;
    await waitFor(() =>
      expect(calls[0]).toEqual({
        method: "POST",
        path: "/api/vms/u1/nics/52%3A54%3A00%3Aaa%3Abb%3Acc/new-mac",
        body: null,
      }),
    );
  });

  it("adds a new virtio disk, and removes one keeping its file", async () => {
    const calls = mockApi();
    render(
      <NotificationProvider>
        <VmSettings vm={makeVm({ uuid: "u1", name: "FW-OPN" })} onClose={() => undefined} />
      </NotificationProvider>,
    );
    fireEvent.pointerDown(await screen.findByRole("button", { name: "Ajouter…" }), {
      button: 0,
      ctrlKey: false,
    });
    fireEvent.click(await screen.findByRole("menuitem", { name: "Disque dur" }));
    const dialog = await screen.findByRole("dialog", { name: "Ajouter un disque dur" });
    fireEvent.change(within(dialog).getByRole("spinbutton"), { target: { value: "30" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Ajouter" }));
    await waitFor(() =>
      expect(calls[0]).toEqual({
        method: "POST",
        path: "/api/vms/u1/disks",
        body: { bus: "virtio", size_gib: 30, existing: null, format: "qcow2" },
      }),
    );

    fireEvent.click(await screen.findByText("Disque VIRTIO (vda)"));
    fireEvent.click(screen.getByRole("button", { name: "Retirer" }));
    const confirm = await screen.findByRole("dialog", { name: "Retirer" });
    fireEvent.click(within(confirm).getByRole("button", { name: "Retirer" }));
    await waitFor(() =>
      expect(calls[1]).toEqual({
        method: "DELETE",
        path: "/api/vms/u1/disks/vda?delete_file=false",
        body: null,
      }),
    );
  });

  it("asks before removing a card", async () => {
    const calls = mockApi();
    render(
      <NotificationProvider>
        <VmSettings vm={makeVm({ uuid: "u1", name: "FW-OPN" })} onClose={() => undefined} />
      </NotificationProvider>,
    );
    fireEvent.click(await screen.findByText("Carte réseau 1"));
    fireEvent.click(screen.getByRole("button", { name: "Retirer" }));
    expect(screen.getByText("Retirer cette carte réseau de la machine virtuelle ?")).toBeTruthy();
    fireEvent.click(screen.getAllByRole("button", { name: "Retirer" }).at(-1) as HTMLElement);
    await waitFor(() => expect(calls[0]?.method).toBe("DELETE"));
  });

  it("changes the boot order and asks before removing the TPM of an installed VM", async () => {
    const calls = mockApi();
    const onClose = vi.fn();
    render(
      <NotificationProvider>
        <VmSettings vm={makeVm({ uuid: "u1", name: "FW-OPN" })} onClose={onClose} />
      </NotificationProvider>,
    );
    fireEvent.click(await screen.findByRole("tab", { name: "Options" }));
    fireEvent.click(screen.getByText("Firmware et démarrage"));
    fireEvent.click(screen.getByLabelText("Carte réseau (52:54:00:aa:bb:cc)"));
    fireEvent.click(
      screen.getByRole("button", { name: "Monter Carte réseau (52:54:00:aa:bb:cc)" }),
    );
    fireEvent.click(screen.getByLabelText("CD/DVD (sda)"));
    fireEvent.click(screen.getByLabelText("TPM 2.0 (émulé)"));
    expect(screen.getByText(/peut l'empêcher de démarrer/)).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "OK" }));
    expect(await screen.findByText("Modifier le firmware ou le TPM ?")).toBeTruthy();
    expect(calls).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Appliquer quand même" }));
    await waitFor(() => expect(calls).toHaveLength(1));
    expect(calls[0]).toEqual({
      method: "PUT",
      path: "/api/vms/u1/options",
      body: {
        tpm: false,
        boot: [
          { kind: "disk", id: "vda", enabled: true },
          { kind: "nic", id: "52:54:00:aa:bb:cc", enabled: true },
          { kind: "cdrom", id: "sda", enabled: false },
        ],
        confirmed: true,
      },
    });
    await waitFor(() => expect(onClose).toHaveBeenCalled());
  });

  it("needs at least one boot device", async () => {
    mockApi();
    render(
      <NotificationProvider>
        <VmSettings vm={makeVm({ uuid: "u1", name: "FW-OPN" })} onClose={() => undefined} />
      </NotificationProvider>,
    );
    fireEvent.click(await screen.findByRole("tab", { name: "Options" }));
    fireEvent.click(screen.getByText("Firmware et démarrage"));
    fireEvent.click(screen.getByLabelText("Disque dur (vda)"));
    fireEvent.click(screen.getByLabelText("CD/DVD (sda)"));
    expect(screen.getByText("Cochez au moins un périphérique de démarrage.")).toBeTruthy();
    expect((screen.getByRole("button", { name: "OK" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("shares a folder and takes it back once confirmed", async () => {
    const folder = { name: "docs", path: "/home/me/docs", read_only: true, as_root: false };
    hardware.active = false;
    const calls = mockApi({ pci: [], folders: [folder] });
    render(
      <NotificationProvider>
        <VmSettings vm={makeVm({ uuid: "u1", name: "FW-OPN" })} onClose={() => undefined} />
      </NotificationProvider>,
    );
    fireEvent.click(await screen.findByText("Dossier partagé"));
    expect(screen.getByText("La machine virtuelle ne fait que lire ce dossier.")).toBeTruthy();
    expect(screen.getByText(/mount -t virtiofs docs/)).toBeTruthy();
    expect(screen.getByText(/sc start VirtioFsSvc/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Retirer" }));
    const dialog = await screen.findByRole("dialog", { name: "Retirer" });
    expect(calls).toHaveLength(0);
    fireEvent.click(within(dialog).getByRole("button", { name: "Retirer" }));
    await waitFor(() =>
      expect(calls).toEqual([
        { method: "DELETE", path: "/api/vms/u1/passthrough/folders/docs", body: null },
      ]),
    );
    hardware.active = true;
  });

  it("keeps folders and PCI devices from someone who is not at this computer", async () => {
    mockApi({
      pci: [{ address: "0000:01:00.0", name: "GPU", kind: "display" }],
      folders: [{ name: "docs", path: "/home/me/docs", read_only: false, as_root: false }],
    });
    render(
      <NotificationProvider>
        <VmSettings
          vm={makeVm({ uuid: "u1", name: "FW-OPN" })}
          owner={false}
          onClose={() => undefined}
        />
      </NotificationProvider>,
    );
    await screen.findByText("Carte réseau 1");
    expect(screen.queryByText("Dossier partagé")).toBeNull();
    expect(screen.queryByText("Périphérique PCI")).toBeNull();
  });
});

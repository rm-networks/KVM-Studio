import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import {
  ApiError,
  api,
  type PveHardware,
  type PveServer,
  type PveVm,
  type VmSummary,
} from "../../api/client";
import "../../i18n";
import { DRAG_TYPE } from "../library/drag";
import { splitAddress } from "./address";
import { fullUser, splitUser } from "./address";
import { ConnectDialog } from "./ConnectDialog";
import { SettingsDialog } from "./SettingsDialog";
import { CreateDialog } from "./CreateDialog";
import { PveTree } from "./PveTree";
import {
  type PveActions,
  PveContext,
  copiesFrom,
  findRemote,
  isServerTab,
  remoteTab,
  serverTab,
  webAddress,
} from "./pveContext";
import { remoteAllows, remoteMenu } from "./pveMenu";
import { asRemoteName, isRemoteName } from "./useNode";

const FINGERPRINT = Array(32).fill("AB").join(":");
const server: PveServer = {
  id: "s1",
  host: "pve.lan",
  name: "",
  port: 8006,
  username: "root@pam",
  connected: true,
  saved: false,
  manager: "",
  hosts: [],
  through: "",
};
const vm = (values: Partial<PveVm> = {}): PveVm => ({
  vmid: 100,
  name: "web",
  container: false,
  movable: false,
  node: "pve",
  state: "shutoff",
  template: false,
  vcpus: 2,
  memory_mib: 2048,
  lock: "",
  tags: [],
  ...values,
});
const actions = (vms: PveVm[], servers = [server]) =>
  ({
    servers,
    vms: new Map([[server.id, vms]]),
    away: new Map(),
    connect: vi.fn(),
    openTab: vi.fn(),
  }) as unknown as PveActions;

afterEach(() => vi.restoreAllMocks());

describe("addresses and names", () => {
  it("reads what people type or paste", () => {
    expect(splitAddress(" pve.lan ")).toEqual({ host: "pve.lan", port: 8006 });
    expect(splitAddress("https://pve.lan:443/#v1")).toEqual({ host: "pve.lan", port: 443 });
    expect(splitAddress("[fe80::1]:8006")).toEqual({ host: "[fe80::1]", port: 8006 });
    expect(splitAddress("fe80::1")).toEqual({ host: "fe80::1", port: 8006 });
  });

  it("suggests a name the server takes", () => {
    expect(asRemoteName("Pare-feu été (2)")).toBe("Pare-feu-ete-2");
    expect(isRemoteName(asRemoteName("Firewall - BSD"))).toBe(true);
    expect(["a b", "", "-a", "a..b"].some(isRemoteName)).toBe(false);
  });

  it("finds the VM of a tab", () => {
    const pve = actions([vm()]);
    expect(findRemote(pve, remoteTab("s1", 100))?.vm.name).toBe("web");
    expect(findRemote(pve, remoteTab("s1", 101))).toBeNull();
    expect(findRemote(pve, "0000-uuid")).toBeNull();
    expect(webAddress(server, 100)).toBe("https://pve.lan:8006/#v1:0:=qemu%2F100");
  });
});

describe("the menu of a remote VM", () => {
  const enabled = (values: Partial<PveVm>) =>
    remoteMenu({ server, vm: vm(values) }, actions([]), ((k: string) => k) as never).flatMap((e) =>
      e.kind === "sub"
        ? (e.entries ?? []).flatMap((s) => (s.kind === "item" && s.onSelect ? [s.label] : []))
        : e.kind === "item" && e.onSelect
          ? [e.label]
          : [],
    );

  it("locks a VM, or unlocks the one that is locked", () => {
    expect(enabled({})).toContain("pve.lock");
    expect(enabled({ lock: "backup" })).toContain("pve.unlock");
    expect(enabled({ lock: "backup" })).not.toContain("pve.lock");
  });

  it("copies, converts and deletes only a VM that is off", () => {
    for (const label of ["menu.toTemplate", "pve.delete"]) {
      expect(enabled({})).toContain(label);
      expect(enabled({ state: "running" })).not.toContain(label);
    }
  });

  it("resumes what is paused or saved to disk", () => {
    expect(enabled({ state: "running" })).toEqual(
      expect.arrayContaining(["power.pause", "pve.suspend"]),
    );
    expect(enabled({ state: "paused" })).toContain("power.resume");
    expect(enabled({ state: "paused" })).not.toContain("power.pause");
    expect(enabled({ state: "suspended" })).toContain("power.start");
  });

  it("goes to another node when there is one", () => {
    expect(enabled({ state: "running" })).not.toContain("pve.migrate");
    expect(enabled({ state: "running", movable: true })).toContain("pve.migrate");
  });

  it("never starts a template", () => {
    expect(remoteAllows({ server, vm: vm({ template: true }) }, "start")).toBe(false);
    expect(enabled({ template: true })).not.toContain("power.start");
  });
});

describe("an ESXi server", () => {
  const esxi = { ...server, id: "esxi-1", port: 443 };
  const labels = (state: PveVm["state"]) =>
    remoteMenu(
      { server: esxi, vm: vm({ state }) },
      actions([], [server, esxi]),
      ((k: string) => k) as never,
    )
      .flatMap((e) => (e.kind === "sub" ? (e.entries ?? []) : [e]))
      .flatMap((e) => (e.kind === "item" ? [e.label] : []));

  it("offers only what it can do", () => {
    const shown = labels("shutoff");
    expect(shown).toEqual(
      expect.arrayContaining([
        "pve.delete",
        "menu.snapshotManager",
        "pve.download",
        "pve.transfer",
      ]),
    );
    expect(shown).toContain("menu.files");
    expect(shown).not.toContain("menu.clone");
    expect(labels("running")).not.toContain("power.pause");
  });

  it("gives its VMs without the tools Proxmox VE takes", () => {
    expect(copiesFrom(esxi)).toBe(true);
    const on = vm({ state: "running" });
    expect(remoteAllows({ server: esxi, vm: on }, "pause")).toBe(false);
    expect(remoteAllows({ server, vm: on }, "pause")).toBe(true);
    expect(copiesFrom({ ...esxi, connected: false })).toBe(false);
    expect(webAddress(esxi, 3)).toBe("https://pve.lan:443/ui/#/host/vms/3");
  });
});

const OPEN = { isClosed: () => false, toggle: () => undefined };
const filed = { only: new Set(["s1", "s2", "esxi-1"]), depth: 0, menu: () => [], folds: OPEN };

describe("the servers in the library", () => {
  const show = (pve: PveActions, query = "") =>
    render(
      <PveContext.Provider value={pve}>
        <PveTree {...filed} localVms={null} active="" query={query} runningOnly={false} />
      </PveContext.Provider>,
    );

  it("lists the VMs, narrows them and opens one", () => {
    const pve = actions([vm(), vm({ vmid: 101, name: "base", template: true })]);
    const { rerender } = show(pve);
    expect(screen.getAllByRole("treeitem")).toHaveLength(3);
    fireEvent.click(screen.getByText("web"));
    expect(pve.openTab).toHaveBeenCalledWith({ server, vm: vm() });
    rerender(
      <PveContext.Provider value={pve}>
        <PveTree {...filed} localVms={null} active="" query="bas" runningOnly={false} />
      </PveContext.Provider>,
    );
    expect(screen.queryByText("web")).toBeNull();
  });

  it("opens the page of a connected server", () => {
    const pve = { ...actions([vm()]), openServer: vi.fn() };
    show(pve);
    fireEvent.click(screen.getByText("pve.lan"));
    expect(pve.openServer).toHaveBeenCalledWith(server);
    expect(isServerTab(serverTab("s1")) && !isServerTab(remoteTab("s1", 100))).toBe(true);
  });

  it("asks to connect when a disconnected server is opened, and shows nothing to a guest", () => {
    const away = { ...server, connected: false };
    const pve = actions([], [away]);
    const { unmount } = show(pve);
    fireEvent.click(screen.getByText(/pve\.lan/));
    expect(pve.connect).toHaveBeenCalledWith(away);
    unmount();
    const { container } = render(
      <PveTree {...filed} localVms={null} active="" query="" runningOnly={false} />,
    );
    expect(container.innerHTML).toBe("");
  });
});

describe("drag and drop", () => {
  const other = { ...server, id: "s2", host: "backup.lan" };
  const transfer = (data: Record<string, string>) => ({
    dataTransfer: {
      types: Object.keys(data),
      getData: (type: string) => data[type] ?? "",
      setData: (type: string, value: string) => (data[type] = value),
    },
  });
  const here = { uuid: "u1", name: "local" } as VmSummary;
  const row = (name: string) => screen.getByText(name).closest(".tree-row") as HTMLElement;

  it("copies to a server what is dropped on it", () => {
    const pve = { ...actions([vm()], [server, other]), copyTo: vi.fn() };
    render(
      <PveContext.Provider value={pve}>
        <PveTree {...filed} localVms={[here]} active="" query="" runningOnly={false} />
      </PveContext.Provider>,
    );
    const dragged = {};
    fireEvent.dragStart(row("web"), transfer(dragged));
    fireEvent.dragOver(row("backup.lan"), transfer(dragged));
    expect(row("backup.lan").className).toContain("drop-target");
    fireEvent.drop(row("backup.lan"), transfer(dragged));
    expect(pve.copyTo).toHaveBeenLastCalledWith([{ remote: { server, vm: vm() } }], other);
    // On its own server: nothing to do.
    fireEvent.drop(row("pve.lan"), transfer(dragged));
    expect(pve.copyTo).toHaveBeenCalledTimes(1);
    fireEvent.drop(row("pve.lan"), transfer({ [DRAG_TYPE]: "u1" }));
    expect(pve.copyTo).toHaveBeenLastCalledWith([{ local: here }], server);
  });
});

describe("ConnectDialog", () => {
  const fill = () => {
    fireEvent.change(screen.getByLabelText("Serveur"), { target: { value: "pve.lan" } });
    fireEvent.change(screen.getByLabelText("Mot de passe"), { target: { value: "x" } });
    fireEvent.click(screen.getByRole("button", { name: "Se connecter" }));
  };

  it("shows the fingerprint and only sends it back once accepted", async () => {
    const connect = vi
      .spyOn(api, "pveConnect")
      .mockRejectedValueOnce(new ApiError(409, "pve.unknown_certificate", FINGERPRINT))
      .mockResolvedValueOnce(server);
    const done = vi.fn();
    render(<ConnectDialog onPeer={() => undefined} onConnected={done} onClose={() => {}} />);
    expect(screen.getByRole("radio", { name: "Serveur Proxmox VE" })).toBeTruthy();
    fill();
    await screen.findByText(FINGERPRINT);
    expect(connect.mock.calls[0]?.[0].accepted_fingerprint).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Faire confiance et continuer" }));
    await waitFor(() => expect(done).toHaveBeenCalledWith(server));
    expect(connect.mock.calls[1]?.[0].accepted_fingerprint).toBe(FINGERPRINT);
  });

  it("makes the account from the user name and the realm", async () => {
    const connect = vi.spyOn(api, "pveConnect").mockResolvedValue(server);
    const { unmount } = render(
      <ConnectDialog onPeer={() => undefined} onConnected={() => {}} onClose={() => {}} />,
    );
    const user = screen.getByLabelText<HTMLInputElement>("Nom d'utilisateur");
    const realm = screen.getByLabelText<HTMLSelectElement>("Realm");
    expect([user.value, realm.value]).toEqual(["root", "pam"]);
    fireEvent.change(user, { target: { value: "lea" } });
    fireEvent.change(realm, { target: { value: "pve" } });
    fill();
    await waitFor(() => expect(connect.mock.calls[0]?.[0].username).toBe("lea@pve"));
    unmount();
    // A server known before: its account in two parts, and the same one sent.
    render(
      <ConnectDialog
        server={{ ...server, username: "lea@pve" }}
        onPeer={() => undefined}
        onConnected={() => {}}
        onClose={() => {}}
      />,
    );
    expect(screen.getByLabelText<HTMLInputElement>("Nom d'utilisateur").value).toBe("lea");
    expect(screen.getByLabelText<HTMLSelectElement>("Realm").value).toBe("pve");
    fireEvent.change(screen.getByLabelText("Mot de passe"), { target: { value: "x" } });
    fireEvent.click(screen.getByRole("button", { name: "Se connecter" }));
    await waitFor(() => expect(connect.mock.calls[1]?.[0].username).toBe("lea@pve"));
  });

  it("keeps an account typed whole, of another realm or a token", () => {
    expect(fullUser(" root ", "pam")).toBe("root@pam");
    expect(fullUser("lea@company", "pam")).toBe("lea@company");
    expect(fullUser("root@pam!lab", "pve")).toBe("root@pam!lab");
    expect(fullUser("root!lab", "pam")).toBe("root@pam!lab");
    for (const whole of ["lea@company", "root@pam!lab"]) expect(splitUser(whole).user).toBe(whole);
    render(<ConnectDialog onPeer={() => undefined} onConnected={() => {}} onClose={() => {}} />);
    fireEvent.change(screen.getByLabelText("Nom d'utilisateur"), {
      target: { value: "lea@company" },
    });
    const realm = screen.getByLabelText<HTMLSelectElement>("Realm");
    expect([realm.value, realm.disabled]).toEqual(["company", true]);
  });

  it("asks for the verification code when the account has one", async () => {
    vi.spyOn(api, "pveConnect").mockRejectedValue(new ApiError(409, "pve.otp_required", ""));
    render(<ConnectDialog onPeer={() => undefined} onConnected={() => {}} onClose={() => {}} />);
    fill();
    expect(await screen.findByLabelText("Code de vérification")).toBeTruthy();
  });
});

describe("CreateDialog", () => {
  it("gives Windows 11 what it asks for", async () => {
    vi.spyOn(api, "pveNodes").mockResolvedValue(["pve"]);
    vi.spyOn(api, "pveNode").mockResolvedValue({
      storages: [
        { name: "iso", content: ["iso"], free: 9e12, total: 9e12 },
        { name: "local", content: ["images"], free: 5e10, total: 9e10 },
      ],
      bridges: ["vmbr0"],
      isos: ["local:iso/win.iso"],
      cpus: 8,
      memory_mib: 16384,
      pools: ["lab"],
      cpu_models: [],
      next_id: 104,
    });
    const create = vi.spyOn(api, "pveCreate").mockResolvedValue(vm());
    const done = vi.fn();
    render(<CreateDialog server={server} onCreated={done} onClose={() => {}} />);
    await screen.findByText("win.iso");
    fireEvent.change(screen.getByLabelText("Nom"), { target: { value: "win" } });
    fireEvent.change(screen.getByLabelText("Système d'exploitation invité"), {
      target: { value: "win11" },
    });
    fireEvent.change(screen.getByLabelText("Numéro de VM (VMID)"), { target: { value: "300" } });
    fireEvent.change(screen.getByLabelText("Pool"), { target: { value: "lab" } });
    fireEvent.click(screen.getByRole("button", { name: "Créer" }));
    await waitFor(() => expect(done).toHaveBeenCalled());
    expect(create.mock.calls[0]?.[1]).toMatchObject({
      storage: "local",
      bridge: "vmbr0",
      bus: "sata",
      uefi: true,
      secure_boot: true,
      tpm: true,
      vmid: 300,
      pool: "lab",
    });
  });
});

describe("SettingsDialog", () => {
  const hardware: PveHardware = {
    digest: "d1",
    memory_mib: 2048,
    sockets: 1,
    cores: 2,
    cpu: "host",
    display: "std",
    ostype: "l26",
    uefi: false,
    tpm: false,
    clipboard: true,
    agent: true,
    autostart: false,
    protection: false,
    notes: "",
    tags: [],
    boot: ["scsi0"],
    drives: [
      { key: "scsi0", kind: "disk", bus: "scsi", volume: "local:vm-100-disk-0", size: "8G" },
    ],
    nics: [
      {
        key: "net0",
        model: "virtio",
        mac: "BC:24:11:00:00:01",
        bridge: "vmbr0",
        vlan: null,
        firewall: false,
        connected: true,
      },
    ],
    pending: [],
  };
  const open = async () => {
    vi.spyOn(api, "pveHardware").mockResolvedValue(hardware);
    vi.spyOn(api, "pveNode").mockResolvedValue({
      storages: [],
      bridges: ["vmbr0", "vmbr1"],
      isos: [],
      cpus: 8,
      memory_mib: 16384,
      pools: [],
      cpu_models: [],
      next_id: 101,
    });
    const saved = vi.fn();
    render(<SettingsDialog remote={{ server, vm: vm() }} onSaved={saved} onClose={() => {}} />);
    await screen.findByText("Disque dur scsi0");
    return saved;
  };

  it("sends only what changed", async () => {
    const change = vi.spyOn(api, "pveChange").mockResolvedValue(undefined);
    const nic = vi.spyOn(api, "pveChangeNic").mockResolvedValue(undefined);
    const saved = await open();
    fireEvent.click(screen.getByText("Carte réseau 0"));
    fireEvent.change(screen.getByLabelText("VLAN"), { target: { value: "12" } });
    fireEvent.click(screen.getByRole("tab", { name: "Options" }));
    fireEvent.change(screen.getByLabelText("Étiquettes"), { target: { value: "Lab, web" } });
    fireEvent.click(screen.getByRole("button", { name: "OK" }));
    await waitFor(() => expect(saved).toHaveBeenCalled());
    expect(change).toHaveBeenCalledWith("s1", 100, { digest: "d1", tags: ["lab", "web"] });
    expect(nic.mock.calls[0]?.[3]).toMatchObject({ digest: "d1", vlan: 12, bridge: "vmbr0" });
  });

  it("keeps the data of a removed disk unless asked otherwise", async () => {
    const remove = vi.spyOn(api, "pveRemoveDrive").mockResolvedValue(undefined);
    await open();
    for (const erase of [false, true]) {
      fireEvent.click(screen.getByText("Disque dur scsi0"));
      const button = screen.getByRole("button", { name: "Retirer" });
      await waitFor(() => expect(button).toHaveProperty("disabled", false));
      fireEvent.click(button);
      if (erase) fireEvent.click(await screen.findByLabelText(/Effacer aussi/));
      const all = await screen.findAllByRole("button", { name: erase ? "Effacer" : "Retirer" });
      fireEvent.click(all[all.length - 1] as HTMLElement);
      await waitFor(() => expect(remove).toHaveBeenLastCalledWith("s1", 100, "scsi0", "d1", erase));
    }
  });
});

describe("a container of a server", () => {
  it("offers what a container has, and nothing of a VM", () => {
    const remote = { server, vm: vm({ container: true, state: "running" }) };
    expect(remoteAllows(remote, "shutdown")).toBe(true);
    expect(remoteAllows(remote, "pause")).toBe(false);
    expect(remoteAllows(remote, "reset")).toBe(false);
    const pve = { away: new Map(), servers: [server] } as unknown as Parameters<
      typeof remoteMenu
    >[1];
    const labels = remoteMenu(remote, pve, ((key: string) => key) as never)
      .map((entry) => ("label" in entry ? entry.label : ""))
      .filter(Boolean);
    expect(labels).toEqual([
      "menu.openTab",
      "menu.power",
      "menu.snapshotManager",
      "menu.manage",
      "pve.openWeb",
    ]);
  });
});

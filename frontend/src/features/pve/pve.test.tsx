import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError, api, type PveServer, type PveVm } from "../../api/client";
import "../../i18n";
import { splitAddress } from "./address";
import { ConnectDialog } from "./ConnectDialog";
import { CreateDialog } from "./CreateDialog";
import { PveTree } from "./PveTree";
import { type PveActions, PveContext, findRemote, remoteTab, webAddress } from "./pveContext";
import { remoteAllows, remoteMenu } from "./pveMenu";
import { asRemoteName, isRemoteName } from "./useNode";

const FINGERPRINT = Array(32).fill("AB").join(":");
const server: PveServer = {
  id: "s1",
  host: "pve.lan",
  port: 8006,
  username: "root@pam",
  connected: true,
};
const vm = (values: Partial<PveVm> = {}): PveVm => ({
  vmid: 100,
  name: "web",
  node: "pve",
  state: "shutoff",
  template: false,
  vcpus: 2,
  memory_mib: 2048,
  ...values,
});
const actions = (vms: PveVm[], servers = [server]) =>
  ({
    servers,
    vms: new Map([[server.id, vms]]),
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

  it("copies, converts and deletes only a VM that is off", () => {
    for (const label of ["pve.download", "menu.toTemplate", "pve.delete"]) {
      expect(enabled({})).toContain(label);
      expect(enabled({ state: "running" })).not.toContain(label);
    }
  });

  it("never starts a template", () => {
    expect(remoteAllows({ server, vm: vm({ template: true }) }, "start")).toBe(false);
    expect(enabled({ template: true })).not.toContain("power.start");
  });
});

describe("the servers in the library", () => {
  const show = (pve: PveActions, query = "") =>
    render(
      <PveContext.Provider value={pve}>
        <PveTree active="" query={query} runningOnly={false} />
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
        <PveTree active="" query="bas" runningOnly={false} />
      </PveContext.Provider>,
    );
    expect(screen.queryByText("web")).toBeNull();
  });

  it("asks to connect when a disconnected server is opened, and shows nothing to a guest", () => {
    const away = { ...server, connected: false };
    const pve = actions([], [away]);
    const { unmount } = show(pve);
    fireEvent.doubleClick(screen.getByText(/pve\.lan/));
    expect(pve.connect).toHaveBeenCalledWith(away);
    unmount();
    const { container } = render(<PveTree active="" query="" runningOnly={false} />);
    expect(container.innerHTML).toBe("");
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
    render(<ConnectDialog onConnected={done} onClose={() => {}} />);
    fill();
    await screen.findByText(FINGERPRINT);
    expect(connect.mock.calls[0]?.[0].accepted_fingerprint).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Faire confiance et continuer" }));
    await waitFor(() => expect(done).toHaveBeenCalledWith(server));
    expect(connect.mock.calls[1]?.[0].accepted_fingerprint).toBe(FINGERPRINT);
  });

  it("asks for the verification code when the account has one", async () => {
    vi.spyOn(api, "pveConnect").mockRejectedValue(new ApiError(409, "pve.otp_required", ""));
    render(<ConnectDialog onConnected={() => {}} onClose={() => {}} />);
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
    });
    const create = vi.spyOn(api, "pveCreate").mockResolvedValue(vm());
    const done = vi.fn();
    render(<CreateDialog server={server} onCreated={done} onClose={() => {}} />);
    await screen.findByText("win.iso");
    fireEvent.change(screen.getByLabelText("Nom"), { target: { value: "win" } });
    fireEvent.change(screen.getByLabelText("Système invité"), { target: { value: "win11" } });
    fireEvent.click(screen.getByRole("button", { name: "Créer" }));
    await waitFor(() => expect(done).toHaveBeenCalled());
    expect(create.mock.calls[0]?.[1]).toMatchObject({
      storage: "local",
      bridge: "vmbr0",
      bus: "sata",
      uefi: true,
      secure_boot: true,
      tpm: true,
    });
  });
});

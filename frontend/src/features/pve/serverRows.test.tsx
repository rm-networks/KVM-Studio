import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { api, type PveNode, type PveServer, type PveVm, type TaskInfo } from "../../api/client";
import "../../i18n";
import { shownName } from "./address";
import { CloneDialog } from "./CloneDialog";
import { ConnectDialog } from "./ConnectDialog";
import { type PveActions, PveContext } from "./pveContext";
import { PveTree } from "./PveTree";
import { ServerNameDialog } from "./ServerNameDialog";
import { ServerTab } from "./ServerTab";

const server: PveServer = {
  id: "s1",
  host: "pve.lan",
  name: "Lab",
  port: 8006,
  username: "root@pam",
  connected: true,
  saved: false,
  manager: "",
  hosts: [],
  through: "",
};
const vm: PveVm = {
  vmid: 100,
  name: "web",
  container: false,
  movable: false,
  node: "pve",
  state: "shutoff",
  template: true,
  vcpus: 2,
  memory_mib: 2048,
  lock: "clone",
  tags: [
    { name: "prod", color: "#d00000", text: "#ffffff" },
    { name: "web", color: "#00aa55", text: "#000000" },
  ],
};
const node = {
  storages: [
    { name: "local", content: ["iso"], free: 10, total: 20 },
    { name: "fast", content: ["images"], free: 10, total: 20 },
  ],
  pools: ["labo"],
  next_id: 312,
} as unknown as PveNode;
const actions = {
  servers: [server],
  vms: new Map([[server.id, [vm]]]),
  away: new Map(),
  asked: new Map(),
} as unknown as PveActions;

afterEach(() => vi.restoreAllMocks());

describe("the storages of a server", () => {
  const usage = {
    version: "9.1",
    cpu_model: "x",
    cpus: 2,
    cpu_cores: 2,
    cpu_percent: 1,
    memory_used: 1,
    memory_total: 2,
    disk_used: 1,
    disk_total: 2,
    uptime: 60,
    storages: ["local", "fast"].map((name) => ({
      name,
      type: name === "fast" ? "lvmthin" : "dir",
      content: ["images"],
      used: 1,
      total: 2,
      shared: false,
    })),
  };

  it("opens the storage clicked in the summary, with whose disks are there", async () => {
    vi.spyOn(api, "pveNodes").mockResolvedValue(["pve"]);
    vi.spyOn(api, "pveUsage").mockResolvedValue(usage);
    const volumes = vi.spyOn(api, "pveVolumes").mockResolvedValue([
      {
        volume: "fast:vm-100-disk-0",
        name: "vm-100-disk-0",
        vmid: 100,
        content: "images",
        format: "raw",
        size: 1024 ** 3,
        used: null,
      },
    ]);
    render(
      <PveContext.Provider value={actions}>
        <ServerTab server={server} active />
      </PveContext.Provider>,
    );
    fireEvent.click(await screen.findByRole("button", { name: "fast" }));
    expect(await screen.findByText("web (100)")).toBeTruthy();
    expect(volumes).toHaveBeenCalledWith("s1", "pve", "fast");
    expect(screen.getByText("Disque de VM")).toBeTruthy();
    fireEvent.change(screen.getByRole("combobox"), { target: { value: "local" } });
    await waitFor(() => expect(volumes).toHaveBeenCalledWith("s1", "pve", "local"));
  });

  it("says that a vCenter server has no host yet", async () => {
    vi.spyOn(api, "pveNodes").mockResolvedValue([]);
    const center = { ...server, id: "esxi-1", manager: "vcenter" as const };
    render(
      <PveContext.Provider value={actions}>
        <ServerTab server={center} active />
      </PveContext.Provider>,
    );
    await screen.findByText(/Aucun hôte|No host/);
    const create = screen.getByRole("button", { name: /Nouvelle|New/ });
    expect((create as HTMLButtonElement).disabled).toBe(true);
  });
});

describe("a server and its VMs in the library", () => {
  it("shows the display name, the tags and the lock", () => {
    render(
      <PveContext.Provider value={actions}>
        <PveTree
          only={new Set(["s1"])}
          depth={0}
          menu={() => []}
          folds={{ isClosed: () => false, toggle: () => undefined }}
          localVms={null}
          active=""
          query=""
          runningOnly={false}
        />
      </PveContext.Provider>,
    );
    expect(screen.getByText("Lab")).toBeTruthy();
    expect(screen.queryByText("pve.lan")).toBeNull();
    expect(screen.getByRole("img", { name: "prod, web" }).children).toHaveLength(2);
    expect(screen.getByRole("img", { name: "Verrouillée : clonage en cours" })).toBeTruthy();
  });

  it("goes by its address without a name", async () => {
    expect(shownName({ ...server, name: "" })).toBe("pve.lan");
    const submit = vi.fn(() => Promise.resolve());
    const close = vi.fn();
    render(<ServerNameDialog server={server} onSubmit={submit} onClose={close} />);
    fireEvent.change(screen.getByLabelText("Nom d'affichage"), { target: { value: "  " } });
    fireEvent.click(screen.getByRole("button", { name: "OK" }));
    await waitFor(() => expect(close).toHaveBeenCalled());
    expect(submit).toHaveBeenCalledWith("");
  });

  it("takes the name with the connection", async () => {
    vi.spyOn(api, "pveConnect").mockResolvedValue({ ...server, name: "" });
    const rename = vi.spyOn(api, "pveRename").mockResolvedValue(undefined);
    const done = vi.fn();
    render(<ConnectDialog onPeer={() => undefined} onConnected={done} onClose={() => {}} />);
    fireEvent.change(screen.getByLabelText("Serveur"), { target: { value: "pve.lan" } });
    fireEvent.change(screen.getByLabelText("Nom d'affichage"), { target: { value: "Lab" } });
    fireEvent.change(screen.getByLabelText("Mot de passe"), { target: { value: "x" } });
    fireEvent.click(screen.getByRole("button", { name: "Se connecter" }));
    await waitFor(() => expect(done).toHaveBeenCalledWith(server));
    expect(rename).toHaveBeenCalledWith("s1", "Lab");
  });
});

describe("CloneDialog", () => {
  it("chooses the number, the storage and the pool of a full clone", async () => {
    vi.spyOn(api, "pveNode").mockResolvedValue(node);
    const clone = vi.spyOn(api, "pveClone").mockResolvedValue({ id: "t" } as TaskInfo);
    render(<CloneDialog remote={{ server, vm }} onDone={() => {}} onClose={() => {}} />);
    await screen.findByRole("option", { name: "labo" });
    const storage = screen.getByLabelText<HTMLSelectElement>("Stockage");
    expect(storage.disabled).toBe(true); // a linked clone stays with its template
    expect(screen.getByPlaceholderText("312")).toBeTruthy();
    fireEvent.click(screen.getByLabelText(/Clone complet/));
    expect([...storage.options].map((o) => o.value)).toEqual(["", "fast"]);
    fireEvent.change(storage, { target: { value: "fast" } });
    fireEvent.change(screen.getByLabelText("Pool"), { target: { value: "labo" } });
    fireEvent.change(screen.getByLabelText(/VMID/), { target: { value: "50" } });
    const submit = screen.getByRole<HTMLButtonElement>("button", { name: "Cloner" });
    expect(submit.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText(/VMID/), { target: { value: "500" } });
    fireEvent.click(submit);
    expect(clone).toHaveBeenCalledWith(
      "s1",
      100,
      expect.objectContaining({ full: true, vmid: 500, storage: "fast", pool: "labo" }),
    );
  });
});

describe("the tasks of a server", () => {
  it("shows how far the running ones are", async () => {
    vi.spyOn(api, "pveNodes").mockResolvedValue(["pve"]);
    vi.spyOn(api, "pveNode").mockResolvedValue(node);
    vi.spyOn(api, "pveUsage").mockRejectedValue(new Error("not here"));
    const task = { user: "root@pam", started: 1, status: "", target: "100" };
    vi.spyOn(api, "pveTasks").mockResolvedValue([
      { ...task, id: "a", kind: "qmclone", ended: null, progress: 0.426 },
      { ...task, id: "b", kind: "newkind", ended: 2, status: "OK", progress: null },
    ]);
    render(
      <PveContext.Provider value={actions}>
        <ServerTab server={server} active />
      </PveContext.Provider>,
    );
    fireEvent.click(screen.getByRole("tab", { name: "Tâches" }));
    expect(await screen.findByText("Cloner une VM")).toBeTruthy();
    expect(screen.getByText("42 %")).toBeTruthy();
    expect(screen.getByRole<HTMLProgressElement>("progressbar").value).toBeCloseTo(0.426);
    expect(screen.getAllByText("100 (web)")).toHaveLength(2);
    expect(screen.getByText("newkind")).toBeTruthy(); // one it has no name for
  });
});

import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { api, type PveBackups, type PveNode, type PveServer, type PveVm } from "../../api/client";
import { BackupsPanel } from "./BackupsPanel";
import { PveContext, type PveActions } from "./pveContext";
import { MoveDisk } from "./MoveDisk";

const server = { id: "s1", host: "pve.lan", name: "", connected: true } as PveServer;
const web = { vmid: 100, name: "web", state: "running" } as PveVm;
const held: PveBackups = {
  storages: ["local"],
  backups: [
    {
      volume: "local:backup/a",
      storage: "local",
      vmid: 100,
      vm: true,
      created: 5,
      size: 7,
      notes: "",
      protected: false,
    },
  ],
  jobs: [
    {
      id: "j1",
      enabled: true,
      schedule: "02:00",
      next: null,
      storage: "local",
      mode: "snapshot",
      vmids: [100, 7],
      pool: "",
      comment: "",
    },
  ],
};
const storage = (name: string) => ({ name, content: ["images"], free: 1, total: 2 });

const show = (found = held) => {
  vi.spyOn(api, "pveBackups").mockResolvedValue(found);
  vi.spyOn(api, "pveNodes").mockResolvedValue(["pve"]);
  vi.spyOn(api, "pveNode").mockResolvedValue({ storages: [storage("local")] } as PveNode);
  const pve = { servers: [server], vms: new Map([["s1", [web]]]) } as unknown as PveActions;
  render(
    <PveContext.Provider value={pve}>
      <BackupsPanel server={server} node="pve" />
    </PveContext.Provider>,
  );
};

afterEach(() => vi.restoreAllMocks());

describe("BackupsPanel", () => {
  it("names the VMs it knows, and runs a job only when asked", async () => {
    const run = vi.spyOn(api, "pveRunBackupJob").mockReturnValue(new Promise(() => undefined));
    show();
    expect(await screen.findByText("web (100), 7")).toBeTruthy();
    expect(run).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Lancer maintenant" }));
    expect(run).toHaveBeenCalledWith("s1", "j1");
  });

  it("restores as a new VM, and never over one that runs", async () => {
    const restore = vi.spyOn(api, "pveRestore").mockReturnValue(new Promise(() => undefined));
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Restaurer…" }));
    const dialog = within(screen.getByRole("dialog"));
    expect(dialog.getByRole("radio", { name: /À la place de web/ })).toHaveProperty(
      "disabled",
      true,
    );
    fireEvent.click(dialog.getByRole("button", { name: "Restaurer" }));
    expect(restore).toHaveBeenCalledWith("s1", "pve", {
      volume: "local:backup/a",
      storage: null,
      over: null,
    });
  });

  it("asks before it deletes a backup", async () => {
    const remove = vi.spyOn(api, "pveDeleteBackup").mockResolvedValue(undefined);
    show();
    const row = (await screen.findByText("web (100)")).closest("tr");
    fireEvent.click(within(row ?? document.body).getByRole("button", { name: "Supprimer…" }));
    expect(remove).not.toHaveBeenCalled();
    const dialog = within(screen.getByRole("dialog"));
    fireEvent.click(dialog.getByRole("button", { name: /^Supprimer/ }));
    await waitFor(() => expect(remove).toHaveBeenCalledWith("s1", "pve", "local:backup/a"));
  });

  it("makes no job without a VM", async () => {
    const create = vi.spyOn(api, "pveCreateBackupJob").mockResolvedValue(undefined);
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Nouvelle tâche de sauvegarde…" }));
    const dialog = within(screen.getByRole("dialog"));
    fireEvent.click(dialog.getByRole("checkbox", { name: /Toutes les machines/ }));
    expect(dialog.getByRole("button", { name: "OK" })).toHaveProperty("disabled", true);
    fireEvent.click(dialog.getByRole("checkbox", { name: "web (100)" }));
    fireEvent.click(dialog.getByRole("button", { name: "OK" }));
    await waitFor(() =>
      expect(create).toHaveBeenCalledWith(
        "s1",
        expect.objectContaining({ schedule: "02:00", storage: "local", vmids: [100], keep: null }),
      ),
    );
  });
});

it("moves a disk to a storage it is not on", () => {
  const move = vi.fn();
  render(
    <MoveDisk
      volume="fast:vm-100-disk-0"
      storages={[storage("fast"), storage("slow")]}
      busy={false}
      onMove={move}
    />,
  );
  expect(screen.queryByRole("option", { name: /fast/ })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Déplacer" }));
  expect(move).toHaveBeenCalledWith("slow", null);
});

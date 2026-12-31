import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { api, type PveServer, type PveSnapshot, type PveVm } from "../../api/client";
import "../../i18n";
import { NotificationProvider } from "../../components/Notifications";
import { TaskTrackerContext } from "../../components/taskContext";
import { keepsSnapshots } from "./pveMenu";
import { RemoteSnapshotRequest } from "./RemoteSnapshotRequest";

const server = { id: "s1", host: "pve.lan", connected: true } as PveServer;
const vm = { vmid: 100, name: "web", state: "running", container: false, template: false } as PveVm;
const kept = (name: string, current: boolean) =>
  ({ name, current, parent: null, description: "", created: 0, memory: false }) as PveSnapshot;

function open(kind: "take" | "revert", snaps: PveSnapshot[]) {
  vi.spyOn(api, "pveSnapshots").mockResolvedValue(snaps);
  const onClose = vi.fn();
  render(
    <NotificationProvider>
      <TaskTrackerContext.Provider value={{ track: vi.fn() } as never}>
        <RemoteSnapshotRequest
          remote={{ server, vm }}
          kind={kind}
          onChanged={vi.fn()}
          onClose={onClose}
        />
      </TaskTrackerContext.Provider>
    </NotificationProvider>,
  );
  return onClose;
}

afterEach(() => vi.restoreAllMocks());

describe("the snapshot buttons, on a VM of a server", () => {
  it("takes one under a free name", async () => {
    const take = vi.spyOn(api, "pveTakeSnapshot").mockResolvedValue({ id: "t" } as never);
    open("take", [kept("Instantane-1", false), kept("Instantane-3", true)]);
    const name = (await screen.findByLabelText("Nom")) as HTMLInputElement;
    expect(name.value).toMatch(/^[A-Za-z][A-Za-z0-9_-]+$/);
    fireEvent.change(name, { target: { value: "Instantane-3" } });
    const button = screen.getByRole("button", { name: "Prendre l'instantané" });
    expect((button as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(name, { target: { value: "avant" } });
    fireEvent.click(button);
    expect(take).toHaveBeenCalledWith("s1", 100, { name: "avant", description: "", memory: false });
  });

  it("goes back to the current one, once confirmed", async () => {
    const revert = vi.spyOn(api, "pveRevertSnapshot").mockResolvedValue({ id: "t" } as never);
    open("revert", [kept("un", false), kept("deux", true)]);
    expect(revert).not.toHaveBeenCalled();
    fireEvent.click(await screen.findByRole("button", { name: "Restaurer" }));
    expect(revert).toHaveBeenCalledWith("s1", 100, "deux");
  });

  it("says so when there is none to go back to", async () => {
    const onClose = open("revert", []);
    await waitFor(() => expect(onClose).toHaveBeenCalled());
  });

  it("is not offered for a template, nor by a plugin", () => {
    expect(keepsSnapshots({ server, vm })).toBe(true);
    expect(keepsSnapshots({ server, vm: { ...vm, template: true } })).toBe(false);
    expect(keepsSnapshots({ server: { ...server, id: "plug-x-1" }, vm })).toBe(false);
  });
});

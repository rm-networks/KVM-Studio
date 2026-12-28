import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { PveServer, PveVm, VmSummary } from "../../api/client";
import { item } from "../../components/menuModel";
import { NotificationProvider } from "../../components/Notifications";
import { makeVm } from "../../test/fixtures";
import { type PveActions, PveContext } from "../pve/pveContext";
import { GroupMenu } from "./GroupMenu";
import { RowMenu } from "./RowMenu";
import { useSelection } from "./selectionContext";
import { SelectionProvider } from "./SelectionProvider";

const server = { id: "s1", name: "lab", connected: true } as PveServer;
const other = { ...server, id: "s2" };
const far = (vmid: number, more: Partial<PveVm> = {}) =>
  ({ vmid, name: `far-${vmid}`, state: "shutoff", node: "n1", movable: true, ...more }) as PveVm;

function Row({ id, open }: { id: string; open: () => void }) {
  const selection = useSelection();
  return (
    <GroupMenu id={id}>
      <RowMenu entries={[item("Its own menu", undefined, () => undefined)]}>
        <button
          type="button"
          aria-pressed={selection.has(id)}
          onClick={(e) => selection.click(e, id) || open()}
        >
          {id}
        </button>
      </RowMenu>
    </GroupMenu>
  );
}

function show(ids: string[], local: VmSummary[], vms: PveVm[] = []) {
  const pve = {
    servers: [server, other],
    vms: new Map([["s1", vms]]),
    copyTo: vi.fn(),
    migrate: vi.fn(),
    refresh: vi.fn(),
  };
  const open = vi.fn();
  render(
    <NotificationProvider>
      <PveContext.Provider value={pve as unknown as PveActions}>
        <SelectionProvider localVms={local} active={ids[0] ?? ""}>
          {ids.map((id) => (
            <Row key={id} id={id} open={open} />
          ))}
        </SelectionProvider>
      </PveContext.Provider>
    </NotificationProvider>,
  );
  return { pve, open };
}

const row = (id: string) => screen.getByRole("button", { name: id });

describe("several VMs selected", () => {
  it("adds and removes with Ctrl, starting from the VM shown, and forgets on a plain click", () => {
    const { open } = show(
      ["a", "b", "c"],
      [
        makeVm({ name: "a", uuid: "a" }),
        makeVm({ name: "b", uuid: "b" }),
        makeVm({ name: "c", uuid: "c" }),
      ],
    );
    fireEvent.click(row("b"), { ctrlKey: true });
    expect(row("a").getAttribute("aria-pressed")).toBe("true");
    expect(row("b").getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(row("c"), { ctrlKey: true });
    fireEvent.click(row("b"), { ctrlKey: true });
    expect(row("b").getAttribute("aria-pressed")).toBe("false");
    expect(open).not.toHaveBeenCalled();
    fireEvent.click(row("b"));
    expect(row("a").getAttribute("aria-pressed")).toBe("false");
    expect(open).toHaveBeenCalledOnce();
  });

  it("moves them all, from the menu of any of them", async () => {
    const { pve } = show(["pve:s1:1", "pve:s1:2"], [], [far(1), far(2)]);
    fireEvent.contextMenu(row("pve:s1:1"));
    fireEvent.click(screen.getByRole("menuitem", { name: "Its own menu" }));
    fireEvent.click(await screen.findByRole("button", { name: "pve:s1:2" }), { ctrlKey: true });
    fireEvent.contextMenu(row("pve:s1:1"));
    expect(screen.queryByRole("menuitem", { name: "Its own menu" })).toBeNull();
    fireEvent.click(screen.getByRole("menuitem", { name: "Migrer…" }));
    expect(pve.migrate).toHaveBeenCalledWith([
      expect.objectContaining({ vm: far(1) }),
      expect.objectContaining({ vm: far(2) }),
    ]);
  });

  it("does not offer a node to VMs of this computer", () => {
    const { pve } = show(["a", "pve:s1:1"], [makeVm({ name: "a", uuid: "a" })], [far(1)]);
    fireEvent.click(row("pve:s1:1"), { ctrlKey: true });
    fireEvent.contextMenu(row("a"));
    expect(screen.getByRole("menuitem", { name: "Migrer…" }).getAttribute("aria-disabled")).toBe(
      "true",
    );
    expect(pve.migrate).not.toHaveBeenCalled();
  });
});

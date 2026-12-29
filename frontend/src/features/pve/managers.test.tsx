import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { PveServer, PveVm } from "../../api/client";
import "../../i18n";
import { type PveActions, PveContext } from "./pveContext";
import { PveTree } from "./PveTree";

const base: PveServer = {
  id: "s1",
  host: "pve.lan",
  name: "",
  port: 8006,
  username: "root@pam",
  connected: true,
  saved: false,
  manager: "",
  through: "",
  hosts: [],
};
const pdm: PveServer = { ...base, id: "pdm-1", host: "pdm.lan", manager: "pdm" };
const paris: PveServer = {
  ...base,
  id: "pdm-1.paris",
  host: "pdm.lan",
  name: "paris",
  through: "pdm-1",
  hosts: ["PVE.lan"],
};
const lyon: PveServer = { ...paris, id: "pdm-1.lyon", name: "lyon", hosts: ["10.9.9.9"] };
const center: PveServer = {
  ...base,
  id: "esxi-1",
  host: "center.lan",
  manager: "vcenter",
  hosts: ["esx1", "esx2"],
};
const vm = (name: string, vmid: number, node = "pve") =>
  ({
    name,
    vmid,
    node,
    state: "shutoff",
    tags: [],
    lock: "",
    vcpus: 1,
    memory_mib: 512,
  }) as unknown as PveVm;

function show(
  servers: PveServer[],
  { query = "", closed = [] as string[], away = [] as string[] } = {},
) {
  const pve = {
    servers,
    vms: new Map([
      ["pdm-1.paris", [vm("web", 100)]],
      ["pdm-1.lyon", [vm("mail", 100)]],
      ["esxi-1", [vm("dns", 1, "esx1")]],
    ]),
    away: new Map(away.map((id) => [id, 0])),
    openServer: vi.fn(),
    connect: vi.fn(),
  } as unknown as PveActions;
  const toggle = vi.fn();
  render(
    <PveContext.Provider value={pve}>
      <PveTree
        localVms={null}
        active=""
        query={query}
        runningOnly={false}
        only={new Set(servers.filter((s) => !s.through).map((s) => s.id))}
        depth={0}
        menu={() => []}
        folds={{ isClosed: (node) => closed.includes(node), toggle }}
      />
    </PveContext.Provider>,
  );
  return { pve, toggle };
}
const rows = () =>
  screen
    .getAllByRole("treeitem")
    .map((r) => `${r.getAttribute("aria-level")} ${r.querySelector(".tree-label")?.textContent}`);

describe("the managers in the library", () => {
  it("puts its servers under it, and says how a server listed twice is reached", () => {
    show([base, pdm, lyon, paris]);
    expect(rows()).toEqual([
      "1 pve.lan (en direct)",
      "1 pdm.lan",
      "2 lyon",
      "3 mail",
      "2 paris (par pdm.lan)",
      "3 web",
    ]);
  });

  it("puts the VMs of a vCenter under their host, which opens on it", () => {
    const { pve, toggle } = show([center]);
    expect(rows()).toEqual(["1 center.lan", "2 esx1", "3 dns", "2 esx2"]);
    fireEvent.click(screen.getByText("esx2"));
    expect(pve.openServer).toHaveBeenCalledWith(center, "esx2");
    const twisty = screen.getByText("esx1").closest(".tree-row")?.querySelector(".tree-twisty");
    fireEvent.click(twisty as Element);
    expect(toggle).toHaveBeenCalledWith("esxi-1/esx1");
  });

  it("stays folded, except for a search, which only keeps what it finds", () => {
    show([pdm, lyon, paris], { closed: ["pdm-1"] });
    expect(rows()).toEqual(["1 pdm.lan"]);
  });

  it("finds a VM or a server at any depth", () => {
    show([pdm, lyon, paris, center], { closed: ["pdm-1", "pdm-1.paris"], query: "web" });
    expect(rows()).toEqual(["1 pdm.lan", "2 paris", "3 web", "1 center.lan"]);
  });

  it("keeps the servers of a manager in sight, greyed, when it is not reached", () => {
    const off = [pdm, lyon, center].map((s) => ({ ...s, connected: false }));
    const { pve } = show(off);
    expect(rows()).toEqual([
      "1 pdm.lan (déconnecté)",
      "2 lyon",
      "1 center.lan (déconnecté)",
      "2 esx1",
      "2 esx2",
    ]);
    for (const name of ["lyon", "esx1"])
      expect(screen.getByText(name).closest(".tree-row")?.className).toContain("away");
    // The manager is what one signs in to.
    fireEvent.click(screen.getByText("lyon"));
    expect(pve.connect).toHaveBeenCalledWith(off[0]);
  });

  it("greys the servers of a manager that no longer answers", () => {
    show([pdm, lyon, paris], { away: ["pdm-1.lyon", "pdm-1.paris"] });
    expect(rows()).toContain("1 pdm.lan (ne répond pas)");
    expect(screen.getByText("lyon").closest(".tree-row")?.className).toContain("away");
    expect(screen.getByText("web")).toBeTruthy();
  });
});

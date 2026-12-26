import { render, renderHook, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import "../../i18n";
import { makeVm } from "../../test/fixtures";
import { sizeOf, useRemoteDisks } from "./vmResources";
import { VmTab } from "./VmTab";

vi.mock("./vmActionsContext", () => ({ useVmActions: () => ({}) }));

afterEach(() => vi.unstubAllGlobals());

describe("resources of a VM", () => {
  it("reads the sizes servers write", () => {
    expect(["32G", "1T", "4M", "", "20"].map(sizeOf)).toEqual([
      32 * 1024 ** 3,
      1024 ** 4,
      4 * 1024 ** 2,
      null,
      null,
    ]);
  });

  it("reads those of a server, and leaves CDs and containers out", async () => {
    const drives = [
      { key: "scsi0:0", kind: "disk", size: "1G" },
      { key: "ide2", kind: "cdrom", size: "600M" },
    ];
    const fetchMock = vi.fn(() => Promise.resolve(new Response(JSON.stringify({ drives }))));
    vi.stubGlobal("fetch", fetchMock);
    const vm = {
      vmid: 1,
      name: "a",
      node: "n",
      state: "shutoff" as const,
      template: false,
      vcpus: 1,
      memory_mib: 512,
      container: false,
      movable: false,
      lock: "",
      tags: [],
    };
    const { result, rerender } = renderHook(
      ({ container }) => useRemoteDisks("esxi-1", { ...vm, container }),
      { initialProps: { container: false } },
    );
    await waitFor(() => expect(result.current).toEqual([{ name: "scsi0:0", bytes: 1024 ** 3 }]));
    rerender({ container: true });
    expect(result.current).toEqual([]);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("shows its disks, and says when a size is not known", async () => {
    const answer = (url: string) => {
      if (url.endsWith("/hardware")) return { disks: [{ target: "vda" }, { target: "vdb" }] };
      if (url.endsWith("/disks/vda")) return { capacity: 20 * 1024 ** 3 };
      if (url.endsWith("/linked-clones")) return { names: [] };
      return null;
    };
    vi.stubGlobal(
      "fetch",
      vi.fn((url: string) => {
        const body = answer(url);
        return Promise.resolve(new Response(JSON.stringify(body), { status: body ? 200 : 500 }));
      }),
    );
    render(<VmTab vm={makeVm({ name: "FW" })} onSettings={vi.fn()} />);
    const row = async (name: string) =>
      (await screen.findByText(`Disque dur (${name})`)).closest("tr")?.textContent;
    expect(await row("vda")).toContain("20 Go");
    expect(await row("vdb")).toContain("Taille inconnue");
  });
});

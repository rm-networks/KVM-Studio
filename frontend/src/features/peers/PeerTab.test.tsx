import { act, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { PeerInfo } from "../../api/client";
import "../../i18n";
import { PeersContext, type PeersActions } from "./peersContext";
import { PeerTab } from "./PeerTab";

const GIB = 1024 ** 3;
const peer = { id: "ab12", host: "atelier", port: 60443, user: "guest", connected: true };
const summary = {
  version: "1.2.5",
  cpu_model: "Some CPU",
  cpus: 16,
  cpu_cores: 8,
  cpu_percent: 12,
  memory_used: 4 * GIB,
  memory_total: 16 * GIB,
  disk_used: 100 * GIB,
  disk_total: 400 * GIB,
  uptime: 90061,
  storages: [{ name: "ISO", used: GIB, total: 2 * GIB }],
};

function show(active: boolean) {
  const actions = { connect: vi.fn(), create: vi.fn() } as unknown as PeersActions;
  return render(
    <PeersContext.Provider value={actions}>
      <PeerTab peer={peer as PeerInfo} active={active} />
    </PeersContext.Provider>,
  );
}

function answer(status: number, body: string) {
  const fetch = vi.fn<typeof globalThis.fetch>(() =>
    Promise.resolve(new Response(body, { status })),
  );
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

describe("PeerTab", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("shows how busy the other computer is", async () => {
    const fetch = answer(200, JSON.stringify(summary));
    show(true);
    expect(await screen.findByText("Some CPU")).toBeTruthy();
    expect(screen.getByText("4 sur 16 Go")).toBeTruthy();
    expect(screen.getByText("1 sur 2 Go")).toBeTruthy();
    expect(screen.getByText(/1\.2\.5/)).toBeTruthy();
    expect(fetch.mock.calls[0]?.[0]).toBe("/api/peers/ab12/api/host/summary");
  });

  it("asks nothing while the page is not shown", async () => {
    const fetch = answer(200, JSON.stringify(summary));
    show(false);
    await act(() => Promise.resolve());
    expect(fetch).not.toHaveBeenCalled();
  });

  it("says plainly that an older version does not tell", async () => {
    answer(404, "Not Found");
    show(true);
    expect(await screen.findByText(/antérieur à la version 1\.2\.5/)).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
  });
});

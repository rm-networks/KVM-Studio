import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Network, LabMap, Reservation } from "../../api/client";
import { NotificationProvider } from "../../components/Notifications";
import { NetworkEditor } from "./NetworkEditor";

const nat: Network = {
  name: "kvmnet8",
  kind: "nat",
  forward_mode: "nat",
  bridge: "kvmnet8",
  managed: true,
  active: true,
  autostart: true,
  persistent: true,
  subnet: "192.168.108.0/24",
  host_ip: "192.168.108.1",
  dhcp: { start: "192.168.108.128", end: "192.168.108.254" },
  gateway: "host",
  gateway_ip: null,
  vlans: false,
};
const MAC = "52:54:00:aa:bb:01";
const used: LabMap = {
  networks: [nat],
  vms: [
    {
      uuid: "1",
      name: "web",
      state: "running",
      folder: "",
      memory_mib: 1024,
      vcpus: 1,
      nics: [
        {
          network: "kvmnet8",
          mac: MAC,
          connected: true,
          model: "virtio",
          vlans: [],
          address: "",
          reserved: "",
        },
      ],
    },
  ],
  reservations: {},
  places: {},
};

function mockApi(map: LabMap) {
  let kept: Reservation[] = [];
  const calls: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((path: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      calls.push(`${method} ${path}`);
      let body: unknown = null;
      if (path === "/api/networks") body = [nat];
      else if (path === "/api/labs/map?folder=") body = map;
      else if (path.endsWith("/reservations")) {
        if (method === "PUT")
          kept = (JSON.parse(init?.body as string) as { reservations: Reservation[] }).reservations;
        else body = { reservations: kept };
      }
      return Promise.resolve(
        new Response(body ? JSON.stringify(body) : null, { status: body ? 200 : 204 }),
      );
    }),
  );
  return calls;
}

const show = () =>
  render(
    <NotificationProvider>
      <NetworkEditor onClose={() => undefined} />
    </NotificationProvider>,
  );

afterEach(() => vi.unstubAllGlobals());

describe("networks and the machines on them", () => {
  it("names the machines that prevent a removal, and removes nothing", async () => {
    const calls = mockApi(used);
    show();
    await screen.findAllByText("kvmnet8");
    fireEvent.click(screen.getByText("Supprimer le réseau"));
    expect(await screen.findByText("web")).toBeTruthy();
    expect(calls.some((c) => c.startsWith("DELETE"))).toBe(false);
  });

  it("removes an unused network once confirmed", async () => {
    const calls = mockApi({ ...used, vms: [] });
    show();
    await screen.findAllByText("kvmnet8");
    fireEvent.click(screen.getByText("Supprimer le réseau"));
    await screen.findByText(/Aucune machine virtuelle ne/);
    expect(calls).not.toContain("DELETE /api/networks/kvmnet8");
    fireEvent.click(screen.getAllByText("Supprimer le réseau").at(-1) as HTMLElement);
    await waitFor(() => expect(calls).toContain("DELETE /api/networks/kvmnet8"));
  });

  it("keeps an address for the card of a machine", async () => {
    mockApi(used);
    show();
    fireEvent.click(await screen.findByText("Réservations DHCP…"));
    fireEvent.change(await screen.findByLabelText("Carte réseau"), { target: { value: MAC } });
    fireEvent.change(screen.getByLabelText("Adresse IP"), { target: { value: "192.168.108.10" } });
    fireEvent.click(screen.getByText("Ajouter"));
    expect(await screen.findByLabelText("Retirer 192.168.108.10")).toBeTruthy();
  });
});

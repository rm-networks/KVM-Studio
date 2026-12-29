import { createEvent, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { api, type PeerInfo, type PveServer } from "../../api/client";
import { PeersContext, type PeersActions } from "../peers/peersContext";
import { PveContext, type PveActions } from "../pve/pveContext";
import { ServerTrees } from "./ServerTrees";

vi.mock("react-i18next", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));

const server = {
  id: "p",
  host: "pve.lan",
  username: "root@pam",
  port: 8006,
  connected: false,
  manager: "",
  through: "",
  hosts: [],
};
const pve = { servers: [server as unknown as PveServer], vms: new Map(), away: new Map() };
const peer = { id: "k", host: "desk.lan", port: 8443, connected: false };
const peers = { peers: [peer as PeerInfo], vms: new Map(), away: new Map() };

const show = () =>
  render(
    <PveContext.Provider value={pve as unknown as PveActions}>
      <PeersContext.Provider value={peers as unknown as PeersActions}>
        <ServerTrees localVms={null} active="" query="" runningOnly={false} onOpen={vi.fn()} />
      </PeersContext.Provider>
    </PveContext.Provider>,
  );

const level = (host: RegExp) =>
  screen.getByText(host).closest("[role=treeitem]")?.getAttribute("aria-level");

beforeEach(() => {
  vi.spyOn(api, "serverOrder").mockResolvedValue([]);
  vi.spyOn(api, "closedNodes").mockResolvedValue([]);
  vi.spyOn(api, "closeNodes").mockResolvedValue(undefined);
});
afterEach(() => vi.restoreAllMocks());

it("shows the servers in their folders, and closes one", async () => {
  vi.spyOn(api, "serverFolders").mockResolvedValue({ p: "Paris" });
  show();
  const folder = await screen.findByRole("button", { name: "Paris" });
  expect(level(/pve\.lan/)).toBe("2");
  fireEvent.click(folder);
  expect(screen.queryByText(/pve\.lan/)).toBeNull();
  expect(level(/desk\.lan/)).toBe("1");
});

it("files the server dropped on a folder", async () => {
  vi.spyOn(api, "serverFolders").mockResolvedValue({ p: "Paris" });
  const file = vi.spyOn(api, "fileServers").mockResolvedValue({ p: "Paris", k: "Paris" });
  show();
  const folder = await screen.findByRole("button", { name: "Paris" });
  const type = "application/x-kvmstudio-server";
  fireEvent.drop(folder, { dataTransfer: { types: [type], getData: () => "k" } });
  expect(file).toHaveBeenCalledWith(["k"], "Paris");
  await waitFor(() => expect(level(/desk\.lan/)).toBe("2"));
});

/** jsdom has no DragEvent: the position is put on the event by hand. */
function drag(kind: "dragOver" | "drop", on: Element, clientY: number) {
  const type = "application/x-kvmstudio-server";
  const event = createEvent[kind](on, { dataTransfer: { types: [type], getData: () => "k" } });
  Object.defineProperty(event, "clientY", { value: clientY });
  fireEvent(on, event);
}

const shownServers = () =>
  screen.getAllByText(/\.lan/).map((label) => label.textContent?.split(" ")[0]);

it("puts a server above another one, whatever its kind", async () => {
  vi.spyOn(api, "serverFolders").mockResolvedValue({});
  const save = vi.spyOn(api, "orderServers").mockResolvedValue(undefined);
  show();
  await waitFor(() => expect(shownServers()).toEqual(["pve.lan", "desk.lan"]));
  const row = screen.getByText(/pve\.lan/);
  drag("dragOver", row, -1);
  expect(row.closest(".server-place")?.className).toContain("drop-before");
  drag("drop", row, -1);
  await waitFor(() => expect(shownServers()).toEqual(["desk.lan", "pve.lan"]));
  expect(save).toHaveBeenCalledWith(["k", "p"]);
});

it("takes the folder of the server it is dropped beside", async () => {
  vi.spyOn(api, "serverFolders").mockResolvedValue({ p: "Paris" });
  const file = vi.spyOn(api, "fileServers").mockResolvedValue({ p: "Paris", k: "Paris" });
  const save = vi.spyOn(api, "orderServers").mockResolvedValue(undefined);
  show();
  await screen.findByRole("button", { name: "Paris" });
  drag("drop", screen.getByText(/pve\.lan/), 1);
  await waitFor(() => expect(save).toHaveBeenCalledWith(["p", "k"]));
  expect(file).toHaveBeenCalledWith(["k"], "Paris");
});

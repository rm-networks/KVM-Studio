import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { api, type PeerInfo, type TaskInfo, type VmSummary, vmPath } from "../../api/client";
import { NotificationProvider } from "../../components/Notifications";
import "../../i18n";
import { ConnectDialog } from "../pve/ConnectDialog";
import { peerMenu, type PeersActions } from "./peersContext";
import { usePeers } from "./usePeers";

const peer: PeerInfo = {
  id: "ab12",
  host: "192.0.2.7",
  name: "",
  port: 60443,
  connected: true,
  user: "",
  saved: false,
};
const vm = { uuid: "u-1", name: "web", state: "running" } as VmSummary;

function answer(routes: Record<string, unknown>) {
  const calls: [string, string, unknown][] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((path: string, init: RequestInit) => {
      calls.push([
        init.method ?? "GET",
        path,
        init.body ? (JSON.parse(init.body as string) as unknown) : null,
      ]);
      const body = routes[`${init.method} ${path}`];
      return Promise.resolve(
        body === undefined
          ? new Response(null, { status: 204 })
          : new Response(JSON.stringify(body), { status: 200 }),
      );
    }),
  );
  return calls;
}

beforeEach(() => vi.useRealTimers());
afterEach(() => vi.unstubAllGlobals());

describe("another KVM Studio", () => {
  it("asks the peer for what belongs to its VMs", async () => {
    const running = { id: "t9", kind: "clone", state: "running", result: { vm: "u-1" } };
    const calls = answer({
      "GET /api/peers/ab12/api/vms": [vm],
      "POST /api/peers/ab12/api/vms/u-1/clone": running,
      "GET /api/peers/ab12/api/tasks/t9": running,
      "GET /api/vms": [vm],
    });
    const [there] = await api.listVms("kvm:ab12:");
    expect(there?.uuid).toBe("kvm:ab12:u-1");
    expect((await api.listVms())[0]?.uuid).toBe("u-1");
    await api.power("kvm:ab12:u-1", "pause");
    const task: TaskInfo = await api.cloneVm("kvm:ab12:u-1", {
      kind: "full",
      name: "b",
      folder: "",
    });
    expect([task.id, task.result.vm]).toEqual(["kvm:ab12:t9", "kvm:ab12:u-1"]);
    await api.task(task.id);
    await api.networks("kvm:ab12:u-1").catch(() => undefined);
    expect(calls.map(([method, path]) => `${method} ${path}`)).toEqual([
      "GET /api/peers/ab12/api/vms",
      "GET /api/vms",
      "POST /api/peers/ab12/api/vms/u-1/power/pause",
      "POST /api/peers/ab12/api/vms/u-1/clone",
      "GET /api/peers/ab12/api/tasks/t9",
      "GET /api/peers/ab12/api/networks",
    ]);
    // A name made up by a peer stays inside the path of that peer.
    expect(vmPath("kvm:ab12:../../sharing")).toBe("/api/peers/ab12/api/vms/..%2F..%2Fsharing");
  });

  it("signs in with an account of the other computer", async () => {
    const calls = answer({ "POST /api/peers": peer, "GET /api/keyring": { available: false } });
    const done = vi.fn();
    render(<ConnectDialog onConnected={() => {}} onPeer={done} onClose={() => {}} />);
    fireEvent.click(screen.getByLabelText("KVM Studio d'un autre ordinateur"));
    expect(screen.getByLabelText("Nom d'utilisateur")).toHaveProperty("value", "guest");
    fireEvent.change(screen.getByLabelText("Nom d'utilisateur"), { target: { value: "lea" } });
    fireEvent.change(screen.getByLabelText("Serveur"), { target: { value: "192.0.2.7" } });
    fireEvent.change(screen.getByLabelText("Mot de passe"), { target: { value: "secret" } });
    fireEvent.click(screen.getByRole("button", { name: "Se connecter" }));
    await waitFor(() => expect(done).toHaveBeenCalledWith(peer));
    expect(calls.find(([method]) => method === "POST")?.[2]).toEqual({
      host: "192.0.2.7",
      port: 60443,
      user: "lea",
      password: "secret",
      accepted_fingerprint: null,
      remember: null,
    });
  });

  it("connects with the password the keyring holds", async () => {
    const calls = answer({ "POST /api/peers": peer, "GET /api/keyring": { available: true } });
    const done = vi.fn();
    const known = { ...peer, connected: false, saved: true };
    render(<ConnectDialog peer={known} onConnected={() => {}} onPeer={done} onClose={() => {}} />);
    expect(await screen.findByLabelText("Retenir le mot de passe")).toHaveProperty("checked", true);
    expect(screen.getByLabelText("Mot de passe")).toHaveProperty("value", "");
    fireEvent.click(screen.getByRole("button", { name: "Se connecter" }));
    await waitFor(() => expect(done).toHaveBeenCalled());
    const sent = calls.find(([method]) => method === "POST")?.[2];
    expect(sent).toMatchObject({ password: "", remember: true });
  });

  it("lists the VMs of the connected peers", async () => {
    answer({ "GET /api/peers": [peer], "GET /api/peers/ab12/api/vms": [vm] });
    let seen: PeersActions | null = null;
    function Probe() {
      const { peers } = usePeers({ enabled: true, openTab: () => {}, askPassword: () => {} });
      seen = peers;
      return <p>{peers?.vms.get("ab12")?.map((v) => v.name)}</p>;
    }
    render(
      <NotificationProvider>
        <Probe />
      </NotificationProvider>,
    );
    expect(await screen.findByText("web")).toBeTruthy();
    const labels = (p: PeerInfo) =>
      peerMenu(p, seen as unknown as PeersActions, (key) => key).flatMap((e) =>
        "label" in e ? [e.label] : [],
      );
    expect(labels(peer)).toEqual(["menu.newVm", "pve.disconnect", "menu.rename", "pve.forget"]);
    expect(labels({ ...peer, connected: false })).toEqual([
      "pve.connect",
      "menu.rename",
      "pve.forget",
    ]);
    await act(() => Promise.resolve());
  });
});

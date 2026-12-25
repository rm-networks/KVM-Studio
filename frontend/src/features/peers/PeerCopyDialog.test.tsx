import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { PeerInfo, VmSummary } from "../../api/client";
import { PeerCopyDialog } from "./PeerCopyDialog";

const peer: PeerInfo = {
  id: "ab12",
  host: "bureau",
  name: "",
  port: 60443,
  connected: true,
  user: "",
  saved: false,
};
const vm = { uuid: "u1", name: "Web", state: "shutoff" } as VmSummary;

function mockApi(names: string[]) {
  const sent: { path: string; body: unknown }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((path: string, init?: RequestInit) => {
      if (init?.method === "POST") sent.push({ path, body: JSON.parse(init.body as string) });
      const answer = path.endsWith("/library")
        ? { root: "/x", folders: ["Labo"] }
        : path.endsWith("/networks")
          ? [
              { name: "br0", managed: false },
              { name: "kvmnet8", managed: true },
            ]
          : path.endsWith("/vms")
            ? names.map((name, i) => ({ uuid: `v${i}`, name }))
            : { id: "t", kind: "x", state: "running", progress: 0, result: {} };
      return Promise.resolve(new Response(JSON.stringify(answer), { status: 200 }));
    }),
  );
  return sent;
}

afterEach(() => vi.unstubAllGlobals());

describe("PeerCopyDialog", () => {
  it("sends a VM to a folder and a network of the other computer", async () => {
    const sent = mockApi([]);
    render(<PeerCopyDialog vm={vm} to={[peer]} onDone={vi.fn()} onClose={vi.fn()} />);
    fireEvent.change(await screen.findByLabelText("Dossier"), { target: { value: "Labo" } });
    // Only the networks a guest may use there.
    expect(screen.queryByRole("option", { name: "br0" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Copier" }));
    await waitFor(() =>
      expect(sent).toEqual([
        {
          path: "/api/peers/ab12/upload",
          body: { name: "Web", folder: "Labo", network: "kvmnet8", uuid: "u1" },
        },
      ]),
    );
  });

  it("brings a VM here by the id its computer knows, under a free name", async () => {
    const sent = mockApi(["Web"]);
    const remote = { ...vm, uuid: "kvm:ab12:u9" };
    render(<PeerCopyDialog vm={remote} to="here" from={peer} onDone={vi.fn()} onClose={vi.fn()} />);
    await screen.findByLabelText("Dossier");
    expect(screen.getByRole("button", { name: "Copier" })).toHaveProperty("disabled", true);
    fireEvent.change(screen.getByDisplayValue("Web"), { target: { value: "Web 2" } });
    fireEvent.click(screen.getByRole("button", { name: "Copier" }));
    await waitFor(() => expect(sent[0]?.path).toBe("/api/peers/ab12/download"));
    expect(sent[0]?.body).toMatchObject({ uuid: "u9", name: "Web 2" });
  });
});

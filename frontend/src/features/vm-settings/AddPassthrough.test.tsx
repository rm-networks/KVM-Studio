import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { NotificationProvider } from "../../components/Notifications";
import "../../i18n";
import { AddFolderDialog } from "./AddFolderDialog";
import { AddPciDialog } from "./AddPciDialog";

function answer(body: unknown) {
  const sent: [string, string, unknown][] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((path: string, init?: RequestInit) => {
      if (init?.method === "POST") sent.push(["POST", path, JSON.parse(init.body as string)]);
      return Promise.resolve(new Response(JSON.stringify(body)));
    }),
  );
  return sent;
}

afterEach(() => vi.unstubAllGlobals());

describe("devices and folders of this computer", () => {
  it("names a shared folder after itself, in a way the guest can mount", async () => {
    const sent = answer({ name: "Etenotes", path: "/x", read_only: true, as_root: false });
    const added = vi.fn();
    render(
      <NotificationProvider>
        <AddFolderDialog uuid="u1" onAdded={added} onCancel={() => undefined} />
      </NotificationProvider>,
    );
    const share = screen.getByRole<HTMLButtonElement>("button", { name: "Partager" });
    expect(share.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Dossier de cet ordinateur"), {
      target: { value: "/home/me/Été notes" },
    });
    const name = screen.getByLabelText("Nom dans la machine virtuelle");
    expect(name).toHaveProperty("value", "Etenotes");
    fireEvent.change(name, { target: { value: "a,b" } });
    expect(share.disabled).toBe(true);
    fireEvent.change(name, { target: { value: "notes" } });
    fireEvent.click(screen.getByLabelText("Lecture seule"));
    fireEvent.click(share);
    await waitFor(() => expect(added).toHaveBeenCalled());
    expect(sent).toEqual([
      [
        "POST",
        "/api/vms/u1/passthrough/folders",
        { name: "notes", path: "/home/me/Été notes", read_only: true },
      ],
    ]);
  });

  it("offers only the PCI groups this computer does not use", async () => {
    const device = (address: string, name: string) => ({ address, name, kind: "other" });
    const sent = answer([
      { id: 4, devices: [device("0000:00:1b.0", "Audio")], in_use: [], vms: ["web"] },
      { id: 10, devices: [device("0000:00:12.0", "Réseau")], in_use: ["ens18"], vms: [] },
    ]);
    const added = vi.fn();
    render(<AddPciDialog uuid="u1" onAdded={added} onCancel={() => undefined} />);
    const audio = await screen.findByLabelText<HTMLInputElement>(/Audio/);
    expect(screen.getByLabelText<HTMLInputElement>(/Réseau/).disabled).toBe(true);
    expect(screen.getByText("Utilisé par cet ordinateur : ens18")).toBeTruthy();
    fireEvent.click(audio);
    fireEvent.click(screen.getByRole("button", { name: "Ajouter" }));
    await waitFor(() => expect(added).toHaveBeenCalled());
    expect(sent).toEqual([["POST", "/api/vms/u1/passthrough/pci", { group: 4 }]]);
  });

  it("says what to turn on when nothing can be given", async () => {
    answer([]);
    render(<AddPciDialog uuid="u1" onAdded={() => undefined} onCancel={() => undefined} />);
    expect(await screen.findByText(/Activez VT-d/)).toBeTruthy();
  });
});

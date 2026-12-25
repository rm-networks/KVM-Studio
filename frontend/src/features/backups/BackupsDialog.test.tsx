import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { VmBackups, VmSummary } from "../../api/client";
import { BackupsDialog } from "./BackupsDialog";

const vm = { uuid: "u", name: "web", state: "shutoff" } as VmSummary;
const FILE = "/mnt/usb/web/web-20261224-010203.ova";
const found: VmBackups = {
  settings: { folder: "/mnt/usb", every: null, keep: 5 },
  backups: [{ file: FILE, created: 1798070000, size: 2_000_000, scheduled: true, missing: [] }],
  free: 5_000_000_000,
};

function mockApi(answer: VmBackups) {
  const calls: { method: string; path: string; body: unknown }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((path: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      calls.push({ method, path, body: init?.body ? JSON.parse(init.body as string) : null });
      const body = method === "GET" ? JSON.stringify(answer) : null;
      return Promise.resolve(new Response(body, { status: body ? 200 : 204 }));
    }),
  );
  return calls;
}

afterEach(() => vi.unstubAllGlobals());

describe("BackupsDialog", () => {
  it("asks before it deletes a backup", async () => {
    const calls = mockApi(found);
    render(<BackupsDialog vm={vm} onRestore={vi.fn()} onClose={vi.fn()} />);
    fireEvent.click(await screen.findByText("Planifiée"));
    fireEvent.click(screen.getByRole("button", { name: "Supprimer" }));
    await screen.findByText(FILE);
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);
    fireEvent.click(screen.getAllByRole("button", { name: "Supprimer" }).at(-1) as HTMLElement);
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE")).toBe(true));
  });

  it("restores through the import, and keeps the other settings when one changes", async () => {
    const calls = mockApi(found);
    const onRestore = vi.fn();
    render(<BackupsDialog vm={vm} onRestore={onRestore} onClose={vi.fn()} />);
    fireEvent.change(await screen.findByLabelText("Fréquence"), { target: { value: "week" } });
    await waitFor(() =>
      expect(calls.find((c) => c.method === "PUT")?.body).toEqual({
        folder: "/mnt/usb",
        every: "week",
        keep: 5,
      }),
    );
    fireEvent.click(await screen.findByText("Planifiée"));
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Restaurer…" })).toHaveProperty("disabled", false),
    );
    fireEvent.click(screen.getByRole("button", { name: "Restaurer…" }));
    expect(onRestore).toHaveBeenCalledWith(FILE);
  });

  it("offers nothing before a folder is chosen", async () => {
    mockApi({ settings: { folder: "", every: null, keep: 5 }, backups: [], free: null });
    render(<BackupsDialog vm={vm} onRestore={vi.fn()} onClose={vi.fn()} />);
    await screen.findByText("Aucun dossier choisi");
    expect(screen.queryByText("Sauvegarder maintenant")).toBeNull();
  });
});

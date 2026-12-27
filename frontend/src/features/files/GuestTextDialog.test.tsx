import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { GuestTextDialog } from "./GuestTextDialog";

const PATH = "/api/esxi/servers/esxi-1/vms/4/clipboard";

afterEach(() => vi.unstubAllGlobals());

it("carries text to the clipboard of the guest, and back", async () => {
  const asked: [string, unknown][] = [];
  const write = vi.fn(() => Promise.resolve());
  vi.stubGlobal("pywebview", {
    api: { read_clipboard: () => Promise.resolve("from here"), write_clipboard: write },
  });
  vi.stubGlobal(
    "fetch",
    vi.fn((path: string, init: RequestInit) => {
      asked.push([path, JSON.parse(init.body as string)]);
      return Promise.resolve(
        path.endsWith("/send")
          ? new Response(null, { status: 204 })
          : new Response(JSON.stringify({ text: "from there" })),
      );
    }),
  );
  render(<GuestTextDialog name="web" server="esxi-1" vmid={4} tab="t" onClose={() => {}} />);
  const text = screen.getByLabelText<HTMLTextAreaElement>("Texte");
  await waitFor(() => expect(text.value).toBe("from here"));
  const send = screen.getByRole<HTMLButtonElement>("button", {
    name: "Copier vers la machine virtuelle",
  });
  expect(send.disabled).toBe(true);
  fireEvent.change(screen.getByLabelText("Nom d'utilisateur dans l'invité"), {
    target: { value: "lea" },
  });
  fireEvent.change(screen.getByLabelText("Mot de passe dans l'invité"), {
    target: { value: "pw" },
  });
  fireEvent.click(send);
  await screen.findByText("Le texte est dans le presse-papiers de la machine virtuelle.");

  fireEvent.click(screen.getByRole("button", { name: "Copier depuis la machine virtuelle" }));
  await screen.findByText("Le texte est dans le presse-papiers de cet ordinateur.");
  expect(text.value).toBe("from there");
  expect(write).toHaveBeenCalledWith("from there");
  const account = { user: "lea", password: "pw" };
  expect(asked).toEqual([
    [`${PATH}/send`, { ...account, text: "from here" }],
    [`${PATH}/fetch`, account],
  ]);
});

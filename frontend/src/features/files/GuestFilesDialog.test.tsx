import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError, type TaskInfo } from "../../api/client";
import { GuestFilesDialog } from "./GuestFilesDialog";

const refused = () => Promise.reject(new ApiError(409, "guest.file_exists", "/srv/a.txt"));

/** The window's own dialogs, which give these paths one after the other. */
function pick(file: string, folder: string) {
  vi.stubGlobal("pywebview", {
    api: {
      choose_file: () => Promise.resolve(file),
      choose_folder: () => Promise.resolve(folder),
    },
  });
}

afterEach(() => vi.unstubAllGlobals());

const NOBODY = { user: "", password: "" };

describe("GuestFilesDialog", () => {
  it("sends files and folders together, and asks before it replaces", async () => {
    pick("/home/me/a.txt", "/home/me/projet");
    const send = vi.fn(refused);
    render(
      <GuestFilesDialog name="web" access={{ send, fetch: vi.fn(refused) }} onClose={vi.fn()} />,
    );
    const copy = screen.getByRole("button", { name: "Copier" });
    expect(copy).toHaveProperty("disabled", true);
    fireEvent.click(screen.getByText("Ajouter un fichier…"));
    await screen.findByText("/home/me/a.txt");
    fireEvent.click(screen.getByText("Ajouter un dossier…"));
    await screen.findByText("/home/me/projet");
    fireEvent.change(screen.getByLabelText("Dossier de la machine virtuelle"), {
      target: { value: "/srv" },
    });
    fireEvent.click(copy);
    fireEvent.click(await screen.findByRole("button", { name: "Remplacer" }));
    const paths = ["/home/me/a.txt", "/home/me/projet"];
    await waitFor(() => expect(send).toHaveBeenLastCalledWith(paths, "/srv", true, NOBODY));
    expect(send).toHaveBeenNthCalledWith(1, paths, "/srv", false, NOBODY);
  });

  it("fetches one file per line", async () => {
    const fetch = vi.fn(refused);
    render(
      <GuestFilesDialog name="web" access={{ send: vi.fn(refused), fetch }} onClose={vi.fn()} />,
    );
    fireEvent.click(screen.getByLabelText("De la machine virtuelle vers cet ordinateur"));
    fireEvent.change(screen.getByLabelText(/un par ligne/), {
      target: { value: "/etc/fstab\n\n /etc/hosts \n" },
    });
    fireEvent.change(screen.getByLabelText("Dossier de cet ordinateur"), {
      target: { value: "/home/me" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Copier" }));
    await waitFor(() =>
      expect(fetch).toHaveBeenCalledWith(["/etc/fstab", "/etc/hosts"], "/home/me", NOBODY),
    );
  });

  it("asks for an account of the guest once, where the server wants one", async () => {
    const task = { id: "t", kind: "guest_files", state: "done", result: {} } as unknown as TaskInfo;
    const fetch = vi.fn(() => Promise.resolve(task));
    const access = { send: vi.fn(refused), fetch, account: "esxi-1/7" };
    const open = () => {
      const shown = render(<GuestFilesDialog name="web" access={access} onClose={vi.fn()} />);
      fireEvent.click(screen.getByLabelText("De la machine virtuelle vers cet ordinateur"));
      fireEvent.change(screen.getByLabelText(/un par ligne/), { target: { value: "/etc/fstab" } });
      fireEvent.change(screen.getByLabelText("Dossier de cet ordinateur"), {
        target: { value: "/home/me" },
      });
      return shown;
    };
    const { unmount } = open();
    const copy = screen.getByRole("button", { name: "Copier" });
    expect(copy).toHaveProperty("disabled", true);
    fireEvent.change(screen.getByLabelText(/Utilisateur|utilisateur/), {
      target: { value: "lea" },
    });
    fireEvent.change(screen.getByLabelText(/Mot de passe/), { target: { value: "pw" } });
    fireEvent.click(copy);
    const account = { user: "lea", password: "pw" };
    await waitFor(() => expect(fetch).toHaveBeenCalledWith(["/etc/fstab"], "/home/me", account));
    unmount();
    open(); // the same VM again: what was typed is still there
    fireEvent.click(screen.getByRole("button", { name: "Copier" }));
    await waitFor(() => expect(fetch).toHaveBeenCalledTimes(2));
    expect(JSON.stringify({ ...localStorage, ...sessionStorage })).not.toContain("pw");
  });
});

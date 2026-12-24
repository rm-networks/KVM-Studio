import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import "../../i18n";
import { api, type LibraryInfo, type ProfileInfo } from "../../api/client";
import { EasyInstallDialog } from "./EasyInstallDialog";

vi.mock("../iso-picker/IsoPicker", () => ({
  IsoPicker: ({ onPick }: { onPick: (path: string) => void }) => (
    <button type="button" onClick={() => onPick("/iso/server.iso")}>
      pick
    </button>
  ),
}));

afterEach(() => vi.restoreAllMocks());

const type = (label: string, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } });

describe("easy install", () => {
  it("installs what the image holds, once both passwords are the same", async () => {
    const profile = { id: "windows-server", memory_mib: 4096, vcpus: 2, disk_gib: 60, nics: 1 };
    vi.spyOn(api, "profiles").mockResolvedValue([profile as ProfileInfo]);
    vi.spyOn(api, "networks").mockResolvedValue([]);
    vi.spyOn(api, "easyRegions").mockResolvedValue(["en-US", "fr-FR"]);
    vi.spyOn(api, "easyMedia").mockResolvedValue({
      system: "windows-server",
      name: "Windows Server",
      editions: [
        { index: 1, name: "Standard" },
        { index: 2, name: "Standard (Desktop Experience)" },
      ],
      guest_tools: false,
    });
    const install = vi.spyOn(api, "easyInstall").mockResolvedValue({ uuid: "u" });
    const created = vi.fn();
    render(
      <EasyInstallDialog
        library={{ root: "/vm", folders: [] } as unknown as LibraryInfo}
        vms={[]}
        onCreated={created}
        onClose={() => {}}
      />,
    );
    fireEvent.click(await screen.findByText("Choisir…"));
    await waitFor(() => expect(api.easyRegions).toHaveBeenCalled());
    fireEvent.click(screen.getByText("pick"));
    await screen.findByText("Windows Server reconnu");
    expect(screen.getByText(/outils invité ne seront pas installés/)).toBeTruthy();

    type("Compte à créer", "lab");
    type("Mot de passe", "Un-Mot-2-Passe");
    type("Mot de passe à nouveau", "autre");
    const button = screen.getByText<HTMLButtonElement>("Installer");
    expect(button.disabled).toBe(true);
    expect(screen.getByText("Les deux mots de passe sont différents.")).toBeTruthy();
    type("Mot de passe à nouveau", "Un-Mot-2-Passe");
    fireEvent.click(button);
    await waitFor(() => expect(created).toHaveBeenCalledWith("u", "Windows Server"));
    expect(install.mock.calls[0]?.[0]).toMatchObject({ edition: 2, user: "lab", ssh: false });
  });
});

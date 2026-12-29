import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { api, type PveAccess, type PveServer } from "../../api/client";
import { AccessPanel } from "./AccessPanel";

const server: PveServer = {
  id: "s1",
  host: "pve.lan",
  name: "",
  port: 8006,
  username: "adm@pve!studio",
  connected: true,
  saved: false,
  manager: "",
  hosts: [],
  through: "",
};
const access: PveAccess = {
  pools: [
    { id: "tp", comment: "" },
    { id: "vide", comment: "" },
  ],
  members: [{ vmid: 100, name: "web", pool: "tp" }],
  users: [
    { id: "adm@pve", enabled: true, comment: "" },
    { id: "lea@pve", enabled: true, comment: "" },
    { id: "root@pam", enabled: true, comment: "" },
  ],
  roles: ["Administrator", "PVEVMUser"],
  permissions: [
    { path: "/pool/tp", kind: "user", who: "lea@pve", role: "PVEVMUser", propagate: true },
  ],
};

afterEach(() => vi.restoreAllMocks());

describe("AccessPanel", () => {
  it("leaves root and the account signed in alone, and a pool that is not empty", async () => {
    vi.spyOn(api, "pveAccess").mockResolvedValue(access);
    render(<AccessPanel server={server} />);
    const row = async (name: string) => {
      const line = (await screen.findByRole("cell", { name })).closest("tr");
      return within(line ?? document.body);
    };
    expect((await row("root@pam")).getByRole("checkbox")).toHaveProperty("disabled", true);
    expect((await row("adm@pve")).queryByRole("button")).toBeNull();
    expect((await row("tp")).getByRole("button", { name: "Supprimer…" })).toHaveProperty(
      "disabled",
      true,
    );
  });

  it("only withdraws a role once confirmed", async () => {
    vi.spyOn(api, "pveAccess").mockResolvedValue(access);
    const set = vi.spyOn(api, "pveSetPermission").mockResolvedValue(undefined);
    render(<AccessPanel server={server} />);
    fireEvent.click(await screen.findByRole("button", { name: "Retirer…" }));
    expect(set).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Retirer la permission" }));
    await waitFor(() => expect(set).toHaveBeenCalledWith("s1", access.permissions[0], false));
  });

  it("gives a role on a pool", async () => {
    vi.spyOn(api, "pveAccess").mockResolvedValue(access);
    const set = vi.spyOn(api, "pveSetPermission").mockResolvedValue(undefined);
    render(<AccessPanel server={server} />);
    fireEvent.click(await screen.findByRole("button", { name: "Ajouter une permission…" }));
    fireEvent.change(screen.getByLabelText("Utilisateur"), { target: { value: "lea@pve" } });
    fireEvent.click(screen.getByRole("button", { name: "OK" }));
    await waitFor(() =>
      expect(set).toHaveBeenCalledWith(
        "s1",
        { path: "/pool/tp", kind: "user", who: "lea@pve", role: "PVEVMUser", propagate: true },
        true,
      ),
    );
  });
});

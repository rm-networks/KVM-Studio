import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError, api, type SetupStatus } from "../../api/client";
import * as drivers from "../../components/useDriver";
import { ErrorMessage } from "../../components/ErrorMessage";
import "../../i18n";
import { SystemCheckDialog } from "./SystemCheckDialog";

const refused = {
  libvirt_group: "not_member",
  user: "lea",
  checks: [{ id: "libvirt", level: "fail", detail: "Permission denied" }],
} as unknown as SetupStatus;
const fine = {
  ...refused,
  libvirt_group: "member",
  checks: [{ id: "libvirt", level: "ok", detail: "libvirt 12" }],
} as unknown as SetupStatus;

afterEach(() => vi.restoreAllMocks());

describe("SystemCheckDialog", () => {
  it("repairs the access to libvirt and says so", async () => {
    vi.spyOn(api, "setup").mockResolvedValueOnce(refused).mockResolvedValue(fine);
    const join = vi.spyOn(api, "joinLibvirtGroup").mockResolvedValue({ libvirt_group: "member" });
    const repaired = vi.fn();
    render(<SystemCheckDialog onRepaired={repaired} onClose={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: "Réparer" }));
    await waitFor(() => expect(repaired).toHaveBeenCalled());
    expect(join).toHaveBeenCalledTimes(1);
    expect(screen.getByText(/libvirt joignable/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Réparer" })).toBeNull();
  });

  it("shows why the repair failed, and can be tried again", async () => {
    vi.spyOn(api, "setup").mockResolvedValue(refused);
    vi.spyOn(api, "joinLibvirtGroup").mockRejectedValue(new ApiError(403, "helper.denied", "no"));
    const repaired = vi.fn();
    render(<SystemCheckDialog onRepaired={repaired} onClose={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: "Réparer" }));
    await waitFor(() => expect(document.querySelector(".error-message")).toBeTruthy());
    expect(repaired).not.toHaveBeenCalled();
    expect(await screen.findByRole("button", { name: "Réparer" })).toBeTruthy();
  });

  it("has nothing to repair when all is well", async () => {
    vi.spyOn(api, "setup").mockResolvedValue(fine);
    render(<SystemCheckDialog onRepaired={() => {}} onClose={() => {}} />);
    await screen.findByText(/libvirt joignable/);
    expect(screen.queryByRole("button", { name: "Réparer" })).toBeNull();
  });

  it("installs Npcap where it is missing, then looks again", async () => {
    const check = (level: string) =>
      ({ ...fine, checks: [{ id: "npcap", level, detail: "" }] }) as unknown as SetupStatus;
    vi.spyOn(api, "setup").mockResolvedValueOnce(check("warn")).mockResolvedValue(check("ok"));
    const install = vi.spyOn(drivers, "useDriver").mockReturnValue((_driver, done) => done?.());
    render(<SystemCheckDialog onRepaired={() => {}} onClose={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: /Npcap/ }));
    await screen.findByText(/Npcap prêt/);
    expect(install).toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: /Npcap/ })).toBeNull();
  });

  it("is offered with the error", () => {
    const repair = vi.fn();
    const error = new ApiError(503, "libvirt.no_access", "Permission denied");
    render(<ErrorMessage error={error} onRepair={repair} />);
    fireEvent.click(screen.getByRole("button", { name: "Vérifier et réparer…" }));
    expect(repair).toHaveBeenCalled();
  });
});

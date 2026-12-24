import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { LabVm } from "../../api/client";
import { LabDialog } from "./LabDialog";

const vm = (name: string, patch: Partial<LabVm> = {}): LabVm => ({
  uuid: name,
  name,
  folder: "AD",
  state: "shutoff",
  rank: null,
  pause: 0,
  ...patch,
});

afterEach(() => vi.unstubAllGlobals());

describe("LabDialog", () => {
  it("keeps the rank and the pause of each machine", async () => {
    let saved: unknown = null;
    vi.stubGlobal(
      "fetch",
      vi.fn((_path: string, init?: RequestInit) => {
        if (init?.method === "PUT") {
          saved = JSON.parse(init.body as string);
          return Promise.resolve(new Response(null, { status: 204 }));
        }
        const found = [vm("DC", { rank: 1, pause: 45 }), vm("Client")];
        return Promise.resolve(new Response(JSON.stringify(found), { status: 200 }));
      }),
    );
    const onClose = vi.fn();
    render(<LabDialog folder="AD" title="Ordre" onClose={onClose} />);
    // A pause set elsewhere stays among the choices.
    expect(await screen.findByLabelText("Pause ensuite, DC")).toHaveProperty("value", "45");
    fireEvent.change(screen.getByLabelText("Rang, Client"), { target: { value: "2" } });
    fireEvent.click(screen.getByText("OK"));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(saved).toEqual({
      vms: [
        { uuid: "DC", rank: 1, pause: 45 },
        { uuid: "Client", rank: 2, pause: 0 },
      ],
    });
  });
});

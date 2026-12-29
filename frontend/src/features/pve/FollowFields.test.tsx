import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { makeVm } from "../../test/fixtures";
import { FollowFields } from "./FollowFields";

afterEach(() => vi.unstubAllGlobals());

describe("FollowFields", () => {
  it("names the snapshots whose memory stays behind, before the copy", async () => {
    const fetched = vi.fn(() =>
      Promise.resolve(
        new Response(
          JSON.stringify([
            { name: "froid", state: "shutoff" },
            { name: "chaud", label: "Avant", state: "running" },
          ]),
        ),
      ),
    );
    vi.stubGlobal("fetch", fetched);
    const fields = (taken: boolean) => (
      <FollowFields
        sources={[{ local: makeVm({ uuid: "u1", name: "FW" }) }]}
        running={false}
        snapshots={taken}
        onSnapshots={() => undefined}
      />
    );
    const { rerender } = render(fields(true));
    expect(await screen.findByText(/n'est pas copiée : Avant\./)).toBeTruthy();
    // Left there, they lose nothing.
    rerender(fields(false));
    await waitFor(() => expect(screen.queryByText(/n'est pas copiée/)).toBeNull());
    expect(fetched).toHaveBeenCalledTimes(1);
  });
});

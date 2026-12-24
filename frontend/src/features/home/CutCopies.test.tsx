import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import "../../i18n";
import { CutCopies } from "./CutCopies";

afterEach(() => vi.unstubAllGlobals());

it("takes a copy up with the request it had, and asks before giving it up", async () => {
  const copy = {
    id: "c1",
    kind: "pve_upload",
    path: "/api/pve/servers/s/upload",
    body: { name: "Web" },
    target: "Web",
    since: 1,
  };
  const asked: string[] = [];
  let left = [copy];
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init: RequestInit) => {
      asked.push(`${init.method} ${url} ${typeof init.body === "string" ? init.body : ""}`);
      if (init.method === "DELETE") left = [];
      const answer = init.method === "GET" ? left : { id: "t", state: "running" };
      return Promise.resolve(new Response(JSON.stringify(answer)));
    }),
  );
  render(<CutCopies />);
  fireEvent.click(await screen.findByRole("button", { name: "Reprendre" }));
  await waitFor(() =>
    expect(asked).toContain('POST /api/pve/servers/s/upload?resume=c1 {"name":"Web"}'),
  );
  fireEvent.click(screen.getByRole("button", { name: "Abandonner…" }));
  expect(asked.some((line) => line.startsWith("DELETE"))).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: "Abandonner" }));
  await waitFor(() => expect(screen.queryByText("Web")).toBeNull());
  expect(asked).toContain("DELETE /api/copies/unfinished/c1 ");
});

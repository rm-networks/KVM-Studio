import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeAll, expect, it, vi } from "vitest";

import { api, type Finding } from "../../api/client";
import i18n from "../../i18n";
import { DiagnosisDialog } from "./DiagnosisDialog";

beforeAll(() => i18n.changeLanguage("en"));
afterEach(() => vi.restoreAllMocks());

it("says what was found and what to do, then tries another computer", async () => {
  const found: Finding[] = [
    { part: "host", status: "ok", code: "gateway.ok", about: "10.0.0.1", detail: "0.5 ms" },
    { part: "networks", status: "fail", code: "net.overlap", about: "Lab", detail: "eth0" },
  ];
  const ask = vi.spyOn(api, "diagnoseNetworks").mockResolvedValue(found);
  render(<DiagnosisDialog onClose={vi.fn()} />);
  await screen.findByText(/10\.0\.0\.1 answers in 0\.5 ms/);
  expect(screen.getByRole("img", { name: "Problem" })).toBeTruthy();
  expect(screen.getByText(/Give the virtual network another subnet/)).toBeTruthy();

  const run = await screen.findByRole("button", { name: "Run Again" });
  fireEvent.change(screen.getByLabelText("Port"), { target: { value: "22" } });
  expect((run as HTMLButtonElement).disabled).toBe(true); // a port of nobody
  fireEvent.change(screen.getByLabelText("Also reach"), { target: { value: " nas.lan " } });
  fireEvent.click(run);
  await waitFor(() => expect(ask).toHaveBeenLastCalledWith({ host: "nas.lan", port: 22 }));
});

import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeAll, expect, it, vi } from "vitest";

import { api, type Diagnostics, type TaskInfo } from "../../api/client";
import en from "../../i18n/en.json";
import i18n from "../../i18n";
import { DiagnosticsDialog } from "./DiagnosticsDialog";
import { STOP_CODES, findStopCode } from "./stopCodes";

beforeAll(() => i18n.changeLanguage("en"));
afterEach(() => vi.restoreAllMocks());

const FOUND: Diagnostics = {
  findings: [
    { part: "host", status: "ok", code: "check.kvm", about: "", detail: "" },
    { part: "storage", status: "warn", code: "room.low", about: "/srv/vm", detail: "4.0 GB" },
    {
      part: "vms",
      status: "warn",
      code: "vm.blue_screen",
      about: "PC-1",
      detail: "0x0000007b|2026-12-20T10:11:12Z",
    },
  ],
  report: "KVM Studio diagnostics\n",
};

it("says what is wrong, why a Windows stopped, and what to do", async () => {
  vi.spyOn(api, "diagnostics").mockResolvedValue(FOUND);
  render(<DiagnosticsDialog onClose={vi.fn()} />);
  await screen.findByText("Only 4.0 GB free in /srv/vm");
  expect(screen.getByText("2 things to look at.")).toBeTruthy();
  expect(screen.getByText(/PC-1 stopped on a blue screen.*INACCESSIBLE_BOOT_DEVICE/)).toBeTruthy();
  expect(screen.getByText(/Put the disk back on SATA/)).toBeTruthy();
});

it("reads the disks as a task, then shows what came out", async () => {
  vi.spyOn(api, "diagnostics").mockResolvedValue({ ...FOUND, findings: [] });
  const done = { id: "t1", state: "done", result: FOUND } as unknown as TaskInfo;
  const check = vi.spyOn(api, "checkDisks").mockResolvedValue(done);
  render(<DiagnosticsDialog onClose={vi.fn()} />);
  await screen.findByText("Nothing to fix.");
  fireEvent.click(screen.getByRole("button", { name: "Check the Disks" }));
  await screen.findByText("2 things to look at.");
  expect(check).toHaveBeenCalledOnce();
});

it("explains a stop code typed by hand", async () => {
  vi.spyOn(api, "diagnostics").mockResolvedValue({ ...FOUND, findings: [] });
  render(<DiagnosticsDialog onClose={vi.fn()} />);
  await screen.findByText("Nothing to fix.");
  fireEvent.change(screen.getByLabelText("Stop code or name"), { target: { value: "0xEF" } });
  await waitFor(() => expect(screen.getByText(/CRITICAL_PROCESS_DIED/)).toBeTruthy());
});

it("finds a code however it is written, and has a text for each", () => {
  expect(findStopCode("7b")).toBe("0x0000007b");
  expect(findStopCode("0x0000007B")).toBe("0x0000007b");
  expect(findStopCode("Inaccessible boot device")).toBe("0x0000007b");
  expect(findStopCode("zz")).toBeNull();
  const texts = en.diagnostics.stop as Record<string, string>;
  for (const code of Object.keys(STOP_CODES)) expect(texts[code], code).toBeTruthy();
});

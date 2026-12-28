import { fireEvent, render, screen, within } from "@testing-library/react";
import i18next from "i18next";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { ActivityEntry, TaskInfo } from "../../api/client";
import { TaskTrackerContext } from "../../components/taskContext";
import { ActivityDialog } from "./ActivityDialog";
import { progressText, timeLeft } from "./progress";

const t = i18next.t.bind(i18next);
const GB = 1024 ** 3;
const copy: TaskInfo = {
  id: "t1",
  kind: "pve_upload",
  state: "running",
  progress: 0.4,
  step: "",
  result: {},
  error_code: null,
  error_detail: null,
  target: "",
  source: "",
  destination: "pve.lan",
  phase: "sending",
  done_bytes: GB,
  total_bytes: 4 * GB,
  speed: 100 * 1024 ** 2,
  seconds_left: 31,
};

afterEach(() => vi.unstubAllGlobals());

describe("progressText", () => {
  it("tells what is known, and nothing else", () => {
    const full = progressText(copy, t);
    for (const part of ["1 Go", "4 Go", "100 Mo/s", "35 s"]) expect(full).toContain(part);
    const start = progressText({ ...copy, speed: null, seconds_left: null }, t);
    expect(start).not.toContain("/s");
    expect(progressText({ ...copy, phase: "", done_bytes: null }, t)).not.toContain("GB");
  });

  it("rounds the time left", () => {
    expect(timeLeft(1, t)).toBe("5 s");
    expect(timeLeft(119, t)).toBe("2 min");
    expect(timeLeft(3 * 3600 + 120, t)).toBe("3 h 2 min");
  });
});

describe("ActivityDialog", () => {
  it("shows the copy under way, the log, and only the failures when asked", async () => {
    const entries: ActivityEntry[] = [
      {
        time: 2,
        kind: "vm.power",
        who: "10.0.0.7",
        target: "FW",
        detail: "poweroff",
        error: null,
        message: "",
      },
      {
        time: 1,
        kind: "vm.copy",
        who: "owner",
        target: "pve.lan",
        detail: "",
        error: "pve.unreachable",
        message: "pve.lan:8006: timed out",
      },
    ];
    vi.stubGlobal(
      "fetch",
      vi.fn(() => Promise.resolve(new Response(JSON.stringify(entries)))),
    );
    const cancel = vi.fn();
    const tasks = [{ info: copy, label: "Copie de FW", doneTitle: "", cancelling: false }];
    render(
      <TaskTrackerContext.Provider value={{ overall: null, tasks, track: () => {}, cancel }}>
        <ActivityDialog onClose={() => {}} />
      </TaskTrackerContext.Provider>,
    );
    const running = screen.getByText("Copie de FW").closest("section") as HTMLElement;
    expect(within(running).getByText(/pve\.lan/)).toBeTruthy();
    fireEvent.click(within(running).getByRole("button"));
    expect(cancel).toHaveBeenCalledWith("t1");
    expect(await screen.findByText("10.0.0.7")).toBeTruthy();
    fireEvent.click(screen.getByRole("checkbox"));
    expect(screen.queryByText("10.0.0.7")).toBeNull();
    expect(screen.getByText("pve.lan")).toBeTruthy();
  });
});

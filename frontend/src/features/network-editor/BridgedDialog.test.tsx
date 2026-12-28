import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { api, ApiError, type HostCard, type TaskInfo } from "../../api/client";
import { TaskTrackerContext } from "../../components/taskContext";
import "../../i18n";
import { BridgedDialog } from "./BridgedDialog";

const CARD: HostCard = {
  name: "Ethernet",
  description: "Intel I219",
  wireless: false,
  connected: true,
  default: true,
} as HostCard;

describe("bridged network", () => {
  afterEach(() => vi.restoreAllMocks());

  it("installs the driver Windows needs, then lists the adapters", async () => {
    const cards = vi
      .spyOn(api, "hostCards")
      .mockRejectedValueOnce(new ApiError(501, "net.needs_npcap", ""))
      .mockResolvedValue([CARD]);
    const task = { id: "1", state: "running" } as TaskInfo;
    const install = vi.spyOn(api, "installDriver").mockResolvedValue(task);
    let end: ((info: TaskInfo) => void) | undefined;
    render(
      <TaskTrackerContext.Provider
        value={{
          overall: null,
          tasks: [],
          cancel: () => {},
          track: (_i, _l, _d, onEnd) => (end = onEnd),
        }}
      >
        <BridgedDialog name="kvmnet0" card={null} onDone={() => {}} onClose={() => {}} />
      </TaskTrackerContext.Provider>,
    );
    const button = await screen.findByRole("button", { name: "Installer Npcap…" });
    expect(screen.queryByText("Intel I219")).toBeNull();
    fireEvent.click(button);
    expect(install).toHaveBeenCalledWith("npcap");
    await vi.waitFor(() => expect(end).toBeTruthy());
    end?.({ ...task, state: "done" });
    const card = await screen.findByRole("radio", { name: /Intel I219/ });
    expect((card as HTMLInputElement).checked).toBe(true);
    expect(screen.queryByRole("button", { name: "Installer Npcap…" })).toBeNull();
    expect(cards).toHaveBeenCalledTimes(2);
  });
});

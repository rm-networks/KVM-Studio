import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeAll, expect, it, vi } from "vitest";

import { ApiError, api, type TaskInfo, type UpdateState } from "../../api/client";
import { NotificationProvider } from "../../components/Notifications";
import { TaskTrackerProvider } from "../../components/TaskTracker";
import i18n from "../../i18n";
import { UpdateDialog } from "./UpdateDialog";

beforeAll(() => i18n.changeLanguage("en"));
afterEach(() => vi.restoreAllMocks());

const STATE: UpdateState = {
  current: "1.2.8",
  installed: "1.2.8",
  latest: "1.2.9",
  newer: true,
  checked: 1_800_000_000,
  automatic: true,
  page: "https://github.com/rm-networks/KVM-Studio/releases/tag/v1.2.9",
  way: "repository",
  command: "sudo dnf upgrade --refresh kvm-studio",
  running: false,
  failed: false,
};

function Held({ state }: { state: UpdateState | null }) {
  const [known, setKnown] = useState(state);
  return (
    <NotificationProvider>
      <TaskTrackerProvider>
        <UpdateDialog known={known} onState={setKnown} onClose={vi.fn()} />
      </TaskTrackerProvider>
    </NotificationProvider>
  );
}

it("updates from the repository, then offers to restart", async () => {
  vi.spyOn(api, "checkUpdate").mockResolvedValue(STATE);
  vi.spyOn(api, "updateState").mockResolvedValue({ ...STATE, installed: "1.2.9" });
  const done = { id: "t1", kind: "update", state: "done", result: {} } as unknown as TaskInfo;
  const install = vi.spyOn(api, "installUpdate").mockResolvedValue(done);
  render(<Held state={null} />);
  const button = await screen.findByRole("button", { name: "Update to 1.2.9" });
  expect(screen.getByText("sudo dnf upgrade --refresh kvm-studio")).toBeTruthy();
  await waitFor(() => expect((button as HTMLButtonElement).disabled).toBe(false));
  fireEvent.click(button);
  await screen.findByRole("button", { name: /^Restart/ });
  expect(install).toHaveBeenCalledOnce();
});

it("sends to the page when it is updated by hand", async () => {
  vi.spyOn(api, "checkUpdate").mockResolvedValue({ ...STATE, way: "page", command: "" });
  render(<Held state={null} />);
  await screen.findByRole("button", { name: "Open the Download Page" });
  expect(screen.queryByRole("button", { name: /^Update to/ })).toBeNull();
});

it("says when the project does not answer, and when there is nothing new", async () => {
  const check = vi
    .spyOn(api, "checkUpdate")
    .mockRejectedValueOnce(new ApiError(503, "update.unreachable", ""));
  const { unmount } = render(<Held state={{ ...STATE, newer: false, latest: "" }} />);
  await screen.findByText(/The page of the project does not answer/);
  expect(screen.queryByText(/is up to date/)).toBeNull();
  unmount();
  check.mockResolvedValue({ ...STATE, newer: false, latest: "1.2.8" });
  render(<Held state={null} />);
  await screen.findByText(/is up to date/);
});

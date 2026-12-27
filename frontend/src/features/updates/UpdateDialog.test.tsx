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
  skipped: false,
  security: false,
  checked: 1_800_000_000,
  automatic: true,
  page: "https://github.com/rm-networks/KVM-Studio/releases/tag/v1.2.9",
  way: "repository",
  command: "sudo dnf upgrade --refresh kvm-studio",
  running: false,
  failed: false,
};

function Held({ state, proposed }: { state: UpdateState | null; proposed?: boolean }) {
  const [known, setKnown] = useState(state);
  return (
    <NotificationProvider>
      <TaskTrackerProvider>
        <UpdateDialog known={known} proposed={proposed} onState={setKnown} onClose={vi.fn()} />
      </TaskTrackerProvider>
    </NotificationProvider>
  );
}

it("updates from the repository, then restarts unless something runs", async () => {
  vi.spyOn(api, "checkUpdate").mockResolvedValue(STATE);
  vi.spyOn(api, "updateState").mockResolvedValue({ ...STATE, installed: "1.2.9" });
  const done = { id: "t1", kind: "update", state: "done", result: {} } as unknown as TaskInfo;
  const install = vi.spyOn(api, "installUpdate").mockResolvedValue(done);
  const running = { ...done, id: "t2", kind: "vm.copy", state: "running" } as TaskInfo;
  const tasks = vi.spyOn(api, "tasks").mockResolvedValueOnce([running]).mockResolvedValue([]);
  const restart = vi.spyOn(api, "restart").mockResolvedValue(undefined as never);
  render(<Held state={null} />);
  const button = await screen.findByRole("button", { name: "Update to 1.2.9" });
  expect(screen.getByText("sudo dnf upgrade --refresh kvm-studio")).toBeTruthy();
  await waitFor(() => expect((button as HTMLButtonElement).disabled).toBe(false));
  fireEvent.click(button);
  await screen.findByRole("button", { name: /^Restart/ });
  expect(install).toHaveBeenCalledOnce();
  await waitFor(() => expect(tasks).toHaveBeenCalledOnce());
  expect(restart).not.toHaveBeenCalled();
});

it("restarts by itself once updated", async () => {
  vi.spyOn(api, "updateState").mockResolvedValue({ ...STATE, installed: "1.2.9" });
  const done = { id: "t1", kind: "update", state: "done", result: {} } as unknown as TaskInfo;
  vi.spyOn(api, "installUpdate").mockResolvedValue(done);
  vi.spyOn(api, "tasks").mockResolvedValue([done]);
  const restart = vi.spyOn(api, "restart").mockResolvedValue(undefined as never);
  render(<Held state={STATE} proposed />);
  fireEvent.click(screen.getByRole("button", { name: "Update to 1.2.9" }));
  await waitFor(() => expect(restart).toHaveBeenCalledOnce());
});

it("asks about the VMs that run before the setup for Windows", async () => {
  const check = vi.spyOn(api, "checkUpdate");
  const running = vi.spyOn(api, "runningVms").mockResolvedValue([{ uuid: "1", name: "web" }]);
  vi.spyOn(api, "preferences").mockResolvedValue({
    config: { workspace: { on_close: "keep", close_reminder: false } },
  } as never);
  const shut = vi.spyOn(api, "closeAction").mockResolvedValue({ done: ["web"], failed: [] });
  const install = vi.spyOn(api, "installUpdate").mockResolvedValue({
    id: "t1",
    kind: "update",
    state: "running",
  } as TaskInfo);
  render(<Held state={{ ...STATE, way: "setup", command: "" }} proposed />);
  expect(check).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Update to 1.2.9" }));
  await screen.findByText(/The update replaces QEMU/);
  expect(screen.queryByRole("button", { name: "Keep them running" })).toBeNull();
  expect(install).not.toHaveBeenCalled();
  running.mockResolvedValue([]);
  fireEvent.click(screen.getByRole("button", { name: "Shut them down" }));
  await waitFor(() => expect(install).toHaveBeenCalledOnce(), { timeout: 5000 });
  expect(shut).toHaveBeenCalledWith("shutdown");
});

it("says when security problems are fixed", () => {
  const { unmount } = render(<Held state={STATE} proposed />);
  expect(screen.queryByText(/security/)).toBeNull();
  unmount();
  render(<Held state={{ ...STATE, security: true }} proposed />);
  expect(screen.getByText(/fixes security problems/)).toBeTruthy();
});

it("does not propose a version that was skipped", async () => {
  const skip = vi.spyOn(api, "skipUpdate").mockResolvedValue({ ...STATE, skipped: true });
  render(<Held state={STATE} proposed />);
  expect(screen.getByRole("button", { name: "Later" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Skip This Version" }));
  await waitFor(() => expect(skip).toHaveBeenCalledOnce());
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

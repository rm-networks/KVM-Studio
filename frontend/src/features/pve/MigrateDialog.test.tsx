import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { api, type PveMigration, type PveServer, type PveVm } from "../../api/client";
import { NotificationProvider } from "../../components/Notifications";
import { TaskTrackerProvider } from "../../components/TaskTracker";
import "../../i18n";
import { MigrateDialog } from "./MigrateDialog";

afterEach(() => vi.restoreAllMocks());

const storage = (name: string) => ({ name, content: ["images"], free: 2 ** 30, total: 2 ** 31 });

function open(plan: PveMigration) {
  vi.spyOn(api, "pveMigration").mockResolvedValue(plan);
  const migrate = vi.spyOn(api, "pveMigrate").mockReturnValue(new Promise(() => undefined));
  const vm = { vmid: 100, name: "web", node: "pve1", state: "running" } as PveVm;
  render(
    <NotificationProvider>
      <TaskTrackerProvider>
        <MigrateDialog
          remotes={[{ server: { id: "s1" } as PveServer, vm }]}
          onDone={vi.fn()}
          onClose={vi.fn()}
        />
      </TaskTrackerProvider>
    </NotificationProvider>,
  );
  return migrate;
}

const move = () => screen.getByRole<HTMLButtonElement>("button", { name: "Migrer" });

it("asks for a storage only where those of the VM are missing", async () => {
  const migrate = open({
    targets: [
      { node: "pve2", storages: [storage("nas")], missing: [] },
      { node: "pve3", storages: [storage("rapide")], missing: ["nas"] },
    ],
    local_size: 0,
    held_by: [],
  });
  await waitFor(() => expect(move().disabled).toBe(false));
  fireEvent.change(screen.getByLabelText("Nœud"), { target: { value: "pve3" } });
  expect(move().disabled).toBe(true);
  expect(screen.getByText("pve3 n'a pas ces stockages : nas.")).toBeTruthy();
  fireEvent.change(screen.getByLabelText("Disques"), { target: { value: "rapide" } });
  fireEvent.click(move());
  expect(migrate).toHaveBeenCalledWith("s1", 100, { node: "pve3", storage: "rapide" });
});

it("says what keeps a VM where it is", async () => {
  open({
    targets: [{ node: "pve2", storages: [], missing: [] }],
    local_size: 0,
    held_by: ["hostpci0"],
  });
  expect(await screen.findByText(/hostpci0/)).toBeTruthy();
  expect(move().disabled).toBe(true);
});

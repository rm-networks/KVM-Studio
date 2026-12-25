import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeAll, expect, it, vi } from "vitest";

import { api, type Script, type ScriptVm, type TaskInfo } from "../../api/client";
import { NotificationProvider } from "../../components/Notifications";
import i18n from "../../i18n";
import { RunScriptDialog } from "./RunScriptDialog";
import { ScriptsDialog } from "./ScriptsDialog";

beforeAll(() => i18n.changeLanguage("en"));
afterEach(() => vi.restoreAllMocks());

const HELLO: Script = {
  id: "a".repeat(32),
  name: "Hello",
  description: "",
  language: "sh",
  body: "echo hello",
  timeout: 600,
};
const show = () =>
  render(
    <NotificationProvider>
      <ScriptsDialog onClose={vi.fn()} />
    </NotificationProvider>,
  );

it("adds a script, and asks before losing what was typed", async () => {
  const list = vi.spyOn(api, "scripts").mockResolvedValue([HELLO]);
  const add = vi.spyOn(api, "addScript").mockResolvedValue({ ...HELLO, id: "b".repeat(32) });
  show();
  await screen.findByDisplayValue("echo hello");
  fireEvent.click(screen.getByRole("button", { name: "New" }));
  expect((screen.getByLabelText("Name") as HTMLInputElement).value).toBe("");
  fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Clean" } });
  fireEvent.change(screen.getByLabelText("Script"), { target: { value: "rm /tmp/x" } });

  fireEvent.click(screen.getByRole("button", { name: "Hello" }));
  fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));
  expect((screen.getByLabelText("Name") as HTMLInputElement).value).toBe("Clean");

  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() =>
    expect(add).toHaveBeenCalledWith(
      expect.objectContaining({ name: "Clean", body: "rm /tmp/x", language: "sh" }),
    ),
  );
  expect(list).toHaveBeenCalledTimes(2);
});

const VMS: ScriptVm[] = [
  { where: "local", server: "", vm: "u1", name: "web", server_name: "", running: true },
  { where: "local", server: "", vm: "u2", name: "off", server_name: "", running: false },
  { where: "esxi", server: "esxi-1", vm: "4", name: "db", server_name: "Lab", running: true },
];

it("runs in the chosen virtual machines and shows what each one said", async () => {
  vi.spyOn(api, "scriptVms").mockResolvedValue({ vms: VMS, silent: ["Old"] });
  const task = (id: string, state: string, result: object) =>
    ({ id, state, result, error_code: null, error_detail: null }) as unknown as TaskInfo;
  const run = vi
    .spyOn(api, "runScript")
    .mockImplementation((_id, { target }) =>
      Promise.resolve(task(target.vm, "running", { output: "" })),
    );
  vi.spyOn(api, "task").mockImplementation((id) =>
    Promise.resolve(task(id, "done", { output: `from ${id}`, exit_code: 3, cut: false })),
  );
  render(<RunScriptDialog script={HELLO} onClose={vi.fn()} />);
  const list = within(await screen.findByRole("list"));
  expect((list.getByLabelText(/off/) as HTMLInputElement).disabled).toBe(true);
  expect(screen.getByText("No answer from: Old.")).toBeTruthy();
  fireEvent.click(list.getByLabelText("web"));
  fireEvent.click(list.getByLabelText("db (Lab)"));
  const go = screen.getByRole("button", { name: "Run in 2 Virtual Machines" });
  expect((go as HTMLButtonElement).disabled).toBe(true); // an account is needed
  fireEvent.change(screen.getByLabelText("User name in the guest"), { target: { value: "root" } });
  fireEvent.click(go);
  await screen.findByText("from u1", undefined, { timeout: 4000 });
  expect(screen.getByText("from 4")).toBeTruthy();
  expect(screen.getAllByText(/finished, exit code 3/)).toHaveLength(2);
  // The account of a guest only goes to the server that asks for it.
  expect(run.mock.calls.map(([, body]) => body.user)).toEqual(["", "root"]);
});

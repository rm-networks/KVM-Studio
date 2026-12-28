import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import "../../i18n";
import { api, type PveNode, type PveServer } from "../../api/client";
import { takesFiles, usePastedFiles } from "../../platform/hostFiles";
import { contentOf } from "./fileContent";
import { SendFilesDialog } from "./SendFilesDialog";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("contentOf", () => {
  it("tells the kinds of files apart", () => {
    expect(["a.ISO", "b.ova", "c.tar.zst", "id_rsa", "d.tar.gz.txt"].map(contentOf)).toEqual([
      "iso",
      "import",
      "vztmpl",
      null,
      null,
    ]);
  });
});

function Zone({ onFiles }: { onFiles: (paths: string[] | null) => void }) {
  usePastedFiles(true, onFiles);
  return (
    <div data-testid="zone" {...takesFiles(onFiles)}>
      <input aria-label="field" />
    </div>
  );
}

describe("files of the desktop", () => {
  it("come from a drop, and from Ctrl+V out of the fields", async () => {
    vi.stubGlobal("pywebview", {
      api: { dropped_files: async () => ["/a.iso"], clipboard_files: async () => ["/b.iso"] },
    });
    const got = vi.fn();
    render(<Zone onFiles={got} />);
    const zone = screen.getByTestId("zone");
    // A VM dragged inside the window is not a file.
    fireEvent.drop(zone, { dataTransfer: { types: ["text/plain"] } });
    fireEvent.keyDown(screen.getByLabelText("field"), { key: "v", ctrlKey: true });
    await act(async () => undefined);
    expect(got).not.toHaveBeenCalled();
    fireEvent.drop(zone, { dataTransfer: { types: ["Files"] } });
    await waitFor(() => expect(got).toHaveBeenLastCalledWith(["/a.iso"]));
    fireEvent.keyDown(document.body, { key: "v", ctrlKey: true });
    await waitFor(() => expect(got).toHaveBeenLastCalledWith(["/b.iso"]));
  });
});

describe("SendFilesDialog", () => {
  it("sends each file to a storage that takes it, and leaves the others", async () => {
    vi.spyOn(api, "pveNodes").mockResolvedValue(["pve"]);
    const storage = (name: string, content: string[]) => ({ name, content, free: 1, total: 2 });
    vi.spyOn(api, "pveNode").mockResolvedValue({
      storages: [storage("local", ["iso", "import"]), storage("nas", ["iso"])],
    } as unknown as PveNode);
    const send = vi.spyOn(api, "pveSendImage").mockRejectedValue(new Error("not here"));
    const onClose = vi.fn();
    render(
      <SendFilesDialog
        server={{ id: "s1", host: "pve.lan", name: "" } as PveServer}
        paths={["/data/debian.iso", "/data/vm.ova", "/home/me/.ssh/id_rsa"]}
        onSent={() => undefined}
        onClose={onClose}
      />,
    );
    fireEvent.change(await screen.findByLabelText("Stockage de debian.iso"), {
      target: { value: "nas" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Envoyer" }));
    await waitFor(() => expect(send).toHaveBeenCalledTimes(2));
    expect(send.mock.calls).toEqual([
      ["s1", "pve", { storage: "nas", path: "/data/debian.iso", accepted_key: null }],
      ["s1", "pve", { storage: "local", path: "/data/vm.ova", accepted_key: null }],
    ]);
    expect(onClose).toHaveBeenCalled();
  });
});

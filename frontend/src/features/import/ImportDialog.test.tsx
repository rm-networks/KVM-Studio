import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { ImportPlan } from "../../api/client";
import { TaskTrackerContext } from "../../components/taskContext";
import { freeName } from "./freeName";
import { ImportDialog } from "./ImportDialog";

const plan: ImportPlan = {
  name: "Serveur été",
  profile: "linux",
  system: "Debian_64",
  memory_mib: 2048,
  vcpus: 2,
  threads: 1,
  uefi: true,
  secure_boot: false,
  disks: [{ name: "d.vmdk", size: 1024 ** 3, capacity: 8 * 1024 ** 3 }],
  nics: [
    { network: "VM Network", model: "vmxnet3", mac: "" },
    { network: "DMZ", model: "e1000e", mac: "" },
  ],
  tpm: false,
  disk_bus: null,
  notes: "",
  warnings: ["no_manifest"],
  ignored: ["sound"],
};
const answers: Record<string, unknown> = {
  "/api/import/plan": plan,
  "/api/host": {
    cpus: 8,
    memory_mib: 16384,
    disk_buses: ["virtio", "sata"],
    nic_models: ["virtio"],
    uefi: true,
    secure_boot: false,
    tpm: false,
  },
  "/api/profiles": [{ id: "linux" }, { id: "other" }],
  "/api/networks": [
    { name: "kvmnet1", kind: "host_only" },
    { name: "kvmnet8", kind: "nat" },
  ],
  "/api/import": { id: "t1", kind: "import", state: "running", progress: 0, result: {} },
};

afterEach(() => vi.unstubAllGlobals());

describe("freeName", () => {
  it("gives a name the library accepts and that nobody has", () => {
    expect(freeName("Serveur été", [])).toBe("Serveur ete");
    expect(freeName("a/b:c", ["a-b-c"])).toBe("a-b-c-2");
    expect(freeName("../..", [])).toBe("vm");
  });
});

describe("ImportDialog", () => {
  it("shows what the file describes and sends what was chosen", async () => {
    const sent: unknown[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn((url: string, init?: RequestInit) => {
        if (url === "/api/import") sent.push(JSON.parse(String(init?.body)));
        return Promise.resolve(new Response(JSON.stringify(answers[url])));
      }),
    );
    const track = vi.fn();
    const onClose = vi.fn();
    render(
      <TaskTrackerContext.Provider value={{ overall: null, tasks: [], track, cancel: () => {} }}>
        <ImportDialog
          path="/data/vm.ova"
          library={null}
          initialFolder="Labo"
          taken={["Serveur ete"]}
          onImported={() => {}}
          onClose={onClose}
        />
      </TaskTrackerContext.Provider>,
    );
    expect(await screen.findByDisplayValue("Serveur ete-2")).toBeTruthy();
    expect(screen.getByText(/VM Network/)).toBeTruthy();
    expect(screen.getByText(/sound/)).toBeTruthy();
    const cards = screen.getAllByDisplayValue("kvmnet8 (NAT)");
    expect(cards).toHaveLength(2);
    fireEvent.change(cards[1] as HTMLElement, { target: { value: "" } });
    fireEvent.click(document.querySelector(".button-primary") as HTMLElement);
    await waitFor(() => expect(track).toHaveBeenCalled());
    expect(onClose).toHaveBeenCalled();
    expect(sent).toEqual([
      {
        path: "/data/vm.ova",
        name: "Serveur ete-2",
        folder: "Labo",
        profile: "linux",
        memory_mib: 2048,
        vcpus: 2,
        threads: 1,
        uefi: true,
        secure_boot: false,
        tpm: false,
        disk_bus: "sata",
        nics: [{ network: "kvmnet8", model: "vmxnet3", mac: "" }],
      },
    ]);
  });

  it("brings a backup back as it was", async () => {
    const mac = "52:54:00:00:00:01";
    const backup = {
      ...plan,
      disk_bus: "virtio",
      tpm: true,
      nics: [
        { network: "kvmnet1", model: "virtio", mac },
        { network: "gone", model: "virtio", mac: "" },
      ],
    };
    vi.stubGlobal(
      "fetch",
      vi.fn((url: string) =>
        Promise.resolve(
          new Response(JSON.stringify(url === "/api/import/plan" ? backup : answers[url])),
        ),
      ),
    );
    render(
      <ImportDialog
        path="/data/vm.ova"
        library={null}
        initialFolder=""
        taken={[]}
        onImported={() => {}}
        onClose={() => {}}
      />,
    );
    await screen.findByText(new RegExp(mac));
    const value = (id: string) => (document.getElementById(id) as HTMLSelectElement).value;
    expect([value("import-nic-0"), value("import-nic-1")]).toEqual(["kvmnet1", "kvmnet8"]);
    expect(value("import-bus")).toBe("virtio");
    // The host of this test has no TPM to give.
    expect(screen.getByText(/TPM:|TPM :/)).toBeTruthy();
  });
});

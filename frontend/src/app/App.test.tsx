import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { captureToken } from "../api/token";
import i18n from "../i18n";
import { FakeWebSocket } from "../test/fakeWebSocket";
import { makeVm } from "../test/fixtures";
import { App } from "./App";

const info = {
  features: {
    engine: "libvirt",
    usb: true,
    pci: true,
    shared_folders: true,
    suspend: true,
    snapshots_with_memory: true,
    network_addressing: true,
    dhcp_settings: true,
    bridged_network: true,
    easy_install: true,
    dhcp_reservations: true,
    live_backup: true,
    remote_disk_copy: true,
    follow_disks: true,
    ssh_terminal: true,
  },
  version: "0.1.0.dev0",
  mode: "desktop",
  role: "owner",
  libvirt: {
    uri: "qemu:///system",
    hostname: "host",
    driver: "QEMU",
    libvirt_version: "12.0.0",
    hypervisor_version: "10.2.2",
  },
  ui: { theme: "system", language: "fr", size_units: "gb", vm_tabs: true, clipboard_notice: true },
};

const vms = [
  makeVm({ uuid: "1", name: "FW-VYOS", state: "running" }),
  makeVm({ uuid: "2", name: "CLT-DEB13" }),
];
const library = { root: null, folders: [] };

function apiResponse(path: string): unknown {
  if (path === "/api/info") return info;
  if (path === "/api/library") return library;
  if (path === "/api/plugins") return { folder: "/plugins", plugins: [] };
  if (/^\/api\/(pve|esxi|peers|usb|plugins)(\/servers)?$/.test(path) || path.endsWith("/cdroms"))
    return [];
  if (path === "/api/host/usage") return { processor: {}, network: null };
  if (path.startsWith("/api/labs/map")) return { networks: [], vms: [] };
  if (path.startsWith("/api/labs/")) return [];
  if (path.endsWith("/linked-clones")) return { names: [] };
  return vms;
}

function mockFetch(handler: (path: string, init?: RequestInit) => [number, unknown]) {
  const fetchMock = vi.fn((path: string, init?: RequestInit) => {
    const [status, body] = handler(path, init);
    return Promise.resolve(new Response(JSON.stringify(body), { status }));
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

function eventSocket(): FakeWebSocket {
  const socket = FakeWebSocket.instances.find((s) => s.url.endsWith("/ws/events"));
  if (!socket) throw new Error("no event socket");
  return socket;
}

describe("App at its start", () => {
  const update = {
    current: "1.3.0",
    installed: "1.3.0",
    latest: "1.3.1",
    newer: true,
    skipped: false,
    security: false,
    checked: 1,
    automatic: true,
    page: "",
    way: "repository",
    command: "",
    running: false,
    failed: false,
  };
  const setup = {
    needed: false,
    user: "lea",
    checks: [
      { id: "nested", level: "warn", detail: "" },
      { id: "folder", level: "fail", detail: "/mnt/vms" },
    ],
    libvirt_group: "member",
    networks: [],
  };
  const start = (state: object, needed = false) => {
    sessionStorage.clear();
    mockFetch((path) => {
      if (path === "/api/updates") return [200, { ...update, ...state }];
      if (path === "/api/setup") return [200, { ...setup, needed }];
      return [200, apiResponse(path)];
    });
    return render(<App />);
  };

  it("proposes a newer version once", async () => {
    const { unmount } = start({});
    expect(await screen.findByText("La version 1.3.1 de KVM Studio est disponible.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Plus tard" }));
    expect(screen.queryByText(/est disponible/)).toBeNull();
    unmount();
  });

  it.each([
    ["skipped", { skipped: true }, false],
    ["not wanted in Preferences", { automatic: false }, false],
    ["already installed", { installed: "1.3.1" }, false],
    ["during the first run", {}, true],
  ])("says nothing of a version %s", async (_name, state, needed) => {
    start(state, needed);
    await screen.findAllByText("FW-VYOS");
    await act(() => new Promise((done) => setTimeout(done, 50)));
    expect(screen.queryByText(/est disponible/)).toBeNull();
  });

  it("tells what is missing, and shows the checks", async () => {
    start({ newer: false });
    expect(
      await screen.findByText("Le dossier des machines virtuelles est introuvable : /mnt/vms"),
    ).toBeTruthy();
    expect(screen.queryByText(/imbriquée/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Vérifier cet ordinateur" }));
    expect(await screen.findByText(/Branchez son disque/)).toBeTruthy();
  });
});

describe("App", () => {
  it("sends the token from the URL and lists the VMs", async () => {
    window.history.replaceState(null, "", "/#token=abc123");
    await captureToken();
    expect(window.location.hash).toBe("");

    const fetchMock = mockFetch((path) => [200, apiResponse(path)]);
    render(<App />);

    expect(await screen.findByText("FW-VYOS")).toBeTruthy();
    expect(screen.getByText("CLT-DEB13")).toBeTruthy();
    expect(screen.getByText("2 machines virtuelles, 1 allumée")).toBeTruthy();
    expect(screen.getByText("Connecté à qemu:///system")).toBeTruthy();

    const headers = fetchMock.mock.calls[0]?.[1]?.headers as Record<string, string>;
    expect(headers.Authorization).toBe("Bearer abc123");
  });

  it("tells at start that a kernel update needs a reboot", async () => {
    const broken = {
      ...info,
      kvm: { problem: "reboot_needed", kernel: "6.17.1", module: "kvm_intel" },
    };
    mockFetch((path) => [200, path === "/api/info" ? broken : apiResponse(path)]);
    render(<App />);
    expect(await screen.findByText("KVM n'est pas disponible")).toBeTruthy();
    expect(screen.getByText(/Redémarrez l'ordinateur pour utiliser le nouveau noyau/)).toBeTruthy();
  });

  it("shows a guest of LAN sharing no host settings", async () => {
    mockFetch((path) => [
      200,
      path === "/api/info" ? { ...info, role: "guest" } : apiResponse(path),
    ]);
    render(<App />);
    expect(await screen.findByText("FW-VYOS")).toBeTruthy();
    expect(screen.getByRole("menuitem", { name: "Fichier" })).toBeTruthy();
  });

  it("lets a guest pick a language for their browser only", async () => {
    const calls: [string, string][] = [];
    mockFetch((path, init) => {
      calls.push([init?.method ?? "GET", path]);
      return [200, path === "/api/info" ? { ...info, role: "guest" } : apiResponse(path)];
    });
    render(<App />);
    await screen.findByText("FW-VYOS");
    fireEvent.pointerDown(screen.getByRole("menuitem", { name: "Édition" }), {
      button: 0,
      ctrlKey: false,
    });
    const prefs = await screen.findByRole("menuitem", { name: /Préférences/ });
    expect(prefs.getAttribute("aria-disabled")).toBe("true");
    const editor = screen.getByRole("menuitem", { name: /Éditeur de réseaux/ });
    expect(editor.getAttribute("aria-disabled")).toBe("true");
    const language = screen.getByRole("menuitem", { name: "Langue" });
    expect(language.getAttribute("aria-disabled")).toBeNull();
    fireEvent.keyDown(language, { key: "ArrowRight" });
    fireEvent.click(await screen.findByRole("menuitemcheckbox", { name: "English" }));
    expect(await screen.findByRole("menuitem", { name: "Edit" })).toBeTruthy();
    expect(localStorage.getItem("kvmstudio.guestLanguage")).toBe("en");
    expect(calls.filter(([method]) => method !== "GET")).toEqual([]);
    localStorage.clear();
    await act(() => i18n.changeLanguage("fr"));
  });

  it("builds a VM around a disk opened from the File menu", async () => {
    const listing = {
      path: "/home/me",
      parent: "/home",
      entries: [{ name: "pfsense.qcow2", path: "/home/me/pfsense.qcow2", folder: false, size: 1 }],
      places: [{ kind: "home", path: "/home/me" }],
      truncated: false,
    };
    mockFetch((path) => {
      if (path.startsWith("/api/files")) return [200, listing];
      if (path === "/api/profiles" || path === "/api/networks") return [200, []];
      if (path === "/api/host") return [200, { disk_buses: [], uefi: true, tpm: true }];
      return [200, apiResponse(path)];
    });
    render(<App />);
    await screen.findByText("FW-VYOS");
    fireEvent.pointerDown(screen.getByRole("menuitem", { name: "Fichier" }), {
      button: 0,
      ctrlKey: false,
    });
    fireEvent.click(await screen.findByRole("menuitem", { name: "Ouvrir…" }));
    // No window dialog in a browser: the backend lists the files.
    fireEvent.doubleClick(await screen.findByText("pfsense.qcow2"));
    expect(await screen.findByDisplayValue("/home/me/pfsense.qcow2")).toBeTruthy();
    expect(screen.getByLabelText(/Utiliser un disque existant/)).toHaveProperty("checked", true);
  });

  it("explains an invalid session", async () => {
    mockFetch(() => [
      401,
      { error: { code: "auth.invalid_token", detail: "Missing or invalid session token" } },
    ]);
    render(<App />);
    expect(await screen.findByText(/Session invalide/)).toBeTruthy();
  });

  it("says so when the server restarted without this session", async () => {
    let known = true;
    mockFetch((path) =>
      known
        ? [200, apiResponse(path)]
        : [
            401,
            { error: { code: "auth.invalid_token", detail: "Missing or invalid session token" } },
          ],
    );
    render(<App />);
    await screen.findByText("2 machines virtuelles, 1 allumée");
    const first = eventSocket();
    act(() => first.open());
    known = false;
    const count = FakeWebSocket.instances.length;
    act(() => first.onclose?.(new CloseEvent("close")));
    await waitFor(() => expect(FakeWebSocket.instances.length).toBeGreaterThan(count), {
      timeout: 3000,
    });
    // The new one is refused: it closes without having been open.
    act(() => FakeWebSocket.instances.at(-1)?.onclose?.(new CloseEvent("close")));
    expect(await screen.findByText(/Session invalide/)).toBeTruthy();
  });

  it("shows libvirt errors with the raw message", async () => {
    mockFetch(() => [
      503,
      { error: { code: "libvirt.unreachable", detail: "Failed to connect socket" } },
    ]);
    render(<App />);
    expect(await screen.findByText(/Impossible de joindre libvirt/)).toBeTruthy();
    expect(screen.getByText("Failed to connect socket")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Réessayer" })).toBeTruthy();
  });

  it("follows live state changes from the event socket", async () => {
    mockFetch((path) => [200, apiResponse(path)]);
    render(<App />);
    await screen.findByText("2 machines virtuelles, 1 allumée");
    const socket = eventSocket();
    expect(socket.protocols[0]).toBe("kvmstudio.events");

    act(() => {
      socket.open();
      socket.push({ type: "vm.changed", vm: { ...vms[1], state: "running" } });
    });
    expect(screen.getByText("2 machines virtuelles, 2 allumées")).toBeTruthy();

    act(() => socket.push({ type: "vm.removed", uuid: "1" }));
    expect(screen.queryByText("FW-VYOS")).toBeNull();
    expect(screen.getByText("1 machine virtuelle, 1 allumée")).toBeTruthy();

    act(() => socket.push({ type: "connection", state: "lost" }));
    expect(screen.getByText(/Connexion à libvirt perdue/)).toBeTruthy();
  });

  it("titles a VM tab with the VM name, whatever happens to the list", async () => {
    let listed = vms;
    const fetchMock = mockFetch((path) => [200, path === "/api/vms" ? listed : apiResponse(path)]);
    render(<App />);
    fireEvent.click(await screen.findByText("CLT-DEB13"));
    const tabLabels = () => screen.getAllByRole("tab").map((tab) => tab.textContent);
    expect(tabLabels()).toEqual(["Accueil", "CLT-DEB13"]);
    const socket = eventSocket();
    act(() => socket.open());

    // libvirt renames a domain by undefining and defining it again.
    listed = [vms[0] as (typeof vms)[number]];
    act(() => socket.push({ type: "vm.removed", uuid: "2" }));
    expect(tabLabels()).toEqual(["Accueil", "CLT-DEB13"]);
    act(() => socket.push({ type: "vm.changed", vm: { ...vms[1], name: "CLT-DEB13-b" } }));
    expect(tabLabels()).toEqual(["Accueil", "CLT-DEB13-b"]);
    expect(tabLabels().join()).not.toContain("2");

    // A VM missing from the list while its tab is open: the list is fetched again.
    const calls = () => fetchMock.mock.calls.filter(([path]) => path === "/api/vms").length;
    const before = calls();
    act(() => socket.push({ type: "vm.removed", uuid: "2" }));
    await vi.waitFor(() => expect(calls()).toBeGreaterThan(before));
  });

  it("hides the VM tab bar when the preferences say so, the library still selects", async () => {
    mockFetch((path) => [
      200,
      path === "/api/info" ? { ...info, ui: { ...info.ui, vm_tabs: false } } : apiResponse(path),
    ]);
    render(<App />);
    fireEvent.click(await screen.findByText("CLT-DEB13"));
    expect(screen.queryAllByRole("tab")).toEqual([]);
    const row = screen.getByRole("treeitem", { name: /CLT-DEB13/ });
    expect(row.getAttribute("aria-selected")).toBe("true");
  });

  it("keeps the VM tab bar hidden with the network lab designer open", async () => {
    mockFetch((path) => [
      200,
      path === "/api/info" ? { ...info, ui: { ...info.ui, vm_tabs: false } } : apiResponse(path),
    ]);
    render(<App />);
    await screen.findByText("CLT-DEB13");
    fireEvent.keyDown(screen.getByRole("menuitem", { name: "Outils" }), { key: "ArrowDown" });
    fireEvent.click(await screen.findByRole("menuitem", { name: /Concepteur/ }));
    await screen.findByRole("region", { name: "Concepteur de labo réseau" });
    expect(screen.queryAllByRole("tab")).toEqual([]);
  });

  it("shows Home from My Computer when the VM tab bar is hidden", async () => {
    mockFetch((path) => [
      200,
      path === "/api/info" ? { ...info, ui: { ...info.ui, vm_tabs: false } } : apiResponse(path),
    ]);
    render(<App />);
    fireEvent.click(await screen.findByText("CLT-DEB13"));
    const home = () =>
      screen.getByText("Créer une machine virtuelle").closest(".workspace-content");
    await vi.waitFor(() => expect(home()?.hasAttribute("hidden")).toBe(true));
    fireEvent.click(screen.getByText("Mon ordinateur"));
    expect(home()?.hasAttribute("hidden")).toBe(false);
  });

  it("keeps the VM tab when My Computer is clicked with the tab bar shown", async () => {
    mockFetch((path) => [200, apiResponse(path)]);
    render(<App />);
    fireEvent.click(await screen.findByText("CLT-DEB13"));
    const home = () =>
      screen.getByText("Créer une machine virtuelle").closest(".workspace-content");
    await vi.waitFor(() => expect(home()?.hasAttribute("hidden")).toBe(true));
    fireEvent.click(screen.getByText("Mon ordinateur"));
    expect(home()?.hasAttribute("hidden")).toBe(true);
  });
});

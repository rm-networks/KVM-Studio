import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Gate } from "../../app/Gate";
import { NotificationProvider } from "../../components/Notifications";
import { makeVm } from "../../test/fixtures";
import { GuestLogin } from "./GuestLogin";
import { SharingPrefs } from "./SharingPrefs";

type Handler = (path: string, init?: RequestInit) => [number, unknown];

function mockFetch(handler: Handler) {
  const calls: { method: string; path: string; body: unknown }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((path: string, init?: RequestInit) => {
      calls.push({
        method: init?.method ?? "GET",
        path,
        body: init?.body ? JSON.parse(init.body as string) : null,
      });
      const [status, body] = handler(path, init);
      return Promise.resolve(
        new Response(status === 204 ? null : JSON.stringify(body), { status }),
      );
    }),
  );
  return calls;
}

afterEach(() => vi.unstubAllGlobals());

const web = {
  port: 60080,
  https_port: 60443,
  share_on_lan: false,
  tls: "auto" as const,
  guest_enabled: true,
  login_max_attempts: 5,
};

describe("LAN sharing", () => {
  it("asks a browser without a session for a name and a password", async () => {
    mockFetch((path) => [200, path === "/api/auth/me" ? { role: null, sharing: true } : {}]);
    render(<Gate />);
    expect(await screen.findByLabelText("Mot de passe")).toBeTruthy();
  });

  it("explains a wrong password and logs in with the right one", async () => {
    let right = false;
    const calls = mockFetch(() =>
      right
        ? [204, null]
        : [401, { error: { code: "auth.bad_password", detail: "Wrong password" } }],
    );
    const onLoggedIn = vi.fn();
    render(<GuestLogin onLoggedIn={onLoggedIn} />);
    const field = screen.getByLabelText("Mot de passe");
    fireEvent.change(field, { target: { value: "nope" } });
    fireEvent.click(screen.getByRole("button", { name: "Se connecter" }));
    expect(await screen.findByText("Nom ou mot de passe incorrect.")).toBeTruthy();
    right = true;
    fireEvent.change(screen.getByLabelText("Nom"), { target: { value: "lea" } });
    fireEvent.change(field, { target: { value: "correct horse" } });
    fireEvent.click(screen.getByRole("button", { name: "Se connecter" }));
    await waitFor(() => expect(onLoggedIn).toHaveBeenCalled());
    expect(calls.map((c) => c.body)).toEqual([
      { user: "", password: "nope" },
      { user: "lea", password: "correct horse" },
    ]);
  });

  it("adds an account before sharing can be turned on", async () => {
    let accounts: { name: string; role: string; vms: string[] | null }[] = [];
    const calls = mockFetch((path, init) => {
      const name = path.split("/accounts/")[1];
      if (name && init?.method === "PUT") {
        const { role, vms } = JSON.parse(init.body as string) as {
          role: string;
          vms?: string[] | null;
        };
        const before = accounts.find((a) => a.name === name)?.vms ?? null;
        accounts = [
          ...accounts.filter((a) => a.name !== name),
          { name, role, vms: vms === undefined ? before : vms },
        ];
        return [204, null];
      }
      if (name && init?.method === "DELETE") {
        accounts = accounts.filter((a) => a.name !== name);
        return [204, null];
      }
      if (path === "/api/sharing/sessions") return [200, []];
      if (path === "/api/vms")
        return [200, [makeVm({ name: "web", uuid: "u1" }), makeVm({ name: "paie", uuid: "u2" })]];
      return [
        200,
        {
          enabled: false,
          active: false,
          https_port: 60443,
          accounts,
          addresses: [],
          fingerprint: "",
          guests: 0,
          firewall: null,
        },
      ];
    });
    const onChange = vi.fn();
    render(
      <NotificationProvider>
        <SharingPrefs web={web} onChange={onChange} />
      </NotificationProvider>,
    );
    const share = await screen.findByRole<HTMLInputElement>("checkbox");
    expect(share.disabled).toBe(true);
    const add = await screen.findByRole<HTMLButtonElement>("button", { name: "Ajouter le compte" });
    fireEvent.change(screen.getByLabelText("Nom"), { target: { value: "Lea" } });
    fireEvent.change(screen.getByLabelText("Mot de passe"), { target: { value: "short" } });
    expect(add.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Mot de passe"), { target: { value: "correct horse" } });
    fireEvent.change(screen.getByLabelText("Droits"), { target: { value: "viewer" } });
    fireEvent.click(add);
    await waitFor(() => expect(share.disabled).toBe(false));
    expect(calls.find((c) => c.method === "PUT")).toEqual({
      method: "PUT",
      path: "/api/sharing/accounts/lea",
      body: { role: "viewer", password: "correct horse" },
    });
    fireEvent.click(share);
    expect(onChange).toHaveBeenCalledWith({ ...web, share_on_lan: true });

    // Other rights: the password stays.
    fireEvent.change(screen.getByLabelText("Droits de lea"), { target: { value: "guest" } });
    await waitFor(() =>
      expect(calls.filter((c) => c.method === "PUT")[1]?.body).toEqual({ role: "guest" }),
    );
    // Kept to one machine.
    fireEvent.click(await screen.findByRole("button", { name: "Machines virtuelles de lea" }));
    const choice = await screen.findByRole("dialog");
    fireEvent.click(within(choice).getByLabelText("Seulement celles-ci :"));
    fireEvent.click(await within(choice).findByLabelText("web"));
    fireEvent.click(within(choice).getByRole("button", { name: "OK" }));
    await waitFor(() =>
      expect(calls.filter((c) => c.method === "PUT")[2]?.body).toEqual({
        role: "guest",
        vms: ["u1"],
      }),
    );
    expect(await screen.findByText("1 machine virtuelle…")).toBeTruthy();
    // Removing asks first.
    fireEvent.click(await screen.findByRole("button", { name: "Supprimer…" }));
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Supprimer…" }));
    await waitFor(() => expect(screen.queryByText("lea")).toBeNull());
  });
});

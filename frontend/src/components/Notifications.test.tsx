import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "../api/client";
import "../i18n";
import { errorDetails, setAppVersion, withoutSecrets } from "./errorDetails";
import { NotificationProvider } from "./Notifications";
import { useNotifier } from "./notifier";

const refused = (detail = "storage 'nas' is offline") => new ApiError(502, "pve.refused", detail);

function Fail({ error, title = "Démarrer" }: { error: ApiError; title?: string }) {
  const { notifyError } = useNotifier();
  return <button onClick={() => notifyError(title, error)}>{error.detail}</button>;
}

describe("notifications", () => {
  afterEach(() => {
    delete window.pywebview;
    setAppVersion("");
  });

  it("counts identical errors instead of piling them up", () => {
    render(
      <NotificationProvider>
        <Fail error={refused()} />
        <Fail error={refused("another one")} />
      </NotificationProvider>,
    );
    const again = screen.getByRole("button", { name: "storage 'nas' is offline" });
    for (let i = 0; i < 3; i++) fireEvent.click(again);
    fireEvent.click(screen.getByRole("button", { name: "another one" }));
    const notices = screen.getAllByRole("status");
    expect(notices).toHaveLength(2);
    expect(notices[0]?.textContent).toContain("3 fois");
    expect(notices[1]?.textContent).not.toContain("fois");
  });

  it("copies the operation, the original message and the version", async () => {
    const write = vi.fn(() => Promise.resolve());
    window.pywebview = { api: { write_clipboard: write } };
    setAppVersion("1.2.5");
    render(
      <NotificationProvider>
        <Fail error={refused()} />
      </NotificationProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: "storage 'nas' is offline" }));
    fireEvent.click(screen.getByRole("button", { name: "Copier les détails" }));
    await act(() => Promise.resolve());
    const [copied] = write.mock.calls[0] as unknown as [string];
    for (const part of ["1.2.5", "Démarrer", "pve.refused", "storage 'nas' is offline"])
      expect(copied).toContain(part);
    expect(screen.getByRole("button", { name: "Copié" })).toBeTruthy();
  });

  it("keeps passwords and tokens out of what is copied", () => {
    for (const secret of [
      "password=hunter2 for root",
      'refused {"password": "hunter2", "node": "srv"}',
      "PVEAPIToken=root@pam!ks=hunter2",
      "Authorization: Bearer hunter2",
      "Cookie: PVEAuthCookie=hunter2",
      "https://root:hunter2@host/api",
      "CSRFPreventionToken: hunter2",
    ])
      expect(withoutSecrets(secret)).not.toContain("hunter2");
    expect(errorDetails("Démarrer", "Refusé.", refused("no space left on nas01"))).toContain(
      "no space left on nas01",
    );
  });
});

import { type ReactNode, useCallback, useState } from "react";
import { useTranslation } from "react-i18next";

import { X } from "../icons";
import { ApiError } from "../api/client";
import { diagnosticsFor } from "../platform/diagnostics";
import { driverInstaller } from "../platform/drivers";
import { hostClipboard } from "../platform/hostClipboard";
import { ErrorReason } from "./ErrorReason";
import { errorDetails } from "./errorDetails";
import { useErrorText } from "./errorText";
import { type NoticeAction, NotifierContext } from "./notifier";
import "./ErrorMessage.css";
import "./Notifications.css";

interface Notice {
  id: number;
  title: string;
  error?: ApiError;
  /** How many times in a row the same error came. */
  count?: number;
  text?: string;
  action?: NoticeAction;
}

let nextId = 1;

function sameError(a: Notice, b: Omit<Notice, "id">): boolean {
  return (
    a.title === b.title && a.error?.code === b.error?.code && a.error?.detail === b.error?.detail
  );
}

function CopyDetails({ details }: { details: string }) {
  const { t } = useTranslation();
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      className="button"
      onClick={() => void hostClipboard.write(details).then(() => setCopied(true))}
    >
      {t(copied ? "errors.copied" : "errors.copyDetails")}
    </button>
  );
}

export function NotificationProvider({ children }: { children: ReactNode }) {
  const { t } = useTranslation();
  const errorText = useErrorText();
  const [notices, setNotices] = useState<Notice[]>([]);

  const dismiss = useCallback(
    (id: number) => setNotices((list) => list.filter((n) => n.id !== id)),
    [],
  );

  const push = useCallback(
    (notice: Omit<Notice, "id">) => {
      const id = nextId++;
      setNotices((list) => {
        const same = list.find((n) => n.error && sameError(n, notice));
        return same
          ? list.map((n) => (n === same ? { ...n, count: (n.count ?? 1) + 1 } : n))
          : [...list.slice(-3), { ...notice, id }];
      });
      // Errors and questions stay until closed.
      if (!notice.error && !notice.action) setTimeout(() => dismiss(id), 6000);
      return id;
    },
    [dismiss],
  );

  const notifyError = useCallback(
    (title: string, err: unknown) =>
      push({
        title,
        error: err instanceof ApiError ? err : new ApiError(0, "http.error", String(err)),
      }),
    [push],
  );
  const notify = useCallback(
    (title: string, text?: string, action?: NoticeAction) => push({ title, text, action }),
    [push],
  );

  return (
    <NotifierContext.Provider value={{ notifyError, notify, dismiss }}>
      {children}
      <div className="notices" aria-live="polite">
        {notices.map((n) => (
          <div key={n.id} className={n.error ? "notice notice-error" : "notice"} role="status">
            <div className="notice-head">
              <strong>{n.title}</strong>
              {n.count && <span className="notice-count">{t("errors.times", { n: n.count })}</span>}
              <button
                type="button"
                className="notice-close"
                aria-label={t("about.close")}
                onClick={() => dismiss(n.id)}
              >
                <X />
              </button>
            </div>
            {n.error && (
              <>
                <p>{errorText(n.error.code)}</p>
                <ErrorReason error={n.error} />
                <div className="notice-actions">
                  {driverInstaller(n.error.code) && (
                    <button
                      type="button"
                      className="button"
                      onClick={() => {
                        dismiss(n.id);
                        driverInstaller(n.error?.code ?? "")?.install();
                      }}
                    >
                      {t("drivers.install", { name: driverInstaller(n.error.code)?.name })}
                    </button>
                  )}
                  {diagnosticsFor(n.error.code) && (
                    <button
                      type="button"
                      className="button"
                      onClick={diagnosticsFor(n.error.code) ?? undefined}
                    >
                      {t("errors.diagnostics")}
                    </button>
                  )}
                  <CopyDetails details={errorDetails(n.title, errorText(n.error.code), n.error)} />
                </div>
              </>
            )}
            {n.text && <p>{n.text}</p>}
            {n.action && (
              <div className="notice-actions">
                <button
                  type="button"
                  className="button"
                  onClick={() => {
                    dismiss(n.id);
                    n.action?.run();
                  }}
                >
                  {n.action.label}
                </button>
              </div>
            )}
          </div>
        ))}
      </div>
    </NotifierContext.Provider>
  );
}

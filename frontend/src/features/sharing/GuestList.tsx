import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { api, type GuestSession } from "../../api/client";
import { useNotifier } from "../../components/notifier";

const REFRESH_MS = 5000;

/** Who is logged in, each with a way to log them out. */
export function GuestList({ onChange }: { onChange: () => void }) {
  const { t, i18n } = useTranslation();
  const { notifyError } = useNotifier();
  const [sessions, setSessions] = useState<GuestSession[]>([]);

  const load = useCallback(
    () =>
      api.guestSessions().then(setSessions, () => {
        // Told by the rest of the page; the list keeps what it showed.
      }),
    [],
  );
  useEffect(() => {
    void load();
    const timer = window.setInterval(() => void load(), REFRESH_MS);
    return () => window.clearInterval(timer);
  }, [load]);

  if (!sessions.length) return null;
  const time = (at: number) =>
    new Date(at * 1000).toLocaleString(i18n.language, { dateStyle: "short", timeStyle: "short" });
  const close = (session: GuestSession) =>
    void api
      .closeGuestSession(session.id)
      .catch((err: unknown) => notifyError(t("sharing.disconnect"), err))
      .then(load)
      .then(onChange);

  return (
    <>
      <table className="table table-controls">
        <thead>
          <tr>
            <th>{t("sharing.name")}</th>
            <th>{t("sharing.address")}</th>
            <th>{t("sharing.since")}</th>
            <th>{t("sharing.lastSeen")}</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {sessions.map((session) => (
            <tr key={session.id}>
              <td>{session.account}</td>
              <td className="mono">{session.address}</td>
              <td>{time(session.since)}</td>
              <td>{time(session.last_seen)}</td>
              <td>
                <button type="button" className="button" onClick={() => close(session)}>
                  {t("sharing.disconnect")}
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="prefs-muted">{t("sharing.disconnectHint")}</p>
    </>
  );
}

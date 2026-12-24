import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { api, type Config, type SharingState } from "../../api/client";
import { Accounts } from "./Accounts";
import { GuestList } from "./GuestList";

interface Props {
  web: Config["web"];
  onChange: (web: Config["web"]) => void;
}

/** Preferences > Interface: LAN sharing and its accounts (F-100, F-105). */
export function SharingPrefs({ web, onChange }: Props) {
  const { t } = useTranslation();
  const [state, setState] = useState<SharingState | null>(null);

  const load = () =>
    api
      .sharing()
      .then(setState)
      .catch(() => setState(null));

  useEffect(() => {
    void load();
  }, []);

  return (
    <>
      <label className="prefs-check">
        <input
          type="checkbox"
          checked={web.share_on_lan}
          disabled={!state?.accounts.length && !web.share_on_lan}
          onChange={(e) => onChange({ ...web, share_on_lan: e.target.checked })}
        />
        {t("sharing.enable")}
      </label>
      <p className="prefs-muted prefs-indent">{t("sharing.enableHint")}</p>
      <label className="prefs-field prefs-inline prefs-indent">
        <span>{t("sharing.httpsPort")}</span>
        <input
          type="number"
          min={1024}
          max={65535}
          value={web.https_port}
          onChange={(e) => onChange({ ...web, https_port: Number(e.target.value) })}
        />
      </label>
      {state && <Accounts accounts={state.accounts} onChange={load} />}
      {state?.problem && (
        <p className="note note-warn prefs-indent" role="alert">
          {state.problem}
        </p>
      )}
      {state?.active && (
        <div className="prefs-indent">
          <p>{t("sharing.active", { count: state.guests })}</p>
          <ul className="prefs-muted">
            {state.addresses.map((address) => (
              <li key={address} className="mono">
                {`https://${address}:${state.https_port}/`}
              </li>
            ))}
          </ul>
          <GuestList onChange={() => void load()} />
          <p className="prefs-muted">
            {t("sharing.fingerprint")} <span className="mono">{state.fingerprint}</span>
          </p>
          <p className="prefs-muted">
            {state.firewall
              ? t("sharing.firewallOpened", { firewall: state.firewall })
              : t("sharing.firewallNone")}
          </p>
        </div>
      )}
    </>
  );
}

import { useCallback } from "react";
import { useTranslation } from "react-i18next";

import { api, peerScope, type PeerInfo } from "../../api/client";
import { ErrorMessage } from "../../components/ErrorMessage";
import { shownName } from "../pve/address";
import { UsageView } from "../pve/UsageView";
import { useUsage } from "../pve/useUsage";
import { usePeersContext } from "./peersContext";
import "../vm/VmTab.css";
import "../pve/ServerTab.css";

/** The computer of another KVM Studio: how busy it is. Nothing is changed from here. */
export function PeerTab({ peer, active }: { peer: PeerInfo | null; active: boolean }) {
  const { t } = useTranslation();
  const peers = usePeersContext();
  if (!peer || !peers) return <div className="vm-tab-note">{t("pve.serverGone")}</div>;
  if (!peer.connected) {
    return (
      <div className="vm-summary">
        <h1 className="vm-summary-name">{shownName(peer)}</h1>
        <p className="vm-summary-state">{t("pve.disconnected")}</p>
        <button type="button" className="button" onClick={() => peers.connect(peer)}>
          {t("pve.connectAgain")}
        </button>
      </div>
    );
  }
  return (
    <div className="server-tab">
      <div className="server-head">
        <h1>{shownName(peer)}</h1>
        <span className="muted">{t("peers.kind")}</span>
        <div className="server-buttons">
          <button type="button" className="button" onClick={() => peers.create(peer)}>
            {t("menu.newVm")}
          </button>
        </div>
      </div>
      <div className="server-body">
        <PeerSummary peer={peer} active={active} />
      </div>
    </div>
  );
}

function PeerSummary({ peer, active }: { peer: PeerInfo; active: boolean }) {
  const { t } = useTranslation();
  const read = useCallback(() => api.hostSummary(peerScope(peer.id)), [peer.id]);
  const { usage, error } = useUsage(read, active);
  // Versions before 1.2.5 do not know the question.
  if (error?.status === 404) return <p className="muted">{t("peers.noSummary")}</p>;
  if (!usage) return error ? <ErrorMessage error={error} /> : <p>{t("library.loading")}</p>;
  return (
    <>
      {error && <ErrorMessage error={error} />}
      <UsageView
        name={shownName(peer)}
        usage={usage}
        version={t("peers.versionValue", { version: usage.version })}
      />
    </>
  );
}

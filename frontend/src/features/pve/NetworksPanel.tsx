import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  type ApiError,
  api,
  type PveNetwork,
  type PveNetworkChange,
  type PveNetworks,
  type PveServer,
} from "../../api/client";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { Dialog } from "../../components/Dialog";
import { ErrorMessage } from "../../components/ErrorMessage";
import { shownName } from "./address";
import { asError } from "./useNode";

interface Props {
  server: PveServer;
  node: string;
}

/** The first bridge name not in use. */
function nextBridge(networks: PveNetwork[]): string {
  let n = 0;
  while (networks.some((x) => x.name === `vmbr${n}`)) n += 1;
  return `vmbr${n}`;
}

function BridgeDialog({
  network,
  networks,
  onSave,
  onClose,
}: {
  /** Null: a new one. */
  network: PveNetwork | null;
  networks: PveNetwork[];
  onSave: (name: string, change: PveNetworkChange) => Promise<unknown>;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const [name, setName] = useState(network?.name ?? nextBridge(networks));
  const [draft, setDraft] = useState<PveNetworkChange>({
    ports: network?.ports ?? "",
    cidr: network?.cidr ?? "",
    gateway: network?.gateway ?? "",
    vlan_aware: network?.vlan_aware ?? false,
    autostart: network?.autostart ?? true,
    comment: network?.comment ?? "",
  });
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (change: Partial<PveNetworkChange>) => setDraft({ ...draft, ...change });
  const title = network ? t("pve.editBridge", { name }) : t("pve.addBridge");
  const field = (key: "cidr" | "gateway" | "ports" | "comment", example?: string) => (
    <>
      <label htmlFor={`pve-net-${key}`}>{t(`pve.net.${key}`)}</label>
      <input
        id={`pve-net-${key}`}
        type="text"
        value={draft[key]}
        placeholder={example}
        onChange={(e) => set({ [key]: e.target.value })}
      />
    </>
  );
  return (
    <Dialog
      open
      width={560}
      onOpenChange={(open) => !open && onClose()}
      title={title}
      buttons={
        <>
          <button
            type="button"
            className="button button-primary"
            disabled={busy || !name}
            onClick={() => {
              setBusy(true);
              onSave(name, draft).then(onClose, (err: unknown) => {
                setBusy(false);
                setError(asError(err));
              });
            }}
          >
            {t("common.ok")}
          </button>
          <button type="button" className="button" onClick={onClose}>
            {t("common.cancel")}
          </button>
        </>
      }
    >
      {error && <ErrorMessage error={error} />}
      <div className="form">
        <label htmlFor="pve-net-name">{t("pve.name")}</label>
        <input
          id="pve-net-name"
          type="text"
          value={name}
          maxLength={15}
          disabled={network !== null}
          onChange={(e) => setName(e.target.value)}
        />
        {field("cidr", "10.10.0.1/24")}
        {field("gateway")}
        {field("ports", "eno1")}
        {field("comment")}
      </div>
      <p className="muted">{t("pve.net.portsHint")}</p>
      <label className="check">
        <input
          type="checkbox"
          checked={draft.vlan_aware}
          onChange={(e) => set({ vlan_aware: e.target.checked })}
        />
        {t("pve.net.vlanAware")}
      </label>
      <label className="check">
        <input
          type="checkbox"
          checked={draft.autostart}
          onChange={(e) => set({ autostart: e.target.checked })}
        />
        {t("pve.net.autostart")}
      </label>
    </Dialog>
  );
}

type Pending =
  | { kind: "edit"; network: PveNetwork | null }
  | { kind: "delete"; network: PveNetwork }
  | { kind: "apply" }
  | null;

/** The networks of a server. Changes wait there until they are applied, all at once. */
export function NetworksPanel({ server, node }: Props) {
  const { t } = useTranslation();
  const [found, setFound] = useState<PveNetworks | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [pending, setPending] = useState<Pending>(null);
  const load = useCallback(
    () =>
      api.pveNetworks(server.id, node).then(
        (list) => {
          setFound(list);
          setError(null);
        },
        (err: unknown) => setError(asError(err)),
      ),
    [server.id, node],
  );
  useEffect(() => {
    void load();
  }, [load]);
  const close = () => setPending(null);

  return (
    <>
      {error && <ErrorMessage error={error} />}
      {found?.pending && (
        <div className="note note-warn">
          <div>
            <p>{t("pve.net.pending")}</p>
            <details>
              <summary>{t("pve.net.changes")}</summary>
              <pre className="code-box">{found.pending}</pre>
            </details>
            <div className="server-buttons">
              <button
                type="button"
                className="button button-primary"
                onClick={() => setPending({ kind: "apply" })}
              >
                {t("pve.net.apply")}
              </button>
              <button
                type="button"
                className="button"
                onClick={() =>
                  void api
                    .pveDiscardNetworks(server.id, node)
                    .then(load, (err: unknown) => setError(asError(err)))
                }
              >
                {t("pve.net.discard")}
              </button>
            </div>
          </div>
        </div>
      )}
      <div className="server-buttons">
        <button
          type="button"
          className="button"
          disabled={!found}
          onClick={() => setPending({ kind: "edit", network: null })}
        >
          {t("pve.addBridge")}
        </button>
      </div>
      <table className="table">
        <thead>
          <tr>
            <th>{t("pve.name")}</th>
            <th>{t("pve.net.kind")}</th>
            <th>{t("pve.net.cidr")}</th>
            <th>{t("pve.net.ports")}</th>
            <th>{t("pve.net.state")}</th>
            <th>{t("pve.net.comment")}</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {found?.networks.map((n) => (
            <tr key={n.name}>
              <td>{n.name}</td>
              <td>{t(`pve.net.kinds.${n.kind}`, { defaultValue: n.kind })}</td>
              <td>{n.cidr}</td>
              <td>{n.ports}</td>
              <td>{t(n.active ? "pve.net.up" : "pve.net.down")}</td>
              <td>{n.comment}</td>
              <td>
                {n.editable && (
                  <div className="server-buttons">
                    <button
                      type="button"
                      className="button"
                      onClick={() => setPending({ kind: "edit", network: n })}
                    >
                      {t("pve.net.edit")}
                    </button>
                    <button
                      type="button"
                      className="button"
                      onClick={() => setPending({ kind: "delete", network: n })}
                    >
                      {t("pve.net.delete")}
                    </button>
                  </div>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {pending?.kind === "edit" && (
        <BridgeDialog
          network={pending.network}
          networks={found?.networks ?? []}
          onSave={(name, change) =>
            (pending.network
              ? api.pveChangeNetwork(server.id, node, name, change)
              : api.pveCreateNetwork(server.id, node, name, change)
            ).then(load)
          }
          onClose={close}
        />
      )}
      {pending?.kind === "delete" && (
        <ConfirmDialog
          title={t("pve.net.delete")}
          confirmLabel={t("pve.net.delete")}
          onConfirm={() => api.pveDeleteNetwork(server.id, node, pending.network.name).then(load)}
          onClose={close}
        >
          <p>{t("pve.net.deleteConfirm", { name: pending.network.name })}</p>
        </ConfirmDialog>
      )}
      {pending?.kind === "apply" && (
        <ConfirmDialog
          title={t("pve.net.apply")}
          confirmLabel={t("pve.net.apply")}
          busyLabel={t("pve.net.applying")}
          onConfirm={() => api.pveApplyNetworks(server.id, node).finally(load)}
          onClose={close}
        >
          <p>{t("pve.net.applyConfirm", { host: shownName(server) })}</p>
        </ConfirmDialog>
      )}
    </>
  );
}

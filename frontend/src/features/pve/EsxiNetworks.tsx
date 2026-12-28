import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { type ApiError, api, type EsxiNetwork, type PveServer } from "../../api/client";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { Dialog } from "../../components/Dialog";
import { ErrorMessage } from "../../components/ErrorMessage";
import { shownName } from "./address";
import { asError } from "./useNode";

/** The last VLAN is ESXi's own way to let them all through. */
const LAST_VLAN = 4095;

function NetworkDialog({
  network,
  switches,
  onSave,
  onClose,
}: {
  /** Null for a new one. */
  network: EsxiNetwork | null;
  switches: string[];
  onSave: (values: { name: string; switch: string | null; vlan: number }) => Promise<unknown>;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const [name, setName] = useState(network?.name ?? "");
  const [on, setOn] = useState(network?.switch ?? switches[0] ?? "");
  const [vlan, setVlan] = useState(network?.vlan ?? 0);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const save = () => {
    setBusy(true);
    onSave({ name: name.trim(), switch: on || null, vlan }).catch((err: unknown) => {
      setBusy(false);
      setError(asError(err));
    });
  };
  return (
    <Dialog
      open
      onOpenChange={(open) => !open && onClose()}
      title={t(network ? "esxi.editNetwork" : "esxi.addNetwork")}
      buttons={
        <>
          <button
            type="button"
            className="button button-primary"
            disabled={busy || !name.trim() || vlan < 0 || vlan > LAST_VLAN}
            onClick={save}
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
        <label htmlFor="esxi-net-name">{t("pve.name")}</label>
        <input
          id="esxi-net-name"
          type="text"
          value={name}
          maxLength={47}
          disabled={network !== null}
          onChange={(e) => setName(e.target.value)}
        />
        <label htmlFor="esxi-net-switch">{t("esxi.switch")}</label>
        <select
          id="esxi-net-switch"
          value={on}
          disabled={network !== null}
          onChange={(e) => setOn(e.target.value)}
        >
          {switches.map((s) => (
            <option key={s}>{s}</option>
          ))}
          <option value="">{t("esxi.isolated")}</option>
        </select>
        <label htmlFor="esxi-net-vlan">{t("pve.vlan")}</label>
        <input
          id="esxi-net-vlan"
          type="number"
          min={0}
          max={LAST_VLAN}
          value={vlan || ""}
          placeholder={t("pve.noVlan")}
          onChange={(e) => setVlan(Number(e.target.value))}
        />
      </div>
    </Dialog>
  );
}

/** The networks of an ESXi server, where the cards of its VMs are plugged. */
export function EsxiNetworks({ server, node }: { server: PveServer; node: string }) {
  const { t } = useTranslation();
  const [networks, setNetworks] = useState<EsxiNetwork[] | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [editing, setEditing] = useState<EsxiNetwork | "new" | null>(null);
  const [deleting, setDeleting] = useState<EsxiNetwork | null>(null);
  const load = useCallback(
    () =>
      api.esxiNetworks(server.id, node).then(setNetworks, (err: unknown) => setError(asError(err))),
    [server.id, node],
  );
  useEffect(() => void load(), [load]);

  return (
    <>
      {error && <ErrorMessage error={error} />}
      <div className="server-buttons">
        <button
          type="button"
          className="button"
          disabled={!networks}
          onClick={() => setEditing("new")}
        >
          {t("esxi.addNetwork")}
        </button>
      </div>
      <table className="table">
        <thead>
          <tr>
            <th>{t("pve.name")}</th>
            <th>{t("esxi.switch")}</th>
            <th>{t("pve.vlan")}</th>
            <th>{t("esxi.uplinks")}</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {networks?.map((n) => (
            <tr key={n.name}>
              <td>{n.name}</td>
              <td>{n.switch}</td>
              <td>{n.vlan || t("pve.noVlan")}</td>
              <td>{n.uplinks.join(", ") || t("esxi.noUplink")}</td>
              <td>
                {n.management ? (
                  <span className="muted">{t("esxi.management")}</span>
                ) : (
                  <div className="server-buttons">
                    <button type="button" className="button" onClick={() => setEditing(n)}>
                      {t("esxi.edit")}
                    </button>
                    <button type="button" className="button" onClick={() => setDeleting(n)}>
                      {t("esxi.delete")}
                    </button>
                  </div>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {editing && (
        <NetworkDialog
          network={editing === "new" ? null : editing}
          switches={[...new Set((networks ?? []).map((n) => n.switch))]}
          onSave={(values) =>
            (editing === "new"
              ? api.esxiCreateNetwork(server.id, node, values)
              : api.esxiChangeNetwork(server.id, node, editing.name, values.vlan)
            ).then(() => {
              setEditing(null);
              return load();
            })
          }
          onClose={() => setEditing(null)}
        />
      )}
      {deleting && (
        <ConfirmDialog
          title={t("esxi.deleteNetwork")}
          confirmLabel={t("esxi.deleteNetwork")}
          onConfirm={() => api.esxiDeleteNetwork(server.id, node, deleting.name).then(load)}
          onClose={() => setDeleting(null)}
        >
          <p>{t("esxi.deleteNetworkConfirm", { name: deleting.name, host: shownName(server) })}</p>
        </ConfirmDialog>
      )}
    </>
  );
}

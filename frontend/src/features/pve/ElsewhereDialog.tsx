import { useState } from "react";
import { useTranslation } from "react-i18next";

import { type ApiError, api, type PveServer } from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { ErrorMessage } from "../../components/ErrorMessage";
import { useTasks } from "../../components/taskContext";
import { NodeFields } from "./NodeFields";
import type { RemoteVm } from "./pveContext";
import { asError, diskStorages, useNode } from "./useNode";

interface Props {
  remote: RemoteVm;
  /** The other servers of the same manager, at least one. */
  servers: PveServer[];
  onDone: () => void;
  onClose: () => void;
}

/** A VM goes to another server of a Datacenter Manager, which moves it without a stop. */
export function ElsewhereDialog({ remote: { server, vm }, servers, onDone, onClose }: Props) {
  const { t } = useTranslation();
  const { track } = useTasks();
  const [target, setTarget] = useState(servers[0]?.id ?? "");
  const choice = useNode(target);
  const [chosen, setStorage] = useState("");
  const [plugged, setBridge] = useState("");
  const [keep, setKeep] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const failed = error ?? choice.error;
  const storages = diskStorages(choice.resources);
  const storage = storages.find((s) => s.name === chosen)?.name ?? storages[0]?.name ?? "";
  const bridge = plugged || (choice.resources?.bridges[0] ?? "");
  const name = servers.find((s) => s.id === target)?.name ?? "";

  const submit = () => {
    setBusy(true);
    api.pveMigrateElsewhere(server.id, vm.vmid, { server: target, storage, bridge, keep }).then(
      (task) => {
        track(
          task,
          t("pdm.moveTask", { name: vm.name, server: name }),
          t("pdm.moveDone", { name: vm.name, server: name }),
          onDone,
        );
        onClose();
      },
      (err: unknown) => {
        setBusy(false);
        setError(asError(err));
      },
    );
  };
  return (
    <Dialog
      open
      onOpenChange={(open) => !open && onClose()}
      title={t("pdm.moveTitle", { name: vm.name })}
      buttons={
        <>
          <button
            type="button"
            className="button button-primary"
            disabled={busy || !storage || !bridge}
            onClick={submit}
          >
            {t("pve.move")}
          </button>
          <button type="button" className="button" onClick={onClose}>
            {t("common.cancel")}
          </button>
        </>
      }
    >
      {failed && <ErrorMessage error={failed} />}
      <p>{t(vm.state === "running" ? "pdm.moveOn" : "pdm.moveOff")}</p>
      <div className="form">
        <label htmlFor="pdm-server">{t("pve.server")}</label>
        <select id="pdm-server" value={target} onChange={(e) => setTarget(e.target.value)}>
          {servers.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}
            </option>
          ))}
        </select>
        <NodeFields
          choice={{ ...choice, nodes: [] }}
          storage={storage}
          onStorage={setStorage}
          bridge={bridge}
          onBridge={setBridge}
        />
      </div>
      <label className="check">
        <input type="checkbox" checked={keep} onChange={(e) => setKeep(e.target.checked)} />
        {t("pdm.keep")}
      </label>
    </Dialog>
  );
}

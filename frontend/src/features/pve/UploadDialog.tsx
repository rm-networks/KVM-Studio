import { useState } from "react";
import { useTranslation } from "react-i18next";

import { api, type PveServer, type VmSummary } from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { ErrorMessage } from "../../components/ErrorMessage";
import { useNotifier } from "../../components/notifier";
import { useTasks } from "../../components/taskContext";
import { NodeFields } from "./NodeFields";
import { useWarnings } from "./useWarnings";
import { asRemoteName, diskStorages, isRemoteName, useNode } from "./useNode";

interface Props {
  vm: VmSummary;
  /** Connected servers, at least one. */
  servers: PveServer[];
  onDone: () => void;
  onClose: () => void;
}

/** VM > Manage > Copy to a Server: the VM stays here, a copy is made there. */
export function UploadDialog({ vm, servers, onDone, onClose }: Props) {
  const { t } = useTranslation();
  const { notifyError } = useNotifier();
  const { track } = useTasks();
  const warn = useWarnings();
  const [serverId, setServerId] = useState(servers[0]?.id ?? "");
  const choice = useNode(serverId);
  const [name, setName] = useState(asRemoteName(vm.name));
  const [storage, setStorage] = useState<string>();
  const [bridge, setBridge] = useState<string>();
  const [busy, setBusy] = useState(false);
  const { resources } = choice;
  const storages = diskStorages(resources);
  const into = storages.find((s) => s.name === storage)?.name ?? storages[0]?.name ?? "";
  const plug = bridge ?? resources?.bridges[0] ?? "";
  const staging = resources?.storages.some((s) => s.content.includes("import")) ?? true;
  const ready = resources && into && staging && isRemoteName(name) && !busy;

  const submit = () => {
    setBusy(true);
    api
      .pveUpload(serverId, {
        uuid: vm.uuid,
        node: choice.node,
        storage: into,
        bridge: plug || null,
        name,
      })
      .then(
        (task) => {
          track(
            task,
            t("pve.uploadTask", { name: vm.name }),
            t("pve.uploadDone", { name }),
            (end) => {
              warn(name, end);
              onDone();
            },
          );
          onClose();
        },
        (err: unknown) => {
          setBusy(false);
          notifyError(t("pve.uploadTitle", { name: vm.name }), err);
        },
      );
  };

  return (
    <Dialog
      open
      width={520}
      onOpenChange={(open) => !open && onClose()}
      title={t("pve.uploadTitle", { name: vm.name })}
      buttons={
        <>
          <button
            type="button"
            className="button button-primary"
            disabled={!ready}
            onClick={submit}
          >
            {t("pve.copy")}
          </button>
          <button type="button" className="button" onClick={onClose}>
            {t("common.cancel")}
          </button>
        </>
      }
    >
      <p>{t("pve.uploadIntro")}</p>
      {choice.error && <ErrorMessage error={choice.error} />}
      {!staging && (
        <div className="note note-warn">
          <span>{t("errors.pve.no_import_storage")}</span>
        </div>
      )}
      <div className="form">
        {servers.length > 1 && (
          <>
            <label htmlFor="pve-server">{t("pve.server")}</label>
            <select id="pve-server" value={serverId} onChange={(e) => setServerId(e.target.value)}>
              {servers.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.host}
                </option>
              ))}
            </select>
          </>
        )}
        <label htmlFor="pve-name">{t("pve.name")}</label>
        <input
          id="pve-name"
          type="text"
          value={name}
          maxLength={255}
          onChange={(e) => setName(e.target.value)}
        />
        <NodeFields
          choice={choice}
          storage={into}
          onStorage={setStorage}
          bridge={plug}
          onBridge={setBridge}
        />
      </div>
      {!isRemoteName(name) && <p className="field-error">{t("errors.pve.bad_name")}</p>}
    </Dialog>
  );
}

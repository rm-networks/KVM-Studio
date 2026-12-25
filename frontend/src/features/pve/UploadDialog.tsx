import { useState } from "react";
import { useTranslation } from "react-i18next";

import { ApiError, api, isEsxiId, type PveServer } from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { ErrorMessage } from "../../components/ErrorMessage";
import { useTasks } from "../../components/taskContext";
import { shownName } from "./address";
import { NodeFields } from "./NodeFields";
import type { CopySource } from "./pveContext";
import { type UnknownKey, unknownKey } from "./sshKey";
import { SshKeyNote } from "./SshKeyNote";
import { useWarnings } from "./useWarnings";
import { asRemoteName, diskStorages, isEsxiName, isRemoteName, useNode } from "./useNode";

interface Props {
  source: CopySource;
  /** Connected servers it can go to, at least one. */
  servers: PveServer[];
  /** The one it was dropped on. */
  initial?: PveServer;
  onDone: () => void;
  onClose: () => void;
}

/** Copy a VM to a server, from this computer or from another server: the VM stays where it is. */
export function UploadDialog({ source, servers, initial, onDone, onClose }: Props) {
  const { t } = useTranslation();
  const { track } = useTasks();
  const warn = useWarnings();
  const [serverId, setServerId] = useState((initial ?? servers[0])?.id ?? "");
  const remote = "remote" in source ? source.remote : null;
  const vm = "remote" in source ? source.remote.vm : source.local;
  // The SSH key of one of the servers, when it was never seen or changed.
  const [unknown, setUnknown] = useState<UnknownKey | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const choice = useNode(serverId);
  const esxi = isEsxiId(serverId);
  // Until it is typed, the closest name the chosen server takes.
  const [typed, setName] = useState<string>();
  const name = typed ?? (esxi ? vm.name : asRemoteName(vm.name));
  const named = esxi ? isEsxiName(name) : isRemoteName(name);
  const [storage, setStorage] = useState<string>();
  const [bridge, setBridge] = useState<string>();
  const [busy, setBusy] = useState(false);
  const { resources } = choice;
  const storages = diskStorages(resources);
  const into = storages.find((s) => s.name === storage)?.name ?? storages[0]?.name ?? "";
  const plug = bridge ?? resources?.bridges[0] ?? "";
  const staging = esxi || (resources?.storages.some((s) => s.content.includes("import")) ?? true);
  const ready = resources && into && staging && named && !busy;

  const submit = () => {
    setBusy(true);
    setError(null);
    const there = {
      node: choice.node,
      storage: into,
      bridge: plug || null,
      name,
      accepted_key: unknown?.fingerprint ?? null,
    };
    ("remote" in source
      ? api.pveTransfer(source.remote.server.id, source.remote.vm.vmid, {
          ...there,
          server: serverId,
        })
      : api.pveUpload(serverId, { ...there, uuid: source.local.uuid })
    ).then(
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
        setUnknown(null);
        const failure = err instanceof ApiError ? err : new ApiError(0, "http.error", String(err));
        const key = unknownKey(failure);
        if (key) setUnknown(key);
        else setError(failure);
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
            className={unknown?.changed ? "button button-danger" : "button button-primary"}
            disabled={!ready}
            onClick={submit}
          >
            {t(unknown ? "pve.trust" : "pve.copy")}
          </button>
          <button type="button" className="button" onClick={onClose}>
            {t("common.cancel")}
          </button>
        </>
      }
    >
      {unknown ? (
        <SshKeyNote unknown={unknown} />
      ) : (
        <>
          {error && <ErrorMessage error={error} />}
          <p>{t(remote ? "pve.transferIntro" : "pve.uploadIntro")}</p>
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
                <select
                  id="pve-server"
                  value={serverId}
                  onChange={(e) => setServerId(e.target.value)}
                >
                  {servers.map((s) => (
                    <option key={s.id} value={s.id}>
                      {shownName(s)}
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
          {!named && (
            <p className="field-error">
              {t(esxi ? "errors.esxi.bad_name" : "errors.pve.bad_name")}
            </p>
          )}
          {esxi && <p className="muted">{t("esxi.copyHint")}</p>}
        </>
      )}
    </Dialog>
  );
}

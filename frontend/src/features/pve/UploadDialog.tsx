import { useState } from "react";
import { useTranslation } from "react-i18next";

import { ApiError, api, isEsxiId, type PveServer } from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { ErrorMessage } from "../../components/ErrorMessage";
import { useTasks } from "../../components/taskContext";
import { features } from "../../platform/features";
import { shownName } from "./address";
import { NodeFields } from "./NodeFields";
import { CopyNotes } from "./CopyNotes";
import { FollowFields } from "./FollowFields";
import { type CopySource, followed } from "./pveContext";
import { type UnknownKey, unknownKey } from "./sshKey";
import { SshKeyNote } from "./SshKeyNote";
import { useWarnings } from "./useWarnings";
import { asRemoteName, diskStorages, isEsxiName, isRemoteName, useNode } from "./useNode";

interface Props {
  sources: CopySource[];
  /** Connected servers it can go to, at least one. */
  servers: PveServer[];
  /** The one it was dropped on. */
  initial?: PveServer;
  onDone: () => void;
  onClose: () => void;
}

const vmOf = (source: CopySource) => ("remote" in source ? source.remote.vm : source.local);

/** Copy VMs to a server, from this computer or from another server: they stay where they are. */
export function UploadDialog({ sources, servers, initial, onDone, onClose }: Props) {
  const { t } = useTranslation();
  const { track } = useTasks();
  const warn = useWarnings();
  const [serverId, setServerId] = useState((initial ?? servers[0])?.id ?? "");
  const [first] = sources;
  const alone = sources.length === 1;
  const names = sources.map((s) => vmOf(s).name).join(", ");
  // Those already on their way, when a key is asked for the next ones.
  const [sent, setSent] = useState(0);
  const running = sources.some((s) => vmOf(s).state !== "shutoff");
  const [snapshots, setSnapshots] = useState(true);
  // The SSH key of one of the servers, when it was never seen or changed.
  const [unknown, setUnknown] = useState<UnknownKey | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const choice = useNode(serverId);
  const esxi = isEsxiId(serverId);
  // An ESXi server has no templates, a vCenter does.
  const plain =
    esxi &&
    !servers.find((s) => s.id === serverId)?.manager &&
    sources.some((s) => vmOf(s).template);
  // Until it is typed, the closest name the chosen server takes.
  const [typed, setName] = useState<string>();
  const nameFor = (source: CopySource) =>
    alone && typed !== undefined
      ? typed
      : esxi
        ? vmOf(source).name
        : asRemoteName(vmOf(source).name);
  const name = first ? nameFor(first) : "";
  const named = sources.every((s) => (esxi ? isEsxiName : isRemoteName)(nameFor(s)));
  // Whether the snapshots, or the state of a VM that runs, can go there.
  const follows =
    features().follow_disks && sources.every((s) => !("remote" in s) || followed(s.remote.server));
  const [storage, setStorage] = useState<string>();
  const [bridge, setBridge] = useState<string>();
  const [busy, setBusy] = useState(false);
  const { resources } = choice;
  const storages = diskStorages(resources);
  const into = storages.find((s) => s.name === storage)?.name ?? storages[0]?.name ?? "";
  const plug = bridge ?? resources?.bridges[0] ?? "";
  const staging = esxi || (resources?.storages.some((s) => s.content.includes("import")) ?? true);
  const ready = resources && into && staging && named && (!running || follows) && !busy;

  const submit = async () => {
    setBusy(true);
    setError(null);
    for (const [i, source] of sources.entries()) {
      if (i < sent) continue;
      const called = nameFor(source);
      const there = {
        node: choice.node,
        storage: into,
        bridge: plug || null,
        name: called,
        accepted_key: unknown?.fingerprint ?? null,
        live: vmOf(source).state !== "shutoff",
        snapshots: follows && !esxi && snapshots,
      };
      try {
        const task = await ("remote" in source
          ? api.pveTransfer(source.remote.server.id, source.remote.vm.vmid, {
              ...there,
              server: serverId,
            })
          : api.pveUpload(serverId, { ...there, uuid: source.local.uuid }));
        track(
          task,
          t("pve.uploadTask", { name: vmOf(source).name }),
          t("pve.uploadDone", { name: called }),
          (end) => {
            warn(called, end);
            onDone();
          },
        );
        setSent(i + 1);
      } catch (err) {
        setBusy(false);
        setUnknown(null);
        const failure = err instanceof ApiError ? err : new ApiError(0, "http.error", String(err));
        const key = unknownKey(failure);
        if (key) setUnknown(key);
        else setError(failure);
        return;
      }
    }
    onClose();
  };

  return (
    <Dialog
      open
      width={520}
      onOpenChange={(open) => !open && onClose()}
      title={t("pve.uploadTitle", { name: names })}
      buttons={
        <>
          <button
            type="button"
            className={unknown?.changed ? "button button-danger" : "button button-primary"}
            disabled={!ready}
            onClick={() => void submit()}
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
          <p>{t(first && "remote" in first ? "pve.transferIntro" : "pve.uploadIntro")}</p>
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
            {alone && (
              <>
                <label htmlFor="pve-name">{t("pve.name")}</label>
                <input
                  id="pve-name"
                  type="text"
                  value={name}
                  maxLength={255}
                  onChange={(e) => setName(e.target.value)}
                />
              </>
            )}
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
          {follows ? (
            <FollowFields
              sources={sources}
              running={running}
              snapshots={esxi ? null : snapshots}
              onSnapshots={setSnapshots}
            />
          ) : (
            running && (
              <div className="note note-warn">
                <span>{t("pve.followNot")}</span>
              </div>
            )
          )}
          {plain && (
            <div className="note note-warn">
              <span>{t("esxi.noTemplates")}</span>
            </div>
          )}
          <CopyNotes
            sources={sources}
            there={storages.find((s) => s.name === into)}
            here={!running}
          />
          {esxi && <p className="muted">{t("esxi.copyHint")}</p>}
        </>
      )}
    </Dialog>
  );
}

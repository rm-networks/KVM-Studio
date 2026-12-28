import { useState } from "react";
import { useTranslation } from "react-i18next";

import { ApiError, api, isEsxiId, type PveServer } from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { ErrorMessage } from "../../components/ErrorMessage";
import { useNotifier } from "../../components/notifier";
import { useTasks } from "../../components/taskContext";
import { baseName } from "../../platform/paths";
import { shownName } from "./address";
import { type FileContent, contentOf } from "./fileContent";
import { type UnknownKey, unknownKey } from "./sshKey";
import { SshKeyNote } from "./SshKeyNote";
import { useNode } from "./useNode";

interface Props {
  server: PveServer;
  paths: string[];
  onSent: () => void;
  onClose: () => void;
}

/** Files of this computer dropped or pasted on a server: where each one goes. */
export function SendFilesDialog({ server, paths, onSent, onClose }: Props) {
  const { t } = useTranslation();
  const { track } = useTasks();
  const { notifyError } = useNotifier();
  const { nodes, node, setNode, resources, error } = useNode(server.id);
  const [chosen, setChosen] = useState<Partial<Record<FileContent, string>>>({});
  // The files not started yet, once the server showed a key to accept.
  const [waiting, setWaiting] = useState<{ key: UnknownKey; from: number } | null>(null);
  const [busy, setBusy] = useState(false);
  const esxi = isEsxiId(server.id);

  const files = paths.map((path) => {
    const name = baseName(path);
    const content = esxi ? "iso" : contentOf(name);
    const storages = (resources?.storages ?? []).filter(
      (s) => content !== null && s.content.includes(content),
    );
    const storage =
      storages.find((s) => content && s.name === chosen[content])?.name ?? storages[0]?.name;
    return { path, name, content, storages, storage };
  });
  const ready = files.filter((f) => f.storage !== undefined);

  const send = async () => {
    setBusy(true);
    for (const [i, { path, name, storage }] of ready.entries()) {
      if (waiting && i < waiting.from) continue;
      const title = t("pve.imageTask", { name });
      try {
        const task = await api.pveSendImage(server.id, node, {
          storage: storage ?? "",
          path,
          accepted_key: waiting?.key.fingerprint ?? null,
        });
        track(task, title, t("pve.imageDone", { name, host: shownName(server) }), onSent);
      } catch (err) {
        const key = err instanceof ApiError ? unknownKey(err) : null;
        if (key) {
          setWaiting({ key, from: i });
          setBusy(false);
          return;
        }
        notifyError(title, err);
      }
    }
    onClose();
  };

  return (
    <Dialog
      open
      width={600}
      onOpenChange={(open) => !open && onClose()}
      title={t("pve.sendFiles", { host: shownName(server) })}
      buttons={
        <>
          <button
            type="button"
            className={waiting?.key.changed ? "button button-danger" : "button button-primary"}
            disabled={ready.length === 0 || busy}
            onClick={() => void send()}
          >
            {t(waiting ? "pve.trust" : "pve.send")}
          </button>
          <button type="button" className="button" onClick={onClose}>
            {t("common.cancel")}
          </button>
        </>
      }
    >
      {waiting && <SshKeyNote unknown={waiting.key} />}
      {error && <ErrorMessage error={error} />}
      {!waiting && nodes.length > 1 && (
        <div className="form">
          <label htmlFor="send-node">{t("pve.node")}</label>
          <select id="send-node" value={node} onChange={(e) => setNode(e.target.value)}>
            {nodes.map((n) => (
              <option key={n}>{n}</option>
            ))}
          </select>
        </div>
      )}
      <table className="table" hidden={waiting !== null}>
        <thead>
          <tr>
            <th>{t("pve.fileName")}</th>
            <th>{t("pve.storage")}</th>
          </tr>
        </thead>
        <tbody>
          {files.map(({ path, name, content, storages, storage }) => (
            <tr key={path}>
              <td title={path}>{name}</td>
              <td>
                {content === null ? (
                  <span className="field-error">{t("errors.pve.bad_file")}</span>
                ) : !resources ? (
                  t("library.loading")
                ) : storages.length === 0 ? (
                  <span className="field-error">
                    {t("pve.noStorageFor", { content: t(`pve.content.${content}`) })}
                  </span>
                ) : storages.length === 1 ? (
                  storage
                ) : (
                  <select
                    aria-label={t("pve.storageOf", { name })}
                    value={storage}
                    onChange={(e) => setChosen({ ...chosen, [content]: e.target.value })}
                  >
                    {storages.map((s) => (
                      <option key={s.name}>{s.name}</option>
                    ))}
                  </select>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </Dialog>
  );
}

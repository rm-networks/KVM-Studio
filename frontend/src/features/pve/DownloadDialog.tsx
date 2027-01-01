import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { ApiError, api, isEsxiId, type LibraryInfo, type Network } from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { ErrorMessage } from "../../components/ErrorMessage";
import { useTasks } from "../../components/taskContext";
import { NetworkOptions } from "../../components/NetworkOptions";
import { isValidName } from "../library/names";
import { shownName } from "./address";
import { CopyNotes } from "./CopyNotes";
import { FollowFields } from "./FollowFields";
import { followed, type RemoteVm } from "./pveContext";
import { type UnknownKey, unknownKey } from "./sshKey";
import { SshKeyNote } from "./SshKeyNote";
import { useWarnings } from "./useWarnings";

interface Props {
  remote: RemoteVm;
  /** The folder it was dropped on. */
  initialFolder?: string;
  library: LibraryInfo | null;
  /** Names already taken on this computer. */
  taken: string[];
  onClose: () => void;
}

/** Copy a VM of a server to this computer: it stays on the server. */
export function DownloadDialog({ remote, initialFolder = "", library, taken, onClose }: Props) {
  const { t } = useTranslation();
  const { track } = useTasks();
  const warn = useWarnings();
  const { server, vm } = remote;
  const [name, setName] = useState(vm.name);
  const [snapshots, setSnapshots] = useState(true);
  const [folder, setFolder] = useState(initialFolder);
  const [networks, setNetworks] = useState<Network[]>([]);
  const [network, setNetwork] = useState<string>();
  // The SSH key of the server, when it was never seen or is not the same any more.
  const [unknown, setUnknown] = useState<UnknownKey | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const plug =
    network ?? networks.find((n) => n.name === "kvmnet8")?.name ?? networks[0]?.name ?? "";
  const used = taken.includes(name);
  const ready = isValidName(name) && !used && !busy;

  useEffect(() => {
    let gone = false;
    api
      .networks()
      .then((list) => !gone && setNetworks(list))
      .catch(() => undefined);
    return () => {
      gone = true;
    };
  }, []);

  const submit = () => {
    setBusy(true);
    setError(null);
    api
      .pveDownload(server.id, vm.vmid, {
        name,
        folder,
        network: plug || null,
        accepted_key: unknown?.fingerprint,
        live: vm.state !== "shutoff",
        snapshots: followed(server) && snapshots,
      })
      .then(
        (task) => {
          track(
            task,
            t("pve.downloadTask", { name: vm.name }),
            t("pve.downloadDone", { name }),
            (end) => warn(name, end),
          );
          onClose();
        },
        (err: unknown) => {
          setBusy(false);
          setUnknown(null);
          const failure =
            err instanceof ApiError ? err : new ApiError(0, "http.error", String(err));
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
      title={t("pve.downloadTitle", { name: vm.name })}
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
          <p>
            {t(isEsxiId(server.id) ? "esxi.downloadIntro" : "pve.downloadIntro", {
              host: shownName(server),
            })}
          </p>
          <div className="form">
            <label htmlFor="pve-local-name">{t("pve.name")}</label>
            <input
              id="pve-local-name"
              type="text"
              value={name}
              maxLength={64}
              onChange={(e) => setName(e.target.value)}
            />
            {(library?.folders.length ?? 0) > 0 && (
              <>
                <label htmlFor="pve-folder">{t("pve.folder")}</label>
                <select id="pve-folder" value={folder} onChange={(e) => setFolder(e.target.value)}>
                  <option value="">{t("library.myComputer")}</option>
                  {library?.folders.map((f) => (
                    <option key={f}>{f}</option>
                  ))}
                </select>
              </>
            )}
            <label htmlFor="pve-network">{t("pve.network")}</label>
            <select id="pve-network" value={plug} onChange={(e) => setNetwork(e.target.value)}>
              <NetworkOptions networks={networks} />
              <option value="">{t("pve.noNetwork")}</option>
            </select>
          </div>
          {used && <p className="field-error">{t("errors.vm.exists")}</p>}
          {followed(server) && (
            <FollowFields
              sources={[{ remote }]}
              running={vm.state !== "shutoff"}
              snapshots={snapshots}
              onSnapshots={setSnapshots}
            />
          )}
          <CopyNotes sources={[{ remote }]} />
          <p className="muted">{t("pve.downloadHint")}</p>
        </>
      )}
    </Dialog>
  );
}

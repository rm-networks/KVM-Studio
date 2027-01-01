import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  ApiError,
  api,
  peerScope,
  type LibraryInfo,
  type Network,
  type PeerInfo,
  type VmSummary,
} from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { ErrorMessage } from "../../components/ErrorMessage";
import { useTasks } from "../../components/taskContext";
import { NetworkOptions } from "../../components/NetworkOptions";
import { isValidName } from "../library/names";
import { shownName } from "../pve/address";
import { CopyNotes } from "../pve/CopyNotes";
import { useWarnings } from "../pve/useWarnings";

interface Props {
  vm: VmSummary;
  /** Where it goes: this computer, or one of these KVM Studio. */
  to: "here" | PeerInfo[];
  /** The KVM Studio it comes from, when it comes here. */
  from?: PeerInfo;
  initial?: PeerInfo;
  /** The folder it was dropped on. */
  initialFolder?: string;
  onDone: () => void;
  onClose: () => void;
}

const asError = (err: unknown) =>
  err instanceof ApiError ? err : new ApiError(0, "http.error", String(err));

/** Copy a VM between this computer and another KVM Studio: the original stays where it is. */
export function PeerCopyDialog({
  vm,
  to,
  from,
  initial,
  initialFolder = "",
  onDone,
  onClose,
}: Props) {
  const { t } = useTranslation();
  const { track } = useTasks();
  const warn = useWarnings();
  const targets = to === "here" ? [] : to;
  const [peerId, setPeerId] = useState((initial ?? targets[0])?.id ?? "");
  const peer = targets.find((p) => p.id === peerId);
  const scope = to === "here" ? undefined : peerScope(peerId);
  const [name, setName] = useState(vm.name);
  const [folder, setFolder] = useState(initialFolder);
  const [there, setThere] = useState<{
    scope?: string;
    library: LibraryInfo;
    networks: Network[];
    taken: string[];
  } | null>(null);
  const [network, setNetwork] = useState<string>();
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let gone = false;
    Promise.all([api.library(scope), api.networks(scope), api.listVms(scope)]).then(
      ([library, networks, vms]) => {
        if (gone) return;
        // A guest there only plugs cards into the networks KVM Studio made.
        const usable = scope ? networks.filter((n) => n.managed) : networks;
        setThere({ scope, library, networks: usable, taken: vms.map((v) => v.name) });
        setError(null);
      },
      (err: unknown) => !gone && setError(asError(err)),
    );
    return () => {
      gone = true;
    };
  }, [scope]);

  // What was read of the computer chosen before says nothing of this one.
  const known = there?.scope === scope ? there : null;
  const networks = known?.networks ?? [];
  const plug =
    networks.find((n) => n.name === network)?.name ??
    (network === ""
      ? ""
      : (networks.find((n) => n.name === "kvmnet8")?.name ?? networks[0]?.name ?? ""));
  const into = known?.library.folders.includes(folder) ? folder : "";
  const used = known?.taken.includes(name) ?? false;
  const ready = known && isValidName(name) && !used && !busy;

  const submit = () => {
    setBusy(true);
    setError(null);
    const body = { name, folder: into, network: plug || null };
    (to === "here" && from
      ? api.peerDownload(from.id, vm.uuid, body)
      : api.peerUpload(peerId, vm.uuid, body)
    ).then(
      (task) => {
        const host = peer ? shownName(peer) : "";
        track(
          task,
          t(to === "here" ? "pve.downloadTask" : "peers.uploadTask", { name: vm.name, host }),
          t(to === "here" ? "pve.downloadDone" : "peers.uploadDone", { name, host }),
          (end) => {
            warn(name, end);
            onDone();
          },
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
      width={520}
      onOpenChange={(open) => !open && onClose()}
      title={t(to === "here" ? "pve.downloadTitle" : "peers.uploadTitle", { name: vm.name })}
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
      {error && <ErrorMessage error={error} />}
      <p>
        {t(to === "here" ? "peers.downloadIntro" : "peers.uploadIntro", {
          host: from && shownName(from),
        })}
      </p>
      <div className="form">
        {targets.length > 0 && (
          <>
            <label htmlFor="peer-to">{t("peers.computer")}</label>
            <select id="peer-to" value={peerId} onChange={(e) => setPeerId(e.target.value)}>
              {targets.map((p) => (
                <option key={p.id} value={p.id}>
                  {shownName(p)}
                </option>
              ))}
            </select>
          </>
        )}
        <label htmlFor="peer-name">{t("pve.name")}</label>
        <input
          id="peer-name"
          type="text"
          value={name}
          maxLength={64}
          onChange={(e) => setName(e.target.value)}
        />
        {(known?.library.folders.length ?? 0) > 0 && (
          <>
            <label htmlFor="peer-folder">{t("pve.folder")}</label>
            <select id="peer-folder" value={into} onChange={(e) => setFolder(e.target.value)}>
              <option value="">{t("library.myComputer")}</option>
              {known?.library.folders.map((f) => (
                <option key={f}>{f}</option>
              ))}
            </select>
          </>
        )}
        <label htmlFor="peer-network">{t("pve.network")}</label>
        <select id="peer-network" value={plug} onChange={(e) => setNetwork(e.target.value)}>
          <NetworkOptions networks={networks} />
          <option value="">{t("pve.noNetwork")}</option>
        </select>
      </div>
      {used && <p className="field-error">{t("errors.vm.exists")}</p>}
      <CopyNotes sources={[{ local: vm }]} />
      <p className="muted">{t("pve.downloadHint")}</p>
    </Dialog>
  );
}

import { type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  ApiError,
  api,
  type LibraryInfo,
  peerScope,
  type PeerInfo,
  type VmSummary,
} from "../../api/client";
import { shownName } from "../pve/address";
import { useAway } from "../pve/away";
import { ServerNameDialog } from "../pve/ServerNameDialog";
import { useNotifier } from "../../components/notifier";
import { ConfirmDialog } from "../vm/ConfirmDialog";
import { NewVmWizard } from "../wizard/NewVmWizard";
import { PeerCopyDialog } from "./PeerCopyDialog";
import type { PeersActions } from "./peersContext";

const POLL_MS = 3000;

interface Options {
  /** False for a guest of LAN sharing. */
  enabled: boolean;
  openTab: (id: string, name: string) => void;
  /** Asks for the password of a peer already known. */
  askPassword: (peer: PeerInfo) => void;
}

/** The other KVM Studio: who is known, their VMs, and the dialogs that are not a VM's own. */
export function usePeers({ enabled, openTab, askPassword }: Options): {
  peers: PeersActions | null;
  dialogs: ReactNode;
} {
  const { t } = useTranslation();
  const { notify, notifyError } = useNotifier();
  const [peers, setPeers] = useState<PeerInfo[]>([]);
  const [vms, setVms] = useState<ReadonlyMap<string, VmSummary[]>>(new Map());
  const [forgetting, setForgetting] = useState<PeerInfo | null>(null);
  const [renaming, setRenaming] = useState<PeerInfo | null>(null);
  const [creating, setCreating] = useState<{ peer: PeerInfo; library: LibraryInfo } | null>(null);
  const [copying, setCopying] = useState<{
    vm: VmSummary;
    from?: PeerInfo;
    to?: PeerInfo;
    folder?: string;
  } | null>(null);
  const { away, answered, failed, reset } = useAway();
  const askRef = useRef(askPassword);
  useEffect(() => {
    askRef.current = askPassword;
  });

  const readPeers = useCallback(() => {
    if (!enabled) return;
    api
      .peers()
      .then(setPeers)
      .catch(() => undefined);
  }, [enabled]);
  useEffect(readPeers, [readPeers]);

  const readVms = useCallback(
    (peer: PeerInfo) =>
      api.listVms(peerScope(peer.id)).then(
        (list) => {
          answered(peer.id, shownName(peer));
          // The same objects while nothing changes: open dialogs depend on them.
          setVms((all) =>
            JSON.stringify(all.get(peer.id)) === JSON.stringify(list)
              ? all
              : new Map(all).set(peer.id, list),
          );
        },
        (err: unknown) => {
          if (err instanceof ApiError && err.code === "peer.signed_out") readPeers();
          failed(peer.id, shownName(peer), err);
        },
      ),
    [answered, failed, readPeers],
  );
  const refresh = useCallback(() => {
    for (const peer of peers) if (peer.connected) void readVms(peer);
  }, [peers, readVms]);

  useEffect(() => {
    if (!peers.some((p) => p.connected)) return;
    refresh();
    const timer = setInterval(() => {
      if (document.visibilityState !== "hidden") refresh();
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [peers, refresh]);

  const actions = useMemo<PeersActions | null>(
    () =>
      enabled
        ? {
            peers,
            vms,
            away,
            connect: (peer) => askRef.current(peer),
            disconnect: (peer) => {
              void api.disconnectPeer(peer.id).then(readPeers, readPeers);
            },
            forget: setForgetting,
            rename: setRenaming,
            create: (peer) => {
              api.library(peerScope(peer.id)).then(
                (library) => setCreating({ peer, library }),
                (err: unknown) => notifyError(shownName(peer), err),
              );
            },
            download: (vm, folder) => {
              const from = peers.find((p) => vm.uuid.startsWith(peerScope(p.id)));
              if (from) setCopying({ vm, from, folder });
            },
            upload: (vm, to) => setCopying({ vm, to }),
            refresh,
            connected: (peer) => {
              reset(peer.id);
              notify(t("pve.connected", { host: shownName(peer) }));
              readPeers();
            },
          }
        : null,
    [enabled, peers, vms, away, readPeers, refresh, reset, notify, notifyError, t],
  );

  let dialogs: ReactNode = null;
  if (forgetting) {
    dialogs = (
      <ConfirmDialog
        title={t("pve.forget")}
        message={t("peers.forgetConfirm", { host: shownName(forgetting) })}
        confirmLabel={t("pve.forget")}
        onCancel={() => setForgetting(null)}
        onConfirm={() => {
          setForgetting(null);
          api
            .forgetPeer(forgetting.id)
            .catch((err: unknown) => notifyError(t("pve.forget"), err))
            .finally(readPeers);
        }}
      />
    );
  } else if (renaming) {
    dialogs = (
      <ServerNameDialog
        server={renaming}
        onSubmit={(name) => api.renamePeer(renaming.id, name).then(readPeers)}
        onClose={() => setRenaming(null)}
      />
    );
  } else if (copying) {
    const { vm, from, to, folder } = copying;
    dialogs = (
      <PeerCopyDialog
        vm={vm}
        from={from}
        to={from ? "here" : peers.filter((p) => p.connected)}
        initial={to}
        initialFolder={folder}
        onDone={refresh}
        onClose={() => setCopying(null)}
      />
    );
  } else if (creating) {
    const { peer, library } = creating;
    dialogs = (
      <NewVmWizard
        library={library}
        vms={vms.get(peer.id) ?? []}
        scope={peerScope(peer.id)}
        onCreated={(uuid, name) => {
          void readVms(peer);
          openTab(uuid, name);
        }}
        onClose={() => setCreating(null)}
      />
    );
  }
  return { peers: actions, dialogs };
}

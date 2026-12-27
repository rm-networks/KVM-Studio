import { type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  ApiError,
  api,
  isEsxiId,
  isPluginId,
  type LibraryInfo,
  type PeerInfo,
  type PvePower,
  type PveServer,
  type PveVm,
  pveVmPath,
  type VmSummary,
} from "../../api/client";
import { ConfirmDialog } from "../vm/ConfirmDialog";
import { useNotifier } from "../../components/notifier";
import { GuestFilesDialog } from "../files/GuestFilesDialog";
import { GuestTextDialog } from "../files/GuestTextDialog";
import { GuestToolsDialog } from "../guest-tools/GuestToolsDialog";
import { readPlugins, usePlugins } from "../plugins/pluginStore";
import { shownName } from "./address";
import { useAway } from "./away";
import { CloneDialog } from "./CloneDialog";
import { MigrateDialog } from "./MigrateDialog";
import { ConnectDialog } from "./ConnectDialog";
import { CreateDialog } from "./CreateDialog";
import { DownloadDialog } from "./DownloadDialog";
import {
  type CopySource,
  type PveActions,
  type RemoteVm,
  remoteTab,
  serverTab,
} from "./pveContext";
import { RemoteSnapshots } from "./RemoteSnapshots";
import { SendFilesDialog } from "./SendFilesDialog";
import { ServerNameDialog } from "./ServerNameDialog";
import { SettingsDialog } from "./SettingsDialog";
import { UploadDialog } from "./UploadDialog";

const POLL_MS = 5000;

type Pending =
  | { kind: "connect"; server?: PveServer; peer?: PeerInfo }
  | { kind: "create"; server: PveServer }
  | { kind: "forget" | "rename"; server: PveServer }
  | { kind: "power"; remote: RemoteVm; action: "poweroff" | "reset" }
  | {
      kind:
        | "settings"
        | "snapshots"
        | "text"
        | "tools"
        | "clone"
        | "migrate"
        | "unlock"
        | "template"
        | "delete";
      remote: RemoteVm;
    }
  | { kind: "files"; remote: RemoteVm; paths?: string[] }
  | { kind: "send"; server: PveServer; paths: string[] }
  | { kind: "download"; remote: RemoteVm; folder?: string }
  | { kind: "copy"; source: CopySource; server?: PveServer }
  | null;

interface Options {
  /** False for a guest of LAN sharing. */
  enabled: boolean;
  library: LibraryInfo | null;
  localVms: VmSummary[] | null;
  openTab: (id: string, name: string) => void;
  /** The dialog also connects to another KVM Studio. */
  onPeer: (peer: PeerInfo) => void;
}

/** The Proxmox VE and ESXi servers: their state, what can be done with them, and the dialogs for it. */
export function usePveServers({ enabled, library, localVms, openTab, onPeer }: Options): {
  pve: PveActions | null;
  /** The same dialog, for a peer already known. */
  connectPeer: (peer: PeerInfo) => void;
  dialogs: ReactNode;
} {
  const { t } = useTranslation();
  const { notify, notifyError } = useNotifier();
  const [servers, setServers] = useState<PveServer[]>([]);
  const [vms, setVms] = useState<ReadonlyMap<string, PveVm[]>>(new Map());
  const [pending, setPending] = useState<Pending>(null);
  const [sent, setSent] = useState(0);
  const { away, answered, failed, reset } = useAway();
  const openTabRef = useRef(openTab);
  useEffect(() => {
    openTabRef.current = openTab;
  });

  const readServers = useCallback(() => {
    if (!enabled) return;
    api
      .pveServers()
      .then(setServers)
      .catch(() => undefined);
  }, [enabled]);
  useEffect(readServers, [readServers]);
  // The servers of a plugin come and go with it.
  const plugins = usePlugins();
  useEffect(() => {
    if (enabled) readPlugins().catch(() => undefined);
  }, [enabled]);
  useEffect(readServers, [plugins.length, readServers]);

  const readVms = useCallback(
    (server: PveServer) =>
      api.pveVms(server.id).then(
        (list) => {
          answered(server.id, shownName(server));
          setVms((all) => new Map(all).set(server.id, list));
        },
        (err: unknown) => {
          if (err instanceof ApiError && err.code === "pve.signed_out") {
            reset(server.id);
            readServers();
            notifyError(shownName(server), err);
          } else failed(server.id, shownName(server), err);
        },
      ),
    [answered, failed, notifyError, readServers, reset],
  );
  const refresh = useCallback(() => {
    for (const server of servers) if (server.connected) void readVms(server);
  }, [servers, readVms]);

  useEffect(() => {
    if (!servers.some((s) => s.connected)) return;
    refresh();
    const timer = setInterval(() => {
      if (document.visibilityState !== "hidden") refresh();
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [servers, refresh]);

  const run = useCallback(
    (title: string, work: Promise<unknown>) => {
      work.then(refresh, (err: unknown) => {
        notifyError(title, err);
        refresh();
      });
    },
    [notifyError, refresh],
  );
  const runPower = useCallback(
    ({ server, vm }: RemoteVm, action: PvePower) => {
      const label = t(action === "suspend" ? "pve.suspend" : `power.${action}`);
      run(
        t("actions.failed", { action: label, name: vm.name }),
        api.pvePower(server.id, vm.vmid, action),
      );
    },
    [run, t],
  );

  const pve = useMemo<PveActions | null>(
    () =>
      enabled
        ? {
            servers,
            vms,
            away,
            connect: (server) => setPending({ kind: "connect", server }),
            disconnect: (server) => {
              void api.pveDisconnect(server.id).then(readServers, readServers);
            },
            forget: (server) => setPending({ kind: "forget", server }),
            rename: (server) => setPending({ kind: "rename", server }),
            create: (server) => setPending({ kind: "create", server }),
            openTab: ({ server, vm }) => openTabRef.current(remoteTab(server.id, vm.vmid), vm.name),
            openServer: (server) => openTabRef.current(serverTab(server.id), shownName(server)),
            power: (remote, action) => {
              if (action === "poweroff" || action === "reset")
                setPending({ kind: "power", remote, action });
              else runPower(remote, action);
            },
            settings: (remote) => setPending({ kind: "settings", remote }),
            snapshots: (remote) => setPending({ kind: "snapshots", remote }),
            files: (remote, paths) => setPending({ kind: "files", remote, paths }),
            text: (remote) => setPending({ kind: "text", remote }),
            guestTools: (remote) => setPending({ kind: "tools", remote }),
            sendFiles: (server, paths) => {
              if (paths === null) notify(t("pve.dropInWindow"));
              else if (paths.length) setPending({ kind: "send", server, paths });
            },
            sent,
            clone: (remote) => setPending({ kind: "clone", remote }),
            migrate: (remote) => setPending({ kind: "migrate", remote }),
            lock: (remote, locked) =>
              locked
                ? run(t("pve.lock"), api.pveLock(remote.server.id, remote.vm.vmid, true))
                : setPending({ kind: "unlock", remote }),
            toTemplate: (remote) => setPending({ kind: "template", remote }),
            remove: (remote) => setPending({ kind: "delete", remote }),
            download: (remote, folder) => setPending({ kind: "download", remote, folder }),
            copyTo: (source, server) => setPending({ kind: "copy", source, server }),
            refresh,
          }
        : null,
    [enabled, servers, vms, away, readServers, run, runPower, refresh, sent, notify, t],
  );

  const close = () => setPending(null);
  let dialogs: ReactNode = null;
  if (pending?.kind === "connect") {
    dialogs = (
      <ConnectDialog
        server={pending.server}
        peer={pending.peer}
        onPeer={(peer) => {
          close();
          onPeer(peer);
        }}
        onConnected={(server) => {
          close();
          reset(server.id);
          notify(t("pve.connected", { host: shownName(server) }));
          readServers();
        }}
        onClose={close}
      />
    );
  } else if (pending?.kind === "create") {
    dialogs = (
      <CreateDialog
        server={pending.server}
        onCreated={(vm) => {
          close();
          setVms((all) => {
            const others = (all.get(pending.server.id) ?? []).filter((v) => v.vmid !== vm.vmid);
            return new Map(all).set(pending.server.id, [...others, vm]);
          });
          openTab(remoteTab(pending.server.id, vm.vmid), vm.name);
        }}
        onClose={close}
      />
    );
  } else if (pending?.kind === "settings") {
    dialogs = (
      <SettingsDialog
        remote={pending.remote}
        onSaved={() => {
          close();
          refresh();
        }}
        onClose={close}
      />
    );
  } else if (pending?.kind === "snapshots") {
    dialogs = <RemoteSnapshots remote={pending.remote} onChanged={refresh} onClose={close} />;
  } else if (pending?.kind === "files") {
    const { server, vm } = pending.remote;
    dialogs = (
      <GuestFilesDialog
        name={vm.name}
        initial={pending.paths}
        access={{
          send: (paths, folder, replace, account) =>
            api.pveSendFile(server.id, vm.vmid, {
              paths,
              folder,
              replace,
              ...(isEsxiId(server.id) && account),
            }),
          fetch: (paths, folder, account) =>
            api.pveFetchFile(server.id, vm.vmid, {
              paths,
              folder,
              ...(isEsxiId(server.id) && account),
            }),
          account: isEsxiId(server.id) ? remoteTab(server.id, vm.vmid) : undefined,
        }}
        onClose={close}
      />
    );
  } else if (pending?.kind === "text") {
    const { server, vm } = pending.remote;
    dialogs = (
      <GuestTextDialog
        name={vm.name}
        server={server.id}
        vmid={vm.vmid}
        tab={remoteTab(server.id, vm.vmid)}
        onClose={close}
      />
    );
  } else if (pending?.kind === "tools") {
    const { server, vm } = pending.remote;
    dialogs = (
      <GuestToolsDialog
        name={vm.name}
        running={vms.get(server.id)?.find((v) => v.vmid === vm.vmid)?.state === "running"}
        at={pveVmPath(server.id, vm.vmid)}
        esxi={isEsxiId(server.id)}
        onClose={close}
      />
    );
  } else if (pending?.kind === "send") {
    dialogs = (
      <SendFilesDialog
        server={pending.server}
        paths={pending.paths}
        onSent={() => setSent((n) => n + 1)}
        onClose={close}
      />
    );
  } else if (pending?.kind === "clone") {
    dialogs = <CloneDialog remote={pending.remote} onDone={refresh} onClose={close} />;
  } else if (pending?.kind === "migrate") {
    dialogs = <MigrateDialog remote={pending.remote} onDone={refresh} onClose={close} />;
  } else if (pending?.kind === "download") {
    dialogs = (
      <DownloadDialog
        remote={pending.remote}
        initialFolder={pending.folder}
        library={library}
        taken={(localVms ?? []).map((vm) => vm.name)}
        onClose={close}
      />
    );
  } else if (pending?.kind === "copy") {
    const { source, server } = pending;
    dialogs = (
      <UploadDialog
        source={source}
        servers={servers.filter(
          (s) =>
            s.connected &&
            !isPluginId(s.id) &&
            !("remote" in source && source.remote.server.id === s.id),
        )}
        initial={server}
        onDone={refresh}
        onClose={close}
      />
    );
  } else if (pending?.kind === "forget") {
    const { server } = pending;
    dialogs = (
      <ConfirmDialog
        title={t("pve.forget")}
        message={t("pve.forgetConfirm", { host: shownName(server) })}
        confirmLabel={t("pve.forget")}
        onCancel={close}
        onConfirm={() => {
          close();
          api
            .pveForget(server.id)
            .catch((err: unknown) => notifyError(t("pve.forget"), err))
            .finally(readServers);
        }}
      />
    );
  } else if (pending?.kind === "rename") {
    const { server } = pending;
    dialogs = (
      <ServerNameDialog
        server={server}
        onSubmit={(name) => api.pveRename(server.id, name).then(readServers)}
        onClose={close}
      />
    );
  } else if (pending?.kind === "power") {
    const { remote, action } = pending;
    dialogs = (
      <ConfirmDialog
        title={t(`power.${action}`)}
        message={t(`power.confirm.${action}`, { name: remote.vm.name })}
        confirmLabel={t(`power.${action}`)}
        danger
        onCancel={close}
        onConfirm={() => {
          close();
          runPower(remote, action);
        }}
      />
    );
  } else if (pending?.kind === "unlock") {
    const { server, vm } = pending.remote;
    dialogs = (
      <ConfirmDialog
        title={t("pve.unlock")}
        message={t("pve.unlockConfirm", {
          name: vm.name,
          reason: t(`lock.${vm.lock}`, { defaultValue: vm.lock }),
        })}
        confirmLabel={t("pve.unlock")}
        onCancel={close}
        onConfirm={() => {
          close();
          run(t("pve.unlock"), api.pveLock(server.id, vm.vmid, false));
        }}
      />
    );
  } else if (pending?.kind === "template" || pending?.kind === "delete") {
    const { kind, remote } = pending;
    const { server, vm } = remote;
    const title = t(kind === "delete" ? "pve.deleteTitle" : "menu.toTemplate");
    dialogs = (
      <ConfirmDialog
        title={title}
        message={t(kind === "delete" ? "pve.deleteConfirm" : "pve.templateConfirm", {
          name: vm.name,
          vmid: vm.vmid,
          host: shownName(server),
        })}
        confirmLabel={t(kind === "delete" ? "pve.deleteTitle" : "pve.convert")}
        danger={kind === "delete"}
        onCancel={close}
        onConfirm={() => {
          close();
          run(
            title,
            kind === "delete"
              ? api.pveDelete(server.id, vm.vmid)
              : api.pveTemplate(server.id, vm.vmid),
          );
        }}
      />
    );
  }
  const connectPeer = (peer: PeerInfo) => setPending({ kind: "connect", peer });
  return { pve, dialogs, connectPeer };
}

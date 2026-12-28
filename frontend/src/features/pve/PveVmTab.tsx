import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { Camera, Copy, Download, Play, Server, Settings, Tag } from "../../icons";
import { api, isEsxiId, isPluginId, pveSocketPath } from "../../api/client";
import { useNotifier } from "../../components/notifier";
import { ConfirmDialog } from "../vm/ConfirmDialog";
import { DeviceRow, Resources } from "../vm/Resources";
import { useRemoteDisks } from "../vm/vmResources";
import { type ConsoleSource, VncScreen } from "../console/VmConsole";
import { HideNotice } from "../console/HideNotice";
import { useClipboardNotice } from "../console/clipboardNotice";
import { TerminalView } from "../console/SerialConsole";
import { socketUrl } from "../console/socketUrl";
import { LockMark } from "../library/LockMark";
import { TagList } from "./Tags";
import { shownName } from "./address";
import { PluginButtons } from "../plugins/PluginButtons";
import { copiesFrom, type RemoteVm, remoteTab, usePve } from "./pveContext";
import { remoteAllows } from "./pveMenu";
import "../vm/VmTab.css";
import "./ServerTab.css";

/** The screen of a running remote VM, through this computer. */
function RemoteConsole({ remote }: { remote: RemoteVm }) {
  const { t } = useTranslation();
  const { notifyError } = useNotifier();
  const pve = usePve();
  const server = remote.server.id;
  const { vmid } = remote.vm;
  const [clipboard, setClipboard] = useState(true);
  const [confirming, setConfirming] = useState(false);
  const [asked, setAsked] = useState(false);
  const [shown, hide] = useClipboardNotice(remoteTab(server, vmid));

  const source = useCallback<ConsoleSource>(async () => {
    try {
      const { key, password } = await api.pveConsole(server, vmid);
      return { url: socketUrl(pveSocketPath(server, key)), password };
    } catch (err) {
      notifyError(t("console.title"), err);
      throw err;
    }
  }, [server, vmid, notifyError, t]);

  useEffect(() => {
    if (isEsxiId(server)) return; // no such setting there
    let gone = false;
    api
      .pveVm(server, vmid)
      .then((d) => !gone && setClipboard(d.clipboard))
      .catch(() => undefined);
    return () => {
      gone = true;
    };
  }, [server, vmid]);

  return (
    <VncScreen
      uuid={remoteTab(server, vmid)}
      source={source}
      onFiles={(paths) => pve?.files(remote, paths ?? [])}
    >
      {!clipboard && shown && (
        <div className="console-banner">
          <span>{t(asked ? "console.restartForClipboard" : "console.clipboardOff")}</span>
          {!asked && (
            <button type="button" className="button" onClick={() => setConfirming(true)}>
              {t("console.enableClipboard")}
            </button>
          )}
          <HideNotice onHide={hide} />
        </div>
      )}
      {confirming && (
        <ConfirmDialog
          title={t("console.enableClipboard")}
          message={t("pve.clipboardConfirm")}
          confirmLabel={t("console.enableClipboard")}
          onCancel={() => setConfirming(false)}
          onConfirm={() => {
            setConfirming(false);
            api.pveClipboard(server, vmid).then(
              () => setAsked(true),
              (err: unknown) => notifyError(t("console.enableClipboard"), err),
            );
          }}
        />
      )}
    </VncScreen>
  );
}

/** The terminal of a running container: it has no screen. */
function ContainerTerminal({ remote }: { remote: RemoteVm }) {
  const server = remote.server.id;
  const { vmid } = remote.vm;
  const source = useCallback(async () => {
    const { key } = await api.pveTerminal(server, vmid);
    return socketUrl(pveSocketPath(server, key));
  }, [server, vmid]);
  return (
    <div className="container-shell">
      <TerminalView source={source} sized />
    </div>
  );
}

/** The tab of a remote VM: its screen while it runs, else what it is and what to do. */
export function PveVmTab({ remote }: { remote: RemoteVm | null }) {
  const { t } = useTranslation();
  const pve = usePve();
  const plain = remote !== null && isPluginId(remote.server.id);
  const live = !plain && (remote?.vm.state === "running" || remote?.vm.state === "paused");
  const disks = useRemoteDisks(remote?.server.id ?? "", live || plain ? undefined : remote?.vm);
  if (!remote || !pve) return <div className="vm-tab-note">{t("pve.gone")}</div>;
  const { server, vm } = remote;
  if (vm.container && live) return <ContainerTerminal remote={remote} />;
  if (live) return <RemoteConsole remote={remote} />;
  const copies = vm.state === "shutoff" && !vm.container && copiesFrom(server);
  return (
    <div className="vm-summary">
      <h1 className="vm-summary-name">{vm.name}</h1>
      <p className="vm-summary-state">
        {t(vm.template ? "template.label" : `state.${vm.state}`)}
        <LockMark lock={vm.lock} />
      </p>
      {vm.template && !vm.container && (
        <button type="button" className="vm-summary-action" onClick={() => pve.clone(remote)}>
          <Copy />
          {t("template.newVm")}
        </button>
      )}
      {remoteAllows(remote, "start") && (
        <button
          type="button"
          className="vm-summary-action"
          onClick={() => pve.power(remote, "start")}
        >
          <Play />
          {t("summary.start")}
        </button>
      )}
      {plain && <p className="muted">{t("plugins.noScreen")}</p>}
      {!vm.container && !plain && (
        <button type="button" className="vm-summary-action" onClick={() => pve.settings(remote)}>
          <Settings />
          {t("summary.settings")}
        </button>
      )}
      {!vm.template && !plain && (
        <button type="button" className="vm-summary-action" onClick={() => pve.snapshots(remote)}>
          <Camera />
          {t("menu.snapshotManager")}
        </button>
      )}
      {copies && (
        <button type="button" className="vm-summary-action" onClick={() => pve.download(remote)}>
          <Download />
          {t("pve.download")}
        </button>
      )}
      <PluginButtons server={server} vm={vm} className="vm-summary-action" />
      <h2 className="vm-summary-heading">{t("summary.devices")}</h2>
      <table className="vm-summary-devices">
        <tbody>
          <DeviceRow icon={Server} label={t("pve.server")}>
            {plain
              ? shownName(server)
              : t("pve.where", { host: shownName(server), node: vm.node, vmid: vm.vmid })}
          </DeviceRow>
          {vm.tags.length > 0 && (
            <DeviceRow icon={Tag} label={t("pve.tags")}>
              <TagList tags={vm.tags} />
            </DeviceRow>
          )}
          <Resources vm={vm} threads={1} disks={disks} />
        </tbody>
      </table>
    </div>
  );
}

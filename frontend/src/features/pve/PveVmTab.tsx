import { Camera, Copy, Cpu, Download, MemoryStick, Play, Server, Settings2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { api, isEsxiId, pveSocketPath } from "../../api/client";
import { useNotifier } from "../../components/notifier";
import { features } from "../../platform/features";
import { ConfirmDialog } from "../vm/ConfirmDialog";
import { type ConsoleSource, VncScreen } from "../console/VmConsole";
import { HideNotice } from "../console/HideNotice";
import { useClipboardNotice } from "../console/clipboardNotice";
import { TerminalView } from "../console/SerialConsole";
import { socketUrl } from "../console/socketUrl";
import { type RemoteVm, remoteTab, usePve } from "./pveContext";
import { remoteAllows } from "./pveMenu";
import "../vm/VmTab.css";
import "./ServerTab.css";

/** The screen of a running remote VM, through this computer. */
function RemoteConsole({ remote }: { remote: RemoteVm }) {
  const { t } = useTranslation();
  const { notifyError } = useNotifier();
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
    <VncScreen uuid={remoteTab(server, vmid)} source={source}>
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
    <div className="server-body server-shell">
      <TerminalView source={source} sized />
    </div>
  );
}

/** The tab of a remote VM: its screen while it runs, else what it is and what to do. */
export function PveVmTab({ remote }: { remote: RemoteVm | null }) {
  const { t } = useTranslation();
  const pve = usePve();
  if (!remote || !pve) return <div className="vm-tab-note">{t("pve.gone")}</div>;
  const { server, vm } = remote;
  if (vm.container && vm.state === "running") return <ContainerTerminal remote={remote} />;
  if (vm.state === "running" || vm.state === "paused") return <RemoteConsole remote={remote} />;
  const copies =
    vm.state === "shutoff" && !vm.container && features().remote_disk_copy && !isEsxiId(server.id);
  return (
    <div className="vm-summary">
      <h1 className="vm-summary-name">{vm.name}</h1>
      <p className="vm-summary-state">{t(vm.template ? "template.label" : `state.${vm.state}`)}</p>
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
      {!vm.container && (
        <button type="button" className="vm-summary-action" onClick={() => pve.settings(remote)}>
          <Settings2 />
          {t("summary.settings")}
        </button>
      )}
      {!vm.template && (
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
      <h2 className="vm-summary-heading">{t("summary.devices")}</h2>
      <table className="vm-summary-devices">
        <tbody>
          <tr>
            <td>
              <span className="vm-summary-device">
                <Server aria-hidden />
                {t("pve.server")}
              </span>
            </td>
            <td>{t("pve.where", { host: server.host, node: vm.node, vmid: vm.vmid })}</td>
          </tr>
          <tr>
            <td>
              <span className="vm-summary-device">
                <MemoryStick aria-hidden />
                {t("summary.memory")}
              </span>
            </td>
            <td>
              {vm.memory_mib % 1024 === 0
                ? t("units.gib", { value: vm.memory_mib / 1024 })
                : t("units.mib", { value: vm.memory_mib })}
            </td>
          </tr>
          <tr>
            <td>
              <span className="vm-summary-device">
                <Cpu aria-hidden />
                {t("summary.processors")}
              </span>
            </td>
            <td>{vm.vcpus}</td>
          </tr>
        </tbody>
      </table>
    </div>
  );
}

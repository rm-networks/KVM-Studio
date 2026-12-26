import { X } from "lucide-react";
import { useTranslation } from "react-i18next";

import type { AppInfo, VmSummary } from "../api/client";
import { useTasks } from "../components/taskContext";
import { progressText } from "../features/activity/progress";
import type { ConsoleHandle } from "../features/console/consoleRegistry";
import type { Connection } from "./connection";
import "./StatusBar.css";

interface Props {
  info: AppInfo | null;
  vms: VmSummary[] | null;
  libvirtLost: boolean;
  /** The server the active tab is about; null for this computer. */
  connection?: Connection | null;
  vmConsole: ConsoleHandle | null;
  /** Opens the details of what is under way. */
  onActivity?: () => void;
}

export function StatusBar({
  info,
  vms: localVms,
  libvirtLost,
  connection = null,
  vmConsole,
  onActivity,
}: Props) {
  const { t } = useTranslation();
  const { tasks, cancel } = useTasks();
  const vms = connection ? connection.vms : localVms;
  const running = vms?.filter((vm) => vm.state === "running").length ?? 0;

  return (
    <footer className="statusbar">
      {connection ? <ServerPart {...connection} /> : <LocalPart info={info} lost={libvirtLost} />}
      <span className="statusbar-spacer" />
      {vmConsole && (
        <span className={vmConsole.grabbed ? "statusbar-grab active" : "statusbar-grab"}>
          {vmConsole.grabbed ? t("status.release") : t("status.grabHint")}
        </span>
      )}
      {tasks.map(({ info, label, cancelling }) => {
        // No percentage when libvirt gives none (internal snapshots): a moving bar.
        const known = info.progress > 0;
        const text = cancelling
          ? t("tasks.cancelling", { label })
          : known
            ? t("tasks.progress", { label, percent: Math.round(info.progress * 100) })
            : label;
        return (
          <span key={info.id} className="statusbar-task">
            {onActivity ? (
              <button
                type="button"
                className="statusbar-details"
                title={progressText(info, t)}
                onClick={onActivity}
              >
                {text}
              </button>
            ) : (
              <span>{text}</span>
            )}
            <span
              className={known ? "statusbar-meter" : "statusbar-meter statusbar-meter-busy"}
              role="progressbar"
              aria-label={label}
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={known ? Math.round(info.progress * 100) : undefined}
            >
              <span style={known ? { width: `${info.progress * 100}%` } : undefined} />
            </span>
            <button
              type="button"
              className="icon-button statusbar-cancel"
              aria-label={t("tasks.cancel", { label })}
              title={t("tasks.cancel", { label })}
              disabled={cancelling}
              onClick={() => cancel(info.id)}
            >
              <X />
            </button>
          </span>
        );
      })}
      {vms && (
        <span>
          {t("status.vmCount", { count: vms.length })}, {t("status.running", { count: running })}
        </span>
      )}
    </footer>
  );
}

type State = "connected" | "away" | "off";
const DOTS: Record<State, string> = {
  connected: "statusbar-dot",
  away: "statusbar-dot statusbar-dot-lost",
  off: "statusbar-dot statusbar-dot-off",
};

function LocalPart({ info, lost }: { info: AppInfo | null; lost: boolean }) {
  const { t } = useTranslation();
  const libvirt = info?.libvirt;
  return (
    <>
      <span className={DOTS[lost ? "away" : libvirt ? "connected" : "off"]} />
      <span>
        {lost
          ? t("status.lost")
          : libvirt
            ? t("status.connected", { uri: libvirt.uri })
            : t("status.disconnected")}
      </span>
      {libvirt && (
        <span className="statusbar-muted">
          {t("status.versions", {
            libvirt: libvirt.libvirt_version,
            driver: libvirt.driver,
            hypervisor: libvirt.hypervisor_version,
          })}
        </span>
      )}
    </>
  );
}

function ServerPart({ name, account, product, state }: Connection) {
  const { t } = useTranslation();
  return (
    <>
      <span className={DOTS[state]} />
      <span>{t(`status.server.${state}`, { name })}</span>
      <span className="statusbar-muted">{[product, account].filter(Boolean).join(", ")}</span>
    </>
  );
}

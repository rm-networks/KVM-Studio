import { useTranslation } from "react-i18next";

import { X } from "../icons";
import type { AppInfo, VmSummary } from "../api/client";
import { TaskMeter } from "../components/TaskMeter";
import { useTasks } from "../components/taskContext";
import { progressText } from "../features/activity/progress";
import type { ConsoleHandle } from "../features/console/consoleRegistry";
import type { Connection } from "./connection";
import { LockKeys } from "../features/console/LockKeys";
import "./StatusBar.css";

interface Props {
  info: AppInfo | null;
  vms: VmSummary[] | null;
  libvirtLost: boolean;
  /** The server the active tab is about; null for this computer. */
  connection?: Connection | null;
  vmConsole: ConsoleHandle | null;
  /** Opens the list of what is under way. */
  onTasks?: () => void;
}

export function StatusBar({
  info,
  vms: localVms,
  libvirtLost,
  connection = null,
  vmConsole,
  onTasks,
}: Props) {
  const { t } = useTranslation();
  const { tasks } = useTasks();
  const vms = connection ? connection.vms : localVms;
  const running = vms?.filter((vm) => vm.state === "running").length ?? 0;

  return (
    <footer className="statusbar">
      {connection ? <ServerPart {...connection} /> : <LocalPart info={info} lost={libvirtLost} />}
      <span className="statusbar-spacer" />
      <LockKeys vmConsole={vmConsole} />
      {vmConsole && (
        <span className={vmConsole.grabbed ? "statusbar-grab active" : "statusbar-grab"}>
          {vmConsole.grabbed ? t("status.release") : t("status.grabHint")}
        </span>
      )}
      {tasks.length > 0 && <TasksPart onOpen={onTasks} />}
      {vms && (
        <span>
          {t("status.vmCount", { count: vms.length })}, {t("status.running", { count: running })}
        </span>
      )}
    </footer>
  );
}

/** The operation under way, or how far all of them are when there are several. */
function TasksPart({ onOpen }: { onOpen?: () => void }) {
  const { t } = useTranslation();
  const { tasks, overall, cancel } = useTasks();
  const only = tasks.length === 1 ? tasks[0] : undefined;
  // No percentage when libvirt gives none (internal snapshots): a moving bar.
  const part = only ? only.info.progress || null : overall;
  const label = only ? only.label : t("tasks.count", { count: tasks.length });
  const text = only?.cancelling
    ? t("tasks.cancelling", { label })
    : part !== null
      ? t("tasks.progress", { label, percent: Math.round(part * 100) })
      : label;
  return (
    <span className="statusbar-task">
      {onOpen ? (
        <button
          type="button"
          className="statusbar-details"
          title={only ? progressText(only.info, t) : tasks.map((task) => task.label).join("\n")}
          onClick={onOpen}
        >
          {text}
        </button>
      ) : (
        <span>{text}</span>
      )}
      <TaskMeter label={label} part={part} />
      {only && (
        <button
          type="button"
          className="icon-button statusbar-cancel"
          aria-label={t("tasks.cancel", { label })}
          title={t("tasks.cancel", { label })}
          disabled={only.cancelling}
          onClick={() => cancel(only.info.id)}
        >
          <X />
        </button>
      )}
    </span>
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

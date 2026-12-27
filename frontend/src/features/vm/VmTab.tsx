import { useContext, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { Copy, Link, Monitor, Play, Settings, Terminal } from "../../icons";
import { api, isPeerId, type VmSummary } from "../../api/client";
import { SerialConsole } from "../console/SerialConsole";
import { VmConsole } from "../console/VmConsole";
import { LockMark } from "../library/LockMark";
import { onlyLooks, onlySomeVms } from "../../platform/viewer";
import { vmAllows } from "./power";
import { DeviceRow, Resources } from "./Resources";
import { useLocalHardware } from "./vmResources";
import { useVmActions } from "./vmActionsContext";
import { VmCommandsContext } from "./vmMenu";
import "./VmTab.css";

const LIVE_STATES: ReadonlySet<VmSummary["state"]> = new Set(["running", "paused"]);

/** VMs whose disks are overlays of this one's: they break if it runs. */
function useLinkedClones(uuid: string | undefined, state: string | undefined): string[] {
  const [names, setNames] = useState<string[]>([]);
  useEffect(() => {
    if (!uuid) return;
    let cancelled = false;
    api
      .linkedClones(uuid)
      .then((r) => !cancelled && setNames(r.names))
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [uuid, state]);
  return names;
}

/** A running VM: its screen, and its serial console when it has one. */
function LiveVm({ vm }: { vm: VmSummary }) {
  const { uuid } = vm;
  const commands = useContext(VmCommandsContext);
  const files = commands?.files;
  // Not to a VM of another KVM Studio, nor from an account that only looks.
  const onFiles =
    files && vm.state === "running" && !isPeerId(uuid) && !onlyLooks()
      ? (paths: string[] | null) => files(vm, paths)
      : undefined;
  const { t } = useTranslation();
  const [serial, setSerial] = useState(false);
  const [view, setView] = useState<"screen" | "serial">("screen");

  useEffect(() => {
    let cancelled = false;
    api
      .display(uuid)
      .then((d) => {
        if (cancelled) return;
        setSerial(d.serial ?? false);
        // An appliance without a display: straight to its serial console.
        if (d.serial && d.live.length === 0) setView("serial");
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [uuid]);

  if (!serial) return <VmConsole uuid={uuid} onFiles={onFiles} />;
  return (
    <div className="vm-live">
      <div className="vm-live-views" role="tablist" aria-label={t("serial.views")}>
        {(["screen", "serial"] as const).map((v) => (
          <button
            key={v}
            type="button"
            role="tab"
            aria-selected={view === v}
            className={view === v ? "vm-live-view active" : "vm-live-view"}
            onClick={() => setView(v)}
          >
            {v === "screen" ? <Monitor aria-hidden /> : <Terminal aria-hidden />}
            {t(`serial.${v}`)}
          </button>
        ))}
      </div>
      <div className="vm-live-body">
        {view === "screen" ? (
          <VmConsole uuid={uuid} onFiles={onFiles} />
        ) : (
          <SerialConsole uuid={uuid} />
        )}
      </div>
    </div>
  );
}

export function VmTab({ vm, onSettings }: { vm: VmSummary | undefined; onSettings: () => void }) {
  const { t } = useTranslation();
  const actions = useVmActions();
  const clones = useLinkedClones(vm?.uuid, vm?.state);
  const live = vm !== undefined && LIVE_STATES.has(vm.state);
  const { disks, threads } = useLocalHardware(live ? undefined : vm?.uuid);
  if (!vm) return <div className="vm-tab-note">{t("errors.libvirt.no_domain")}</div>;
  if (live) return <LiveVm vm={vm} />;

  return (
    <div className="vm-summary">
      <h1 className="vm-summary-name">{vm.name}</h1>
      <p className="vm-summary-state">
        {t(vm.template ? "template.label" : `state.${vm.state}`)}
        <LockMark lock={vm.lock} />
      </p>
      {vm.template && !onlySomeVms() && (
        <button type="button" className="vm-summary-action" onClick={() => actions.clone(vm)}>
          <Copy />
          {t("template.newVm")}
        </button>
      )}
      {vmAllows(vm, "start") && (
        <button
          type="button"
          className="vm-summary-action"
          onClick={() => actions.power(vm, "start")}
        >
          <Play />
          {t("summary.start")}
        </button>
      )}
      <button type="button" className="vm-summary-action" onClick={onSettings}>
        <Settings />
        {t("summary.settings")}
      </button>
      <h2 className="vm-summary-heading">{t("summary.devices")}</h2>
      <table className="vm-summary-devices">
        <tbody>
          <Resources vm={vm} threads={threads} disks={disks} />
          {clones.length > 0 && (
            <DeviceRow icon={Link} label={t("clone.linkedClones")}>
              {clones.join(", ")}
            </DeviceRow>
          )}
        </tbody>
      </table>
      {vm.notes && (
        <>
          <h2 className="vm-summary-heading">{t("summary.notes")}</h2>
          <p className="vm-summary-notes">{vm.notes}</p>
        </>
      )}
    </div>
  );
}

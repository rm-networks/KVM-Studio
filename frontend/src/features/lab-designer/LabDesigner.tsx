import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  api,
  type LabFinding,
  type LabMap,
  type LabMapNic,
  type LabMapVm,
  type LabPlan,
  type Network,
  type NetworkSettings,
} from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { useNotifier } from "../../components/notifier";
import { useTasks } from "../../components/taskContext";
import { features } from "../../platform/features";
import { saveTextFile } from "../../platform/files";
import { BridgedDialog } from "../network-editor/BridgedDialog";
import { NetworkEditor } from "../network-editor/NetworkEditor";
import { ReservationsDialog } from "../network-editor/ReservationsDialog";
import { ConfirmDialog } from "../vm/ConfirmDialog";
import { connect } from "./connect";
import { Findings } from "./Findings";
import { arranged, networkBox, placed, type Places, type Point } from "./geometry";
import { LabCanvas } from "./LabCanvas";
import "./LabDesigner.css";
import { LabImportDialog } from "./LabImportDialog";
import { readLab } from "./readLab";
import { CHOICES, type NetworkChoice, PALETTE_TYPE, type Selection } from "./selection";
import { SidePanel } from "./SidePanel";

const BRIDGED_NAME = "kvmnet0";
/** The states change by themselves: read again this often. */
const REFRESH_MS = 5000;

type Pending =
  | { kind: "edit"; name: string }
  | { kind: "reservations"; network: Network }
  | { kind: "delete"; network: Network }
  | { kind: "unplug"; vm: LabMapVm; nic: LabMapNic }
  | { kind: "bridged"; at: Point | null }
  | { kind: "import"; plan: LabPlan }
  | { kind: "stop" }
  | null;

export interface DesignerActions {
  folders: string[];
  onNewVm: (folder: string) => void;
  onOpenVm: (uuid: string, name: string) => void;
}

/** Networks and VMs drawn, moved and joined: a lab, built by hand. */
export function LabDesigner({
  folders,
  onNewVm,
  onOpenVm,
  onClose,
}: DesignerActions & { onClose: () => void }) {
  const { t } = useTranslation();
  const { notifyError } = useNotifier();
  const { track } = useTasks();
  const [folder, setFolder] = useState("");
  const [map, setMap] = useState<LabMap | null>(null);
  const [found, setFound] = useState<LabFinding[]>([]);
  const [selected, setSelected] = useState<Selection | null>(null);
  const [pending, setPending] = useState<Pending>(null);
  const [busy, setBusy] = useState(false);
  const file = useRef<HTMLInputElement>(null);
  // The answer of an earlier question must not replace a later one.
  const asked = useRef(0);

  const load = useCallback(async () => {
    const number = ++asked.current;
    const [read, check] = await Promise.all([api.labMap(folder), api.checkLab(folder)]);
    if (number !== asked.current) return;
    setMap(read);
    setFound(check);
  }, [folder]);

  useEffect(() => {
    let failed = false;
    const again = () =>
      load().then(
        () => (failed = false),
        (err: unknown) => {
          // Once, not at each turn.
          if (!failed) notifyError(t("labs.title"), err);
          failed = true;
        },
      );
    void again();
    const timer = window.setInterval(() => void again(), REFRESH_MS);
    const questions = asked;
    return () => {
      window.clearInterval(timer);
      questions.current++;
    };
  }, [load, notifyError, t]);

  const run = async (title: string, work: () => Promise<unknown>) => {
    setBusy(true);
    try {
      await work();
    } catch (err) {
      notifyError(title, err);
    }
    await load().catch(() => undefined);
    setBusy(false);
  };

  const places: Places = map ? placed(map) : {};
  const move = (moved: Places) => {
    if (!map) return;
    // Every place, so that what was never moved stays where it is seen.
    const all = { ...places, ...moved };
    asked.current++;
    setMap({ ...map, places: { ...map.places, ...all } });
    api.setLabLayout(all).catch((err: unknown) => notifyError(t("labs.title"), err));
  };

  const offered = CHOICES.filter(
    (kind) =>
      (kind !== "routed" || features().routed_network) &&
      (kind !== "isolated" || features().network_addressing) &&
      (kind !== "bridged" || features().bridged_network),
  );
  const add = (kind: NetworkChoice, at: Point | null) => {
    if (kind === "bridged") {
      setPending({ kind: "bridged", at });
      return;
    }
    void run(t("networks.add"), async () => {
      const free = await api.networkSuggestion();
      const settings: NetworkSettings =
        kind === "isolated"
          ? { kind: "host_only", host_adapter: false }
          : { kind, subnet: free.subnet, host_adapter: true, dhcp: free.dhcp };
      const made = await api.createNetwork({ ...settings, number: free.number, autostart: true });
      if (at) await api.setLabLayout({ ...places, [networkBox(made.name)]: at });
      setSelected({ kind: "network", name: made.name });
    });
  };

  const power = (action: "start" | "stop") =>
    void run(folder, async () => {
      const task = await api.labPower(folder, action);
      const [now, done] = action === "start" ? ["starting", "started"] : ["stopping", "stopped"];
      track(task, t(`lab.${now}`, { name: folder }), t(`lab.${done}`, { name: folder }));
    });

  const save = () =>
    void run(t("labs.export"), async () => {
      const lab = await api.exportLab(folder, folder.split("/").at(-1) || t("labs.untitled"));
      const name = (folder.split("/").at(-1) || "lab").replace(/[^A-Za-z0-9._-]+/g, "-");
      await saveTextFile(`${name}.json`, JSON.stringify(lab, null, 2), "application/json");
    });

  const open = (picked: File | undefined) => {
    if (!picked) return;
    readLab(picked).then(
      (plan) => setPending({ kind: "import", plan }),
      (err: unknown) => notifyError(t("labs.import"), err),
    );
  };

  const close = () => {
    setPending(null);
    void load().catch(() => undefined);
  };

  return (
    <>
      <Dialog
        open
        width={1400}
        onOpenChange={(now) => !now && onClose()}
        title={t("labs.title")}
        tutorial="designer"
        extraButtons={
          <>
            <button type="button" className="button" onClick={() => file.current?.click()}>
              {t("labs.import")}
            </button>
            <button
              type="button"
              className="button"
              disabled={busy || !map?.vms.length}
              onClick={save}
            >
              {t("labs.export")}
            </button>
          </>
        }
        buttons={
          <button type="button" className="button button-primary" onClick={onClose}>
            {t("common.close")}
          </button>
        }
      >
        <input
          ref={file}
          type="file"
          accept="application/json,.json"
          hidden
          aria-label={t("labs.import")}
          onChange={(e) => {
            open(e.target.files?.[0]);
            e.target.value = "";
          }}
        />
        <div className="lab-bar">
          <label>
            {t("labs.folder")}
            <select
              value={folder}
              onChange={(e) => {
                setSelected(null);
                setFolder(e.target.value);
              }}
            >
              <option value="">{t("labs.everything")}</option>
              {folders.map((f) => (
                <option key={f} value={f}>
                  {f}
                </option>
              ))}
            </select>
          </label>
          <span className="lab-palette" role="group" aria-label={t("labs.palette")}>
            {offered.map((kind) => (
              <button
                key={kind}
                type="button"
                className="button"
                draggable
                disabled={
                  busy || (kind === "bridged" && map?.networks.some((n) => n.kind === "bridged"))
                }
                title={t(`labs.about.${kind}`)}
                onDragStart={(e) => {
                  e.dataTransfer.setData(PALETTE_TYPE, kind);
                  e.dataTransfer.effectAllowed = "copy";
                }}
                onClick={() => add(kind, null)}
              >
                {t(`labs.kind.${kind}`)}
              </button>
            ))}
          </span>
          <button type="button" className="button" onClick={() => onNewVm(folder)}>
            {t("labs.newVm")}
          </button>
          <span className="lab-bar-end">
            <button
              type="button"
              className="button"
              disabled={!map}
              onClick={() => map && move(arranged(map))}
            >
              {t("labs.arrange")}
            </button>
            {(["start", "stop"] as const).map((action) => (
              <button
                key={action}
                type="button"
                className="button"
                disabled={busy || !folder || !map?.vms.length}
                title={folder ? undefined : t("labs.chooseFolder")}
                onClick={() => (action === "stop" ? setPending({ kind: "stop" }) : power(action))}
              >
                {t(`labs.${action}`)}
              </button>
            ))}
          </span>
        </div>
        {map && (
          <div className="lab-area">
            <LabCanvas
              map={map}
              places={places}
              selected={selected}
              onSelect={setSelected}
              onMove={(box, at) => move({ [box]: at })}
              onConnect={(uuid, network) => {
                const vm = map.vms.find((v) => v.uuid === uuid);
                if (vm) void run(vm.name, () => connect(vm, network));
              }}
              onAdd={add}
              onOpen={(what) => {
                if (what.kind === "network") setPending({ kind: "edit", name: what.name });
                else if (what.kind === "vm") {
                  onOpenVm(what.uuid, map.vms.find((v) => v.uuid === what.uuid)?.name ?? "");
                }
              }}
            />
            <SidePanel
              map={map}
              selected={selected}
              busy={busy}
              run={run}
              onEditNetwork={(name) => setPending({ kind: "edit", name })}
              onReservations={(network) => setPending({ kind: "reservations", network })}
              onDeleteNetwork={(network) => setPending({ kind: "delete", network })}
              onRemoveNic={(vm, nic) => setPending({ kind: "unplug", vm, nic })}
              onOpenVm={onOpenVm}
            />
          </div>
        )}
        <Findings found={found} />
      </Dialog>

      {pending?.kind === "edit" && <NetworkEditor initial={pending.name} onClose={close} />}
      {pending?.kind === "reservations" && (
        <ReservationsDialog network={pending.network} onClose={close} />
      )}
      {pending?.kind === "bridged" && (
        <BridgedDialog
          name={BRIDGED_NAME}
          card={null}
          onDone={() => {
            if (pending.at) move({ [networkBox(BRIDGED_NAME)]: pending.at });
            close();
          }}
          onClose={close}
        />
      )}
      {pending?.kind === "import" && (
        <LabImportDialog
          plan={pending.plan}
          onStarted={() => {
            setPending(null);
            void load().catch(() => undefined);
          }}
          onClose={close}
        />
      )}
      {pending?.kind === "stop" && (
        <ConfirmDialog
          title={t("labs.stop")}
          message={t("lab.stopIntro", { name: folder })}
          confirmLabel={t("lab.stopConfirm")}
          onCancel={() => setPending(null)}
          onConfirm={() => {
            setPending(null);
            power("stop");
          }}
        />
      )}
      {pending?.kind === "delete" && (
        <ConfirmDialog
          title={t("networks.remove")}
          message={t("networks.confirmRemove", { name: pending.network.name })}
          confirmLabel={t("networks.remove")}
          danger
          onCancel={() => setPending(null)}
          onConfirm={() => {
            const { name } = pending.network;
            setPending(null);
            setSelected(null);
            void run(t("networks.remove"), () => api.deleteNetwork(name));
          }}
        />
      )}
      {pending?.kind === "unplug" && (
        <ConfirmDialog
          title={t("labs.removeCard")}
          message={t("labs.confirmRemoveCard", {
            name: pending.vm.name,
            network: pending.nic.network ?? "?",
          })}
          confirmLabel={t("labs.removeCard")}
          danger
          onCancel={() => setPending(null)}
          onConfirm={() => {
            const { vm, nic } = pending;
            setPending(null);
            setSelected(null);
            void run(vm.name, () => api.removeNic(vm.uuid, nic.mac));
          }}
        />
      )}
    </>
  );
}

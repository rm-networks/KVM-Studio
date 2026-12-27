import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { Success, Copy, Refresh, Warning } from "../../icons";
import { api, type GuestFamily, type GuestToolsInfo, type InsertResult } from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { useNotifier } from "../../components/notifier";
import { hostClipboard } from "../../platform/hostClipboard";
import { AddIsoLibraryDialog } from "../preferences/PreferencesDialog";
import "./GuestToolsDialog.css";

type Phase = "form" | "waiting" | "done" | "timeout";

const POLL_MS = 5000;
const WAIT_MS = 10 * 60 * 1000;

interface Props {
  name: string;
  running: boolean;
  /** The routes of the VM: vmPath or pveVmPath. */
  at: string;
  /** ESXi has a CD of its own for Windows, and none for the others. */
  esxi?: boolean;
  onClose: () => void;
}

export function GuestToolsDialog({ name, running, at, esxi = false, onClose }: Props) {
  const { t } = useTranslation();
  const { notifyError } = useNotifier();
  const [info, setInfo] = useState<GuestToolsInfo | null>(null);
  const [family, setFamily] = useState<GuestFamily>("linux");
  const [phase, setPhase] = useState<Phase>("form");
  const [result, setResult] = useState<InsertResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);
  const [addingLibrary, setAddingLibrary] = useState(false);
  const [reload, setReload] = useState(0);

  useEffect(() => {
    let live = true;
    api
      .guestTools(at)
      .then((value) => {
        if (!live) return;
        setInfo(value);
        // A reload (library added) keeps what the user chose.
        if (reload) return;
        if (value.family) setFamily(value.family);
        if (value.inserted) setPhase("waiting");
      })
      .catch((err: unknown) => notifyError(t("guestTools.failed"), err));
    return () => {
      live = false;
    };
  }, [at, notifyError, t, reload]);

  useEffect(() => {
    if (phase !== "waiting" || !running) return;
    const started = Date.now();
    const timer = window.setInterval(() => {
      api
        .agentStatus(at)
        .then(({ responding }) => {
          if (responding) setPhase("done");
          else if (Date.now() - started > WAIT_MS) setPhase("timeout");
        })
        .catch(() => undefined);
    }, POLL_MS);
    return () => window.clearInterval(timer);
  }, [phase, running, at]);

  const supported = family === "windows" || family === "linux";
  const virtioState = info?.virtio_state ?? "unset";
  const missingIso = family === "windows" && virtioState !== "ok";
  // Nothing to insert: open-vm-tools comes from the distribution.
  const fromDistribution = esxi && family === "linux";
  const canInsert =
    info !== null && supported && !missingIso && !busy && !fromDistribution && (!esxi || running);
  const restart = result?.restart_required ?? false;
  const virtioFolder = info?.virtio_win?.replace(/\/[^/]*$/, "") || "/";

  const insert = () => {
    setBusy(true);
    api
      .insertGuestTools(at, family)
      .then((value) => {
        setResult(value);
        setPhase("waiting");
      })
      .catch((err: unknown) => notifyError(t("guestTools.failed"), err))
      .finally(() => setBusy(false));
  };

  const eject = () => {
    setBusy(true);
    api
      .ejectGuestTools(at)
      .then(onClose)
      .catch((err: unknown) => notifyError(t("guestTools.ejectFailed"), err))
      .finally(() => setBusy(false));
  };

  const command = ({ linux_command: line }: GuestToolsInfo) => (
    <div className="guest-tools-command">
      <code>{line}</code>
      <button
        type="button"
        className="button"
        onClick={() => void hostClipboard.write(line).then(() => setCopied(true))}
      >
        <Copy aria-hidden /> {copied ? t("guestTools.copied") : t("guestTools.copy")}
      </button>
    </div>
  );

  type StepState = "done" | "pending" | "warn" | "todo";
  const step = (state: StepState, text: string) => (
    <li key={text} className={`guest-tools-step ${state}`}>
      {state === "done" ? (
        <Success aria-hidden />
      ) : state === "pending" ? (
        <Refresh className="spin" aria-hidden />
      ) : state === "warn" ? (
        <Warning aria-hidden />
      ) : (
        <span className="guest-tools-dot" />
      )}
      <span>{text}</span>
    </li>
  );

  const done = phase === "done";
  // Reopened while the CD is in: the drive and installer are not known any more.
  const steps: [StepState, string][] = [];
  if (result?.installer) {
    steps.push(["done", t("guestTools.step.installer", { name: result.installer })]);
  }
  steps.push(
    result?.drive
      ? restart
        ? ["warn", t("guestTools.step.insertedRestart", { drive: result.drive })]
        : ["done", t("guestTools.step.insertedIn", { drive: result.drive })]
      : ["done", t("guestTools.step.inserted")],
  );
  steps.push([done ? "done" : "todo", t("guestTools.step.run")]);
  steps.push(
    done
      ? ["done", t("guestTools.step.done")]
      : [
          phase === "waiting" && running && !restart ? "pending" : "todo",
          t("guestTools.step.wait"),
        ],
  );

  return (
    <Dialog
      open
      onOpenChange={(open) => !open && onClose()}
      title={t("guestTools.title", { name })}
      width={520}
      buttons={
        phase === "form" ? (
          <>
            {!fromDistribution && (
              <button
                type="button"
                className="button button-primary"
                disabled={!canInsert}
                onClick={insert}
              >
                {t("guestTools.insert")}
              </button>
            )}
            <button type="button" className="button" onClick={onClose}>
              {t(fromDistribution ? "common.close" : "common.cancel")}
            </button>
          </>
        ) : (
          <>
            <button
              type="button"
              className={phase === "done" ? "button button-primary" : "button"}
              disabled={busy}
              onClick={eject}
            >
              {t("guestTools.eject")}
            </button>
            <button type="button" className="button" onClick={onClose}>
              {t("common.close")}
            </button>
          </>
        )
      }
    >
      <div className="guest-tools">
        {phase === "form" && (
          <>
            {info?.agent && <p className="guest-tools-ok">{t("guestTools.alreadyOk")}</p>}
            <p>{t(esxi ? "guestTools.introEsxi" : "guestTools.intro")}</p>
            <label className="field">
              <span>{t("guestTools.family")}</span>
              <select value={family} onChange={(e) => setFamily(e.target.value as GuestFamily)}>
                <option value="windows">Windows</option>
                <option value="linux">Linux</option>
              </select>
            </label>
            {fromDistribution && info && (
              <>
                <p className="guest-tools-help">{t("guestTools.linuxHowEsxi")}</p>
                {command(info)}
              </>
            )}
            {!supported && <p className="field-error">{t("guestTools.unsupported")}</p>}
            {family === "windows" && info && !esxi && (
              <>
                <p className="guest-tools-help">{t("guestTools.windowsIntro")}</p>
                {info.virtio_win && <p className="guest-tools-path">{info.virtio_win}</p>}
                {virtioState !== "ok" && (
                  <p className="field-error">{t(`guestTools.virtio.${virtioState}`)}</p>
                )}
                {virtioState === "outside" && (
                  <p>
                    <button type="button" className="button" onClick={() => setAddingLibrary(true)}>
                      {t("guestTools.addLibrary")}
                    </button>
                  </p>
                )}
              </>
            )}
          </>
        )}

        {phase !== "form" && (
          <>
            <ol className="guest-tools-steps">
              {steps.map(([state, text], i) => step(state, `${i + 1}. ${text}`))}
            </ol>
            {phase !== "done" &&
              (family === "linux" && info ? (
                <>
                  <p className="guest-tools-help">{t("guestTools.linuxHow")}</p>
                  {command(info)}
                </>
              ) : (
                <p className="guest-tools-help">
                  {t(esxi ? "guestTools.windowsHowEsxi" : "guestTools.windowsHow")}
                </p>
              ))}
            {restart && !done && <p className="field-error">{t("guestTools.restart")}</p>}
            {!running && phase === "waiting" && (
              <p className="guest-tools-path">{t("guestTools.notRunning")}</p>
            )}
            {phase === "timeout" && <p className="field-error">{t("guestTools.timeout")}</p>}
          </>
        )}
      </div>
      {addingLibrary && (
        <AddIsoLibraryDialog
          initialPath={virtioFolder}
          onClose={() => setAddingLibrary(false)}
          onAdded={() => {
            setAddingLibrary(false);
            setReload((n) => n + 1);
          }}
        />
      )}
    </Dialog>
  );
}

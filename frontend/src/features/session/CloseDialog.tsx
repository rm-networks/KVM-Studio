import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { api, type Config, type RunningVm } from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { useErrorText } from "../../components/errorText";
import { useNotifier } from "../../components/notifier";
import { features } from "../../platform/features";
import "../vm/DeleteDialog.css";

/** "update": the setup for Windows replaces QEMU, so no VM can stay on. */
export type CloseReason = "quit" | "switch" | "update";

// Clean shutdown: how long the guests get before offering to force.
const SHUTDOWN_WAIT_S = 60;
const POLL_MS = 2000;

const TITLES = {
  quit: "close.titleQuit",
  switch: "close.titleSwitch",
  update: "updates.title",
} as const;

type Step =
  | { kind: "loading" }
  | { kind: "reminder" }
  | { kind: "ask" }
  | { kind: "suspending" }
  | { kind: "stopping"; left: number }
  | { kind: "stuck" };

interface Props {
  reason: CloseReason;
  onProceed: () => void;
  onCancel: () => void;
}

/**
 * Before KVM Studio closes or changes mode: VMs are run by libvirt and QEMU and
 * keep running, unless Preferences > Workspace says to suspend or shut them down.
 */
export function CloseDialog({ reason, onProceed, onCancel }: Props) {
  const { t } = useTranslation();
  const { notifyError } = useNotifier();
  const [step, setStep] = useState<Step>({ kind: "loading" });
  const [vms, setVms] = useState<RunningVm[]>([]);
  const [config, setConfig] = useState<Config | null>(null);
  const [hideReminder, setHideReminder] = useState(false);
  const [reasons, setReasons] = useState<Record<string, string>>({});
  // Also set by Cancel: what still runs then must not close the window at its end.
  const proceeded = useRef(false);
  const errorText = useErrorText();

  const proceed = useCallback(() => {
    if (proceeded.current) return;
    proceeded.current = true;
    onProceed();
  }, [onProceed]);

  const suspend = useCallback(() => {
    setStep({ kind: "suspending" });
    api
      .closeAction("suspend")
      .then((result) => {
        if (result.failed.length === 0) proceed();
        else {
          setVms(result.failed.map((f) => ({ uuid: f.name, name: f.name })));
          setReasons(
            Object.fromEntries(
              result.failed.map((f) => [
                f.name,
                f.code === "libvirt.error" ? f.detail : errorText(f.code),
              ]),
            ),
          );
          setStep({ kind: "stuck" });
        }
      })
      .catch(async (err: unknown) => {
        notifyError(t("close.failed"), err);
        // Some may be suspended already: only those that still run are listed.
        const running = await api.runningVms().catch(() => null);
        if (running?.length === 0) proceed();
        else {
          if (running) setVms(running);
          setStep({ kind: "stuck" });
        }
      });
  }, [proceed, notifyError, errorText, t]);

  const shutdown = useCallback(() => {
    setReasons({});
    setStep({ kind: "stopping", left: SHUTDOWN_WAIT_S });
    api.closeAction("shutdown").catch((err: unknown) => notifyError(t("close.failed"), err));
  }, [notifyError, t]);

  useEffect(() => {
    let cancelled = false;
    Promise.all([api.runningVms(), api.preferences()])
      .then(([running, prefs]) => {
        if (cancelled) return;
        setVms(running);
        setConfig(prefs.config);
        const policy = prefs.config.workspace.on_close;
        if (running.length === 0) proceed();
        else if (policy === "ask" || (reason === "update" && policy === "keep"))
          setStep({ kind: "ask" });
        else if (policy === "suspend" && features().suspend) suspend();
        else if (policy === "suspend") setStep({ kind: "ask" });
        else if (policy === "shutdown") shutdown();
        else if (prefs.config.workspace.close_reminder) setStep({ kind: "reminder" });
        else proceed();
      })
      // Without an answer from the backend there is nothing to protect.
      .catch(() => !cancelled && proceed());
    return () => {
      cancelled = true;
    };
  }, [proceed, suspend, shutdown, reason]);

  // While the guests shut down: follow which ones still run, then offer to force.
  const stopping = step.kind === "stopping";
  useEffect(() => {
    if (!stopping) return;
    const started = Date.now();
    const timer = setInterval(() => {
      api
        .runningVms()
        .then((running) => {
          setVms(running);
          const left = SHUTDOWN_WAIT_S - Math.round((Date.now() - started) / 1000);
          if (running.length === 0) proceed();
          else if (left <= 0) setStep({ kind: "stuck" });
          else setStep({ kind: "stopping", left });
        })
        .catch(() => undefined);
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [stopping, proceed]);

  const keep = () => {
    if (hideReminder && config) {
      const next = { ...config, workspace: { ...config.workspace, close_reminder: false } };
      api.savePreferences(next).catch(() => undefined);
    }
    proceed();
  };

  const go = reason === "quit" ? t("close.quit") : t("close.restart");
  const list = (
    <ul className="delete-files">
      {vms.map((vm) => (
        <li key={vm.uuid}>
          {vm.name}
          {step.kind === "stuck" && reasons[vm.name] && (
            <p className="delete-muted">{reasons[vm.name]}</p>
          )}
        </li>
      ))}
    </ul>
  );
  const giveUp = () => {
    proceeded.current = true;
    onCancel();
  };
  const cancel = (
    <button type="button" className="button" onClick={giveUp}>
      {t("common.cancel")}
    </button>
  );

  if (step.kind === "loading") return null;

  return (
    <Dialog
      open
      width={520}
      onOpenChange={(open) => !open && giveUp()}
      title={t(TITLES[reason])}
      buttons={
        step.kind === "reminder" ? (
          <>
            <button type="button" className="button button-primary" onClick={keep} autoFocus>
              {go}
            </button>
            {cancel}
          </>
        ) : step.kind === "ask" ? (
          <>
            {reason !== "update" && (
              <button type="button" className="button button-primary" onClick={proceed} autoFocus>
                {t("close.keepRunning")}
              </button>
            )}
            {features().suspend && (
              <button type="button" className="button" onClick={suspend}>
                {t("close.suspend")}
              </button>
            )}
            <button type="button" className="button" onClick={shutdown}>
              {t("close.shutdown")}
            </button>
            {cancel}
          </>
        ) : step.kind === "stuck" ? (
          <>
            {reason !== "update" && (
              <button type="button" className="button button-primary" onClick={proceed} autoFocus>
                {t("close.leaveRunning")}
              </button>
            )}
            {Object.keys(reasons).length > 0 && (
              <button type="button" className="button" onClick={shutdown}>
                {t("close.shutdown")}
              </button>
            )}
            <button
              type="button"
              className="button button-danger"
              onClick={() =>
                void api
                  .closeAction("poweroff")
                  .then(proceed)
                  .catch((err: unknown) => notifyError(t("close.failed"), err))
              }
            >
              {t("close.powerOff")}
            </button>
            {cancel}
          </>
        ) : (
          cancel
        )
      }
    >
      {(step.kind === "reminder" || step.kind === "ask") && (
        <>
          <p>{t("close.stillRunning", { count: vms.length })}</p>
          {list}
          <p className="delete-muted">{t(reason === "update" ? "close.whyUpdate" : "close.why")}</p>
        </>
      )}
      {step.kind === "reminder" && (
        <label className="check">
          <input
            type="checkbox"
            checked={hideReminder}
            onChange={(e) => setHideReminder(e.target.checked)}
          />
          {t("close.dontShow")}
        </label>
      )}
      {step.kind === "suspending" && <p>{t("close.suspending")}</p>}
      {step.kind === "stopping" && (
        <>
          <p>{t("close.stopping", { seconds: step.left })}</p>
          {list}
        </>
      )}
      {step.kind === "stuck" && (
        <>
          <p>{t("close.stuck", { count: vms.length })}</p>
          {list}
          <p className="delete-muted">{t("close.powerOffWarning")}</p>
        </>
      )}
    </Dialog>
  );
}

import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { Success, Problem, Info, Warning } from "../../icons";
import { api, type ApiError, type Diagnostics, type DiagnosticFinding } from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { DriverButton } from "../../components/DriverButton";
import { ErrorMessage } from "../../components/ErrorMessage";
import { saveTextFile } from "../../platform/files";
import { hostClipboard } from "../../platform/hostClipboard";
import { asError } from "../pve/useNode";
import { BlueScreenHelp, StopCode } from "./BlueScreenHelp";
import { STOP_CODES } from "./stopCodes";
import "../network-editor/NetworkEditor.css";
import "./DiagnosticsDialog.css";

const ICONS = { ok: Success, info: Info, warn: Warning, fail: Problem };
const PARTS = ["host", "storage", "networks", "vms", "plugins", "app"] as const;
const POLL_MS = 500;

function useFindingText() {
  const { t, i18n } = useTranslation();
  return ({ code, about, detail, status }: DiagnosticFinding) => {
    // The first-run assistant and the network diagnosis have their words already.
    const [kind, ...rest] = code.split(".");
    const name = rest.join(".");
    if (kind === "check") {
      const hint =
        name === "kvm" && detail && status === "fail"
          ? t(`errors.kvm.${detail}`)
          : t(`firstRun.check.${name}.hint`, { detail });
      const text = t(`firstRun.check.${name}.${status}`, { detail });
      return { text, hint: status === "ok" ? "" : hint };
    }
    if (code === "plugin.said") {
      const [text = "", hint = ""] = detail.split("|");
      return { text: `${about}: ${text}`, hint };
    }
    const base = kind === "net" ? "networks.check" : "diagnostics";
    const key = kind === "net" ? name : code;
    const hint = `${base}.hint.${key}`;
    return {
      text: t(`${base}.found.${key}`, { about, detail }),
      hint: i18n.exists(hint) ? t(hint) : "",
    };
  };
}

function Row({ finding, onChange }: { finding: DiagnosticFinding; onChange: () => void }) {
  const { t, i18n } = useTranslation();
  const textOf = useFindingText();
  const Icon = ICONS[finding.status];
  const label = t(`networks.check.status.${finding.status}`);
  const icon = <Icon className={`check-${finding.status}`} role="img" aria-label={label} />;
  if (finding.code === "vm.blue_screen") {
    const [code = "", time = ""] = finding.detail.split("|");
    return (
      <li>
        {icon}
        <div>
          {t("diagnostics.found.vm.blue_screen", {
            about: finding.about,
            code: STOP_CODES[code] ? `${STOP_CODES[code]} (${code})` : code,
            date: new Date(time).toLocaleString(i18n.language, {
              dateStyle: "medium",
              timeStyle: "short",
            }),
          })}
          <StopCode code={code} />
        </div>
      </li>
    );
  }
  const { text, hint } = textOf(finding);
  return (
    <li>
      {icon}
      <div>
        {text}
        {hint && <p className="dialog-muted">{hint}</p>}
        {finding.code === "check.npcap" && finding.status !== "ok" && (
          <DriverButton driver="npcap" onDone={onChange} />
        )}
      </div>
    </li>
  );
}

/** Help > Diagnostics: what is wrong, what to do, and a report to send. */
export function DiagnosticsDialog({ onClose }: { onClose: () => void }) {
  const { t } = useTranslation();
  const [found, setFound] = useState<Diagnostics | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(true);
  const [copied, setCopied] = useState(false);

  const look = useCallback(
    () =>
      api
        .diagnostics()
        .then(setFound, (err: unknown) => setError(asError(err)))
        .finally(() => setBusy(false)),
    [],
  );
  useEffect(() => void look(), [look]);

  const start = (work: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    setCopied(false);
    void work();
  };

  const checkDisks = async () => {
    try {
      let task = await api.checkDisks();
      while (task.state === "running") {
        await new Promise((done) => setTimeout(done, POLL_MS));
        task = await api.task(task.id);
      }
      if (task.state === "done") setFound(task.result as unknown as Diagnostics);
    } catch (err) {
      setError(asError(err));
    } finally {
      setBusy(false);
    }
  };

  const report = found?.report ?? "";
  const wrong = found?.findings.filter((f) => f.status === "fail" || f.status === "warn").length;
  return (
    <Dialog
      open
      width={680}
      onOpenChange={(open) => !open && onClose()}
      title={t("diagnostics.title")}
      tutorial="diagnostics"
      extraButtons={
        <>
          <button
            type="button"
            className="button"
            disabled={!report}
            onClick={() => void saveTextFile("kvm-studio-report.txt", report, "text/plain")}
          >
            {t("diagnostics.save")}
          </button>
          <button
            type="button"
            className="button"
            disabled={!report}
            onClick={() => void hostClipboard.write(report).then(() => setCopied(true))}
          >
            {t(copied ? "errors.copied" : "diagnostics.copy")}
          </button>
        </>
      }
      buttons={
        <>
          <button
            type="button"
            className="button"
            disabled={busy}
            title={t("diagnostics.disksHint")}
            data-tutorial="disks"
            onClick={() => start(checkDisks)}
          >
            {t("diagnostics.disks")}
          </button>
          <button
            type="button"
            className="button button-primary"
            disabled={busy}
            onClick={() => start(look)}
          >
            {t(busy ? "networks.check.running" : "diagnostics.again")}
          </button>
          <button type="button" className="button" onClick={onClose}>
            {t("common.close")}
          </button>
        </>
      }
    >
      <div className="diagnostics-body">
        <p className="dialog-muted">{t("diagnostics.intro")}</p>
        {error && <ErrorMessage error={error} />}
        {!found && !error && <p>{t("systemCheck.checking")}</p>}
        {wrong !== undefined && (
          <p className="diagnostics-count">{t("diagnostics.count", { count: wrong })}</p>
        )}
        <div className="check-found" aria-busy={busy}>
          {PARTS.map((part) => {
            const rows = (found?.findings ?? []).filter((f) => f.part === part);
            if (rows.length === 0) return null;
            return (
              <section key={part}>
                <h3>{t(`diagnostics.part.${part}`)}</h3>
                <ul>
                  {rows.map((f, i) => (
                    <Row key={i} finding={f} onChange={() => start(look)} />
                  ))}
                </ul>
              </section>
            );
          })}
        </div>
        <BlueScreenHelp />
      </div>
    </Dialog>
  );
}

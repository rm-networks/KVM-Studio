import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { ApiError, api, type Script, type ScriptVm, type TaskInfo } from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { ErrorMessage } from "../../components/ErrorMessage";
import { saveTextFile } from "../../platform/files";
import { asError } from "../pve/useNode";

const POLL_MS = 700;
/** Finished tasks are kept by the server for a while: more at once would lose some. */
const MOST = 15;

interface Run {
  vm: ScriptVm;
  task: TaskInfo | null;
  error: ApiError | null;
}

const idOf = (vm: ScriptVm) => `${vm.where}:${vm.server}:${vm.vm}`;
const outputOf = (task: TaskInfo | null) => (task?.result.output as string | undefined) ?? "";
const labelOf = (vm: ScriptVm) => (vm.server_name ? `${vm.name} (${vm.server_name})` : vm.name);

/** Where a script runs, then what it says in each VM. */
export function RunScriptDialog({ script, onClose }: { script: Script; onClose: () => void }) {
  const { t } = useTranslation();
  const [vms, setVms] = useState<ScriptVm[] | null>(null);
  const [silent, setSilent] = useState<string[]>([]);
  const [error, setError] = useState<ApiError | null>(null);
  const [chosen, setChosen] = useState<ReadonlySet<string>>(new Set());
  const [args, setArgs] = useState("");
  const [user, setUser] = useState("");
  const [password, setPassword] = useState("");
  const [runs, setRuns] = useState<Run[] | null>(null);

  useEffect(() => {
    api.scriptVms().then(
      (found) => {
        setVms(found.vms);
        setSilent(found.silent);
      },
      (err: unknown) => setError(asError(err)),
    );
  }, []);

  const going = (runs ?? []).filter((r) => r.task?.state === "running");
  const follow = useCallback(async (list: Run[]) => {
    const next = await Promise.all(
      list.map(async (run) => {
        if (run.task?.state !== "running") return run;
        try {
          return { ...run, task: await api.task(run.task.id) };
        } catch (err) {
          // One answer missed is not the end of the script.
          const lost = asError(err);
          return lost.status === 404 ? { ...run, task: null, error: lost } : run;
        }
      }),
    );
    setRuns(next);
  }, []);
  useEffect(() => {
    if (!runs || going.length === 0) return;
    const timer = setTimeout(() => void follow(runs), POLL_MS);
    return () => clearTimeout(timer);
  }, [runs, going.length, follow]);

  const targets = (vms ?? []).filter((vm) => chosen.has(idOf(vm)));
  const account = targets.some((vm) => vm.where === "esxi");
  const start = async () => {
    const begun = await Promise.all(
      targets.map(async (vm): Promise<Run> => {
        const target = { where: vm.where, server: vm.server, vm: vm.vm };
        const login = vm.where === "esxi" ? { user, password } : { user: "", password: "" };
        try {
          const task = await api.runScript(script.id, { target, arguments: args, ...login });
          return { vm, task, error: null };
        } catch (err) {
          return { vm, task: null, error: asError(err) };
        }
      }),
    );
    setPassword("");
    setRuns(begun);
  };

  const toggle = (vm: ScriptVm) =>
    setChosen((old) => {
      const next = new Set(old);
      if (!next.delete(idOf(vm))) next.add(idOf(vm));
      return next;
    });

  const statusOf = ({ task, error: failed }: Run) => {
    if (failed || task?.state === "failed") return t("scripts.state.failed");
    if (task?.state === "cancelled") return t("scripts.state.cancelled");
    if (task?.state === "running") return t("scripts.state.running");
    return t("scripts.state.done", { code: task?.result.exit_code as number });
  };
  const everything = () =>
    (runs ?? []).map((r) => `== ${labelOf(r.vm)}: ${statusOf(r)}\n${outputOf(r.task)}`).join("\n");

  return (
    <Dialog
      open
      width={640}
      onOpenChange={(open) => !open && onClose()}
      title={t("scripts.runTitle", { name: script.name })}
      extraButtons={
        runs && (
          <button
            type="button"
            className="button"
            onClick={() => void saveTextFile("output.txt", everything(), "text/plain")}
          >
            {t("scripts.saveOutput")}
          </button>
        )
      }
      buttons={
        <>
          {!runs && (
            <button
              type="button"
              className="button button-primary"
              disabled={targets.length === 0 || targets.length > MOST || (account && !user)}
              onClick={() => void start()}
            >
              {t("scripts.runIn", { count: targets.length })}
            </button>
          )}
          {going.length > 0 && (
            <button
              type="button"
              className="button"
              onClick={() => {
                for (const r of going) if (r.task) void api.cancelTask(r.task.id);
              }}
            >
              {t("scripts.stop")}
            </button>
          )}
          {runs && going.length === 0 && (
            <button type="button" className="button" onClick={() => setRuns(null)}>
              {t("scripts.again")}
            </button>
          )}
          <button type="button" className="button" onClick={onClose}>
            {t("common.close")}
          </button>
        </>
      }
    >
      {runs ? (
        <div className="scripts-run">
          {runs.map((r) => {
            const failed =
              r.error ??
              (r.task?.state === "failed"
                ? new ApiError(0, r.task.error_code ?? "task.failed", r.task.error_detail ?? "")
                : null);
            const output = outputOf(r.task);
            return (
              <details key={idOf(r.vm)} className="scripts-result" open={runs.length <= 3}>
                <summary>
                  <strong>{labelOf(r.vm)}</strong> {statusOf(r)}
                </summary>
                {failed && <ErrorMessage error={failed} />}
                {r.task?.result.cut === true && <p className="dialog-muted">{t("scripts.cut")}</p>}
                {output && <pre className="code-box">{output}</pre>}
              </details>
            );
          })}
        </div>
      ) : (
        <div className="scripts-run">
          {error && <ErrorMessage error={error} />}
          <fieldset className="scripts-vms">
            <legend>{t("scripts.where")}</legend>
            {!vms && !error && <p>{t("systemCheck.checking")}</p>}
            {vms && (
              <ul>
                {vms.map((vm) => (
                  <li key={idOf(vm)}>
                    <label className="check">
                      <input
                        type="checkbox"
                        checked={chosen.has(idOf(vm))}
                        disabled={!vm.running}
                        onChange={() => toggle(vm)}
                      />
                      {labelOf(vm)}
                      {!vm.running && <span className="dialog-muted"> {t("scripts.off")}</span>}
                    </label>
                  </li>
                ))}
              </ul>
            )}
          </fieldset>
          {silent.length > 0 && (
            <p className="dialog-muted">{t("scripts.silent", { servers: silent.join(", ") })}</p>
          )}
          {targets.length > MOST && <p>{t("scripts.tooMany", { count: MOST })}</p>}
          <label className="scripts-field">
            {t("scripts.arguments")}
            <input
              type="text"
              value={args}
              maxLength={2000}
              onChange={(e) => setArgs(e.target.value)}
            />
          </label>
          {account && (
            <>
              <p className="dialog-muted">{t("scripts.account")}</p>
              <div className="scripts-account">
                <label className="scripts-field">
                  {t("scripts.user")}
                  <input
                    type="text"
                    value={user}
                    autoComplete="off"
                    onChange={(e) => setUser(e.target.value)}
                  />
                </label>
                <label className="scripts-field">
                  {t("scripts.password")}
                  <input
                    type="password"
                    value={password}
                    autoComplete="off"
                    onChange={(e) => setPassword(e.target.value)}
                  />
                </label>
              </div>
            </>
          )}
          <p className="dialog-muted">{t("scripts.rights")}</p>
        </div>
      )}
    </Dialog>
  );
}

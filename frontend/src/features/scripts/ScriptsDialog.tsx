import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { ApiError, api, type Script, type ScriptContent } from "../../api/client";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { Dialog } from "../../components/Dialog";
import { ErrorMessage } from "../../components/ErrorMessage";
import { asError } from "../pve/useNode";
import { EXAMPLES } from "./examples";
import { RunScriptDialog } from "./RunScriptDialog";
import "./ScriptsDialog.css";

const LANGUAGES = ["sh", "bash", "python", "powershell", "cmd"] as const;
const BY_EXTENSION: Record<string, ScriptContent["language"]> = {
  sh: "sh",
  bash: "bash",
  py: "python",
  ps1: "powershell",
  cmd: "cmd",
  bat: "cmd",
};
const MAX_FILE = 256 * 1024;
const EMPTY: ScriptContent = {
  name: "",
  description: "",
  language: "sh",
  body: "",
  timeout: 600,
};

const contentOf = ({ name, description, language, body, timeout }: Script): ScriptContent => ({
  name,
  description,
  language,
  body,
  timeout,
});

/** Tools > Scripts: add, change and run scripts in the VMs, here and on the servers. */
export function ScriptsDialog({ onClose }: { onClose: () => void }) {
  const { t } = useTranslation();
  const [scripts, setScripts] = useState<Script[]>([]);
  // null: a script that was not saved yet.
  const [selected, setSelected] = useState<Script | null>(null);
  const [draft, setDraft] = useState<ScriptContent>(EMPTY);
  const [error, setError] = useState<ApiError | null>(null);
  const [running, setRunning] = useState<Script | null>(null);
  const [deleting, setDeleting] = useState<Script | null>(null);
  // Where to go once the person agreed to lose what was typed.
  const [leaving, setLeaving] = useState<(() => void) | null>(null);
  const file = useRef<HTMLInputElement>(null);

  const open = useCallback((script: Script | null, content?: ScriptContent) => {
    setSelected(script);
    setDraft(content ?? (script ? contentOf(script) : EMPTY));
    setError(null);
  }, []);
  useEffect(() => {
    api.scripts().then(
      (found) => {
        setScripts(found);
        if (found[0]) open(found[0]);
      },
      (err: unknown) => setError(asError(err)),
    );
  }, [open]);

  const saved = selected ? contentOf(selected) : EMPTY;
  const changed = JSON.stringify(draft) !== JSON.stringify(saved);
  const ready = draft.name.trim() !== "" && draft.body.trim() !== "";
  const change = (part: Partial<ScriptContent>) => setDraft((old) => ({ ...old, ...part }));
  const leave = (go: () => void) => (changed ? setLeaving(() => go) : go());

  const save = async (): Promise<Script | null> => {
    setError(null);
    try {
      const script = await (selected ? api.changeScript(selected.id, draft) : api.addScript(draft));
      setScripts(await api.scripts());
      open(script);
      return script;
    } catch (err) {
      setError(asError(err));
      return null;
    }
  };
  const run = async () => {
    const script = changed ? await save() : selected;
    if (script) setRunning(script);
  };
  const importFile = async (chosen: File | undefined) => {
    if (!chosen) return;
    if (chosen.size > MAX_FILE) return void setError(new ApiError(0, "script.too_large", ""));
    const [, name = chosen.name, extension = ""] = /^(.*)\.([^.]+)$/.exec(chosen.name) ?? [];
    const body = await chosen.text();
    const language = BY_EXTENSION[extension.toLowerCase()] ?? "sh";
    leave(() => open(null, { ...EMPTY, name: name.slice(0, 100), language, body }));
  };

  return (
    <Dialog
      open
      width={900}
      onOpenChange={(o) => !o && leave(onClose)}
      title={t("scripts.title")}
      tutorial="scripts"
      extraButtons={
        selected && (
          <button type="button" className="button" onClick={() => setDeleting(selected)}>
            {t("scripts.delete")}
          </button>
        )
      }
      buttons={
        <>
          <button
            type="button"
            className="button"
            disabled={!changed || !ready}
            onClick={() => void save()}
          >
            {t("scripts.save")}
          </button>
          <button
            type="button"
            className="button button-primary"
            disabled={!ready}
            onClick={() => void run()}
          >
            {t(changed ? "scripts.saveAndRun" : "scripts.run")}
          </button>
          <button type="button" className="button" onClick={() => leave(onClose)}>
            {t("common.close")}
          </button>
        </>
      }
    >
      <div className="scripts">
        <div className="scripts-list">
          <ul aria-label={t("scripts.title")}>
            {scripts.map((script) => (
              <li key={script.id}>
                <button
                  type="button"
                  aria-current={script.id === selected?.id}
                  title={script.description || script.name}
                  onClick={() => leave(() => open(script))}
                >
                  {script.name}
                </button>
              </li>
            ))}
            {scripts.length === 0 && <li className="dialog-muted">{t("scripts.empty")}</li>}
          </ul>
          <button type="button" className="button" onClick={() => leave(() => open(null))}>
            {t("scripts.new")}
          </button>
          <button type="button" className="button" onClick={() => file.current?.click()}>
            {t("scripts.import")}
          </button>
          <input
            ref={file}
            type="file"
            hidden
            accept=".sh,.bash,.py,.ps1,.cmd,.bat,.txt"
            onChange={(e) => {
              void importFile(e.target.files?.[0]);
              e.target.value = "";
            }}
          />
          <select
            value=""
            aria-label={t("scripts.example")}
            data-tutorial="example"
            onChange={(e) => {
              const id = e.target.value;
              const example = EXAMPLES[id];
              if (example)
                leave(() =>
                  open(null, { ...EMPTY, ...example, name: t(`scripts.examples.${id}`) }),
                );
            }}
          >
            <option value="">{t("scripts.example")}</option>
            {Object.keys(EXAMPLES).map((id) => (
              <option key={id} value={id}>
                {t(`scripts.examples.${id}`)}
              </option>
            ))}
          </select>
        </div>
        <div className="scripts-form">
          {error && <ErrorMessage error={error} />}
          <div className="scripts-row">
            <label>
              {t("scripts.name")}
              <input
                type="text"
                value={draft.name}
                maxLength={100}
                onChange={(e) => change({ name: e.target.value })}
              />
            </label>
            <label>
              {t("scripts.language")}
              <select
                value={draft.language}
                data-tutorial="language"
                onChange={(e) => change({ language: e.target.value as ScriptContent["language"] })}
              >
                {LANGUAGES.map((language) => (
                  <option key={language} value={language}>
                    {t(`scripts.languages.${language}`)}
                  </option>
                ))}
              </select>
            </label>
            <label>
              {t("scripts.timeout")}
              <input
                type="number"
                min={1}
                max={1440}
                value={Math.max(1, Math.round((draft.timeout ?? 600) / 60))}
                onChange={(e) =>
                  change({ timeout: Math.min(1440, Math.max(1, Number(e.target.value))) * 60 })
                }
              />
            </label>
          </div>
          <label>
            {t("scripts.description")}
            <input
              type="text"
              value={draft.description}
              maxLength={500}
              onChange={(e) => change({ description: e.target.value })}
            />
          </label>
          <label className="scripts-body">
            {t("scripts.body")}
            <textarea
              value={draft.body}
              spellCheck={false}
              onChange={(e) => change({ body: e.target.value })}
            />
          </label>
        </div>
      </div>
      {running && <RunScriptDialog script={running} onClose={() => setRunning(null)} />}
      {deleting && (
        <ConfirmDialog
          title={t("scripts.delete")}
          confirmLabel={t("scripts.delete")}
          onConfirm={async () => {
            await api.deleteScript(deleting.id);
            const left = scripts.filter((s) => s.id !== deleting.id);
            setScripts(left);
            open(left[0] ?? null);
          }}
          onClose={() => setDeleting(null)}
        >
          {t("scripts.deleteText", { name: deleting.name })}
        </ConfirmDialog>
      )}
      {leaving && (
        <ConfirmDialog
          title={t("scripts.unsaved")}
          confirmLabel={t("scripts.discard")}
          onConfirm={() => {
            leaving();
            return Promise.resolve();
          }}
          onClose={() => setLeaving(null)}
        >
          {t("scripts.unsavedText")}
        </ConfirmDialog>
      )}
    </Dialog>
  );
}

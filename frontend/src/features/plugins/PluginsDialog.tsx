import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { api, type ApiError, type PluginInfo, type PluginList } from "../../api/client";
import { APP_NAME, DOCS_URL } from "../../brand";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { Dialog } from "../../components/Dialog";
import { ErrorMessage } from "../../components/ErrorMessage";
import { openLink } from "../../platform/links";
import { asError } from "../pve/useNode";
import { setPlugins } from "./pluginStore";
import "./PluginsDialog.css";

/** Tools > Plugins: which ones may run, and adding or removing one. */
export function PluginsDialog({ onClose }: { onClose: () => void }) {
  const { t } = useTranslation();
  const [plugins, setList] = useState<PluginInfo[] | null>(null);
  const [folder, setFolder] = useState("");
  const [error, setError] = useState<ApiError | null>(null);
  const [allowing, setAllowing] = useState<PluginInfo | null>(null);
  const [removing, setRemoving] = useState<PluginInfo | null>(null);
  const file = useRef<HTMLInputElement>(null);

  const show = useCallback((found: PluginList) => {
    setList(found.plugins);
    setFolder(found.folder);
    setPlugins(found.plugins);
  }, []);
  const read = useCallback(
    () => api.plugins().then(show, (err: unknown) => setError(asError(err))),
    [show],
  );
  useEffect(() => void read(), [read]);
  const act = async (work: () => Promise<unknown>) => {
    setError(null);
    try {
      await work();
    } catch (err) {
      setError(asError(err));
    }
    await read();
  };

  return (
    <Dialog
      open
      width={620}
      onOpenChange={(open) => !open && onClose()}
      title={t("plugins.title")}
      tutorial="plugins"
      extraButtons={
        <button
          type="button"
          className="button"
          onClick={() => openLink(`${DOCS_URL}/blob/main/docs/PLUGINS.md`)}
        >
          {t("plugins.write")}
        </button>
      }
      buttons={
        <>
          <button
            type="button"
            className="button"
            data-tutorial="add"
            onClick={() => file.current?.click()}
          >
            {t("plugins.add")}
          </button>
          <button type="button" className="button button-primary" onClick={onClose}>
            {t("common.close")}
          </button>
        </>
      }
    >
      <div className="plugins">
        <p>{t("plugins.intro")}</p>
        <p className="dialog-muted plugins-folder">{t("plugins.folder", { folder })}</p>
        {error && <ErrorMessage error={error} />}
        {plugins?.length === 0 && <p>{t("plugins.empty")}</p>}
        {plugins && plugins.length > 0 && (
          <ul>
            {plugins.map((plugin) => (
              <li key={plugin.id}>
                <div>
                  <strong>{plugin.name}</strong> {plugin.version}
                  {plugin.author && (
                    <span className="dialog-muted">
                      {" "}
                      {t("plugins.by", { author: plugin.author })}
                    </span>
                  )}
                  {plugin.description && <p>{plugin.description}</p>}
                  {plugin.status !== "on" && plugin.status !== "off" && (
                    <p className="dialog-muted">
                      {t(`plugins.status.${plugin.status}`, { error: plugin.error })}
                    </p>
                  )}
                </div>
                <label className="check">
                  <input
                    type="checkbox"
                    checked={plugin.status === "on"}
                    disabled={plugin.status === "unusable"}
                    aria-label={t("plugins.allow", { name: plugin.name })}
                    onChange={(e) =>
                      e.target.checked
                        ? setAllowing(plugin)
                        : void act(() => api.refusePlugin(plugin.id))
                    }
                  />
                  {t("plugins.on")}
                </label>
                <button type="button" className="button" onClick={() => setRemoving(plugin)}>
                  {t("plugins.remove")}
                </button>
              </li>
            ))}
          </ul>
        )}
        <input
          ref={file}
          type="file"
          hidden
          accept=".zip"
          aria-label={t("plugins.add")}
          onChange={(e) => {
            const chosen = e.target.files?.[0];
            e.target.value = "";
            if (chosen) void act(() => api.addPlugin(chosen));
          }}
        />
      </div>
      {allowing && (
        <ConfirmDialog
          title={t("plugins.allow", { name: allowing.name })}
          confirmLabel={t("plugins.allowIt")}
          onConfirm={() => act(() => api.allowPlugin(allowing.id, allowing.digest))}
          onClose={() => setAllowing(null)}
        >
          <p>{t("plugins.warning", { app: APP_NAME })}</p>
        </ConfirmDialog>
      )}
      {removing && (
        <ConfirmDialog
          title={t("plugins.remove")}
          confirmLabel={t("plugins.remove")}
          onConfirm={() => act(() => api.removePlugin(removing.id))}
          onClose={() => setRemoving(null)}
        >
          <p>{t("plugins.removeText", { name: removing.name })}</p>
        </ConfirmDialog>
      )}
    </Dialog>
  );
}

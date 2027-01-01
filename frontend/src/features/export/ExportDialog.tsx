import { useState } from "react";
import { useTranslation } from "react-i18next";

import { api, type ExportFormat, type VmSummary } from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { useNotifier } from "../../components/notifier";
import { useTasks } from "../../components/taskContext";
import { folderPicker } from "../../platform/folders";
import { inFolder, isAbsolutePath } from "../../platform/paths";
import { PathPicker } from "../files/PathPicker";
import { isValidName } from "../library/names";
import { CopyNotes } from "../pve/CopyNotes";

const FORMATS: ExportFormat[] = ["ova", "ovf", "qcow2", "vmdk", "vdi", "vhdx", "raw"];

interface Props {
  vm: VmSummary;
  /** Folder offered first. */
  start: string | null;
  onClose: () => void;
}

/** VM > Manage > Export: what to write and where; the status bar follows the rest. */
export function ExportDialog({ vm, start, onClose }: Props) {
  const { t } = useTranslation();
  const { notifyError } = useNotifier();
  const { track } = useTasks();
  const [folder, setFolder] = useState(start ?? "");
  const [name, setName] = useState(vm.name);
  const [format, setFormat] = useState<ExportFormat>("ova");
  const [picking, setPicking] = useState(false);
  const [busy, setBusy] = useState(false);
  const off = vm.state === "shutoff";
  const ready = off && isValidName(name) && isAbsolutePath(folder) && !busy;

  const browse = () => {
    const native = folderPicker();
    if (native) void native(folder || null).then((path) => path && setFolder(path));
    else setPicking(true);
  };
  const submit = () => {
    setBusy(true);
    api.exportVm(vm.uuid, folder, name, format).then(
      (task) => {
        track(
          task,
          t("export.task", { name: vm.name }),
          t("export.done", {
            path: inFolder(folder, format === "ovf" ? name : `${name}.${format}`),
          }),
        );
        onClose();
      },
      (err: unknown) => {
        setBusy(false);
        notifyError(t("export.title", { name: vm.name }), err);
      },
    );
  };

  return (
    <Dialog
      open
      width={560}
      onOpenChange={(open) => !open && onClose()}
      title={t("export.title", { name: vm.name })}
      buttons={
        <>
          <button
            type="button"
            className="button button-primary"
            disabled={!ready}
            onClick={submit}
          >
            {t("export.confirm")}
          </button>
          <button type="button" className="button" onClick={onClose}>
            {t("common.cancel")}
          </button>
        </>
      }
    >
      <p>{t("export.intro")}</p>
      {!off && <p className="field-error">{t("errors.vm.not_shut_off")}</p>}
      <label className="field">
        <span>{t("export.name")}</span>
        <input type="text" value={name} maxLength={64} onChange={(e) => setName(e.target.value)} />
      </label>
      <label className="field">
        <span>{t("export.format")}</span>
        <select value={format} onChange={(e) => setFormat(e.target.value as ExportFormat)}>
          {FORMATS.map((f) => (
            <option key={f} value={f}>
              {t(`export.formats.${f}`)}
            </option>
          ))}
        </select>
      </label>
      <div className="field">
        <label htmlFor="export-folder">{t("export.folder")}</label>
        <div className="field-with-button">
          <input
            id="export-folder"
            type="text"
            value={folder}
            onChange={(e) => setFolder(e.target.value)}
          />
          <button type="button" className="button" onClick={browse}>
            {t("export.browse")}
          </button>
        </div>
      </div>
      <CopyNotes sources={[{ local: vm }]} folder={isAbsolutePath(folder) ? folder : undefined} />
      <p className="muted">
        {t(format === "ova" || format === "ovf" ? "export.hint" : "export.diskHint")}
      </p>
      {picking && (
        <PathPicker
          kind="folder"
          title={t("export.folder")}
          start={folder || null}
          onChoose={(path) => {
            setFolder(path);
            setPicking(false);
          }}
          onClose={() => setPicking(false)}
        />
      )}
    </Dialog>
  );
}

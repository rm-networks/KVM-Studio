import { useState } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { useNotifier } from "../../components/notifier";
import { baseName, isAbsolutePath } from "../../platform/paths";
import { BrowseButton } from "../files/BrowseButton";

interface Props {
  uuid: string;
  onAdded: (name: string) => void;
  onCancel: () => void;
}

/** What `mount` takes in the guest. */
const NAME = /^[A-Za-z0-9][A-Za-z0-9._-]{0,35}$/;
const asName = (path: string) =>
  baseName(path)
    .normalize("NFD")
    .replace(/[^A-Za-z0-9._-]+/g, "")
    .replace(/^[._-]+/, "")
    .slice(0, 36) || "share";

/** Shares a folder of this computer with a VM. */
export function AddFolderDialog({ uuid, onAdded, onCancel }: Props) {
  const { t } = useTranslation();
  const { notifyError } = useNotifier();
  const [path, setPath] = useState("");
  const [typed, setName] = useState<string>();
  const [readOnly, setReadOnly] = useState(false);
  const [busy, setBusy] = useState(false);
  const name = typed ?? (path ? asName(path) : "");
  const valid = isAbsolutePath(path.trim()) && NAME.test(name) && !busy;

  const submit = () => {
    setBusy(true);
    api.shareFolder(uuid, { name, path: path.trim(), read_only: readOnly }).then(
      (added) => onAdded(added.name),
      (err: unknown) => {
        setBusy(false);
        notifyError(t("folders.add"), err);
      },
    );
  };

  return (
    <Dialog
      open
      width={520}
      onOpenChange={(open) => !open && onCancel()}
      title={t("folders.add")}
      buttons={
        <>
          <button
            type="button"
            className="button button-primary"
            disabled={!valid}
            onClick={submit}
          >
            {t("folders.share")}
          </button>
          <button type="button" className="button" onClick={onCancel}>
            {t("common.cancel")}
          </button>
        </>
      }
    >
      <p>{t("folders.intro")}</p>
      <div className="field">
        <label htmlFor="shared-folder">{t("folders.path")}</label>
        <div className="field-with-button">
          <input
            id="shared-folder"
            type="text"
            value={path}
            onChange={(e) => setPath(e.target.value)}
          />
          <BrowseButton
            kind="folder"
            start={path || null}
            title={t("folders.path")}
            onPick={setPath}
          />
        </div>
      </div>
      <label className="field">
        <span>{t("folders.name")}</span>
        <input type="text" value={name} maxLength={36} onChange={(e) => setName(e.target.value)} />
      </label>
      {name !== "" && !NAME.test(name) && (
        <p className="field-error">{t("errors.folder.bad_name")}</p>
      )}
      <label className="check">
        <input type="checkbox" checked={readOnly} onChange={(e) => setReadOnly(e.target.checked)} />
        {t("folders.readOnly")}
      </label>
      <p className="muted">{t("folders.rights")}</p>
    </Dialog>
  );
}

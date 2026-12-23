import { useState } from "react";
import { useTranslation } from "react-i18next";

import type { Snapshot } from "../../api/client";
import { Dialog } from "../../components/Dialog";

interface Props {
  snap: Snapshot;
  onSave: (label: string, description: string) => void;
  onClose: () => void;
}

/** The name shown for a snapshot, free text, and its description. */
export function EditSnapshotDialog({ snap, onSave, onClose }: Props) {
  const { t } = useTranslation();
  const [label, setLabel] = useState(snap.label || snap.name);
  const [description, setDescription] = useState(snap.description);
  return (
    <Dialog
      open
      width={440}
      onOpenChange={(open) => !open && onClose()}
      title={t("snapshots.editTitle", { name: snap.label || snap.name })}
      buttons={
        <>
          <button
            type="button"
            className="button button-primary"
            disabled={!label.trim()}
            onClick={() => {
              onSave(label.trim(), description);
              onClose();
            }}
          >
            {t("common.ok")}
          </button>
          <button type="button" className="button" onClick={onClose}>
            {t("common.cancel")}
          </button>
        </>
      }
    >
      <label className="snap-field">
        <span>{t("snapshots.name")}</span>
        <input
          type="text"
          value={label}
          maxLength={100}
          autoFocus
          onChange={(e) => setLabel(e.target.value)}
        />
      </label>
      <label className="snap-field">
        <span>{t("snapshots.description")}</span>
        <textarea rows={4} value={description} onChange={(e) => setDescription(e.target.value)} />
      </label>
      <p className="check-hint">{t("snapshots.editHint")}</p>
    </Dialog>
  );
}

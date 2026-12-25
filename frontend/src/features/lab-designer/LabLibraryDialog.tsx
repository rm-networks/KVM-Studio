import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { api, ApiError, type LabPlan, type SharedLab } from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { ErrorMessage } from "../../components/ErrorMessage";
import { formatMemory } from "../../i18n/units";
import { DOCS_URL } from "../../brand";
import { openLink } from "../../platform/links";
import "./LabDesigner.css";
import { LabImportDialog } from "./LabImportDialog";
import { readLab } from "./readLab";
import { textsOf } from "./texts";

const asError = (err: unknown) =>
  err instanceof ApiError ? err : new ApiError(0, "http.error", String(err));

/** The labs others shared: one is imported like a VM. */
export function LabLibraryDialog({ onClose }: { onClose: () => void }) {
  const { t, i18n } = useTranslation();
  const [labs, setLabs] = useState<SharedLab[] | null>(null);
  const [plan, setPlan] = useState<LabPlan | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const file = useRef<HTMLInputElement>(null);

  useEffect(() => {
    let gone = false;
    api.labCatalogue().then(
      (found) => !gone && setLabs(found.labs),
      (err: unknown) => {
        if (gone) return;
        setLabs([]);
        setError(asError(err));
      },
    );
    return () => {
      gone = true;
    };
  }, []);

  const open = (read: Promise<LabPlan>) => {
    setBusy(true);
    setError(null);
    read.then(setPlan, (err: unknown) => setError(asError(err))).finally(() => setBusy(false));
  };

  return (
    <>
      <Dialog
        open
        width={700}
        onOpenChange={(now) => !now && onClose()}
        title={t("labs.library")}
        tutorial="labs"
        extraButtons={
          <>
            <button
              type="button"
              className="button"
              disabled={busy}
              onClick={() => file.current?.click()}
            >
              {t("labs.fromFile")}
            </button>
            <button
              type="button"
              className="button"
              data-tutorial="share"
              onClick={() => openLink(`${DOCS_URL}/blob/main/labs/README.md`)}
            >
              {t("labs.share")}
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
          aria-label={t("labs.fromFile")}
          onChange={(e) => {
            const picked = e.target.files?.[0];
            e.target.value = "";
            if (picked) open(readLab(picked));
          }}
        />
        <p className="muted">{t("labs.libraryHint")}</p>
        {error && <ErrorMessage error={error} />}
        {labs === null && <p className="muted">{t("labs.reading")}</p>}
        <ul className="lab-shared" aria-busy={busy}>
          {(labs ?? []).map((lab) => {
            const texts = textsOf(lab, i18n.language);
            return (
              <li key={lab.id}>
                <div>
                  <strong>{texts.title}</strong>
                  <p>{texts.summary}</p>
                  <p className="muted">
                    {t("labs.size", {
                      count: lab.vms,
                      memory: formatMemory(lab.memory_mib),
                      disk: lab.disk_gib,
                    })}
                    {lab.author && `, ${t("plugins.by", { author: lab.author })}`}
                  </p>
                </div>
                <button
                  type="button"
                  className="button"
                  disabled={busy}
                  aria-label={t("labs.importTitle", { name: texts.title })}
                  onClick={() => open(api.sharedLab(lab.id))}
                >
                  {t("labs.import")}
                </button>
              </li>
            );
          })}
        </ul>
      </Dialog>
      {plan && <LabImportDialog plan={plan} onStarted={onClose} onClose={() => setPlan(null)} />}
    </>
  );
}

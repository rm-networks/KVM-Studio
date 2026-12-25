import { useTranslation } from "react-i18next";

import { Dialog } from "../../components/Dialog";
import "./Tutorial.css";
import { TUTORIAL_IDS, type TutorialId } from "./tutorials";

/** Help > Tutorials: each one opens the window it is about. */
export function TutorialsDialog({
  onStart,
  onClose,
}: {
  onStart: (id: TutorialId) => void;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  return (
    <Dialog
      open
      width={560}
      onOpenChange={(open) => !open && onClose()}
      title={t("tutorials.title")}
      buttons={
        <button type="button" className="button button-primary" onClick={onClose}>
          {t("common.close")}
        </button>
      }
    >
      <ul className="tutorial-list">
        {TUTORIAL_IDS.map((id) => (
          <li key={id}>
            <div>
              <strong>{t(`tutorials.${id}.title`)}</strong>
              <p className="dialog-muted">{t(`tutorials.${id}.about`)}</p>
            </div>
            <button
              type="button"
              className="button"
              aria-label={t("tutorials.startNamed", { name: t(`tutorials.${id}.title`) })}
              onClick={() => onStart(id)}
            >
              {t("tutorials.start")}
            </button>
          </li>
        ))}
      </ul>
    </Dialog>
  );
}

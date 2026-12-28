import { useTranslation } from "react-i18next";

import { TaskMeter } from "../../components/TaskMeter";
import { useTasks } from "../../components/taskContext";
import { progressText } from "./progress";

/** The operations under way, each with where it is and what stops it. */
export function RunningTasks() {
  const { t } = useTranslation();
  const { tasks, cancel } = useTasks();
  return (
    <>
      {tasks.map(({ info, label, cancelling }) => {
        const known = info.progress > 0;
        const percent = Math.round(info.progress * 100);
        const here = t("activity.thisComputer");
        return (
          <div key={info.id} className="activity-task">
            <div className="activity-task-text">
              <strong>{label}</strong>
              {(info.source || info.destination) && (
                <span className="muted">
                  {t("activity.route", {
                    from: info.source || here,
                    to: info.destination || here,
                  })}
                </span>
              )}
              <span className="muted">
                {cancelling ? t("activity.cancelling") : progressText(info, t)}
              </span>
            </div>
            {known && <span className="activity-percent">{percent} %</span>}
            <TaskMeter label={label} part={known ? info.progress : null} />
            <button
              type="button"
              className="button"
              disabled={cancelling}
              onClick={() => cancel(info.id)}
            >
              {t("common.cancel")}
            </button>
          </div>
        );
      })}
    </>
  );
}

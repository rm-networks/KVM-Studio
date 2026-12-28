import { useTranslation } from "react-i18next";

import { Dialog } from "../../components/Dialog";
import { TaskMeter } from "../../components/TaskMeter";
import { useTasks } from "../../components/taskContext";
import { RunningTasks } from "./RunningTasks";
import "./ActivityDialog.css";

interface Props {
  /** Shows what was done before. */
  onActivity?: () => void;
  onClose: () => void;
}

/** What the status bar sums up: every operation under way, stopped one by one or all together. */
export function TasksDialog({ onActivity, onClose }: Props) {
  const { t } = useTranslation();
  const { tasks, overall, cancel } = useTasks();
  const left = tasks.filter((task) => !task.cancelling);
  return (
    <Dialog
      open
      width={640}
      onOpenChange={(open) => !open && onClose()}
      title={t("tasks.title")}
      extraButtons={
        <>
          <button
            type="button"
            className="button"
            disabled={left.length === 0}
            onClick={() => left.forEach((task) => cancel(task.info.id))}
          >
            {t("tasks.stopAll")}
          </button>
          {onActivity && (
            <button type="button" className="button" onClick={onActivity}>
              {t("tasks.history")}
            </button>
          )}
        </>
      }
      buttons={
        <button type="button" className="button button-primary" onClick={onClose}>
          {t("about.close")}
        </button>
      }
    >
      {tasks.length === 0 ? (
        <p className="muted">{t("tasks.none")}</p>
      ) : (
        <>
          <div className="activity-task activity-overall">
            <strong className="activity-task-text">
              {t("tasks.count", { count: tasks.length })}
            </strong>
            {overall !== null && (
              <span className="activity-percent">{Math.round(overall * 100)} %</span>
            )}
            <TaskMeter label={t("tasks.overall")} part={overall} />
          </div>
          <div className="activity-running">
            <RunningTasks />
          </div>
        </>
      )}
    </Dialog>
  );
}

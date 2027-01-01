import { type ReactNode, useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { api, ApiError, type TaskInfo } from "../api/client";
import { useNotifier } from "./notifier";
import { type TaskTracker, type TrackedTask, TaskTrackerContext } from "./taskContext";

const POLL_MS = 1000;

const COPY = /^(pve|peer)_(upload|download|transfer)$|^guest_files$/;

/** Background tasks the status bar follows after their dialog is closed. */
export function TaskTrackerProvider({ children }: { children: ReactNode }) {
  const { t } = useTranslation();
  const { notify, notifyError } = useNotifier();
  const [tasks, setTasks] = useState<TrackedTask[]>([]);
  // Those over since the last time nothing ran: the whole does not go backwards.
  const [over, setOver] = useState(0);
  const endings = useRef(new Map<string, (info: TaskInfo) => void>());

  const finish = useCallback(
    (task: TrackedTask, info: TaskInfo) => {
      setTasks((list) => list.filter((x) => x.info.id !== info.id));
      setOver((n) => n + 1);
      if (info.state === "done")
        notify(typeof task.doneTitle === "string" ? task.doneTitle : task.doneTitle(info.result));
      else if (info.state === "cancelled") notify(t("tasks.cancelled", { label: task.label }));
      else {
        notifyError(
          task.label,
          new ApiError(0, info.error_code ?? "task.failed", info.error_detail ?? ""),
        );
        // What was copied is kept when the other end is lost: say where to go on.
        if (COPY.test(info.kind))
          api.cutCopies().then(
            (cut) =>
              cut.some((copy) => copy.target === info.target) &&
              notify(t("cutCopies.title"), t("cutCopies.goOn", { name: info.target })),
            () => undefined,
          );
      }
      endings.current.get(info.id)?.(info);
      endings.current.delete(info.id);
    },
    [notify, notifyError, t],
  );

  const track = useCallback<TaskTracker["track"]>(
    (info, label, doneTitle, onEnd) => {
      const task = { info, label, doneTitle, cancelling: false };
      if (onEnd) endings.current.set(info.id, onEnd);
      if (info.state !== "running") finish(task, info);
      else setTasks((list) => (list.some((x) => x.info.id === info.id) ? list : [...list, task]));
    },
    [finish],
  );

  const cancel = useCallback((id: string) => {
    setTasks((list) => list.map((x) => (x.info.id === id ? { ...x, cancelling: true } : x)));
    api.cancelTask(id).catch(() => undefined);
  }, []);

  if (tasks.length === 0 && over > 0) setOver(0);
  const known = over > 0 || tasks.some(({ info }) => info.progress > 0);
  const overall =
    tasks.length > 0 && known
      ? tasks.reduce((sum, { info }) => sum + info.progress, over) / (tasks.length + over)
      : null;

  useEffect(() => {
    if (tasks.length === 0) return;
    const timer = setTimeout(() => {
      for (const task of tasks) {
        api
          .task(task.info.id)
          .then((info) => {
            if (info.state === "running")
              setTasks((list) => list.map((x) => (x.info.id === info.id ? { ...x, info } : x)));
            else finish(task, info);
          })
          .catch((err: unknown) => {
            setTasks((list) => list.filter((x) => x.info.id !== task.info.id));
            setOver((n) => n + 1);
            notifyError(task.label, err);
          });
      }
    }, POLL_MS);
    return () => clearTimeout(timer);
  }, [tasks, finish, notifyError]);

  return (
    <TaskTrackerContext.Provider value={{ tasks, overall, track, cancel }}>
      {children}
    </TaskTrackerContext.Provider>
  );
}

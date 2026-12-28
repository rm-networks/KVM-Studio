import { createContext, useContext } from "react";

import type { TaskInfo } from "../api/client";

export interface TrackedTask {
  info: TaskInfo;
  /** Shown in the status bar while it runs: "Snapshot of FW-OPN". */
  label: string;
  /** Notified when it ends well; may depend on how it went. */
  doneTitle: string | ((result: TaskInfo["result"]) => string);
  cancelling: boolean;
}

export interface TaskTracker {
  tasks: TrackedTask[];
  /** Of all of them together, with those already over; null when none says where it is. */
  overall: number | null;
  track: (
    info: TaskInfo,
    label: string,
    doneTitle: TrackedTask["doneTitle"],
    onEnd?: (info: TaskInfo) => void,
  ) => void;
  cancel: (id: string) => void;
}

export const TaskTrackerContext = createContext<TaskTracker>({
  tasks: [],
  overall: null,
  track: () => {},
  cancel: () => {},
});

export function useTasks(): TaskTracker {
  return useContext(TaskTrackerContext);
}

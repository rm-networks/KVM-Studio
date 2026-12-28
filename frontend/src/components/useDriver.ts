import { useCallback } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../api/client";
import { type DriverId, DRIVERS } from "../platform/drivers";
import { useNotifier } from "./notifier";
import { useTasks } from "./taskContext";

/** Downloads a driver and opens its own installer; onDone once it is there. */
export function useDriver(): (driver: DriverId, onDone?: () => void, onEnd?: () => void) => void {
  const { t } = useTranslation();
  const { track } = useTasks();
  const { notifyError } = useNotifier();
  return useCallback(
    (driver, onDone, onEnd) => {
      const name = DRIVERS[driver];
      api.installDriver(driver).then(
        (task) =>
          track(
            task,
            t("drivers.installing", { name }),
            t("drivers.installed", { name }),
            (info) => {
              onEnd?.();
              if (info.state === "done") onDone?.();
            },
          ),
        (err: unknown) => {
          onEnd?.();
          notifyError(t("drivers.failed", { name }), err);
        },
      );
    },
    [notifyError, t, track],
  );
}

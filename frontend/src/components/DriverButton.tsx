import { useState } from "react";
import { useTranslation } from "react-i18next";

import { type DriverId, DRIVERS } from "../platform/drivers";
import { useDriver } from "./useDriver";

/** Installs a driver this computer lacks; onDone once it is there. */
export function DriverButton({ driver, onDone }: { driver: DriverId; onDone: () => void }) {
  const { t } = useTranslation();
  const installDriver = useDriver();
  const [busy, setBusy] = useState(false);
  return (
    <button
      type="button"
      className="button"
      disabled={busy}
      onClick={() => {
        setBusy(true);
        installDriver(driver, onDone, () => setBusy(false));
      }}
    >
      {t("drivers.install", { name: DRIVERS[driver] })}
    </button>
  );
}

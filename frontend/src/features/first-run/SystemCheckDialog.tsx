import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { type ApiError, api, type SetupStatus } from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { ErrorMessage } from "../../components/ErrorMessage";
import { asError } from "../pve/useNode";
import { HostChecks } from "./HostChecks";

interface Props {
  /** Libvirt answers again: what is shown behind can be read. */
  onRepaired: () => void;
  onClose: () => void;
}

/** Help > Check This Computer: what is missing, and the repair of the access to libvirt. */
export function SystemCheckDialog({ onRepaired, onClose }: Props) {
  const { t } = useTranslation();
  const [status, setStatus] = useState<SetupStatus | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);

  const check = useCallback(
    () =>
      api.setup().then(
        (found) => {
          setStatus(found);
          return found;
        },
        (err: unknown) => {
          setError(asError(err));
          return null;
        },
      ),
    [],
  );
  useEffect(() => void check(), [check]);

  const repair = async () => {
    setBusy(true);
    setError(null);
    try {
      await api.joinLibvirtGroup();
      const found = await check();
      if (found && !broken(found)) onRepaired();
    } catch (err) {
      setError(asError(err));
    } finally {
      setBusy(false);
    }
  };

  const group = status?.libvirt_group;
  const repairable = status !== null && group !== "not_needed" && broken(status);
  return (
    <Dialog
      open
      width={520}
      onOpenChange={(open) => !open && onClose()}
      title={t("systemCheck.title")}
      buttons={
        <>
          {repairable && (
            <button
              type="button"
              className="button button-primary"
              disabled={busy}
              onClick={() => void repair()}
            >
              {t(busy ? "systemCheck.repairing" : "systemCheck.repair")}
            </button>
          )}
          <button
            type="button"
            className={repairable ? "button" : "button button-primary"}
            onClick={onClose}
          >
            {t("firstRun.close")}
          </button>
        </>
      }
    >
      {error && <ErrorMessage error={error} />}
      {!status && !error && <p>{t("systemCheck.checking")}</p>}
      {status && <HostChecks checks={status.checks} onChange={() => void check()} />}
      {status && group && group !== "not_needed" && (
        <p className={group === "member" ? "note" : "note note-warn"}>
          {t(`firstRun.group.state.${group}`, { user: status.user })}
        </p>
      )}
      {repairable && <p className="muted">{t("systemCheck.repairHint")}</p>}
    </Dialog>
  );
}

const broken = (status: SetupStatus) =>
  status.libvirt_group === "not_member" ||
  status.checks.some((c) => c.id === "libvirt" && c.level === "fail");

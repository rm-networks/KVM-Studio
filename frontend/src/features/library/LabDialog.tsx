import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { api, ApiError, type LabVm } from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { ErrorMessage } from "../../components/ErrorMessage";

const asError = (err: unknown) =>
  err instanceof ApiError ? err : new ApiError(0, "http.error", String(err));
const RANKS = [1, 2, 3, 4, 5, 6, 7, 8, 9];
const PAUSES = [0, 15, 30, 60, 120, 300];

/** In what order the VMs of a folder start together. */
export function LabDialog({
  folder,
  title,
  onClose,
}: {
  folder: string;
  title: string;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const [vms, setVms] = useState<LabVm[] | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let gone = false;
    api.lab(folder).then(
      (found) => !gone && setVms(found),
      (err: unknown) => !gone && setError(asError(err)),
    );
    return () => {
      gone = true;
    };
  }, [folder]);

  const set = (uuid: string, patch: Partial<LabVm>) =>
    setVms((all) => (all ?? []).map((vm) => (vm.uuid === uuid ? { ...vm, ...patch } : vm)));
  const save = () => {
    if (!vms) return;
    setBusy(true);
    api
      .setLabPlaces(vms.map(({ uuid, rank, pause }) => ({ uuid, rank, pause })))
      .then(onClose, (err: unknown) => {
        setBusy(false);
        setError(asError(err));
      });
  };

  return (
    <Dialog
      open
      width={600}
      onOpenChange={(open) => !open && onClose()}
      title={title}
      buttons={
        <>
          <button
            type="button"
            className="button button-primary"
            disabled={busy || !vms?.length}
            onClick={save}
          >
            {t("common.ok")}
          </button>
          <button type="button" className="button" onClick={onClose}>
            {t("common.cancel")}
          </button>
        </>
      }
    >
      <p className="muted">{t("lab.hint")}</p>
      {error && <ErrorMessage error={error} />}
      {vms?.length === 0 && <p>{t("lab.none")}</p>}
      {vms && vms.length > 0 && (
        <table className="table table-controls">
          <thead>
            <tr>
              <th>{t("networks.reservations.vm")}</th>
              <th>{t("lab.rank")}</th>
              <th>{t("lab.pause")}</th>
            </tr>
          </thead>
          <tbody>
            {vms.map((vm) => (
              <tr key={vm.uuid}>
                <td>
                  {vm.name}
                  {vm.folder !== folder && <span className="muted"> ({vm.folder})</span>}
                </td>
                <td>
                  <select
                    aria-label={`${t("lab.rank")}, ${vm.name}`}
                    value={vm.rank ?? ""}
                    onChange={(e) => set(vm.uuid, { rank: Number(e.target.value) || null })}
                  >
                    <option value="">{t("lab.last")}</option>
                    {[...new Set([...RANKS, ...(vm.rank ? [vm.rank] : [])])].map((n) => (
                      <option key={n}>{n}</option>
                    ))}
                  </select>
                </td>
                <td>
                  <select
                    aria-label={`${t("lab.pause")}, ${vm.name}`}
                    value={vm.pause}
                    disabled={vm.rank === null}
                    onChange={(e) => set(vm.uuid, { pause: Number(e.target.value) })}
                  >
                    {[...new Set([...PAUSES, vm.pause])].map((n) => (
                      <option key={n} value={n}>
                        {t("lab.seconds", { count: n })}
                      </option>
                    ))}
                  </select>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Dialog>
  );
}

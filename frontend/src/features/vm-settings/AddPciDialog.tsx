import { TriangleAlert } from "lucide-react";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { api, ApiError, type PciGroup } from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { ErrorMessage } from "../../components/ErrorMessage";

interface Props {
  uuid: string;
  onAdded: () => void;
  onCancel: () => void;
}

/** Gives a group of PCI devices of this computer to a VM. */
export function AddPciDialog({ uuid, onAdded, onCancel }: Props) {
  const { t } = useTranslation();
  const [groups, setGroups] = useState<PciGroup[] | null>(null);
  const [chosen, setChosen] = useState<number | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const failed = (err: unknown) =>
    setError(err instanceof ApiError ? err : new ApiError(0, "http.error", String(err)));

  useEffect(() => {
    api.pciGroups().then(setGroups, failed);
  }, []);

  const submit = () => {
    if (chosen === null) return;
    setBusy(true);
    api.addPci(uuid, chosen).then(onAdded, (err: unknown) => {
      setBusy(false);
      failed(err);
    });
  };
  const uses = (group: PciGroup) =>
    group.in_use
      .map((use) =>
        use === "screen" || use === "system" || use === "input" ? t(`pci.use.${use}`) : use,
      )
      .join(", ");

  return (
    <Dialog
      open
      width={600}
      onOpenChange={(open) => !open && onCancel()}
      title={t("pci.add")}
      buttons={
        <>
          <button
            type="button"
            className="button button-primary"
            disabled={chosen === null || busy}
            onClick={submit}
          >
            {t("settings.addDiskOk")}
          </button>
          <button type="button" className="button" onClick={onCancel}>
            {t("common.cancel")}
          </button>
        </>
      }
    >
      {error && <ErrorMessage error={error} />}
      <p>{t("pci.intro")}</p>
      {groups?.length === 0 ? (
        <p className="note note-warn">
          <TriangleAlert aria-hidden />
          <span>{t("pci.noIommu")}</span>
        </p>
      ) : (
        <ul className="list pci-groups" aria-label={t("pci.add")}>
          {groups?.map((group) => (
            <li key={group.id}>
              <label className="check">
                <input
                  type="radio"
                  name="pci-group"
                  checked={chosen === group.id}
                  disabled={group.in_use.length > 0}
                  onChange={() => setChosen(group.id)}
                />
                <span>
                  {group.devices.map((device) => (
                    <span key={device.address} className="pci-device">
                      {device.name} <span className="muted mono">{device.address}</span>
                    </span>
                  ))}
                  {group.in_use.length > 0 && (
                    <span className="muted">{t("pci.inUse", { by: uses(group) })}</span>
                  )}
                  {group.vms.length > 0 && (
                    <span className="muted">{t("pci.inVms", { names: group.vms.join(", ") })}</span>
                  )}
                </span>
              </label>
            </li>
          ))}
        </ul>
      )}
      <p className="muted">{t("pci.hint")}</p>
    </Dialog>
  );
}

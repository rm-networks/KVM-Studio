import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { ApiError, api, type PveVmDetails } from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { ErrorMessage } from "../../components/ErrorMessage";
import { MemoryField } from "../../components/MemoryField";
import { openLink } from "../../platform/links";
import { type RemoteVm, webAddress } from "./pveContext";
import { isRemoteName } from "./useNode";

interface Props {
  remote: RemoteVm;
  onSaved: () => void;
  onClose: () => void;
}

const asError = (err: unknown) =>
  err instanceof ApiError ? err : new ApiError(0, "http.error", String(err));

/** Name, memory and processors of a remote VM; the rest is in the web interface. */
export function SettingsDialog({ remote, onSaved, onClose }: Props) {
  const { t } = useTranslation();
  const { server, vm } = remote;
  const [details, setDetails] = useState<PveVmDetails | null>(null);
  const [name, setName] = useState(vm.name);
  const [memory, setMemory] = useState(vm.memory_mib);
  const [cores, setCores] = useState(vm.vcpus);
  const [hostMib, setHostMib] = useState<number>();
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let gone = false;
    api.pveVm(server.id, vm.vmid).then(
      (d) => {
        if (gone) return;
        setDetails(d);
        setCores(d.cores);
      },
      (err: unknown) => !gone && setError(asError(err)),
    );
    api
      .pveNode(server.id, vm.node)
      .then((n) => !gone && setHostMib(n.memory_mib))
      .catch(() => undefined);
    return () => {
      gone = true;
    };
  }, [server.id, vm.vmid, vm.node]);

  const submit = () => {
    if (!details) return;
    setBusy(true);
    api
      .pveChange(server.id, vm.vmid, { name, memory_mib: memory, cores, digest: details.digest })
      .then(onSaved, (err: unknown) => {
        setBusy(false);
        setError(asError(err));
      });
  };

  return (
    <Dialog
      open
      width={560}
      onOpenChange={(open) => !open && onClose()}
      title={t("pve.settingsTitle", { name: vm.name })}
      extraButtons={
        <button
          type="button"
          className="button"
          onClick={() => openLink(webAddress(server, vm.vmid))}
        >
          {t("pve.openWeb")}
        </button>
      }
      buttons={
        <>
          <button
            type="button"
            className="button button-primary"
            disabled={!details || !isRemoteName(name) || cores < 1 || memory < 16 || busy}
            onClick={submit}
          >
            {t("common.ok")}
          </button>
          <button type="button" className="button" onClick={onClose}>
            {t("common.cancel")}
          </button>
        </>
      }
    >
      {error && <ErrorMessage error={error} />}
      <div className="form">
        <label htmlFor="pve-set-name">{t("pve.name")}</label>
        <input
          id="pve-set-name"
          type="text"
          value={name}
          maxLength={255}
          onChange={(e) => setName(e.target.value)}
        />
        <span>{t("summary.memory")}</span>
        <MemoryField
          value={memory}
          onChange={setMemory}
          hostMib={hostMib}
          label={t("summary.memory")}
        />
        <label htmlFor="pve-set-cores">
          {t(details && details.sockets > 1 ? "pve.coresPerSocket" : "summary.processors", {
            count: details?.sockets ?? 1,
          })}
        </label>
        <input
          id="pve-set-cores"
          type="number"
          min={1}
          value={cores || ""}
          onChange={(e) => setCores(Number(e.target.value))}
        />
      </div>
      {vm.state !== "shutoff" && <p className="muted">{t("pve.nextStart")}</p>}
      {details && (
        <table className="facts">
          <tbody>
            {details.disks.map((d) => (
              <tr key={d.key}>
                <td>{t("pve.disk", { key: d.key })}</td>
                <td>
                  {d.volume}
                  {d.size && `, ${d.size}`}
                </td>
              </tr>
            ))}
            {details.bridges.map((b, i) => (
              <tr key={i}>
                <td>{t("pve.networkCard", { index: i })}</td>
                <td>{b || t("pve.noNetwork")}</td>
              </tr>
            ))}
            <tr>
              <td>{t("pve.firmware")}</td>
              <td>
                {details.uefi ? "UEFI" : "BIOS"}
                {details.tpm && ", TPM"}
              </td>
            </tr>
          </tbody>
        </table>
      )}
    </Dialog>
  );
}

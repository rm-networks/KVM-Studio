import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { type ApiError, api, type PveServer, type PveVolume } from "../../api/client";
import { ErrorMessage } from "../../components/ErrorMessage";
import { Meter } from "../../components/Meter";
import { formatSize, formatUse } from "../../i18n/units";
import { Database } from "../../icons";
import { usePve } from "./pveContext";
import { asError } from "./useNode";
import { useUsage } from "./useUsage";

/** Storages where a disk takes only what is written in it. */
const THIN = ["lvmthin", "zfspool", "rbd"];

/** What is on a storage of the server, the largest first: whose disk it is, and its size. */
export function StoragePanel({
  server,
  node,
  active,
  chosen,
  onChoose,
}: {
  server: PveServer;
  node: string;
  active: boolean;
  chosen: string;
  onChoose: (storage: string) => void;
}) {
  const { t } = useTranslation();
  const names = new Map(
    usePve()
      ?.vms.get(server.id)
      ?.map((vm) => [vm.vmid, vm.name]),
  );
  const read = useCallback(() => api.pveUsage(server.id, node), [server.id, node]);
  const { usage, error } = useUsage(read, active);
  const [found, setFound] = useState<{ storage: string; volumes: PveVolume[] } | null>(null);
  const [failed, setFailed] = useState<ApiError | null>(null);
  const storage = usage?.storages.find((s) => s.name === chosen) ?? usage?.storages[0];
  const name = storage?.name;

  useEffect(() => {
    if (!name) return;
    let gone = false;
    api.pveVolumes(server.id, node, name).then(
      (volumes) => {
        if (gone) return;
        setFound({ storage: name, volumes });
        setFailed(null);
      },
      (err: unknown) => !gone && setFailed(asError(err)),
    );
    return () => {
      gone = true;
    };
  }, [server.id, node, name]);

  if (!usage) return error ? <ErrorMessage error={error} /> : <p>{t("library.loading")}</p>;
  if (!storage) return <p className="muted">{t("pve.noVolumes")}</p>;
  const volumes = found && found.storage === name ? found.volumes : null;
  const used = volumes?.some((v) => v.used !== null);
  return (
    <>
      {(failed ?? error) && <ErrorMessage error={(failed ?? error) as ApiError} />}
      <select
        aria-label={t("pve.storage")}
        value={storage.name}
        onChange={(e) => onChoose(e.target.value)}
      >
        {usage.storages.map((s) => (
          <option key={s.name}>{s.name}</option>
        ))}
      </select>
      <section className="usage server-storage" aria-label={storage.name}>
        <Meter
          icon={Database}
          label={storage.name}
          percent={storage.total ? (100 * storage.used) / storage.total : 0}
          detail={formatUse(storage.used, storage.total)}
        />
      </section>
      {THIN.includes(storage.type) && <p className="muted">{t("pve.thinHint")}</p>}
      <table className="table">
        <thead>
          <tr>
            <th>{t("pve.vm")}</th>
            <th>{t("pve.fileKind")}</th>
            <th>{t("pve.volume")}</th>
            <th>{t("pve.format")}</th>
            <th>{t("pve.allocated")}</th>
            {used && <th>{t("pve.inUse")}</th>}
          </tr>
        </thead>
        <tbody>
          {volumes?.map((v) => (
            <tr key={v.volume}>
              <td>
                {v.vmid !== null &&
                  (names.has(v.vmid) ? `${names.get(v.vmid)} (${v.vmid})` : `${v.vmid}`)}
              </td>
              <td>{t(`pve.content.${v.content}`, { defaultValue: v.content })}</td>
              <td title={v.volume}>{v.name}</td>
              <td>{v.format}</td>
              <td>{formatSize(v.size)}</td>
              {used && <td>{v.used !== null && formatSize(v.used)}</td>}
            </tr>
          ))}
          {volumes?.length === 0 && (
            <tr>
              <td colSpan={5} className="muted">
                {t("pve.noVolumes")}
              </td>
            </tr>
          )}
        </tbody>
      </table>
    </>
  );
}

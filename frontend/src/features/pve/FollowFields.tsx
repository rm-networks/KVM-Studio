import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../../api/client";
import { shownName } from "../snapshots/names";
import type { CopySource } from "./pveContext";

interface Props {
  sources: CopySource[];
  running: boolean;
  /** Null where none can arrive. */
  snapshots: boolean | null;
  onSnapshots: (taken: boolean) => void;
}

/** The snapshots of these VMs taken while they ran: their memory does not travel. */
const withMemory = async (sources: CopySource[]) => {
  const found = await Promise.all(
    sources.map(async (source) =>
      "remote" in source
        ? (await api.pveSnapshots(source.remote.server.id, source.remote.vm.vmid))
            .filter((s) => s.memory || s.memory_left)
            .map((s) => s.name)
        : (await api.snapshots(source.local.uuid))
            .filter((s) => s.state !== "shutoff" || s.memory_left)
            .map(shownName),
    ),
  );
  return found.flat();
};

/** What goes with a VM that moves, and what happens to one that runs. */
export function FollowFields({ sources, running, snapshots, onSnapshots }: Props) {
  const { t } = useTranslation();
  const [cold, setCold] = useState<string[]>([]);
  const none = snapshots === null;
  // The same VMs, whatever list they come in.
  const [asked] = useState(sources);

  useEffect(() => {
    let gone = false;
    if (!none)
      withMemory(asked)
        .then((names) => !gone && setCold(names))
        .catch(() => undefined);
    return () => {
      gone = true;
    };
  }, [asked, none]);

  return (
    <>
      {none ? (
        <p className="muted">{t("esxi.noSnapshots")}</p>
      ) : (
        <label className="check">
          <input
            type="checkbox"
            checked={snapshots}
            onChange={(e) => onSnapshots(e.target.checked)}
          />
          {t("pve.followSnapshots")}
        </label>
      )}
      {snapshots && cold.length > 0 && (
        <div className="note note-warn">
          <span>{t("pve.followCold", { names: cold.join(", ") })}</span>
        </div>
      )}
      {running && <p className="muted">{t("pve.followLive")}</p>}
    </>
  );
}

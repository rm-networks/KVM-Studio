import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { api, type PveVm } from "../../api/client";
import { formatMemory } from "../../i18n/units";

export interface ShownDisk {
  name: string;
  /** What the VM sees of it, not what it takes; null when nobody says. */
  bytes: number | null;
}

const UNITS: Record<string, number> = { K: 1024, M: 1024 ** 2, G: 1024 ** 3, T: 1024 ** 4 };

/** The size of a disk as the servers write it: "32G", "528K". */
export function sizeOf(text: string): number | null {
  const found = /^(\d+(?:\.\d+)?)([KMGT])$/.exec(text);
  return found?.[1] && found[2] ? Number(found[1]) * (UNITS[found[2]] ?? 0) : null;
}

interface Shown {
  disks: ShownDisk[];
  /** Threads of each core. */
  threads?: number;
}

const NOTHING: Shown = { disks: [] };

function useShown(key: string, read: (() => Promise<Shown>) | null): Shown {
  const [found, setFound] = useState<{ key: string; shown: Shown }>({ key: "", shown: NOTHING });
  useEffect(() => {
    if (!read) return;
    let gone = false;
    read().then(
      (shown) => !gone && setFound({ key, shown }),
      () => undefined,
    );
    return () => {
      gone = true;
    };
    // The key says all that read depends on.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, read === null]);
  return found.key === key ? found.shown : NOTHING;
}

/** The disks and the threads of a VM of this computer; nothing while uuid is undefined. */
export function useLocalHardware(uuid: string | undefined): Shown {
  return useShown(
    uuid ?? "",
    uuid
      ? async () => {
          const { disks, threads } = await api.hardware(uuid);
          const sizes = disks.map(async ({ target }) => ({
            name: target,
            bytes: await api.diskSize(uuid, target).then(
              (size) => size.capacity,
              () => null,
            ),
          }));
          return { disks: await Promise.all(sizes), threads };
        }
      : null,
  );
}

/** The disks of a VM of a server; those of a container are not read. */
export function useRemoteDisks(server: string, vm: PveVm | undefined): ShownDisk[] {
  const vmid = vm && !vm.container ? vm.vmid : null;
  return useShown(
    `${server}:${vmid}`,
    vmid === null
      ? null
      : async () => {
          const { drives } = await api.pveHardware(server, vmid);
          const disks = drives
            .filter((drive) => drive.kind === "disk")
            .map((drive) => ({ name: drive.key, bytes: sizeOf(drive.size) }));
          return { disks };
        },
  ).disks;
}

/** "2 vCPU, 4 GiB of memory" on its own line, for the tooltip of a VM; "" when not known. */
export function useResourcesLine(): (vm: { vcpus: number; memory_mib: number }) => string {
  const { t } = useTranslation();
  return ({ vcpus, memory_mib }) =>
    vcpus > 0 && memory_mib > 0
      ? `\n${t("summary.resources", { vcpus, memory: formatMemory(memory_mib) })}`
      : "";
}

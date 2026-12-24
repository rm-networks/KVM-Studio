import { Cpu, HardDrive, type LucideIcon, MemoryStick } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { formatMemory, formatSize } from "../../i18n/units";
import type { ShownDisk } from "./vmResources";

export function DeviceRow({
  icon: Icon,
  label,
  children,
}: {
  icon: LucideIcon;
  label: string;
  children: ReactNode;
}) {
  return (
    <tr>
      <td>
        <span className="vm-summary-device">
          <Icon aria-hidden />
          {label}
        </span>
      </td>
      <td>{children}</td>
    </tr>
  );
}

/** What a VM is given, told the same way for this computer and for every server. */
export function Resources({
  vm,
  disks,
}: {
  vm: { vcpus: number; memory_mib: number };
  disks: ShownDisk[];
}) {
  const { t } = useTranslation();
  return (
    <>
      {vm.memory_mib > 0 && (
        <DeviceRow icon={MemoryStick} label={t("summary.memory")}>
          {formatMemory(vm.memory_mib)}
        </DeviceRow>
      )}
      {vm.vcpus > 0 && (
        <DeviceRow icon={Cpu} label={t("summary.processors")}>
          {vm.vcpus}
        </DeviceRow>
      )}
      {disks.map((disk) => (
        <DeviceRow key={disk.name} icon={HardDrive} label={t("summary.disk", { name: disk.name })}>
          {disk.bytes === null ? t("summary.sizeUnknown") : formatSize(disk.bytes)}
        </DeviceRow>
      ))}
    </>
  );
}

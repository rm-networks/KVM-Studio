import { Cpu, HardDrive, type LucideIcon, MemoryStick } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { type ShownDisk, useMemoryText } from "./vmResources";

const GIB = 1024 ** 3;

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
  const { t, i18n } = useTranslation();
  const memory = useMemoryText();
  const size = (bytes: number) =>
    t("units.gib", {
      value: (bytes / GIB).toLocaleString(i18n.language, { maximumFractionDigits: 1 }),
    });
  return (
    <>
      {vm.memory_mib > 0 && (
        <DeviceRow icon={MemoryStick} label={t("summary.memory")}>
          {memory(vm.memory_mib)}
        </DeviceRow>
      )}
      {vm.vcpus > 0 && (
        <DeviceRow icon={Cpu} label={t("summary.processors")}>
          {vm.vcpus}
        </DeviceRow>
      )}
      {disks.map((disk) => (
        <DeviceRow key={disk.name} icon={HardDrive} label={t("summary.disk", { name: disk.name })}>
          {disk.bytes === null ? t("summary.sizeUnknown") : size(disk.bytes)}
        </DeviceRow>
      ))}
    </>
  );
}

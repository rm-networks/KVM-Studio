import { useTranslation } from "react-i18next";

import { api, type VmSummary } from "../../api/client";
import { ConfirmDialog } from "../../components/ConfirmDialog";

/** A VM into a template, or a template back into a VM. */
export function ConvertDialog({ vm, onClose }: { vm: VmSummary; onClose: () => void }) {
  const { t } = useTranslation();
  const way = vm.template ? "toVm" : "toTemplate";
  return (
    <ConfirmDialog
      title={t(`template.${way}.title`)}
      confirmLabel={t("template.confirm")}
      onConfirm={() => api.setTemplate(vm.uuid, !vm.template)}
      onClose={onClose}
    >
      <p>{t(`template.${way}.text`, { name: vm.name })}</p>
    </ConfirmDialog>
  );
}

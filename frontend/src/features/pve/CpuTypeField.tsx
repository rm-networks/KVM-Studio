import { useTranslation } from "react-i18next";

import { CPU_MODELS } from "./useNode";

interface Props {
  id: string;
  value: string;
  /** Those the server knows. */
  models: string[];
  onChange: (model: string) => void;
}

/** The CPU a VM sees: the models worth a look first, then all those of the server. */
export function CpuTypeField({ id, value, models, onChange }: Props) {
  const { t } = useTranslation();
  const usual = new Set<string>([...CPU_MODELS, value].filter(Boolean));
  const others = [...new Set(models)].filter((m) => !usual.has(m));
  const options = (names: Iterable<string>) =>
    [...names].map((m) => (
      <option key={m} value={m}>
        {m}
      </option>
    ));
  return (
    <select id={id} value={value} onChange={(e) => onChange(e.target.value)}>
      {options(usual)}
      {others.length > 0 && <optgroup label={t("pve.otherCpus")}>{options(others)}</optgroup>}
    </select>
  );
}

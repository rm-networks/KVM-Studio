import { useTranslation } from "react-i18next";

import "./CpuField.css";
import type { CpuShape } from "./cpuShape";

/** Cores, and the threads of each. */
export function CpuField({
  value,
  onChange,
  hostThreads,
}: {
  value: CpuShape;
  onChange: (value: CpuShape) => void;
  hostThreads?: number;
}) {
  const { t } = useTranslation();
  const { vcpus, threads } = value;
  const choices = [...new Set([1, 2, threads])].sort((a, b) => a - b);
  return (
    <div className="cpu-field">
      <label>
        {t("cpu.cores")}
        <input
          type="number"
          min={1}
          max={hostThreads ? Math.max(1, Math.floor(hostThreads / threads)) : undefined}
          value={Math.floor(vcpus / threads) || ""}
          onChange={(e) => onChange({ vcpus: Number(e.target.value) * threads, threads })}
        />
      </label>
      <label>
        {t("cpu.threadsPerCore")}
        <select
          value={threads}
          onChange={(e) => {
            const chosen = Number(e.target.value);
            onChange({ vcpus: Math.floor(vcpus / threads) * chosen, threads: chosen });
          }}
        >
          {choices.map((n) => (
            <option key={n} value={n}>
              {n}
            </option>
          ))}
        </select>
      </label>
      {threads > 1 && <span className="muted">{t("cpu.total", { count: vcpus })}</span>}
    </div>
  );
}

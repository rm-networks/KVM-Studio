import "./TaskMeter.css";

/** How far something is, 0 to 1; a bar that moves when nothing says it. */
export function TaskMeter({ label, part }: { label: string; part: number | null }) {
  const percent = part === null ? undefined : Math.round(part * 100);
  return (
    <span
      className={part === null ? "task-meter task-meter-busy" : "task-meter"}
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={percent}
    >
      <span style={part === null ? undefined : { width: `${part * 100}%` }} />
    </span>
  );
}

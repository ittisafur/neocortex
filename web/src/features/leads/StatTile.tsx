export function StatTile({
  label,
  value,
  accent,
}: {
  label: string;
  value: number | string;
  accent?: boolean;
}) {
  return (
    <div className="border border-line bg-panel px-4 py-3">
      <p className="text-[0.65rem] font-semibold uppercase tracking-[0.12em] text-ink/45">
        {label}
      </p>
      <p
        className={`mt-1 font-display text-2xl font-bold tabular-nums ${
          accent ? "text-signal" : "text-ink"
        }`}
      >
        {value}
      </p>
    </div>
  );
}

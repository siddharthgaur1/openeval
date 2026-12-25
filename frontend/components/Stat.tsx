export function Stat({ label, value }: { label: string; value: string | number }) {
  return (
    <div className="rounded-xl border border-line bg-raised p-5">
      <div className="text-sm text-muted">{label}</div>
      <div className="mt-2 font-display text-2xl font-medium tabular-nums">{value}</div>
    </div>
  );
}

import type { LucideIcon } from "lucide-react";

interface PhaseEmptyStateProps {
  title: string;
  phase: string;
  description: string;
  icon: LucideIcon;
}

export function PhaseEmptyState({
  title,
  phase,
  description,
  icon: Icon,
}: PhaseEmptyStateProps) {
  return (
    <div className="rounded-xl border border-dashed border-slate-300 bg-white p-10 text-center">
      <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-brand-50 text-brand-600">
        <Icon className="h-6 w-6" />
      </div>
      <span className="mt-4 inline-block rounded-full bg-slate-100 px-3 py-1 text-xs font-medium text-slate-700">
        {phase}
      </span>
      <h2 className="mt-3 text-lg font-semibold text-slate-900">{title}</h2>
      <p className="mx-auto mt-2 max-w-lg text-sm text-slate-600">{description}</p>
    </div>
  );
}

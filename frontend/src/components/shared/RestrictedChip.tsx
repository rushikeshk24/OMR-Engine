import { Lock } from 'lucide-react';
import { cn } from '@/lib/utils';

interface RestrictedChipProps {
  label?: string;
  className?: string;
}

export function RestrictedChip({ label = 'Restricted source', className }: RestrictedChipProps) {
  return (
    <span
      role="status"
      aria-label={`${label}: content hidden by workspace access controls`}
      title="Restricted by source access permissions"
      className={cn(
        'inline-flex items-center gap-1.5 rounded-sm border border-border bg-muted px-2 py-0.5 font-mono text-xs font-medium text-muted-foreground select-none dark:border-slate-700',
        className,
      )}
    >
      <Lock className="h-3 w-3 shrink-0" aria-hidden="true" />
      <span>{label}</span>
    </span>
  );
}

import { cn } from '@/lib/utils';
import type { OrgRole } from '@/types/orgmind';

interface RoleBadgeProps {
  role: OrgRole;
  className?: string;
}

export function RoleBadge({ role, className }: RoleBadgeProps) {
  const isAdmin = role === 'ADMIN';
  return (
    <span
      aria-label={`Organization role: ${isAdmin ? 'Admin' : 'Employee'}`}
      className={cn(
        'inline-flex items-center rounded-sm border px-2 py-0.5 font-mono text-[11px] font-semibold uppercase tracking-wide',
        isAdmin
          ? 'border-accent-coral/60 bg-accent-coral-tint/60 text-on-accent-coral dark:bg-accent-coral/15 dark:text-[#FF8DA1]'
          : 'border-deep-teal/60 bg-deep-teal/10 text-deep-teal dark:border-[#419DA8]/60 dark:bg-[#419DA8]/15 dark:text-[#419DA8]',
        className,
      )}
    >
      {isAdmin ? 'Admin' : 'Employee'}
    </span>
  );
}

import { AlertOctagon, AlertTriangle, ShieldCheck } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import type { RiskLevel } from '@/types/orgmind';

interface ImpactBadgeProps {
  risk: RiskLevel;
  score?: number;
  className?: string;
}

export function ImpactBadge({ risk, score, className }: ImpactBadgeProps) {
  const label = score !== undefined ? `${risk} risk · ${score}` : `${risk} risk`;
  if (risk === 'High') {
    return (
      <Badge variant="conflict" className={className}>
        <AlertOctagon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
        <span>{label}</span>
      </Badge>
    );
  }
  if (risk === 'Medium') {
    return (
      <Badge variant="needsReview" className={className}>
        <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
        <span>{label}</span>
      </Badge>
    );
  }
  return (
    <Badge variant="verified" className={className}>
      <ShieldCheck className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      <span>{label}</span>
    </Badge>
  );
}

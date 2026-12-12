import { AlertTriangle, CheckCircle2, Clock, History } from 'lucide-react';
import { Link } from 'react-router-dom';
import { Badge } from '@/components/ui/badge';
import { Card } from '@/components/ui/card';
import { normalizeConfidence } from '@/components/shared/ConfidenceBadge';
import { RestrictedChip } from '@/components/shared/RestrictedChip';
import { SourceChip } from '@/components/shared/SourceChip';
import { cn } from '@/lib/utils';
import { isRestrictedEvidence, type Decision, type DecisionStatus } from '@/types/orgmind';

export function DecisionStatusBadge({
  status,
  confidence,
}: {
  status: DecisionStatus;
  confidence?: number;
}) {
  const pct = confidence !== undefined ? ` · ${normalizeConfidence(confidence)}%` : '';
  if (status === 'active') {
    return (
      <Badge variant="verified">
        <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
        <span>Verified{pct}</span>
      </Badge>
    );
  }
  if (status === 'disputed') {
    return (
      <Badge variant="conflict">
        <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
        <span>Conflict{pct}</span>
      </Badge>
    );
  }
  if (status === 'superseded') {
    return (
      <Badge variant="secondary">
        <History className="h-3.5 w-3.5" aria-hidden="true" />
        <span>Superseded{pct}</span>
      </Badge>
    );
  }
  return (
    <Badge variant="needsReview">
      <Clock className="h-3.5 w-3.5" aria-hidden="true" />
      <span>Needs review{pct}</span>
    </Badge>
  );
}

interface DecisionCardProps {
  decision: Decision;
  className?: string;
}

export function DecisionCard({ decision, className }: DecisionCardProps) {
  const primaryOwner = decision.decided_by?.[0] || 'Unknown owner';
  const initials = primaryOwner
    .split(/\s+/)
    .map((p) => p[0])
    .join('')
    .slice(0, 2)
    .toUpperCase();
  const evidenceList = decision.evidence ?? [];
  const restrictedCount = evidenceList.filter((e) => isRestrictedEvidence(e)).length;
  const sources = Array.from(
    new Set(
      evidenceList
        .filter((e): e is Exclude<(typeof evidenceList)[number], { restricted: true }> => !isRestrictedEvidence(e))
        .map((e) => e.source),
    ),
  );

  return (
    <Card className={cn('p-4 transition-shadow hover:shadow-md', className)}>
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0 space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-mono text-xs text-muted-foreground">{decision.id}</span>
            {sources.slice(0, 3).map((src) => (
              <SourceChip key={src} source={src} />
            ))}
            {restrictedCount > 0 && <RestrictedChip />}
            {(decision.tags ?? []).slice(0, 3).map((tag) => (
              <span
                key={tag}
                className="rounded-sm border border-border bg-muted/60 px-2 py-0.5 text-xs text-muted-foreground"
              >
                {tag}
              </span>
            ))}
          </div>

          <Link
            to={`/decisions/${encodeURIComponent(decision.id)}`}
            className="block text-base font-semibold text-foreground hover:text-deep-teal dark:hover:text-[#419DA8]"
          >
            {decision.title}
          </Link>

          <div className="flex flex-wrap items-center gap-3 text-xs text-muted-foreground">
            <span className="inline-flex items-center gap-1.5">
              <span className="inline-flex h-5 w-5 items-center justify-center rounded-full bg-deep-teal/15 text-[10px] font-semibold text-deep-teal dark:text-[#419DA8]">
                {initials}
              </span>
              <span>{primaryOwner}</span>
            </span>
            <span className="font-mono">{decision.decided_at}</span>
            <span>{decision.evidence?.length ?? 0} sources</span>
          </div>
        </div>

        <div className="shrink-0">
          <DecisionStatusBadge status={decision.status} confidence={decision.confidence} />
        </div>
      </div>
    </Card>
  );
}

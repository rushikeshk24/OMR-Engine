import { AlertTriangle, CheckCircle2, Clock } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip';
import { cn } from '@/lib/utils';

interface ConfidenceBadgeProps {
  confidence: number; // 0..1 or 0..100
  statusLabel?: string;
  className?: string;
}

export function normalizeConfidence(value: number): number {
  return value <= 1 ? Math.round(value * 100) : Math.round(value);
}

export function ConfidenceBadge({ confidence, statusLabel, className }: ConfidenceBadgeProps) {
  const pct = normalizeConfidence(confidence);
  const tier = pct >= 85 ? 'High' : pct >= 65 ? 'Medium' : 'Low';
  const variant = pct >= 85 ? 'verified' : pct >= 65 ? 'needsReview' : 'conflict';
  const Icon = pct >= 85 ? CheckCircle2 : pct >= 65 ? Clock : AlertTriangle;

  return (
    <TooltipProvider delayDuration={150}>
      <Tooltip>
        <TooltipTrigger asChild>
          <Badge variant={variant} className={cn('cursor-default', className)} role="status">
            <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            <span>
              {statusLabel ? `${statusLabel} · ${pct}%` : `${tier} confidence · ${pct}%`}
            </span>
          </Badge>
        </TooltipTrigger>
        <TooltipContent>
          <p>
            Confidence score: <span className="font-mono font-semibold">{pct}%</span> ({tier}) —
            derived from source agreement and verified span coverage.
          </p>
        </TooltipContent>
      </Tooltip>
    </TooltipProvider>
  );
}

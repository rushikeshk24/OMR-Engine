import { Check, Pencil, X } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { normalizeConfidence } from '@/components/shared/ConfidenceBadge';
import { SourceChip } from '@/components/shared/SourceChip';
import { cn } from '@/lib/utils';
import type { ReviewQueueItem } from '@/types/orgmind';

interface ReviewQueueItemProps {
  item: ReviewQueueItem;
  focused?: boolean;
  canEdit?: boolean;
  isSubmitting?: boolean;
  onApprove: (item: ReviewQueueItem) => void;
  onEdit: (item: ReviewQueueItem) => void;
  onReject: (item: ReviewQueueItem) => void;
  onFocus?: () => void;
}

export function ReviewQueueItemCard({
  item,
  focused = false,
  canEdit = true,
  isSubmitting = false,
  onApprove,
  onEdit,
  onReject,
  onFocus,
}: ReviewQueueItemProps) {
  const pct = normalizeConfidence(item.confidence);

  return (
    <div
      tabIndex={0}
      onFocus={onFocus}
      onClick={onFocus}
      aria-label={`Review item: ${item.title}`}
      className={cn(
        'rounded-card border bg-slate-50/70 p-3.5 transition-colors dark:border-slate-700 dark:bg-slate-800/50',
        focused && 'ring-2 ring-deep-teal',
      )}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="space-y-1 min-w-0">
          <div className="flex flex-wrap items-center gap-1.5">
            <SourceChip source={item.source} label={item.source_label ?? undefined} />
            <span className="font-mono text-[11px] text-muted-foreground">{item.created_at}</span>
          </div>
          <h4 className="text-sm font-semibold text-foreground">{item.title}</h4>
        </div>
        <span className="shrink-0 rounded-sm bg-needs-review-tint px-2 py-0.5 font-mono text-xs font-medium text-on-needs-review-tint dark:bg-needs-review/20 dark:text-amber-300">
          {pct}%
        </span>
      </div>

      {(item.reason || item.summary) && (
        <p className="mt-1.5 text-xs text-muted-foreground leading-relaxed">
          {item.reason || item.summary}
        </p>
      )}

      <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
        <span className="font-mono text-[11px] text-muted-foreground">
          Shortcuts: <kbd className="rounded border px-1">A</kbd> approve ·{' '}
          <kbd className="rounded border px-1">E</kbd> edit ·{' '}
          <kbd className="rounded border px-1">R</kbd> reject
        </span>

        <div className="flex items-center gap-1.5">
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={!canEdit || isSubmitting}
            onClick={(e) => {
              e.stopPropagation();
              onReject(item);
            }}
            aria-label={`Reject ${item.title}`}
          >
            <X className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Reject</span>
          </Button>
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={!canEdit || isSubmitting}
            onClick={(e) => {
              e.stopPropagation();
              onEdit(item);
            }}
            aria-label={`Edit ${item.title}`}
          >
            <Pencil className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Edit</span>
          </Button>
          <Button
            type="button"
            size="sm"
            disabled={!canEdit || isSubmitting}
            onClick={(e) => {
              e.stopPropagation();
              onApprove(item);
            }}
            aria-label={`Approve ${item.title}`}
          >
            <Check className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Approve</span>
          </Button>
        </div>
      </div>
    </div>
  );
}

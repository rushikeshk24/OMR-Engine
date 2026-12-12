import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ClipboardCheck, Sparkles } from 'lucide-react';
import { orgMindApi } from '@/api/client';
import { ApiErrorState, EmptyState } from '@/components/shared/EmptyState';
import { ReviewQueueItemCard } from '@/components/shared/ReviewQueueItem';
import { Badge } from '@/components/ui/badge';
import { Card } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';

export function ReviewQueuePage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [focusedIndex, setFocusedIndex] = useState(0);
  const [notice, setNotice] = useState<string | null>(null);

  const reviewQuery = useQuery({
    queryKey: ['review-queue'],
    queryFn: orgMindApi.getReviewQueue,
    retry: false,
  });

  const patchMutation = useMutation({
    mutationFn: ({
      decisionId,
      action,
    }: {
      decisionId: string;
      action: 'approve' | 'reject';
    }) =>
      orgMindApi.patchDecision(decisionId, {
        action,
        status: action === 'approve' ? 'active' : 'superseded',
      }),
    onSuccess: (_, vars) => {
      setNotice(`Decision ${vars.decisionId} ${vars.action === 'approve' ? 'approved' : 'rejected'}.`);
      void queryClient.invalidateQueries({ queryKey: ['review-queue'] });
      void queryClient.invalidateQueries({ queryKey: ['decisions'] });
    },
  });

  const items = reviewQuery.data ?? [];

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.isContentEditable)
      ) {
        return;
      }
      if (items.length === 0) return;
      const active = items[focusedIndex] ?? items[0];
      if (!active) return;

      const key = e.key.toLowerCase();
      if (key === 'a') {
        e.preventDefault();
        patchMutation.mutate({ decisionId: active.decision_id, action: 'approve' });
      } else if (key === 'r') {
        e.preventDefault();
        patchMutation.mutate({ decisionId: active.decision_id, action: 'reject' });
      } else if (key === 'e') {
        e.preventDefault();
        navigate(`/decisions/${encodeURIComponent(active.decision_id)}`);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [focusedIndex, items, navigate, patchMutation]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-[28px] font-semibold tracking-tight text-foreground">Review queue</h1>
          <p className="text-sm text-muted-foreground">
            Verify low-confidence extractions and uncertain linker merges before they enter the graph.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Badge variant={items.length > 0 ? 'needsReview' : 'verified'} className="font-mono">
            {items.length} pending
          </Badge>
          <span className="hidden rounded-md border border-border bg-card px-2.5 py-1 font-mono text-[11px] text-muted-foreground sm:inline-flex items-center gap-1.5">
            <Sparkles className="h-3 w-3 text-deep-teal" aria-hidden="true" />
            Shortcuts: A Approve · E Edit · R Reject
          </span>
        </div>
      </div>

      {notice && (
        <div
          role="status"
          className="rounded-card border border-verified/30 bg-verified-tint/50 px-4 py-2.5 text-xs text-on-verified-tint dark:bg-verified/15 dark:text-green-300"
        >
          {notice}
        </div>
      )}

      {reviewQuery.isError && (
        <ApiErrorState
          title="Could not load review queue"
          error={reviewQuery.error}
          onRetry={reviewQuery.refetch}
        />
      )}

      {reviewQuery.isLoading ? (
        <div className="space-y-3">
          <Skeleton className="h-28 w-full" />
          <Skeleton className="h-28 w-full" />
        </div>
      ) : items.length === 0 ? (
        <EmptyState
          title="Review queue is clear"
          description="All extracted decision candidates meet confidence and linking thresholds."
          actionLabel="Explore Decisions"
          actionTo="/decisions"
        />
      ) : (
        <Card className="p-4 space-y-3">
          <div className="flex items-center gap-2 text-xs text-muted-foreground">
            <ClipboardCheck className="h-4 w-4 text-deep-teal" aria-hidden="true" />
            <span>Click an item to target it with A / E / R keyboard shortcuts.</span>
          </div>
          {items.map((item, idx) => (
            <div key={item.id} onClick={() => setFocusedIndex(idx)}>
              <ReviewQueueItemCard
                item={item}
                focused={idx === focusedIndex}
                isSubmitting={patchMutation.isPending}
                onFocus={() => setFocusedIndex(idx)}
                onApprove={(it) =>
                  patchMutation.mutate({ decisionId: it.decision_id, action: 'approve' })
                }
                onReject={(it) =>
                  patchMutation.mutate({ decisionId: it.decision_id, action: 'reject' })
                }
                onEdit={(it) => navigate(`/decisions/${encodeURIComponent(it.decision_id)}`)}
              />
            </div>
          ))}
        </Card>
      )}
    </div>
  );
}

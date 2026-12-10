import { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowLeft, CheckCircle2, Flag } from 'lucide-react';
import { orgMindApi } from '@/api/client';
import { ConfidenceBadge } from '@/components/shared/ConfidenceBadge';
import { ApiErrorState, EmptyState } from '@/components/shared/EmptyState';
import { SourceChip } from '@/components/shared/SourceChip';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Skeleton } from '@/components/ui/skeleton';
import { useAuthStore } from '@/store/authStore';
import { cn } from '@/lib/utils';

export function SourceInspectorPage() {
  const [searchParams] = useSearchParams();
  const decisionIdParam = searchParams.get('decision_id') ?? '';
  const sourceIdParam = searchParams.get('source_id') ?? '';
  const queryClient = useQueryClient();
  const canEdit = useAuthStore((s) => s.hasCapability('verify_and_edit_decisions'));

  const [activeSpanIndex, setActiveSpanIndex] = useState<number>(0);
  const [feedbackOpen, setFeedbackOpen] = useState(false);
  const [feedbackReason, setFeedbackReason] = useState('');
  const [statusMessage, setStatusMessage] = useState<string | null>(null);

  const decisionsQuery = useQuery({
    queryKey: ['decisions'],
    queryFn: () => orgMindApi.getDecisions(),
    enabled: !decisionIdParam,
    retry: false,
  });

  const targetDecisionId = decisionIdParam || decisionsQuery.data?.[0]?.id || '';

  const decisionQuery = useQuery({
    queryKey: ['decision', targetDecisionId],
    queryFn: () => orgMindApi.getDecision(targetDecisionId),
    enabled: Boolean(targetDecisionId),
    retry: false,
  });

  const verifyMutation = useMutation({
    mutationFn: () =>
      orgMindApi.patchDecision(targetDecisionId, { action: 'approve', status: 'active' }),
    onSuccess: () => {
      setStatusMessage('Decision verified via PATCH /decisions/{id}.');
      void queryClient.invalidateQueries({ queryKey: ['decision', targetDecisionId] });
    },
  });

  const feedbackMutation = useMutation({
    mutationFn: (reason: string) =>
      orgMindApi.submitFeedback({
        target_type: 'citation',
        target_id: sourceIdParam || targetDecisionId,
        reason,
      }),
    onSuccess: () => {
      setStatusMessage('Provenance discrepancy reported via POST /feedback.');
      setFeedbackOpen(false);
      setFeedbackReason('');
    },
  });

  const decision = decisionQuery.data;
  const activeEvidence =
    decision?.evidence?.find((e) => e.source_id === sourceIdParam) ?? decision?.evidence?.[0];

  const extractedSpans = decision
    ? [
        { label: 'Span A · Decision', text: decision.title },
        ...decision.rationale.map((r, i) => ({
          label: `Span ${String.fromCharCode(66 + i)} · Rationale`,
          text: r,
        })),
        {
          label: 'People involved',
          text: decision.decided_by.join(', ') || 'Unassigned',
        },
      ]
    : [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="space-y-1">
          <Link
            to="/sources"
            className="inline-flex items-center gap-1.5 text-sm font-medium text-deep-teal hover:underline dark:text-[#419DA8]"
          >
            <ArrowLeft className="h-4 w-4" aria-hidden="true" />
            <span>Back to Sources</span>
          </Link>
          <h1 className="text-[28px] font-semibold tracking-tight text-foreground">
            Source Inspector (Provenance)
          </h1>
          <p className="text-sm text-muted-foreground">
            Compare the original raw source item against the AI-extracted decision structure and
            verify provenance spans.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            disabled={!targetDecisionId}
            onClick={() => setFeedbackOpen(true)}
          >
            <Flag className="h-4 w-4 text-conflict" aria-hidden="true" />
            <span>Mark as incorrect</span>
          </Button>
          {canEdit && targetDecisionId && (
            <Button
              size="sm"
              disabled={verifyMutation.isPending}
              onClick={() => verifyMutation.mutate()}
            >
              <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
              <span>Verify</span>
            </Button>
          )}
        </div>
      </div>

      {statusMessage && (
        <div role="status" className="rounded-md border border-border bg-card px-4 py-2 text-xs">
          {statusMessage}
        </div>
      )}

      {decisionQuery.isLoading || decisionsQuery.isLoading ? (
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
          <Skeleton className="h-80 w-full" />
          <Skeleton className="h-80 w-full" />
        </div>
      ) : decisionQuery.isError || decisionsQuery.isError ? (
        <ApiErrorState
          title="Could not load provenance details"
          error={decisionQuery.error || decisionsQuery.error}
          onRetry={() => void decisionQuery.refetch()}
        />
      ) : !decision ? (
        <EmptyState
          title="No source evidence selected"
          description="Open a citation from Ask or Decision Detail to inspect its raw provenance spans."
          actionLabel="Go to Ask"
          actionTo="/ask"
        />
      ) : (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
          {/* Left: Original Raw Item */}
          <Card className="p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-3 dark:border-slate-700">
              <div className="flex items-center gap-2">
                <h2 className="text-lg font-semibold text-foreground">Original raw item</h2>
                {activeEvidence && <SourceChip source={activeEvidence.source} />}
              </div>
              <span className="font-mono text-xs text-muted-foreground">Read-only</span>
            </div>

            {activeEvidence?.raw_messages?.length ? (
              <div className="space-y-3">
                {activeEvidence.raw_messages.map((msg, idx) => (
                  <div
                    key={msg.id}
                    className={cn(
                      'rounded-md border p-3.5 text-sm space-y-1 dark:border-slate-700',
                      idx === activeSpanIndex
                        ? 'border-deep-teal bg-deep-teal/5'
                        : 'bg-slate-50/70 dark:bg-slate-800/50',
                    )}
                  >
                    <div className="flex items-center justify-between text-xs text-muted-foreground">
                      <span className="font-semibold text-foreground">{msg.author}</span>
                      <span className="font-mono">{msg.timestamp}</span>
                    </div>
                    <p className="text-foreground leading-relaxed">{msg.content}</p>
                  </div>
                ))}
              </div>
            ) : (
              <div className="space-y-3">
                <div className="font-mono text-xs text-muted-foreground">
                  {activeEvidence?.channel_or_subject || activeEvidence?.source_id || 'Raw source'}
                  {activeEvidence?.span
                    ? ` · span [${activeEvidence.span[0]}, ${activeEvidence.span[1]}]`
                    : ''}
                </div>
                <blockquote className="rounded-md border-l-4 border-deep-teal bg-deep-teal/5 p-4 text-sm text-foreground leading-relaxed">
                  {activeEvidence?.snippet || decision.raw_text || decision.summary}
                </blockquote>
              </div>
            )}
          </Card>

          {/* Right: AI-Extracted Structure */}
          <Card className="p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-3 dark:border-slate-700">
              <h2 className="text-lg font-semibold text-foreground">AI-extracted structure</h2>
              <ConfidenceBadge confidence={decision.confidence} />
            </div>

            <div className="space-y-2.5">
              {extractedSpans.map((sp, idx) => (
                <button
                  key={sp.label}
                  type="button"
                  onClick={() => setActiveSpanIndex(idx)}
                  className={cn(
                    'w-full text-left rounded-md border p-3.5 transition-colors dark:border-slate-700',
                    activeSpanIndex === idx
                      ? 'border-deep-teal bg-deep-teal/5'
                      : 'hover:bg-muted/50',
                  )}
                >
                  <span className="font-mono text-xs font-medium text-deep-teal dark:text-[#419DA8] block">
                    {sp.label}
                  </span>
                  <span className="mt-1 block text-sm text-foreground">{sp.text}</span>
                </button>
              ))}
            </div>
          </Card>
        </div>
      )}

      <Dialog open={feedbackOpen} onOpenChange={setFeedbackOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Mark provenance as incorrect</DialogTitle>
            <DialogDescription>Submits span feedback to POST /feedback.</DialogDescription>
          </DialogHeader>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (feedbackReason.trim()) feedbackMutation.mutate(feedbackReason.trim());
            }}
            className="space-y-4"
          >
            <Input
              value={feedbackReason}
              onChange={(e) => setFeedbackReason(e.target.value)}
              placeholder="Describe the extraction or span mismatch..."
            />
            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" onClick={() => setFeedbackOpen(false)}>
                Cancel
              </Button>
              <Button
                type="submit"
                variant="destructive"
                disabled={!feedbackReason.trim() || feedbackMutation.isPending}
              >
                Submit feedback
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}

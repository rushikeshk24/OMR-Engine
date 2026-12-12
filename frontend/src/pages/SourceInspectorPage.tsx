import { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowLeft, CheckCircle2, Flag, Search } from 'lucide-react';
import { orgMindApi } from '@/api/client';
import { ConfidenceBadge } from '@/components/shared/ConfidenceBadge';
import { ApiErrorState, EmptyState } from '@/components/shared/EmptyState';
import { SourceChip } from '@/components/shared/SourceChip';
import { Badge } from '@/components/ui/badge';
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
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { Skeleton } from '@/components/ui/skeleton';
import { useAuthStore } from '@/store/authStore';
import { isRestrictedEvidence, type EvidenceItem } from '@/types/orgmind';
import { cn } from '@/lib/utils';

export function SourceInspectorPage() {
  const [searchParams] = useSearchParams();
  const decisionIdParam = searchParams.get('decision_id') ?? '';
  const sourceIdParam = searchParams.get('source_id') ?? '';
  const queryClient = useQueryClient();
  const canEdit = useAuthStore((s) => s.hasCapability('verify_and_edit_decisions'));

  const [selectedCleanId, setSelectedCleanId] = useState<string>('');
  const [activeSpanIndex, setActiveSpanIndex] = useState<number>(0);
  const [spanStart, setSpanStart] = useState<string>('0');
  const [spanEnd, setSpanEnd] = useState<string>('40');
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

  const cleanItemsQuery = useQuery({
    queryKey: ['clean-items'],
    queryFn: () => orgMindApi.listCleanItems({ limit: 50 }),
    retry: false,
  });

  const rawItemsQuery = useQuery({
    queryKey: ['raw-items'],
    queryFn: () => orgMindApi.listRawItems({ limit: 50 }),
    retry: false,
  });

  const cleanItems = cleanItemsQuery.data ?? [];
  const rawItems = rawItemsQuery.data ?? [];

  const matchedCleanItem =
    cleanItems.find((c) => c.id === selectedCleanId) ??
    (sourceIdParam ? cleanItems.find((c) => c.source_id === sourceIdParam) : undefined) ??
    cleanItems[0];

  const matchedRawItem = matchedCleanItem
    ? rawItems.find((r) => r.id === matchedCleanItem.raw_item_id)
    : sourceIdParam
      ? rawItems.find((r) => r.source_id === sourceIdParam)
      : rawItems[0];

  const spanResolveMutation = useMutation({
    mutationFn: ({ cleanId, start, end }: { cleanId: string; start: number; end: number }) =>
      orgMindApi.resolveCleanSpan(cleanId, start, end),
    onError: (err) => {
      setStatusMessage(err instanceof Error ? err.message : 'Unable to resolve span.');
    },
  });

  const verifyMutation = useMutation({
    mutationFn: () =>
      orgMindApi.patchDecision(targetDecisionId, { action: 'approve', status: 'active' }),
    onSuccess: () => {
      setStatusMessage('Decision verified via PATCH /decisions/{id}.');
      void queryClient.invalidateQueries({ queryKey: ['decision', targetDecisionId] });
    },
  });

  const flagMutation = useMutation({
    mutationFn: (reason: string) =>
      orgMindApi.patchDecision(targetDecisionId, {
        action: 'reject',
        status: 'disputed',
        summary: decisionQuery.data
          ? `${decisionQuery.data.summary}\n[Provenance Flag: ${reason}]`
          : reason,
      }),
    onSuccess: () => {
      setStatusMessage('Provenance discrepancy flagged as disputed via PATCH /decisions/{id}.');
      setFeedbackOpen(false);
      setFeedbackReason('');
      void queryClient.invalidateQueries({ queryKey: ['decision', targetDecisionId] });
    },
    onError: (err) => {
      setStatusMessage(err instanceof Error ? err.message : 'Unable to flag provenance.');
    },
  });

  const decision = decisionQuery.data;
  const visibleEvidence = (decision?.evidence ?? []).filter(
    (e): e is EvidenceItem => !isRestrictedEvidence(e)
  );
  const activeEvidence =
    visibleEvidence.find((e) => e.source_id === sourceIdParam) ?? visibleEvidence[0];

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
            Inspect immutable raw items, PII-redacted clean text, offset maps, and extracted decision
            spans.
          </p>
        </div>

        <div className="flex items-center gap-2">
          {canEdit && targetDecisionId && (
            <>
              <Button variant="outline" size="sm" onClick={() => setFeedbackOpen(true)}>
                <Flag className="h-4 w-4 text-conflict" aria-hidden="true" />
                <span>Flag as disputed</span>
              </Button>
              <Button
                size="sm"
                disabled={verifyMutation.isPending}
                onClick={() => verifyMutation.mutate()}
              >
                <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
                <span>Verify</span>
              </Button>
            </>
          )}
        </div>
      </div>

      {statusMessage && (
        <div role="status" className="rounded-md border border-border bg-card px-4 py-2 text-xs">
          {statusMessage}
        </div>
      )}

      {/* CleanItem Selector when inspecting cleaned/raw items directly */}
      {cleanItems.length > 0 && (
        <Card className="p-4 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2 min-w-[260px] flex-1">
            <span className="text-xs font-medium text-muted-foreground whitespace-nowrap">
              Cleaned item:
            </span>
            <Select
              value={matchedCleanItem?.id ?? ''}
              onValueChange={(v) => setSelectedCleanId(v)}
            >
              <SelectTrigger aria-label="Select clean item to inspect">
                <SelectValue placeholder="Choose a cleaned source item..." />
              </SelectTrigger>
              <SelectContent>
                {cleanItems.map((ci) => (
                  <SelectItem key={ci.id} value={ci.id}>
                    {ci.source}:{ci.source_id} ({ci.status})
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          {matchedCleanItem && (
            <div className="flex flex-wrap items-center gap-2 text-xs font-mono">
              <Badge variant="outline">Cleaner v{matchedCleanItem.cleaner_version}</Badge>
              {Object.entries(matchedCleanItem.redaction_summary ?? {}).map(([k, v]) => (
                <Badge key={k} variant="secondary">
                  {k}: {v}
                </Badge>
              ))}
            </div>
          )}
        </Card>
      )}

      {decisionQuery.isLoading && cleanItemsQuery.isLoading ? (
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
          <Skeleton className="h-80 w-full" />
          <Skeleton className="h-80 w-full" />
        </div>
      ) : decisionQuery.isError && cleanItemsQuery.isError ? (
        <ApiErrorState
          title="Could not load provenance details"
          error={decisionQuery.error || cleanItemsQuery.error}
          onRetry={() => {
            void decisionQuery.refetch();
            void cleanItemsQuery.refetch();
          }}
        />
      ) : !decision && !matchedCleanItem && !matchedRawItem ? (
        <EmptyState
          title="No source evidence selected"
          description="Ingest items in Sources or open a citation from Ask or Decision Detail to inspect raw provenance spans."
          actionLabel="Go to Sources"
          actionTo="/sources"
        />
      ) : (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
          {/* Left: Original Raw Item & Redacted Clean Text */}
          <Card className="p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-3 dark:border-slate-700">
              <div className="flex items-center gap-2">
                <h2 className="text-lg font-semibold text-foreground">Original &amp; Clean Source</h2>
                {(matchedCleanItem?.source || activeEvidence?.source) && (
                  <SourceChip source={matchedCleanItem?.source ?? activeEvidence?.source ?? 'slack'} />
                )}
              </div>
              <span className="font-mono text-xs text-muted-foreground">Read-only</span>
            </div>

            {matchedCleanItem ? (
              <div className="space-y-4">
                <div className="space-y-1.5">
                  <span className="font-mono text-[11px] uppercase text-muted-foreground">
                    PII-Redacted Clean Text ({matchedCleanItem.cleaned_text.length} chars)
                  </span>
                  <blockquote className="rounded-md border-l-4 border-deep-teal bg-deep-teal/5 p-3.5 text-sm text-foreground leading-relaxed whitespace-pre-wrap">
                    {matchedCleanItem.cleaned_text}
                  </blockquote>
                </div>

                {matchedRawItem && (
                  <div className="space-y-1.5">
                    <span className="font-mono text-[11px] uppercase text-muted-foreground">
                      Immutable Raw Item ({(matchedRawItem.raw_text ?? '').length} chars)
                    </span>
                    <pre className="max-h-48 overflow-y-auto rounded-md border border-border bg-slate-50/70 p-3 text-xs text-foreground whitespace-pre-wrap dark:border-slate-700 dark:bg-slate-800/50">
                      {matchedRawItem.raw_text}
                    </pre>
                  </div>
                )}

                {/* Span Resolver via GET /cleaning/clean-items/{id}/resolve-span */}
                <div className="space-y-2 border-t border-border pt-3 dark:border-slate-700">
                  <span className="text-xs font-semibold text-foreground block">
                    Verify clean → raw offset mapping
                  </span>
                  <div className="flex flex-wrap items-center gap-2">
                    <Input
                      type="number"
                      min={0}
                      value={spanStart}
                      onChange={(e) => setSpanStart(e.target.value)}
                      className="w-24 font-mono text-xs"
                      aria-label="Clean start offset"
                    />
                    <Input
                      type="number"
                      min={1}
                      value={spanEnd}
                      onChange={(e) => setSpanEnd(e.target.value)}
                      className="w-24 font-mono text-xs"
                      aria-label="Clean end offset"
                    />
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={spanResolveMutation.isPending}
                      onClick={() => {
                        const s = Math.max(0, Number(spanStart) || 0);
                        const e = Math.min(
                          matchedCleanItem.cleaned_text.length,
                          Math.max(s + 1, Number(spanEnd) || s + 1),
                        );
                        spanResolveMutation.mutate({
                          cleanId: matchedCleanItem.id,
                          start: s,
                          end: e,
                        });
                      }}
                    >
                      <Search className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>Resolve raw span</span>
                    </Button>
                  </div>
                  {spanResolveMutation.data && (
                    <p className="font-mono text-xs text-deep-teal dark:text-[#419DA8]">
                      Clean [{spanResolveMutation.data.clean_start}, {spanResolveMutation.data.clean_end}] →
                      Raw [{spanResolveMutation.data.raw_start}, {spanResolveMutation.data.raw_end}]
                    </p>
                  )}
                </div>
              </div>
            ) : activeEvidence?.raw_messages?.length ? (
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
                  {activeEvidence?.channel_or_subject || activeEvidence?.source_id || 'Source excerpt'}
                  {activeEvidence?.span
                    ? ` · span [${activeEvidence.span[0]}, ${activeEvidence.span[1]}]`
                    : ''}
                </div>
                <blockquote className="rounded-md border-l-4 border-deep-teal bg-deep-teal/5 p-4 text-sm text-foreground leading-relaxed">
                  {activeEvidence?.snippet ||
                    activeEvidence?.quote ||
                    decision?.summary ||
                    'No raw snippet available.'}
                </blockquote>
              </div>
            )}
          </Card>

          {/* Right: AI-Extracted Decision Structure */}
          <Card className="p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-3 dark:border-slate-700">
              <h2 className="text-lg font-semibold text-foreground">AI-extracted structure</h2>
              {decision && <ConfidenceBadge confidence={decision.confidence} />}
            </div>

            {extractedSpans.length === 0 ? (
              <p className="text-xs text-muted-foreground">
                No decision linked to this source item yet. Run the pipeline in Agents Monitor to
                extract decisions.
              </p>
            ) : (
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
            )}
          </Card>
        </div>
      )}

      <Dialog open={feedbackOpen} onOpenChange={setFeedbackOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Flag provenance as disputed</DialogTitle>
            <DialogDescription>
              Updates the linked decision status to disputed via PATCH /decisions/{targetDecisionId}.
            </DialogDescription>
          </DialogHeader>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (feedbackReason.trim()) flagMutation.mutate(feedbackReason.trim());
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
                disabled={!feedbackReason.trim() || flagMutation.isPending}
              >
                Flag disputed
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}

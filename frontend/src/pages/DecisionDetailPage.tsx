import { useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Lock, ExternalLink, Flag, ArrowLeft, Check, Network, Pencil, X } from 'lucide-react';
import { orgMindApi } from '@/api/client';
import { ConfidenceBadge } from '@/components/shared/ConfidenceBadge';
import { DecisionStatusBadge } from '@/components/shared/DecisionCard';
import { ApiErrorState } from '@/components/shared/EmptyState';
import { ReasoningChain } from '@/components/shared/ReasoningChain';
import { RestrictedChip } from '@/components/shared/RestrictedChip';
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
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { useAuthStore } from '@/store/authStore';
import { isRestrictedEvidence } from '@/types/orgmind';

export function DecisionDetailPage() {
  const { id = '' } = useParams<{ id: string }>();
  const queryClient = useQueryClient();
  const canEdit = useAuthStore((s) => s.hasCapability('verify_and_edit_decisions'));

  const [editOpen, setEditOpen] = useState(false);
  const [editTitle, setEditTitle] = useState('');
  const [editSummary, setEditSummary] = useState('');
  const [feedbackOpen, setFeedbackOpen] = useState(false);
  const [feedbackReason, setFeedbackReason] = useState('');
  const [statusBanner, setStatusBanner] = useState<string | null>(null);

  const { data: decision, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['decision', id],
    queryFn: () => orgMindApi.getDecision(id),
    enabled: Boolean(id),
    retry: false,
  });

  const patchMutation = useMutation({
    mutationFn: (payload: Parameters<typeof orgMindApi.patchDecision>[1]) =>
      orgMindApi.patchDecision(id, payload),
    onSuccess: () => {
      setStatusBanner('Decision updated via PATCH /decisions/{id}.');
      setEditOpen(false);
      void queryClient.invalidateQueries({ queryKey: ['decision', id] });
      void queryClient.invalidateQueries({ queryKey: ['decisions'] });
      void queryClient.invalidateQueries({ queryKey: ['review-queue'] });
    },
    onError: (err) => {
      setStatusBanner(err instanceof Error ? err.message : 'Failed to update decision.');
    },
  });

  const feedbackMutation = useMutation({
    mutationFn: (reason: string) =>
      orgMindApi.patchDecision(id, {
        action: 'reject',
        status: 'disputed',
        summary: decision ? `${decision.summary}\n[Flagged: ${reason}]` : reason,
      }),
    onSuccess: () => {
      setStatusBanner('Decision flagged as disputed via PATCH /decisions/{id}.');
      setFeedbackOpen(false);
      setFeedbackReason('');
      void queryClient.invalidateQueries({ queryKey: ['decision', id] });
      void queryClient.invalidateQueries({ queryKey: ['decisions'] });
    },
    onError: (err) => {
      setStatusBanner(err instanceof Error ? err.message : 'Unable to flag decision.');
    },
  });

  if (isLoading) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-10 w-64" />
        <Skeleton className="h-48 w-full" />
      </div>
    );
  }

  if (isError || !decision) {
    return (
      <div className="space-y-4">
        <Link
          to="/decisions"
          className="inline-flex items-center gap-1.5 text-sm text-deep-teal hover:underline"
        >
          <ArrowLeft className="h-4 w-4" aria-hidden="true" />
          <span>Back to Decision Explorer</span>
        </Link>
        <ApiErrorState
          title={`Could not load decision ${id}`}
          error={error}
          onRetry={refetch}
        />
      </div>
    );
  }

  const reasoningSteps = [
    { step: 1, label: 'Context', summary: decision.summary },
    {
      step: 2,
      label: 'Options',
      summary:
        decision.options_considered?.map((o) => o.name).join(', ') ||
        'Options captured from source discussions',
    },
    {
      step: 3,
      label: 'Trade-offs',
      summary:
        decision.options_considered
          ?.filter((o) => o.rejected_because)
          .map((o) => `${o.name}: ${o.rejected_because}`)
          .join(' · ') ||
        decision.rationale?.[0] ||
        'Evaluated trade-offs across team criteria',
    },
    { step: 4, label: 'Decision', summary: decision.title },
  ];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Link
          to="/decisions"
          className="inline-flex items-center gap-1.5 text-sm font-medium text-deep-teal hover:underline dark:text-[#419DA8]"
        >
          <ArrowLeft className="h-4 w-4" aria-hidden="true" />
          <span>Back to Decision Explorer</span>
        </Link>

        <div className="flex flex-wrap items-center gap-2">
          <Button asChild variant="outline" size="sm">
            <Link to={`/graph?center=${encodeURIComponent(decision.id)}`}>
              <Network className="h-4 w-4" aria-hidden="true" />
              <span>View in Graph</span>
            </Link>
          </Button>
          {canEdit && (
            <Button variant="outline" size="sm" onClick={() => setFeedbackOpen(true)}>
              <Flag className="h-4 w-4 text-conflict" aria-hidden="true" />
              <span>Flag as disputed</span>
            </Button>
          )}
          {canEdit && (
            <>
              <Button
                variant="outline"
                size="sm"
                onClick={() => {
                  setEditTitle(decision.title);
                  setEditSummary(decision.summary);
                  setEditOpen(true);
                }}
              >
                <Pencil className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Edit</span>
              </Button>
              {decision.status !== 'active' && (
                <>
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={patchMutation.isPending}
                    onClick={() =>
                      patchMutation.mutate({ action: 'reject', status: 'superseded' })
                    }
                  >
                    <X className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Reject</span>
                  </Button>
                  <Button
                    size="sm"
                    disabled={patchMutation.isPending}
                    onClick={() =>
                      patchMutation.mutate({ action: 'approve', status: 'active' })
                    }
                  >
                    <Check className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Approve</span>
                  </Button>
                </>
              )}
            </>
          )}
        </div>
      </div>

      {statusBanner && (
        <div role="status" className="rounded-md border border-border bg-card px-4 py-2 text-xs">
          {statusBanner}
        </div>
      )}

      {/* Header Card */}
      <Card className="p-6 space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-mono text-xs text-muted-foreground">{decision.id}</span>
          <DecisionStatusBadge status={decision.status} />
          <ConfidenceBadge confidence={decision.confidence} />
          <span className="font-mono text-xs text-muted-foreground">{decision.decided_at}</span>
        </div>

        <h1 className="text-[28px] font-semibold tracking-tight text-foreground">
          {decision.title}
        </h1>

        <p className="text-sm text-muted-foreground">
          Decided by: <span className="font-medium text-foreground">{decision.decided_by?.join(', ') || 'Unknown'}</span>
        </p>
      </Card>

      {/* 5 Tabs: Overview | Reasoning | Evidence | Dependencies | History (design.md §5) */}
      <Tabs defaultValue="overview" className="w-full">
        <TabsList className="w-full justify-start">
          <TabsTrigger value="overview">Overview</TabsTrigger>
          <TabsTrigger value="reasoning">Reasoning</TabsTrigger>
          <TabsTrigger value="evidence">
            Evidence ({decision.evidence?.length ?? 0})
          </TabsTrigger>
          <TabsTrigger value="dependencies">
            Dependencies ({decision.dependencies?.length ?? 0})
          </TabsTrigger>
          <TabsTrigger value="history">History</TabsTrigger>
        </TabsList>

        <TabsContent value="overview" className="space-y-4">
          <Card className="p-5 space-y-3">
            <h2 className="text-lg font-semibold text-foreground">Executive summary</h2>
            <p className="text-[15px] leading-relaxed text-foreground">{decision.summary}</p>
          </Card>

          <Card className="p-5 space-y-3">
            <h2 className="text-lg font-semibold text-foreground">Key rationale</h2>
            <ul className="list-disc pl-5 space-y-1.5 text-sm text-foreground">
              {(decision.rationale ?? []).map((item, i) => (
                <li key={i}>{item}</li>
              ))}
            </ul>
          </Card>
        </TabsContent>

        <TabsContent value="reasoning" className="space-y-4">
          <Card className="p-5 space-y-5">
            <ReasoningChain steps={reasoningSteps} />
            <div className="space-y-2.5 pt-2 border-t border-border dark:border-slate-700">
              <h3 className="text-sm font-semibold text-foreground">Options considered</h3>
              {(decision.options_considered ?? []).length === 0 ? (
                <p className="text-xs text-muted-foreground">No rejected alternatives recorded.</p>
              ) : (
                <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                  {decision.options_considered.map((opt, idx) => (
                    <div
                      key={idx}
                      className="rounded-card border border-border p-3.5 text-sm dark:border-slate-700"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-semibold text-foreground">{opt.name}</span>
                        <span className="font-mono text-xs text-muted-foreground">
                          {opt.selected ? 'Selected' : 'Rejected'}
                        </span>
                      </div>
                      {opt.rejected_because && (
                        <p className="mt-1 text-xs text-muted-foreground">{opt.rejected_because}</p>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          </Card>
        </TabsContent>

        <TabsContent value="evidence" className="space-y-3">
          {(decision.evidence ?? []).length === 0 ? (
            <Card className="p-6 text-sm text-muted-foreground">No evidence spans linked.</Card>
          ) : (
            decision.evidence.map((ev, idx) =>
              isRestrictedEvidence(ev) ? (
                <Card
                  key={`restricted-${idx}`}
                  className="p-4 flex flex-wrap items-center justify-between gap-2 bg-muted/40 dark:bg-slate-800/40"
                >
                  <RestrictedChip label={ev.label || 'Restricted source'} />
                  <span className="inline-flex items-center gap-1.5 text-xs text-muted-foreground">
                    <Lock className="h-3.5 w-3.5" aria-hidden="true" />
                    Source content is hidden under workspace access controls.
                  </span>
                </Card>
              ) : (
                <Card key={`${ev.source_id}-${idx}`} className="p-4 space-y-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <SourceChip source={ev.source} />
                      <span className="font-mono text-xs text-muted-foreground">
                        {ev.channel_or_subject || ev.source_id}
                      </span>
                    </div>
                    {ev.timestamp && (
                      <span className="font-mono text-xs text-muted-foreground">
                        {ev.timestamp}
                      </span>
                    )}
                  </div>
                  {ev.snippet && (
                    <p className="text-sm text-foreground leading-relaxed">“{ev.snippet}”</p>
                  )}
                  <div className="flex items-center justify-between text-xs">
                    <span className="text-muted-foreground">
                      {ev.author || 'Source participant'}
                      {ev.span ? ` · span [${ev.span[0]}, ${ev.span[1]}]` : ''}
                    </span>
                    <div className="flex items-center gap-3">
                      <Link
                        to={`/inspector?decision_id=${encodeURIComponent(decision.id)}&source_id=${encodeURIComponent(ev.source_id)}`}
                        className="font-medium text-deep-teal hover:underline dark:text-[#419DA8]"
                      >
                        Open in Source Inspector
                      </Link>
                      {ev.url && (
                        <a
                          href={ev.url}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-1 text-muted-foreground hover:text-foreground"
                        >
                          <span>Original</span>
                          <ExternalLink className="h-3 w-3" aria-hidden="true" />
                        </a>
                      )}
                    </div>
                  </div>
                </Card>
              ),
            )
          )}
        </TabsContent>

        <TabsContent value="dependencies" className="space-y-3">
          <Card className="p-5 space-y-3">
            <h2 className="text-lg font-semibold text-foreground">
              Downstream &amp; upstream dependencies
            </h2>
            {(decision.dependencies ?? []).length === 0 ? (
              <p className="text-sm text-muted-foreground">
                No dependencies linked yet. View the full neighborhood in Knowledge Graph or run
                Impact Analysis.
              </p>
            ) : (
              <div className="divide-y divide-border dark:divide-slate-700">
                {decision.dependencies!.map((dep) => (
                  <div key={dep.id} className="flex items-center justify-between py-2.5 text-sm">
                    <div>
                      <span className="font-medium text-foreground">{dep.title}</span>
                      <span className="ml-2 font-mono text-xs text-muted-foreground">
                        {dep.relation}
                      </span>
                    </div>
                    <Button asChild size="sm" variant="outline">
                      <Link to={`/impact?entity_id=${encodeURIComponent(dep.id)}`}>
                        Impact Analysis
                      </Link>
                    </Button>
                  </div>
                ))}
              </div>
            )}
          </Card>
        </TabsContent>

        <TabsContent value="history">
          <Card className="p-5 space-y-3">
            <h2 className="text-lg font-semibold text-foreground">Audit history</h2>
            {(decision.history ?? []).length === 0 ? (
              <p className="text-sm text-muted-foreground">
                Extracted on {decision.decided_at}. Future approvals, edits, and supersessions are
                recorded here.
              </p>
            ) : (
              <ol className="space-y-2.5 text-sm">
                {decision.history!.map((h) => (
                  <li key={h.id} className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-2 last:border-0 dark:border-slate-700">
                    <span>
                      <strong>{h.actor}</strong> — {h.action}
                      {h.details ? ` (${h.details})` : ''}
                    </span>
                    <span className="font-mono text-xs text-muted-foreground">{h.timestamp}</span>
                  </li>
                ))}
              </ol>
            )}
          </Card>
        </TabsContent>
      </Tabs>

      {/* Edit Decision Modal */}
      <Dialog open={editOpen} onOpenChange={setEditOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Edit decision</DialogTitle>
            <DialogDescription>
              Updates decision record via PATCH /decisions/{id}.
            </DialogDescription>
          </DialogHeader>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              patchMutation.mutate({
                action: 'edit',
                title: editTitle,
                summary: editSummary,
              });
            }}
            className="space-y-4"
          >
            <div className="space-y-1.5">
              <label htmlFor="edit-title" className="text-xs font-medium">
                Title
              </label>
              <Input
                id="edit-title"
                value={editTitle}
                onChange={(e) => setEditTitle(e.target.value)}
              />
            </div>
            <div className="space-y-1.5">
              <label htmlFor="edit-summary" className="text-xs font-medium">
                Summary
              </label>
              <textarea
                id="edit-summary"
                rows={4}
                value={editSummary}
                onChange={(e) => setEditSummary(e.target.value)}
                className="w-full rounded-input border border-input bg-card px-3 py-2 text-sm text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-deep-teal dark:border-slate-700"
              />
            </div>
            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" onClick={() => setEditOpen(false)}>
                Cancel
              </Button>
              <Button type="submit" disabled={patchMutation.isPending}>
                Save changes
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>

      {/* Feedback Dialog */}
      <Dialog open={feedbackOpen} onOpenChange={setFeedbackOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Flag decision as disputed</DialogTitle>
            <DialogDescription>Marks this decision as disputed via PATCH /decisions/{id}.</DialogDescription>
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
              placeholder="What is wrong with this extracted decision?"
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
                Flag disputed
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}

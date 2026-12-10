import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  Bot,
  Cable,
  CheckCircle2,
  MessageSquareText,
  Sparkles,
} from 'lucide-react';
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip as RechartsTooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { orgMindApi } from '@/api/client';
import { DecisionCard } from '@/components/shared/DecisionCard';
import { ApiErrorState, EmptyState } from '@/components/shared/EmptyState';
import { ReviewQueueItemCard } from '@/components/shared/ReviewQueueItem';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { useAuthStore } from '@/store/authStore';
import type { ReviewQueueItem } from '@/types/orgmind';

export function DashboardPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const user = useAuthStore((s) => s.user);
  const canEdit = useAuthStore((s) => s.hasCapability('verify_and_edit_decisions'));
  const [focusedIndex, setFocusedIndex] = useState<number>(0);

  const decisionsQuery = useQuery({
    queryKey: ['decisions'],
    queryFn: () => orgMindApi.getDecisions(),
    retry: false,
  });

  const sourcesQuery = useQuery({
    queryKey: ['sources'],
    queryFn: orgMindApi.getSources,
    retry: false,
  });

  const reviewQuery = useQuery({
    queryKey: ['review-queue'],
    queryFn: orgMindApi.getReviewQueue,
    retry: false,
  });

  const agentsQuery = useQuery({
    queryKey: ['agents-status'],
    queryFn: orgMindApi.getAgentsStatus,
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
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['review-queue'] });
      void queryClient.invalidateQueries({ queryKey: ['decisions'] });
    },
  });

  const reviewItems = reviewQuery.data ?? [];

  // Keyboard shortcuts for Review Queue: A = approve, E = edit, R = reject (design.md §8)
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === 'INPUT' ||
          target.tagName === 'TEXTAREA' ||
          target.isContentEditable)
      ) {
        return;
      }
      if (!canEdit || reviewItems.length === 0) return;
      const item = reviewItems[focusedIndex] ?? reviewItems[0];
      if (!item) return;

      const key = e.key.toLowerCase();
      if (key === 'a') {
        e.preventDefault();
        patchMutation.mutate({ decisionId: item.decision_id, action: 'approve' });
      } else if (key === 'r') {
        e.preventDefault();
        patchMutation.mutate({ decisionId: item.decision_id, action: 'reject' });
      } else if (key === 'e') {
        e.preventDefault();
        navigate(`/decisions/${encodeURIComponent(item.decision_id)}`);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [canEdit, focusedIndex, navigate, patchMutation, reviewItems]);

  const decisions = decisionsQuery.data ?? [];
  const sources = sourcesQuery.data ?? [];
  const connectedSources = sources.filter((s) => s.status === 'connected').length;
  const conflictCount = decisions.filter((d) => d.status === 'disputed').length;

  // Derive chart series directly from real decisions grouped by date
  const chartData = Object.entries(
    decisions.reduce<Record<string, number>>((acc, d) => {
      const day = d.decided_at?.slice(0, 10) || 'Unknown';
      acc[day] = (acc[day] ?? 0) + 1;
      return acc;
    }, {}),
  )
    .sort(([a], [b]) => a.localeCompare(b))
    .reduce<Array<{ date: string; total: number }>>((arr, [date, count]) => {
      const prev = arr.length ? arr[arr.length - 1].total : 0;
      arr.push({ date, total: prev + count });
      return arr;
    }, []);

  const firstName = user?.name?.split(' ')[0] || 'there';
  const hasAnyError =
    decisionsQuery.isError && sourcesQuery.isError && reviewQuery.isError && agentsQuery.isError;

  const handleEditReview = (item: ReviewQueueItem) => {
    navigate(`/decisions/${encodeURIComponent(item.decision_id)}`);
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-[28px] font-semibold tracking-tight text-foreground">
            Good morning, {firstName}
          </h1>
          <p className="text-sm text-muted-foreground">
            Organizational decisions, low-confidence reviews, and pipeline health.
          </p>
        </div>
        <Button variant="coral" onClick={() => navigate('/ask')}>
          <Sparkles className="h-4 w-4" aria-hidden="true" />
          <span>Ask OrgMind</span>
        </Button>
      </div>

      {hasAnyError && (
        <ApiErrorState
          title="Backend services unreachable"
          error={decisionsQuery.error}
          onRetry={() => {
            void decisionsQuery.refetch();
            void sourcesQuery.refetch();
            void reviewQuery.refetch();
            void agentsQuery.refetch();
          }}
        />
      )}

      {/* Stat Cards */}
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Card className="p-4 space-y-1">
          <div className="flex items-center justify-between text-xs text-muted-foreground">
            <span>Decisions captured</span>
            <CheckCircle2 className="h-4 w-4 text-deep-teal" aria-hidden="true" />
          </div>
          {decisionsQuery.isLoading ? (
            <Skeleton className="h-7 w-20" />
          ) : (
            <p className="text-2xl font-semibold text-foreground">{decisions.length}</p>
          )}
        </Card>

        <Card className="p-4 space-y-1">
          <div className="flex items-center justify-between text-xs text-muted-foreground">
            <span>Sources synced</span>
            <Cable className="h-4 w-4 text-verified" aria-hidden="true" />
          </div>
          {sourcesQuery.isLoading ? (
            <Skeleton className="h-7 w-20" />
          ) : (
            <p className="text-2xl font-semibold text-foreground">
              {connectedSources} / {sources.length}
            </p>
          )}
        </Card>

        <Card className="p-4 space-y-1">
          <div className="flex items-center justify-between text-xs text-muted-foreground">
            <span>Open conflicts</span>
            <AlertTriangle className="h-4 w-4 text-conflict" aria-hidden="true" />
          </div>
          {decisionsQuery.isLoading ? (
            <Skeleton className="h-7 w-16" />
          ) : (
            <p className="text-2xl font-semibold text-foreground">{conflictCount}</p>
          )}
        </Card>

        <Card className="p-4 space-y-1">
          <div className="flex items-center justify-between text-xs text-muted-foreground">
            <span>Needs review</span>
            <MessageSquareText className="h-4 w-4 text-needs-review" aria-hidden="true" />
          </div>
          {reviewQuery.isLoading ? (
            <Skeleton className="h-7 w-16" />
          ) : (
            <p className="text-2xl font-semibold text-foreground">{reviewItems.length}</p>
          )}
        </Card>
      </div>

      {/* Main 2-column desktop grid */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        {/* Left 2 columns: Knowledge Growth Chart + Recent Decisions */}
        <div className="space-y-6 lg:col-span-2">
          <Card className="p-5 space-y-4">
            <div className="flex items-center justify-between">
              <h2 className="text-lg font-semibold text-foreground">
                Knowledge captured over time
              </h2>
              <span className="font-mono text-xs text-muted-foreground">
                Cumulative decisions
              </span>
            </div>

            {decisionsQuery.isLoading ? (
              <Skeleton className="h-52 w-full" />
            ) : chartData.length === 0 ? (
              <p className="py-12 text-center text-sm text-muted-foreground">
                Connect a source and sync items to populate knowledge growth over time.
              </p>
            ) : (
              <div className="h-52 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <AreaChart data={chartData}>
                    <defs>
                      <linearGradient id="orgTeal" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="5%" stopColor="#0E7C86" stopOpacity={0.35} />
                        <stop offset="95%" stopColor="#0E7C86" stopOpacity={0} />
                      </linearGradient>
                    </defs>
                    <CartesianGrid strokeDasharray="3 3" strokeOpacity={0.25} />
                    <XAxis dataKey="date" tick={{ fontSize: 11 }} />
                    <YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
                    <RechartsTooltip />
                    <Area
                      type="monotone"
                      dataKey="total"
                      stroke="#0E7C86"
                      strokeWidth={2}
                      fill="url(#orgTeal)"
                    />
                  </AreaChart>
                </ResponsiveContainer>
              </div>
            )}
          </Card>

          <section className="space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="text-lg font-semibold text-foreground">Recent decisions</h2>
              <Link
                to="/decisions"
                className="text-xs font-medium text-deep-teal hover:underline dark:text-[#419DA8]"
              >
                View all
              </Link>
            </div>

            {decisionsQuery.isLoading ? (
              <div className="space-y-3">
                <Skeleton className="h-24 w-full" />
                <Skeleton className="h-24 w-full" />
              </div>
            ) : decisions.length === 0 ? (
              <EmptyState
                title="No decisions extracted yet"
                description="Connect Slack, Gmail, or Drive in Sources to begin passive decision extraction."
              />
            ) : (
              <div className="space-y-3">
                {decisions.slice(0, 5).map((d) => (
                  <DecisionCard key={d.id} decision={d} />
                ))}
              </div>
            )}
          </section>
        </div>

        {/* Right column: Needs review + Agent activity */}
        <div className="space-y-6">
          <Card className="p-5 space-y-4">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <h2 className="text-lg font-semibold text-foreground">Needs review</h2>
                <Badge variant="needsReview" className="font-mono">
                  {reviewItems.length}
                </Badge>
              </div>
              <span className="text-xs text-muted-foreground">Low confidence</span>
            </div>

            {reviewQuery.isLoading ? (
              <Skeleton className="h-32 w-full" />
            ) : reviewItems.length === 0 ? (
              <p className="text-xs text-muted-foreground">
                No low-confidence decisions currently waiting for review.
              </p>
            ) : (
              <div className="space-y-3">
                {reviewItems.map((item, idx) => (
                  <ReviewQueueItemCard
                    key={item.id}
                    item={item}
                    focused={idx === focusedIndex}
                    canEdit={canEdit}
                    isSubmitting={patchMutation.isPending}
                    onFocus={() => setFocusedIndex(idx)}
                    onApprove={(it) =>
                      patchMutation.mutate({ decisionId: it.decision_id, action: 'approve' })
                    }
                    onEdit={handleEditReview}
                    onReject={(it) =>
                      patchMutation.mutate({ decisionId: it.decision_id, action: 'reject' })
                    }
                  />
                ))}
              </div>
            )}
          </Card>

          <Card className="p-5 space-y-4">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <span className="h-2.5 w-2.5 rounded-full bg-verified" aria-hidden="true" />
                <h2 className="text-lg font-semibold text-foreground">Agent activity</h2>
              </div>
              <Link
                to="/agents"
                className="font-mono text-xs text-deep-teal hover:underline dark:text-[#419DA8]"
              >
                Monitor →
              </Link>
            </div>

            {agentsQuery.isLoading ? (
              <Skeleton className="h-28 w-full" />
            ) : !agentsQuery.data?.logs?.length ? (
              <p className="text-xs text-muted-foreground">
                No recent pipeline logs reported by GET /agents/status.
              </p>
            ) : (
              <ol className="space-y-3">
                {agentsQuery.data.logs.slice(0, 4).map((log) => (
                  <li key={log.id} className="flex items-start gap-2.5">
                    <span className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-md bg-deep-teal/10 text-deep-teal dark:text-[#419DA8]">
                      <Bot className="h-4 w-4" aria-hidden="true" />
                    </span>
                    <div className="min-w-0">
                      <p className="text-xs text-foreground">{log.message}</p>
                      <span className="font-mono text-[11px] text-muted-foreground">
                        {log.agent} · {log.timestamp}
                      </span>
                    </div>
                  </li>
                ))}
              </ol>
            )}
          </Card>
        </div>
      </div>
    </div>
  );
}

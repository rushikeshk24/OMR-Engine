import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { ArrowRight, Calendar, List, X } from 'lucide-react';
import { orgMindApi } from '@/api/client';
import { DecisionStatusBadge } from '@/components/shared/DecisionCard';
import { ApiErrorState, EmptyState } from '@/components/shared/EmptyState';
import { SourceChip } from '@/components/shared/SourceChip';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { Skeleton } from '@/components/ui/skeleton';
import { normalizeConfidence } from '@/components/shared/ConfidenceBadge';
import { isRestrictedEvidence, type Decision, type EvidenceItem } from '@/types/orgmind';

export function DecisionExplorerPage() {
  const [view, setView] = useState<'table' | 'timeline'>('table');
  const [q, setQ] = useState('');
  const [dateRange, setDateRange] = useState('all');
  const [status, setStatus] = useState('all');
  const [source, setSource] = useState('all');
  const [tag, setTag] = useState('all');
  const [drawerDecision, setDrawerDecision] = useState<Decision | null>(null);

  const { data: rawDecisions = [], isLoading, isError, error, refetch } = useQuery({
    queryKey: ['decisions', { q, status, tag }],
    queryFn: () =>
      orgMindApi.getDecisions({
        q: q.trim() || undefined,
        status,
        tag,
      }),
    retry: false,
  });

  const decisions = rawDecisions.filter((d) => {
    if (source !== 'all') {
      const hasSource = (d.evidence ?? [])
        .filter((e): e is EvidenceItem => !isRestrictedEvidence(e))
        .some((e) => e.source?.toLowerCase() === source);
      if (!hasSource) return false;
    }
    if (dateRange !== 'all' && d.decided_at) {
      const days = dateRange === '7d' ? 7 : dateRange === '30d' ? 30 : 90;
      const parsed = Date.parse(d.decided_at);
      if (!Number.isNaN(parsed)) {
        const cutoff = Date.now() - days * 86_400_000;
        if (parsed < cutoff) return false;
      }
    }
    return true;
  });

  const allTags = Array.from(new Set(rawDecisions.flatMap((d) => d.tags ?? [])));

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-[28px] font-semibold tracking-tight text-foreground">
            Decision Explorer
          </h1>
          <p className="text-sm text-muted-foreground">
            Browse every captured organizational decision, its reasoning chain, and evidence.
          </p>
        </div>

        <div className="inline-flex rounded-md border border-border bg-card p-1 dark:border-slate-700">
          <Button
            type="button"
            size="sm"
            variant={view === 'table' ? 'default' : 'ghost'}
            onClick={() => setView('table')}
          >
            <List className="h-4 w-4" aria-hidden="true" />
            <span>Table</span>
          </Button>
          <Button
            type="button"
            size="sm"
            variant={view === 'timeline' ? 'default' : 'ghost'}
            onClick={() => setView('timeline')}
          >
            <Calendar className="h-4 w-4" aria-hidden="true" />
            <span>Timeline</span>
          </Button>
        </div>
      </div>

      {/* Filters */}
      <Card className="grid grid-cols-1 gap-3 p-4 sm:grid-cols-2 lg:grid-cols-5">
        <Input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Filter by title or keyword..."
          aria-label="Search decisions"
        />

        <Select value={dateRange} onValueChange={setDateRange}>
          <SelectTrigger aria-label="Filter by date range">
            <SelectValue placeholder="Date range" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all">All dates</SelectItem>
            <SelectItem value="7d">Last 7 days</SelectItem>
            <SelectItem value="30d">Last 30 days</SelectItem>
            <SelectItem value="90d">Last 90 days</SelectItem>
          </SelectContent>
        </Select>

        <Select value={status} onValueChange={setStatus}>
          <SelectTrigger aria-label="Filter by status">
            <SelectValue placeholder="Status" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all">All statuses</SelectItem>
            <SelectItem value="active">Active (Verified)</SelectItem>
            <SelectItem value="needs_review">Needs review</SelectItem>
            <SelectItem value="disputed">Disputed</SelectItem>
            <SelectItem value="superseded">Superseded</SelectItem>
          </SelectContent>
        </Select>

        <Select value={source} onValueChange={setSource}>
          <SelectTrigger aria-label="Filter by source">
            <SelectValue placeholder="Source" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all">All sources</SelectItem>
            <SelectItem value="slack">Slack</SelectItem>
            <SelectItem value="gmail">Gmail</SelectItem>
            <SelectItem value="drive">Docs / Drive</SelectItem>
            <SelectItem value="meetings">Meetings</SelectItem>
          </SelectContent>
        </Select>

        <Select value={tag} onValueChange={setTag}>
          <SelectTrigger aria-label="Filter by topic tag">
            <SelectValue placeholder="Topic tag" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all">All tags</SelectItem>
            {allTags.map((t) => (
              <SelectItem key={t} value={t}>
                {t}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </Card>

      {isLoading ? (
        <div className="space-y-3">
          <Skeleton className="h-14 w-full" />
          <Skeleton className="h-14 w-full" />
          <Skeleton className="h-14 w-full" />
        </div>
      ) : isError ? (
        <ApiErrorState
          title="Could not load decisions from GET /decisions"
          error={error}
          onRetry={refetch}
        />
      ) : decisions.length === 0 ? (
        <EmptyState
          title="No matching decisions found"
          description="Try clearing your active filters or connect a source to ingest decisions."
        />
      ) : view === 'table' ? (
        <Card className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-border bg-slate-50/70 text-xs uppercase text-muted-foreground dark:border-slate-700 dark:bg-slate-800/50">
              <tr>
                <th className="px-4 py-3 font-medium">Decision title</th>
                <th className="px-4 py-3 font-medium">Owner</th>
                <th className="px-4 py-3 font-medium">Date</th>
                <th className="px-4 py-3 font-medium">Sources</th>
                <th className="px-4 py-3 font-medium">Status</th>
                <th className="px-4 py-3 font-medium text-right">Confidence</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border dark:divide-slate-700">
              {decisions.map((d) => {
                const uniqueSources = Array.from(
                  new Set(
                    (d.evidence ?? [])
                      .filter((e): e is EvidenceItem => !isRestrictedEvidence(e))
                      .map((e) => e.source)
                  )
                );
                return (
                  <tr
                    key={d.id}
                    onClick={() => setDrawerDecision(d)}
                    className="cursor-pointer transition-colors hover:bg-muted/50"
                  >
                    <td className="px-4 py-3">
                      <div className="font-semibold text-foreground">{d.title}</div>
                      <div className="mt-1 flex flex-wrap gap-1">
                        {(d.tags ?? []).map((t) => (
                          <span
                            key={t}
                            className="rounded-sm bg-muted px-1.5 py-0.5 text-[11px] text-muted-foreground"
                          >
                            {t}
                          </span>
                        ))}
                      </div>
                    </td>
                    <td className="px-4 py-3 text-muted-foreground">
                      {d.decided_by?.join(', ') || '—'}
                    </td>
                    <td className="px-4 py-3 font-mono text-xs text-muted-foreground">
                      {d.decided_at}
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex flex-wrap gap-1">
                        {uniqueSources.slice(0, 2).map((s) => (
                          <SourceChip key={s} source={s} />
                        ))}
                      </div>
                    </td>
                    <td className="px-4 py-3">
                      <DecisionStatusBadge status={d.status} />
                    </td>
                    <td className="px-4 py-3 text-right font-mono text-xs font-semibold">
                      {normalizeConfidence(d.confidence)}%
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </Card>
      ) : (
        <div className="relative space-y-4 border-l-2 border-deep-teal/30 pl-6 ml-3">
          {decisions.map((d) => (
            <Card
              key={d.id}
              onClick={() => setDrawerDecision(d)}
              className="relative cursor-pointer p-4 transition-shadow hover:shadow-md"
            >
              <span
                className="absolute -left-[31px] top-5 h-3 w-3 rounded-full border-2 border-white bg-deep-teal"
                aria-hidden="true"
              />
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-mono text-xs text-muted-foreground">{d.decided_at}</span>
                <DecisionStatusBadge status={d.status} confidence={d.confidence} />
              </div>
              <h3 className="mt-1 text-base font-semibold text-foreground">{d.title}</h3>
              <p className="mt-1 text-xs text-muted-foreground line-clamp-2">{d.summary}</p>
            </Card>
          ))}
        </div>
      )}

      {/* Quick Detail Drawer */}
      {drawerDecision && (
        <div
          className="fixed inset-0 z-50 flex justify-end bg-slate-950/40"
          onClick={() => setDrawerDecision(null)}
        >
          <aside
            aria-label="Decision quick preview"
            onClick={(e) => e.stopPropagation()}
            className="flex h-full w-full max-w-md flex-col justify-between overflow-y-auto border-l border-border bg-card p-6 shadow-2xl dark:border-slate-700"
          >
            <div className="space-y-5">
              <div className="flex items-start justify-between gap-3">
                <div className="space-y-1">
                  <span className="font-mono text-xs text-muted-foreground">
                    {drawerDecision.id} · {drawerDecision.decided_at}
                  </span>
                  <h2 className="text-xl font-semibold text-foreground">{drawerDecision.title}</h2>
                </div>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  onClick={() => setDrawerDecision(null)}
                  aria-label="Close drawer"
                >
                  <X className="h-4 w-4" />
                </Button>
              </div>

              <DecisionStatusBadge
                status={drawerDecision.status}
                confidence={drawerDecision.confidence}
              />

              <section className="space-y-1.5">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                  Decision summary
                </h3>
                <p className="text-sm text-foreground leading-relaxed">{drawerDecision.summary}</p>
              </section>

              <section className="space-y-1.5">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                  Why it was made
                </h3>
                <ul className="list-disc pl-4 space-y-1 text-sm text-foreground">
                  {(drawerDecision.rationale ?? []).map((r, i) => (
                    <li key={i}>{r}</li>
                  ))}
                </ul>
              </section>

              <section className="space-y-1.5">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                  Alternatives rejected
                </h3>
                <div className="space-y-2">
                  {(drawerDecision.options_considered ?? []).map((opt, i) => (
                    <div
                      key={i}
                      className="rounded-md border border-border p-2.5 text-xs dark:border-slate-700"
                    >
                      <span className="font-semibold text-foreground">{opt.name}</span>
                      {opt.rejected_because && (
                        <p className="mt-0.5 text-muted-foreground">{opt.rejected_because}</p>
                      )}
                    </div>
                  ))}
                </div>
              </section>
            </div>

            <div className="pt-6 border-t border-border mt-6 dark:border-slate-700">
              <Button asChild className="w-full">
                <Link to={`/decisions/${encodeURIComponent(drawerDecision.id)}`}>
                  <span>Open full decision detail</span>
                  <ArrowRight className="h-4 w-4" aria-hidden="true" />
                </Link>
              </Button>
            </div>
          </aside>
        </div>
      )}
    </div>
  );
}

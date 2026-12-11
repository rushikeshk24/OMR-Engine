import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useMutation, useQuery } from '@tanstack/react-query';
import {
  Bell,
  CheckCircle2,
  Download,
  FileText,
  Layers,
  Users,
} from 'lucide-react';
import { orgMindApi } from '@/api/client';
import { ApiErrorState, EmptyState } from '@/components/shared/EmptyState';
import { ImpactBadge } from '@/components/shared/ImpactBadge';
import { Badge } from '@/components/ui/badge';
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
import type { ImpactAffectedItem, ImpactReport } from '@/types/orgmind';

export function ImpactAnalysisPage() {
  const [searchParams] = useSearchParams();
  const initialEntity = searchParams.get('entity_id') ?? '';

  const [entityId, setEntityId] = useState(initialEntity);
  const [depth, setDepth] = useState(2);
  const [report, setReport] = useState<ImpactReport | null>(null);
  const [notified, setNotified] = useState(false);

  const decisionsQuery = useQuery({
    queryKey: ['decisions'],
    queryFn: () => orgMindApi.getDecisions(),
    retry: false,
  });

  const graphNodesQuery = useQuery({
    queryKey: ['impact-graph-entities'],
    queryFn: () => orgMindApi.getGraph('', 1),
    retry: false,
  });

  const impactMutation = useMutation({
    mutationFn: ({ id, hops }: { id: string; hops: number }) =>
      orgMindApi.runImpactAnalysis(id, hops),
    onSuccess: (data) => {
      setReport(data);
      setNotified(false);
    },
  });

  useEffect(() => {
    if (initialEntity) {
      impactMutation.mutate({ id: initialEntity, hops: depth });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const exportCsv = () => {
    if (!report) return;
    const rows = [
      ...report.affected_decisions,
      ...report.affected_teams,
      ...report.affected_documents,
      ...report.affected_integrations,
    ];
    const csvLines = [
      'Category,ID,Name,Risk,Relation,Owner',
      ...rows.map(
        (r) =>
          `"${r.category}","${r.id}","${r.name.replace(/"/g, '""')}","${r.risk}","${r.relation}","${r.owner ?? ''}"`,
      ),
    ];
    const blob = new Blob([csvLines.join('\n')], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `orgmind-impact-${report.entity_id}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const renderSection = (
    title: string,
    items: ImpactAffectedItem[],
    Icon: typeof FileText,
  ) => (
    <Card className="p-5 space-y-3">
      <div className="flex items-center justify-between">
        <h3 className="flex items-center gap-2 text-base font-semibold text-foreground">
          <Icon className="h-4 w-4 text-deep-teal" aria-hidden="true" />
          <span>
            {title} ({items.length})
          </span>
        </h3>
      </div>
      {items.length === 0 ? (
        <p className="text-xs text-muted-foreground">No affected items in this category.</p>
      ) : (
        <div className="divide-y divide-border dark:divide-slate-700">
          {items.map((item) => (
            <div key={item.id} className="space-y-1.5 py-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="space-y-0.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <p className="text-sm font-medium text-foreground">{item.name}</p>
                    {item.impact_type && (
                      <Badge variant="outline" className="font-mono text-[10px] capitalize">
                        {item.impact_type} · {item.hop_distance ?? 1}h
                      </Badge>
                    )}
                    {item.is_inferred && (
                      <Badge variant="secondary" className="font-mono text-[10px]">
                        inferred
                      </Badge>
                    )}
                  </div>
                  <p className="font-mono text-xs text-muted-foreground">
                    {item.relation}
                    {item.owner ? ` · Owner: ${item.owner}` : ''}
                  </p>
                </div>
                <ImpactBadge risk={item.risk} score={item.risk_score} />
              </div>
              {item.explanation && (
                <p className="text-xs text-muted-foreground">{item.explanation}</p>
              )}
              {item.supporting_references && item.supporting_references.length > 0 && (
                <div className="flex flex-wrap gap-2 pt-0.5">
                  {item.supporting_references.map((ref, idx) => (
                    <Link
                      key={`${ref.source_id}-${idx}`}
                      to={`/inspector?source_id=${encodeURIComponent(ref.source_id)}`}
                      className="font-mono text-[11px] text-deep-teal hover:underline"
                    >
                      [{ref.source}:{ref.source_id}]
                    </Link>
                  ))}
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </Card>
  );

  const decisionOptions = decisionsQuery.data ?? [];
  const entityOptions = [
    ...decisionOptions.map((d) => ({ id: d.id, label: `Decision: ${d.title}` })),
    ...(graphNodesQuery.data?.nodes ?? [])
      .filter((n) => n.type !== 'decision')
      .map((n) => ({ id: n.id, label: `${n.type}: ${n.label}` })),
  ];

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-[28px] font-semibold tracking-tight text-foreground">
            What breaks if we change this?
          </h1>
          <p className="text-sm text-muted-foreground">
            Traverse Neo4j DEPENDS_ON and ABOUT edges to score blast radius before changing a
            feature, vendor, or decision.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={!report}
            onClick={() => setNotified(true)}
          >
            <Bell className="h-4 w-4" aria-hidden="true" />
            <span>Notify owners</span>
          </Button>
          <Button type="button" variant="outline" size="sm" disabled={!report} onClick={exportCsv}>
            <Download className="h-4 w-4" aria-hidden="true" />
            <span>Export CSV</span>
          </Button>
        </div>
      </div>

      {/* Entity Selection Form */}
      <Card className="p-4">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (entityId.trim()) {
              impactMutation.mutate({ id: entityId.trim(), hops: depth });
            }
          }}
          className="grid grid-cols-1 gap-3 md:grid-cols-4"
        >
          <div className="md:col-span-2 flex flex-col gap-2 sm:flex-row">
            {entityOptions.length > 0 && (
              <Select value={entityId} onValueChange={setEntityId}>
                <SelectTrigger aria-label="Select decision or entity">
                  <SelectValue placeholder="Choose a decision, feature, or vendor..." />
                </SelectTrigger>
                <SelectContent>
                  {entityOptions.map((opt) => (
                    <SelectItem key={opt.id} value={opt.id}>
                      {opt.label} ({opt.id})
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            )}
            <Input
              value={entityId}
              onChange={(e) => setEntityId(e.target.value)}
              placeholder="Or enter entity ID / name (e.g. Stripe Billing)..."
              aria-label="Entity ID for impact analysis"
            />
          </div>

          <Select value={String(depth)} onValueChange={(v) => setDepth(Number(v))}>
            <SelectTrigger aria-label="Traversal depth">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="1">Depth: 1 hop</SelectItem>
              <SelectItem value="2">Depth: 2 hops</SelectItem>
              <SelectItem value="3">Depth: 3 hops</SelectItem>
            </SelectContent>
          </Select>

          <Button type="submit" disabled={!entityId.trim() || impactMutation.isPending}>
            {impactMutation.isPending ? 'Analyzing...' : 'Run Impact Analysis'}
          </Button>
        </form>
      </Card>

      {notified && (
        <div role="status" className="rounded-md border border-verified/30 bg-verified-tint px-4 py-2.5 text-xs text-on-verified-tint">
          Owner notification summary prepared for affected teams.
        </div>
      )}

      {impactMutation.isPending ? (
        <div className="space-y-4">
          <Skeleton className="h-28 w-full" />
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            <Skeleton className="h-44 w-full" />
            <Skeleton className="h-44 w-full" />
          </div>
        </div>
      ) : impactMutation.isError ? (
        <ApiErrorState
          title="Impact analysis failed (POST /impact)"
          error={impactMutation.error}
          onRetry={() => entityId && impactMutation.mutate({ id: entityId, hops: depth })}
        />
      ) : !report ? (
        <EmptyState
          title="Select an entity to analyze impact"
          description="Choose a decision, feature, or vendor above to compute downstream dependency risk via POST /impact."
          actionLabel="Browse Decisions"
          actionTo="/decisions"
        />
      ) : (
        <div className="space-y-5">
          <Card className="flex flex-wrap items-center justify-between gap-4 p-5">
            <div className="space-y-1">
              <div className="flex items-center gap-2">
                <h2 className="text-xl font-semibold text-foreground">{report.entity_name}</h2>
                <ImpactBadge risk={report.risk_level} score={report.risk_score} />
              </div>
              <p className="text-sm text-muted-foreground">{report.summary}</p>
            </div>
            <Button asChild size="sm" variant="outline">
              <Link to={`/graph?center=${encodeURIComponent(report.entity_id)}`}>
                Inspect in Knowledge Graph
              </Link>
            </Button>
          </Card>

          <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
            {renderSection('Affected Decisions', report.affected_decisions, CheckCircle2)}
            {renderSection('Affected Teams', report.affected_teams, Users)}
            {renderSection('Affected Documents', report.affected_documents, FileText)}
            {renderSection('Affected Integrations', report.affected_integrations, Layers)}
          </div>

          {/* Transparent Risk Scoring Breakdown */}
          {report.risk_factors && report.risk_factors.length > 0 && (
            <Card className="p-5 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-base font-semibold text-foreground">
                  Risk scoring breakdown
                </h3>
                <span className="font-mono text-xs text-muted-foreground">
                  Direct: {report.direct_impact_count ?? 0} · Indirect cascading:{' '}
                  {report.indirect_impact_count ?? 0}
                </span>
              </div>
              <div className="space-y-2.5">
                {report.risk_factors.map((f) => (
                  <div key={f.name} className="space-y-1 text-xs">
                    <div className="flex items-center justify-between">
                      <span className="font-mono font-medium text-foreground">{f.name}</span>
                      <span className="font-mono text-muted-foreground">
                        {(f.contribution * 100).toFixed(1)} pts (weight {(f.weight * 100).toFixed(0)}%)
                      </span>
                    </div>
                    <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted">
                      <div
                        className="h-full bg-deep-teal"
                        style={{ width: `${Math.round(f.raw_value * 100)}%` }}
                      />
                    </div>
                    <p className="text-muted-foreground">{f.description}</p>
                  </div>
                ))}
              </div>
            </Card>
          )}
        </div>
      )}
    </div>
  );
}

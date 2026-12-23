import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowRight, Play, RefreshCw, RotateCcw } from 'lucide-react';
import { orgMindApi } from '@/api/client';
import { ActiveModelBadge } from '@/components/ai/ConnectionHealth';
import { AgentNode } from '@/components/shared/AgentNode';
import { ApiErrorState, EmptyState } from '@/components/shared/EmptyState';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { useAuthStore } from '@/store/authStore';

export function AgentsMonitorPage() {
  const queryClient = useQueryClient();
  const canManageSources = useAuthStore((s) => s.hasCapability('manage_sources'));
  const [actionNotice, setActionNotice] = useState<string | null>(null);

  const { data, isLoading, isError, error, refetch, isFetching } = useQuery({
    queryKey: ['agents-status'],
    queryFn: orgMindApi.getAgentsStatus,
    refetchInterval: 15_000,
    retry: false,
  });

  const runsQuery = useQuery({
    queryKey: ['pipeline-runs'],
    queryFn: () => orgMindApi.listPipelineRuns(15),
    refetchInterval: 15_000,
    retry: false,
  });

  const preferencesQuery = useQuery({
    queryKey: ['ai-preferences'],
    queryFn: orgMindApi.getAIPreferences,
    retry: false,
  });

  const runAsyncMutation = useMutation({
    mutationFn: () => orgMindApi.runPipelineAsync(100, false),
    onSuccess: (res) => {
      setActionNotice(`Pipeline queued (run_id=${res.run_id}, task_id=${res.task_id}).`);
      void queryClient.invalidateQueries({ queryKey: ['pipeline-runs'] });
      void queryClient.invalidateQueries({ queryKey: ['agents-status'] });
    },
    onError: (err) => {
      setActionNotice(err instanceof Error ? err.message : 'Failed to enqueue pipeline.');
    },
  });

  const runSyncMutation = useMutation({
    mutationFn: () => orgMindApi.runPipelineSync(100, false),
    onSuccess: (res) => {
      setActionNotice(
        `Pipeline run ${res.id.slice(0, 8)} finished with status '${res.pipeline_status}'.`,
      );
      void queryClient.invalidateQueries({ queryKey: ['pipeline-runs'] });
      void queryClient.invalidateQueries({ queryKey: ['agents-status'] });
      void queryClient.invalidateQueries({ queryKey: ['decisions'] });
    },
    onError: (err) => {
      setActionNotice(err instanceof Error ? err.message : 'Pipeline execution failed.');
    },
  });

  const resumeMutation = useMutation({
    mutationFn: (runId: string) => orgMindApi.resumePipelineRun(runId),
    onSuccess: (res) => {
      setActionNotice(`Resumed run ${res.id.slice(0, 8)} (${res.pipeline_status}).`);
      void queryClient.invalidateQueries({ queryKey: ['pipeline-runs'] });
      void queryClient.invalidateQueries({ queryKey: ['agents-status'] });
    },
    onError: (err) => {
      setActionNotice(err instanceof Error ? err.message : 'Failed to resume pipeline run.');
    },
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-[28px] font-semibold tracking-tight text-foreground">
            Agents Monitor
          </h1>
          <p className="text-sm text-muted-foreground">
            Real-time health, throughput, and LangGraph orchestration runs across the pipeline.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {data?.pipeline_state && (
            <Badge
              variant={
                data.pipeline_state === 'running' || data.pipeline_state === 'operational'
                  ? 'verified'
                  : data.pipeline_state === 'paused' || data.pipeline_state === 'idle'
                    ? 'needsReview'
                    : 'conflict'
              }
              className="capitalize"
            >
              Pipeline: {data.pipeline_state}
            </Badge>
          )}
          {canManageSources && (
            <>
              <Button
                variant="outline"
                size="sm"
                disabled={runSyncMutation.isPending}
                onClick={() => runSyncMutation.mutate()}
              >
                <Play className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{runSyncMutation.isPending ? 'Running...' : 'Run sync'}</span>
              </Button>
              <Button
                size="sm"
                disabled={runAsyncMutation.isPending}
                onClick={() => runAsyncMutation.mutate()}
              >
                <Play className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{runAsyncMutation.isPending ? 'Queuing...' : 'Queue pipeline'}</span>
              </Button>
            </>
          )}
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              void refetch();
              void runsQuery.refetch();
            }}
            disabled={isFetching}
          >
            <RefreshCw className="h-4 w-4" aria-hidden="true" />
            <span>Refresh</span>
          </Button>
        </div>
      </div>

      {actionNotice && (
        <div role="status" className="rounded-md border border-border bg-card px-4 py-2 text-xs">
          {actionNotice}
        </div>
      )}

      {data &&
        (data.celery_worker_available !== undefined ||
          data.neo4j_available !== undefined ||
          data.chromadb_available !== undefined) && (
          <div className="flex flex-wrap items-center gap-2 text-xs font-mono">
            <Badge variant={data.celery_worker_available ? 'verified' : 'secondary'}>
              Celery Worker: {data.celery_worker_available ? 'Online' : 'Offline'}
            </Badge>
            <Badge variant={data.neo4j_available ? 'verified' : 'secondary'}>
              Neo4j: {data.neo4j_available ? 'Connected' : 'Unavailable'}
            </Badge>
            <Badge variant={data.chromadb_available ? 'verified' : 'secondary'}>
              ChromaDB: {data.chromadb_available ? 'Connected' : 'Unavailable'}
            </Badge>
            {data.total_items_ingested !== undefined && (
              <Badge variant="outline">Ingested items: {data.total_items_ingested}</Badge>
            )}
          </div>
        )}

      {isLoading ? (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {[1, 2, 3, 4].map((n) => (
            <Skeleton key={n} className="h-32 w-full rounded-card" />
          ))}
        </div>
      ) : isError ? (
        <ApiErrorState
          title="Could not load pipeline metrics from GET /agents/status"
          error={error}
          onRetry={refetch}
        />
      ) : !data ? (
        <EmptyState
          title="No pipeline telemetry available"
          description="Start the FastAPI backend and Celery workers to monitor agent throughput and latency."
          actionLabel="Go to Sources"
          actionTo="/sources"
        />
      ) : (
        <>
          <section className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-lg font-semibold text-foreground">Multi-agent pipeline</h2>
              <span className="font-mono text-xs text-muted-foreground">
                {data.agents.length} registered stages
              </span>
            </div>

            {preferencesQuery.data?.effective_models && (
              <div className="flex flex-wrap items-center gap-2">
                {Object.entries(preferencesQuery.data.effective_models).map(([cap, info]) => (
                  <ActiveModelBadge
                    key={cap}
                    providerId={info.provider_id}
                    modelId={info.model_id}
                    labelPrefix={cap.replace('_', ' ')}
                  />
                ))}
              </div>
            )}

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
              {data.agents.map((agent, idx) => (
                <div key={agent.id} className="relative flex items-stretch gap-2">
                  <AgentNode agent={agent} className="w-full" />
                  {idx < data.agents.length - 1 && (
                    <ArrowRight
                      className="hidden self-center text-muted-foreground lg:block shrink-0 h-4 w-4"
                      aria-hidden="true"
                    />
                  )}
                </div>
              ))}
            </div>
          </section>

          {/* Durable LangGraph Pipeline Runs (GET /pipeline/runs) */}
          {runsQuery.data && runsQuery.data.length > 0 && (
            <Card className="p-5 space-y-4">
              <h2 className="text-lg font-semibold text-foreground">Recent pipeline runs</h2>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-border text-muted-foreground dark:border-slate-700">
                    <tr>
                      <th className="py-2 pr-4 font-medium">Run ID</th>
                      <th className="py-2 pr-4 font-medium">Status</th>
                      <th className="py-2 pr-4 font-medium">Current Stage</th>
                      <th className="py-2 pr-4 font-medium">Items / Decisions</th>
                      <th className="py-2 font-medium text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border dark:divide-slate-700">
                    {runsQuery.data.map((run) => {
                      const canResume =
                        canManageSources &&
                        (run.pipeline_status === 'failed' || run.pipeline_status === 'partial_failed');
                      return (
                        <tr key={run.id}>
                          <td className="py-2.5 pr-4 font-mono text-muted-foreground">
                            {run.id.slice(0, 12)}
                          </td>
                          <td className="py-2.5 pr-4">
                            <Badge
                              variant={
                                run.pipeline_status === 'completed'
                                  ? 'verified'
                                  : run.pipeline_status === 'failed'
                                    ? 'conflict'
                                    : 'needsReview'
                              }
                              className="capitalize text-[10px]"
                            >
                              {run.pipeline_status}
                            </Badge>
                          </td>
                          <td className="py-2.5 pr-4 font-mono text-foreground">{run.current_stage}</td>
                          <td className="py-2.5 pr-4 font-mono text-muted-foreground">
                            {run.raw_item_ids.length} raw → {run.decision_ids.length} decisions
                          </td>
                          <td className="py-2.5 text-right">
                            {canResume && (
                              <Button
                                size="sm"
                                variant="outline"
                                disabled={resumeMutation.isPending}
                                onClick={() => resumeMutation.mutate(run.id)}
                              >
                                <RotateCcw className="h-3 w-3" aria-hidden="true" />
                                <span>Resume</span>
                              </Button>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </Card>
          )}

          <Card className="p-5 space-y-4">
            <h2 className="text-lg font-semibold text-foreground">Recent pipeline logs</h2>
            {data.logs.length === 0 ? (
              <p className="text-sm text-muted-foreground">No recent logs recorded.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-border text-muted-foreground dark:border-slate-700">
                    <tr>
                      <th className="py-2 pr-4 font-medium">Time</th>
                      <th className="py-2 pr-4 font-medium">Agent</th>
                      <th className="py-2 pr-4 font-medium">Level</th>
                      <th className="py-2 font-medium">Message</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border dark:divide-slate-700">
                    {data.logs.map((log) => (
                      <tr key={log.id}>
                        <td className="py-2.5 pr-4 font-mono text-muted-foreground whitespace-nowrap">
                          {log.timestamp}
                        </td>
                        <td className="py-2.5 pr-4 font-medium text-foreground whitespace-nowrap">
                          {log.agent}
                        </td>
                        <td className="py-2.5 pr-4">
                          <Badge
                            variant={
                              log.level === 'error'
                                ? 'conflict'
                                : log.level === 'warn'
                                  ? 'needsReview'
                                  : 'secondary'
                            }
                            className="font-mono uppercase text-[10px]"
                          >
                            {log.level}
                          </Badge>
                        </td>
                        <td className="py-2.5 text-foreground">{log.message}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </>
      )}
    </div>
  );
}

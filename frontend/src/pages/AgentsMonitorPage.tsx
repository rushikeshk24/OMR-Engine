import { useQuery } from '@tanstack/react-query';
import { ArrowRight, RefreshCw } from 'lucide-react';
import { orgMindApi } from '@/api/client';
import { AgentNode } from '@/components/shared/AgentNode';
import { ApiErrorState, EmptyState } from '@/components/shared/EmptyState';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';

export function AgentsMonitorPage() {
  const { data, isLoading, isError, error, refetch, isFetching } = useQuery({
    queryKey: ['agents-status'],
    queryFn: orgMindApi.getAgentsStatus,
    refetchInterval: 15_000,
    retry: false,
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-[28px] font-semibold tracking-tight text-foreground">
            Agents Monitor
          </h1>
          <p className="text-sm text-muted-foreground">
            Real-time health, throughput, and latency across the LangGraph multi-agent pipeline.
          </p>
        </div>

        <div className="flex items-center gap-2">
          {data?.pipeline_state && (
            <Badge
              variant={
                data.pipeline_state === 'running'
                  ? 'verified'
                  : data.pipeline_state === 'paused'
                    ? 'needsReview'
                    : 'conflict'
              }
              className="capitalize"
            >
              Pipeline: {data.pipeline_state}
            </Badge>
          )}
          <Button variant="outline" size="sm" onClick={() => refetch()} disabled={isFetching}>
            <RefreshCw className="h-4 w-4" aria-hidden="true" />
            <span>Refresh</span>
          </Button>
        </div>
      </div>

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
            <div className="flex items-center justify-between">
              <h2 className="text-lg font-semibold text-foreground">Multi-agent pipeline</h2>
              <span className="font-mono text-xs text-muted-foreground">
                {data.agents.length} active stages
              </span>
            </div>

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

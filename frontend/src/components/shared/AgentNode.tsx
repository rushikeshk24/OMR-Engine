import { Badge } from '@/components/ui/badge';
import { Card } from '@/components/ui/card';
import { cn } from '@/lib/utils';
import type { AgentStageMetric } from '@/types/orgmind';

interface AgentNodeProps {
  agent: AgentStageMetric;
  className?: string;
}

export function AgentNode({ agent, className }: AgentNodeProps) {
  const norm = agent.status.toLowerCase();
  const isHealthy = norm === 'healthy' || norm === 'operational';
  const isWarning = norm === 'degraded' || norm === 'paused' || norm === 'configured' || norm === 'idle';

  const dotClass = isHealthy
    ? 'bg-verified'
    : isWarning
      ? 'bg-needs-review'
      : 'bg-conflict';

  const variant = isHealthy ? 'verified' : isWarning ? 'needsReview' : 'conflict';

  return (
    <Card className={cn('p-4 flex flex-col gap-2.5', className)}>
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <span className={cn('h-2.5 w-2.5 rounded-full shrink-0', dotClass)} aria-hidden="true" />
          <h3 className="truncate text-sm font-semibold text-foreground">{agent.name}</h3>
        </div>
        <Badge variant={variant} className="capitalize">
          {agent.status}
        </Badge>
      </div>

      <div className="grid grid-cols-2 gap-2 text-xs">
        <div>
          <span className="text-muted-foreground block">Throughput</span>
          <span className="font-mono font-medium text-foreground">{agent.throughput}</span>
        </div>
        <div>
          <span className="text-muted-foreground block">Latency</span>
          <span className="font-mono font-medium text-foreground">{agent.latency_ms} ms</span>
        </div>
      </div>

      {(agent.processed_count !== undefined || agent.recent_failures !== undefined) && (
        <div className="flex items-center justify-between text-[11px] font-mono text-muted-foreground border-t border-border pt-2 dark:border-slate-700">
          <span>Processed: {agent.processed_count ?? 0}</span>
          <span>Failures: {agent.recent_failures ?? 0}</span>
        </div>
      )}

      {agent.last_error ? (
        <p className="rounded-sm bg-conflict-tint px-2 py-1 font-mono text-[11px] text-on-conflict-tint dark:bg-conflict/20 dark:text-red-300">
          {agent.last_error}
        </p>
      ) : (
        <p className="font-mono text-[11px] text-muted-foreground">
          {agent.config_status ? `${agent.config_status} · ` : ''}No errors
        </p>
      )}
    </Card>
  );
}

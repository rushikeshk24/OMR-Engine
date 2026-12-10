import { Badge } from '@/components/ui/badge';
import { Card } from '@/components/ui/card';
import { cn } from '@/lib/utils';
import type { AgentStageMetric } from '@/types/orgmind';

interface AgentNodeProps {
  agent: AgentStageMetric;
  className?: string;
}

export function AgentNode({ agent, className }: AgentNodeProps) {
  const dotClass =
    agent.status === 'healthy'
      ? 'bg-verified'
      : agent.status === 'degraded'
        ? 'bg-needs-review'
        : agent.status === 'paused'
          ? 'bg-slate-400'
          : 'bg-conflict';

  const variant =
    agent.status === 'healthy'
      ? 'verified'
      : agent.status === 'degraded' || agent.status === 'paused'
        ? 'needsReview'
        : 'conflict';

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

      {agent.last_error ? (
        <p className="rounded-sm bg-conflict-tint px-2 py-1 font-mono text-[11px] text-on-conflict-tint dark:bg-conflict/20 dark:text-red-300">
          {agent.last_error}
        </p>
      ) : (
        <p className="font-mono text-[11px] text-muted-foreground">No errors</p>
      )}
    </Card>
  );
}

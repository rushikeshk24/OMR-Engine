import { ArrowRight, CheckCircle2 } from 'lucide-react';
import { cn } from '@/lib/utils';
import type { ReasoningStep } from '@/types/orgmind';

interface ReasoningChainProps {
  steps: ReasoningStep[];
  className?: string;
}

const DEFAULT_STAGE_LABELS = ['Context', 'Options', 'Trade-offs', 'Decision'];

export function ReasoningChain({ steps, className }: ReasoningChainProps) {
  if (!steps.length) return null;

  return (
    <div className={cn('space-y-3', className)} aria-label="Reasoning chain">
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-semibold text-foreground">Reasoning chain</h3>
        <span className="font-mono text-xs text-muted-foreground">{steps.length}-step trace</span>
      </div>
      <div className="grid grid-cols-1 gap-2.5 md:grid-cols-4">
        {steps.map((item, idx) => {
          const isFinal = idx === steps.length - 1;
          const stageLabel = item.label || DEFAULT_STAGE_LABELS[idx] || `Step ${idx + 1}`;
          return (
            <div
              key={`${item.step}-${idx}`}
              className={cn(
                'flex flex-col gap-1.5 rounded-card border p-3.5',
                isFinal
                  ? 'border-deep-teal/30 bg-deep-teal/5 dark:border-[#419DA8]/40 dark:bg-[#419DA8]/10'
                  : 'border-border bg-slate-50/70 dark:border-slate-700 dark:bg-slate-800/50',
              )}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="font-mono text-xs font-medium text-deep-teal dark:text-[#419DA8]">
                  {item.step ?? idx + 1}. {stageLabel}
                </span>
                {isFinal ? (
                  <CheckCircle2 className="h-4 w-4 text-verified shrink-0" aria-hidden="true" />
                ) : (
                  <ArrowRight
                    className="hidden h-4 w-4 text-muted-foreground md:inline shrink-0"
                    aria-hidden="true"
                  />
                )}
              </div>
              <p className="text-[13px] leading-5 text-foreground">{item.summary}</p>
            </div>
          );
        })}
      </div>
    </div>
  );
}

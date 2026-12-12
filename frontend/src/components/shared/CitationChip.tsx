import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip';
import { RestrictedChip } from '@/components/shared/RestrictedChip';
import { getSourceMeta } from '@/components/shared/SourceChip';
import { cn } from '@/lib/utils';
import type { CitationEvent } from '@/types/orgmind';

interface CitationChipProps {
  citation: CitationEvent;
  compact?: boolean;
  onSelect?: (citation: CitationEvent) => void;
  className?: string;
}

export function CitationChip({ citation, compact = false, onSelect, className }: CitationChipProps) {
  if (
    citation.source_id === 'restricted' ||
    citation.source === 'restricted' ||
    citation.snippet === 'Restricted source'
  ) {
    return <RestrictedChip className={className} />;
  }

  const meta = getSourceMeta(citation.source);
  const Icon = meta.Icon;
  const channelText = citation.channel_or_subject || citation.source_id;
  const label = compact
    ? `[${citation.index}]`
    : `[${citation.index}] ${meta.label}${channelText ? ` · ${channelText}` : ''}${
        citation.timestamp ? ` · ${citation.timestamp}` : ''
      }`;

  return (
    <TooltipProvider delayDuration={150}>
      <Tooltip>
        <TooltipTrigger asChild>
          <button
            type="button"
            onClick={() => onSelect?.(citation)}
            className={cn(
              'inline-flex items-center gap-1 rounded-sm border px-2 py-0.5 font-mono text-xs font-medium transition-colors hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-deep-teal',
              meta.chipClass,
              className,
            )}
          >
            {!compact && <Icon className="h-3 w-3 shrink-0" aria-hidden="true" />}
            <span>{label}</span>
          </button>
        </TooltipTrigger>
        <TooltipContent side="top" className="max-w-xs space-y-1 p-3">
          <div className="flex items-center justify-between gap-2 text-[11px] text-muted-foreground font-mono">
            <span>
              {meta.label} {channelText}
            </span>
            {citation.timestamp && <span>{citation.timestamp}</span>}
          </div>
          <p className="text-xs text-foreground leading-relaxed">“{citation.snippet}”</p>
          {citation.author && (
            <p className="text-[11px] text-muted-foreground">— {citation.author} · Click to inspect</p>
          )}
        </TooltipContent>
      </Tooltip>
    </TooltipProvider>
  );
}

import { AlertTriangle, Cpu, DollarSign, Lock, Wifi, WifiOff } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { cn } from '@/lib/utils';
import type { AIAvailabilityStatus } from '@/types/orgmind';

export function ConnectionHealth({
  status,
  detail,
}: {
  status: AIAvailabilityStatus;
  detail?: string | null;
}) {
  const meta: Record<
    AIAvailabilityStatus,
    { label: string; variant: 'verified' | 'conflict' | 'needsReview' | 'secondary'; Icon: typeof Wifi }
  > = {
    available: { label: 'Connected', variant: 'verified', Icon: Wifi },
    unavailable: { label: 'Unavailable', variant: 'conflict', Icon: WifiOff },
    not_configured: { label: 'Not configured', variant: 'needsReview', Icon: Lock },
    disabled: { label: 'Disabled', variant: 'secondary', Icon: Lock },
  };

  const { label, variant, Icon } = meta[status] ?? meta.not_configured;

  return (
    <Badge
      variant={variant}
      className="gap-1.5 font-medium"
      title={detail ?? label}
      aria-label={`Provider status: ${label}`}
    >
      <Icon className="h-3 w-3" aria-hidden="true" />
      <span>{label}</span>
    </Badge>
  );
}

export function ActiveModelBadge({
  providerId,
  modelId,
  labelPrefix,
  className,
}: {
  providerId?: string | null;
  modelId?: string | null;
  labelPrefix?: string;
  className?: string;
}) {
  if (!providerId && !modelId) return null;
  const prov = (providerId || 'ollama').toLowerCase();
  const mod = modelId || 'default';
  const isBillable = prov !== 'ollama' && prov !== 'deterministic';

  return (
    <Badge
      variant="outline"
      className={cn(
        'gap-1.5 font-mono text-[11px] bg-card/80 dark:border-slate-700',
        className,
      )}
      title={`Active AI model: ${prov} / ${mod}`}
    >
      <Cpu className="h-3 w-3 text-deep-teal shrink-0" aria-hidden="true" />
      {labelPrefix && <span className="text-muted-foreground font-sans">{labelPrefix}:</span>}
      <span className="truncate max-w-[200px]">
        {prov} · {mod}
      </span>
      {isBillable && (
        <span className="text-[10px] text-amber-600 dark:text-amber-400 font-sans">Hosted</span>
      )}
    </Badge>
  );
}

export function ModelUsageNotice({
  hostedEnabled,
  disclosureAcknowledged,
}: {
  hostedEnabled: boolean;
  disclosureAcknowledged: boolean;
}) {
  if (!hostedEnabled) {
    return (
      <div className="flex items-start gap-2.5 rounded-card border border-deep-teal/30 bg-deep-teal/5 px-4 py-3 text-xs text-foreground">
        <Cpu className="h-4 w-4 text-deep-teal shrink-0 mt-0.5" aria-hidden="true" />
        <div className="space-y-0.5">
          <p className="font-semibold">Local-first Ollama mode active (no external API billing)</p>
          <p className="text-muted-foreground">
            Organizational text stays local via Ollama. Hosted providers remain disabled until
            explicitly opted into by an Admin, and provider failures never fall back silently to
            paid services.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div
      className={cn(
        'flex items-start gap-2.5 rounded-card border px-4 py-3 text-xs',
        disclosureAcknowledged
          ? 'border-amber-500/40 bg-amber-500/10 text-foreground'
          : 'border-conflict/40 bg-conflict-tint text-on-conflict-tint',
      )}
      role="status"
    >
      {disclosureAcknowledged ? (
        <DollarSign className="h-4 w-4 text-amber-600 dark:text-amber-400 shrink-0 mt-0.5" aria-hidden="true" />
      ) : (
        <AlertTriangle className="h-4 w-4 text-conflict shrink-0 mt-0.5" aria-hidden="true" />
      )}
      <div className="space-y-0.5">
        <p className="font-semibold">
          Hosted AI providers may incur usage charges &amp; transmit workspace prompts externally
        </p>
        <p className="text-muted-foreground">
          {disclosureAcknowledged
            ? 'Hosted opt-in disclosure acknowledged. Only ACL-authorized excerpts wrapped in <untrusted_source_data> are sent to enabled hosted capabilities.'
            : 'Acknowledge the external transfer & billing disclosure below before saving hosted AI settings.'}
        </p>
      </div>
    </div>
  );
}

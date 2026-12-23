import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import type { CapabilityModelSelection, ProviderModelSpec } from '@/types/orgmind';

interface ModelCapabilitySelectProps {
  id: string;
  label: string;
  description: string;
  capabilityKind: 'chat' | 'embeddings';
  value: CapabilityModelSelection;
  models: ProviderModelSpec[];
  disabled?: boolean;
  onChange: (next: CapabilityModelSelection) => void;
}

export function ModelCapabilitySelect({
  id,
  label,
  description,
  capabilityKind,
  value,
  models,
  disabled = false,
  onChange,
}: ModelCapabilitySelectProps) {
  const filteredModels = models.filter((m) => m.capability_kind === capabilityKind);
  const currentKey = `${value.provider_id}::${value.model_id}`;
  const hasCurrent = filteredModels.some(
    (m) => `${m.provider_id}::${m.model_id}` === currentKey,
  );

  return (
    <div className="flex flex-col gap-2 rounded-card border border-border p-4 sm:flex-row sm:items-center sm:justify-between dark:border-slate-700">
      <div className="space-y-0.5 max-w-md">
        <label htmlFor={id} className="text-sm font-medium text-foreground">
          {label}
        </label>
        <p className="text-xs text-muted-foreground">{description}</p>
      </div>

      <Select
        disabled={disabled || filteredModels.length === 0}
        value={currentKey}
        onValueChange={(combined) => {
          const [provider_id, ...rest] = combined.split('::');
          const model_id = rest.join('::');
          if (provider_id && model_id) {
            onChange({ provider_id, model_id });
          }
        }}
      >
        <SelectTrigger
          id={id}
          aria-label={label}
          className="w-full sm:w-80 font-mono text-xs"
        >
          <SelectValue placeholder="Select model" />
        </SelectTrigger>
        <SelectContent>
          {!hasCurrent && value.provider_id && value.model_id && (
            <SelectItem value={currentKey}>
              {value.provider_id} · {value.model_id} (configured)
            </SelectItem>
          )}
          {filteredModels.map((m) => {
            const key = `${m.provider_id}::${m.model_id}`;
            const dimsLabel = m.dimensions ? ` (${m.dimensions}d)` : '';
            const statusLabel = m.available ? '' : ' [Unavailable]';
            const billableLabel = m.is_billable ? ' · Hosted' : ' · Local';
            return (
              <SelectItem key={key} value={key}>
                {m.provider_id} · {m.model_id}
                {dimsLabel}
                {billableLabel}
                {statusLabel}
              </SelectItem>
            );
          })}
        </SelectContent>
      </Select>
    </div>
  );
}

import { CheckCircle2, KeyRound, Play, Server, Trash2 } from 'lucide-react';
import { ConnectionHealth } from '@/components/ai/ConnectionHealth';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { cn } from '@/lib/utils';
import type {
  ProviderMetadata,
  ProviderSecretStatus,
  ProviderTestResponse,
} from '@/types/orgmind';

interface ProviderCardProps {
  provider: ProviderMetadata;
  secretStatus?: ProviderSecretStatus;
  ollamaBaseUrl?: string;
  onOllamaBaseUrlChange?: (val: string) => void;
  apiKeyDraft?: string;
  onApiKeyDraftChange?: (val: string) => void;
  onClearApiKey?: () => void;
  onTestConnection: () => void;
  testing?: boolean;
  testResult?: ProviderTestResponse | null;
  testError?: string | null;
  isDefaultChat?: boolean;
  onSetOrgChatDefault?: () => void;
  disabled?: boolean;
}

export function ProviderCard({
  provider,
  secretStatus,
  ollamaBaseUrl,
  onOllamaBaseUrlChange,
  apiKeyDraft = '',
  onApiKeyDraftChange,
  onClearApiKey,
  onTestConnection,
  testing = false,
  testResult,
  testError,
  isDefaultChat = false,
  onSetOrgChatDefault,
  disabled = false,
}: ProviderCardProps) {
  const isOllama = provider.provider_id === 'ollama';

  const capabilityTags = [
    provider.capabilities.chat && 'Chat',
    provider.capabilities.structured_json && 'Structured output',
    provider.capabilities.streaming && 'Streaming',
    provider.capabilities.embeddings && 'Embeddings',
  ].filter(Boolean) as string[];

  return (
    <Card
      className={cn(
        'p-5 flex flex-col justify-between gap-4 border-border dark:border-slate-700',
        isDefaultChat && 'ring-1 ring-deep-teal/60',
      )}
      data-testid={`provider-card-${provider.provider_id}`}
    >
      <div className="space-y-3">
        <div className="flex items-start justify-between gap-2">
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-base font-semibold text-foreground">{provider.display_name}</h3>
              {isDefaultChat && (
                <Badge variant="verified" className="text-[10px]">
                  Org default
                </Badge>
              )}
              {provider.is_billable ? (
                <Badge variant="needsReview" className="text-[10px]">
                  Hosted · Billable
                </Badge>
              ) : (
                <Badge variant="secondary" className="text-[10px]">
                  Local / Self-hosted
                </Badge>
              )}
            </div>
            {provider.detail && (
              <p className="text-xs text-muted-foreground leading-relaxed">{provider.detail}</p>
            )}
          </div>
          <ConnectionHealth status={provider.availability_status} detail={provider.detail} />
        </div>

        {/* Capability labels */}
        <div className="flex flex-wrap gap-1.5">
          {capabilityTags.map((tag) => (
            <Badge key={tag} variant="outline" className="text-[10px] font-medium">
              {tag}
            </Badge>
          ))}
        </div>

        {/* Models advertised by backend */}
        <div className="space-y-1">
          <p className="text-[11px] font-medium uppercase tracking-wider text-muted-foreground">
            Supported models ({provider.supported_models.length})
          </p>
          <div className="flex flex-wrap gap-1.5">
            {provider.supported_models.slice(0, 6).map((m) => (
              <span
                key={`${m.provider_id}:${m.model_id}`}
                className={cn(
                  'inline-flex items-center gap-1 rounded-sm border px-2 py-0.5 font-mono text-[11px]',
                  m.available
                    ? 'border-border bg-muted/40 text-foreground dark:border-slate-700'
                    : 'border-dashed border-border text-muted-foreground',
                )}
              >
                {m.model_id}
                {m.dimensions ? ` (${m.dimensions}d)` : ''}
              </span>
            ))}
          </div>
        </div>

        {/* Provider-specific config */}
        {isOllama ? (
          <div className="space-y-1.5 pt-1">
            <label
              htmlFor="ollama-base-url-input"
              className="flex items-center gap-1.5 text-xs font-medium text-foreground"
            >
              <Server className="h-3.5 w-3.5 text-deep-teal" aria-hidden="true" />
              <span>Ollama endpoint URL</span>
            </label>
            <Input
              id="ollama-base-url-input"
              disabled={disabled}
              value={ollamaBaseUrl ?? ''}
              onChange={(e) => onOllamaBaseUrlChange?.(e.target.value)}
              placeholder="http://host.docker.internal:11434"
              className="font-mono text-xs"
            />
          </div>
        ) : (
          <div className="space-y-1.5 pt-1">
            <div className="flex items-center justify-between gap-2">
              <label
                htmlFor={`ai-key-${provider.provider_id}`}
                className="flex items-center gap-1.5 text-xs font-medium text-foreground"
              >
                <KeyRound className="h-3.5 w-3.5 text-deep-teal" aria-hidden="true" />
                <span>Server API key (encrypted at rest)</span>
              </label>
              {secretStatus?.has_secret ? (
                <span className="font-mono text-[11px] text-verified">
                  {secretStatus.key_hint || '****'} ({secretStatus.source})
                </span>
              ) : (
                <span className="text-[11px] text-muted-foreground">Not set</span>
              )}
            </div>
            <div className="flex items-center gap-2">
              <Input
                id={`ai-key-${provider.provider_id}`}
                type="password"
                autoComplete="new-password"
                disabled={disabled}
                value={apiKeyDraft}
                onChange={(e) => onApiKeyDraftChange?.(e.target.value)}
                placeholder={
                  secretStatus?.has_secret
                    ? `Saved (${secretStatus.key_hint || '****'}) — enter new key to rotate`
                    : 'Paste API key (stored server-side only)'
                }
                className="font-mono text-xs"
              />
              {secretStatus?.source === 'workspace' && onClearApiKey && (
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  disabled={disabled}
                  onClick={onClearApiKey}
                  aria-label={`Remove saved ${provider.display_name} API key`}
                >
                  <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                </Button>
              )}
            </div>
          </div>
        )}

        {testResult && (
          <div
            role="status"
            className={cn(
              'rounded-md border px-3 py-2 text-xs flex items-center justify-between gap-2',
              testResult.ok
                ? 'border-verified/30 bg-verified-tint text-on-verified-tint'
                : 'border-conflict/30 bg-conflict-tint text-on-conflict-tint',
            )}
          >
            <span className="truncate">{testResult.message}</span>
            <span className="font-mono shrink-0">{testResult.latency_ms} ms</span>
          </div>
        )}

        {testError && (
          <div
            role="alert"
            className="rounded-md border border-conflict/30 bg-conflict-tint px-3 py-2 text-xs text-on-conflict-tint"
          >
            {testError}
          </div>
        )}
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border pt-3 dark:border-slate-700">
        <Button
          type="button"
          size="sm"
          variant="outline"
          disabled={disabled || testing}
          onClick={onTestConnection}
        >
          <Play className="h-3.5 w-3.5" aria-hidden="true" />
          <span>{testing ? 'Testing...' : 'Test connection'}</span>
        </Button>

        {onSetOrgChatDefault && (
          <Button
            type="button"
            size="sm"
            variant={isDefaultChat ? 'secondary' : 'ghost'}
            disabled={disabled || isDefaultChat}
            onClick={onSetOrgChatDefault}
          >
            <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{isDefaultChat ? 'Default provider' : 'Set as org default'}</span>
          </Button>
        )}
      </div>
    </Card>
  );
}

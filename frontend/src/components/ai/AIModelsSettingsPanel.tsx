import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Activity, Cpu, Database, RefreshCw, ShieldAlert } from 'lucide-react';
import { orgMindApi } from '@/api/client';
import {
  ActiveModelBadge,
  ModelUsageNotice,
} from '@/components/ai/ConnectionHealth';
import { ModelCapabilitySelect } from '@/components/ai/ModelCapabilitySelect';
import { ProviderCard } from '@/components/ai/ProviderCard';
import { ApiErrorState } from '@/components/shared/EmptyState';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Checkbox } from '@/components/ui/checkbox';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { Skeleton } from '@/components/ui/skeleton';
import { Switch } from '@/components/ui/switch';
import { useAuthStore } from '@/store/authStore';
import type {
  AICapabilityName,
  AIReindexResponse,
  CapabilityModelSelection,
  ProviderModelSpec,
  ProviderTestResponse,
  WorkspaceAISettingsUpdate,
} from '@/types/orgmind';

const CHAT_CAPABILITY_ROWS: Array<{
  key: Exclude<AICapabilityName, 'embeddings'>;
  label: string;
  description: string;
}> = [
  {
    key: 'extraction',
    label: 'Decision extraction',
    description: 'Extracts structured decisions, options, and evidence spans from CleanItems.',
  },
  {
    key: 'query_routing',
    label: 'Query intent routing',
    description: 'Classifies user questions (WHY / WHO / WHEN / IMPACT / HISTORY) & selects stores.',
  },
  {
    key: 'answer_synthesis',
    label: 'Answer synthesis',
    description: 'Synthesizes ACL-filtered, evidence-grounded answers and streaming tokens.',
  },
  {
    key: 'citation_verification',
    label: 'Citation verification',
    description: 'Verifies claim-to-quote entailment before presenting verified facts.',
  },
];

const DEFAULT_CHAT_SELECTION: CapabilityModelSelection = {
  provider_id: 'ollama',
  model_id: 'qwen2.5:1.5b',
};

const DEFAULT_EMB_SELECTION: CapabilityModelSelection = {
  provider_id: 'ollama',
  model_id: 'nomic-embed-text:latest',
};

function selectionKey(sel: CapabilityModelSelection): string {
  return `${sel.provider_id}::${sel.model_id}`;
}

export function AIModelsSettingsPanel() {
  const queryClient = useQueryClient();
  const isAdmin = useAuthStore((s) => s.isAdmin());

  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Admin draft state
  const [ollamaBaseUrl, setOllamaBaseUrl] = useState('http://host.docker.internal:11434');
  const [hostedEnabled, setHostedEnabled] = useState(false);
  const [disclosureAck, setDisclosureAck] = useState(false);
  const [defaultChat, setDefaultChat] = useState<CapabilityModelSelection>(DEFAULT_CHAT_SELECTION);
  const [defaultEmbedding, setDefaultEmbedding] =
    useState<CapabilityModelSelection>(DEFAULT_EMB_SELECTION);
  const [capConfigs, setCapConfigs] = useState<Record<AICapabilityName, CapabilityModelSelection>>({
    extraction: DEFAULT_CHAT_SELECTION,
    query_routing: DEFAULT_CHAT_SELECTION,
    answer_synthesis: DEFAULT_CHAT_SELECTION,
    citation_verification: DEFAULT_CHAT_SELECTION,
    embeddings: DEFAULT_EMB_SELECTION,
  });
  const [employeeSelectionEnabled, setEmployeeSelectionEnabled] = useState(false);
  const [allowList, setAllowList] = useState<CapabilityModelSelection[]>([]);
  const [apiKeyDrafts, setApiKeyDrafts] = useState<Record<string, string>>({});
  const [clearApiKeys, setClearApiKeys] = useState<string[]>([]);
  const [testResults, setTestResults] = useState<Record<string, ProviderTestResponse | null>>({});
  const [testErrors, setTestErrors] = useState<Record<string, string | null>>({});
  const [testingProvider, setTestingProvider] = useState<string | null>(null);
  const [reindexResult, setReindexResult] = useState<AIReindexResponse | null>(null);

  // Employee preference draft
  const [empSelectionKey, setEmpSelectionKey] = useState<string>('org-default');

  const providersQuery = useQuery({
    queryKey: ['ai-providers'],
    queryFn: () => orgMindApi.listAIProviders(true),
    retry: false,
  });

  const modelsQuery = useQuery({
    queryKey: ['ai-models'],
    queryFn: () => orgMindApi.listAIModels({ probe_ollama: true }),
    retry: false,
  });

  const settingsQuery = useQuery({
    queryKey: ['ai-settings'],
    queryFn: orgMindApi.getAISettings,
    enabled: isAdmin,
    retry: false,
  });

  const usageQuery = useQuery({
    queryKey: ['ai-usage'],
    queryFn: orgMindApi.getAIUsage,
    enabled: isAdmin,
    retry: false,
  });

  const preferencesQuery = useQuery({
    queryKey: ['ai-preferences'],
    queryFn: orgMindApi.getAIPreferences,
    retry: false,
  });

  useEffect(() => {
    const s = settingsQuery.data;
    if (!s) return;
    setOllamaBaseUrl(s.ollama_base_url);
    setHostedEnabled(s.hosted_providers_enabled);
    setDisclosureAck(s.hosted_disclosure_acknowledged);
    const dChat = { provider_id: s.default_chat_provider, model_id: s.default_chat_model };
    const dEmb = {
      provider_id: s.default_embedding_provider,
      model_id: s.default_embedding_model,
    };
    setDefaultChat(dChat);
    setDefaultEmbedding(dEmb);
    setCapConfigs({
      extraction: s.capability_configs.extraction ?? dChat,
      query_routing: s.capability_configs.query_routing ?? dChat,
      answer_synthesis: s.capability_configs.answer_synthesis ?? dChat,
      citation_verification: s.capability_configs.citation_verification ?? dChat,
      embeddings: s.capability_configs.embeddings ?? dEmb,
    });
    setEmployeeSelectionEnabled(s.employee_selection_enabled);
    setAllowList(s.employee_allow_list ?? []);
  }, [settingsQuery.data]);

  useEffect(() => {
    const p = preferencesQuery.data;
    if (!p) return;
    if (p.preferred_chat_provider && p.preferred_chat_model) {
      setEmpSelectionKey(`${p.preferred_chat_provider}::${p.preferred_chat_model}`);
    } else {
      setEmpSelectionKey('org-default');
    }
  }, [preferencesQuery.data]);

  const saveSettingsMutation = useMutation({
    mutationFn: () => {
      const apiKeysPayload: Record<string, string> = {};
      for (const [pid, rawVal] of Object.entries(apiKeyDrafts)) {
        const trimmed = rawVal.trim();
        if (trimmed) apiKeysPayload[pid] = trimmed;
      }
      const payload: WorkspaceAISettingsUpdate = {
        ollama_base_url: ollamaBaseUrl.trim() || undefined,
        hosted_providers_enabled: hostedEnabled,
        hosted_disclosure_acknowledged: disclosureAck,
        default_chat_provider: defaultChat.provider_id,
        default_chat_model: defaultChat.model_id,
        default_embedding_provider: defaultEmbedding.provider_id,
        default_embedding_model: defaultEmbedding.model_id,
        capability_configs: capConfigs,
        employee_selection_enabled: employeeSelectionEnabled,
        employee_allow_list: allowList,
        ...(Object.keys(apiKeysPayload).length > 0 ? { api_keys: apiKeysPayload } : {}),
        ...(clearApiKeys.length > 0 ? { clear_api_keys: clearApiKeys } : {}),
      };
      return orgMindApi.updateAISettings(payload);
    },
    onSuccess: () => {
      setErrorMsg(null);
      setApiKeyDrafts({});
      setClearApiKeys([]);
      setNotice('AI provider & model settings saved.');
      void queryClient.invalidateQueries({ queryKey: ['ai-settings'] });
      void queryClient.invalidateQueries({ queryKey: ['ai-providers'] });
      void queryClient.invalidateQueries({ queryKey: ['ai-models'] });
      void queryClient.invalidateQueries({ queryKey: ['ai-preferences'] });
    },
    onError: (err) => {
      setNotice(null);
      setErrorMsg(err instanceof Error ? err.message : 'Failed to save AI settings.');
    },
  });

  const handleTestProvider = async (providerId: string) => {
    setTestingProvider(providerId);
    setTestErrors((prev) => ({ ...prev, [providerId]: null }));
    try {
      const provModels = (modelsQuery.data ?? []).filter((m) => m.provider_id === providerId);
      const chatModel = provModels.find((m) => m.capability_kind === 'chat');
      const embModel = provModels.find((m) => m.capability_kind === 'embeddings');
      const targetModel = chatModel ?? embModel;
      const res = await orgMindApi.testAIProvider(providerId, {
        model_id: targetModel?.model_id,
        capability: targetModel?.capability_kind === 'embeddings' ? 'embeddings' : 'answer_synthesis',
        ...(providerId === 'ollama' && ollamaBaseUrl.trim()
          ? { ollama_base_url: ollamaBaseUrl.trim() }
          : {}),
      });
      setTestResults((prev) => ({ ...prev, [providerId]: res }));
      void queryClient.invalidateQueries({ queryKey: ['ai-providers'] });
    } catch (err) {
      setTestResults((prev) => ({ ...prev, [providerId]: null }));
      setTestErrors((prev) => ({
        ...prev,
        [providerId]: err instanceof Error ? err.message : 'Provider connection test failed.',
      }));
    } finally {
      setTestingProvider(null);
    }
  };

  const reindexMutation = useMutation({
    mutationFn: () =>
      orgMindApi.reindexEmbeddings({
        provider_id: capConfigs.embeddings.provider_id,
        model_id: capConfigs.embeddings.model_id,
      }),
    onSuccess: (res) => {
      setErrorMsg(null);
      setReindexResult(res);
      setNotice(
        `Re-indexed ${res.items_processed} clean items (${res.verified_chunks} chunks) into ${res.active_collection}.`,
      );
      void queryClient.invalidateQueries({ queryKey: ['ai-settings'] });
      void queryClient.invalidateQueries({ queryKey: ['ai-preferences'] });
    },
    onError: (err) => {
      setNotice(null);
      setErrorMsg(err instanceof Error ? err.message : 'Embedding re-index failed.');
    },
  });

  const saveEmployeePreferenceMutation = useMutation({
    mutationFn: () => {
      if (empSelectionKey === 'org-default') {
        return orgMindApi.updateAIPreferences({
          preferred_chat_provider: null,
          preferred_chat_model: null,
        });
      }
      const [providerId, ...rest] = empSelectionKey.split('::');
      return orgMindApi.updateAIPreferences({
        preferred_chat_provider: providerId,
        preferred_chat_model: rest.join('::'),
      });
    },
    onSuccess: () => {
      setErrorMsg(null);
      setNotice('Personal Ask model preference updated.');
      void queryClient.invalidateQueries({ queryKey: ['ai-preferences'] });
    },
    onError: (err) => {
      setNotice(null);
      setErrorMsg(err instanceof Error ? err.message : 'Failed to update preference.');
    },
  });

  const models = modelsQuery.data ?? [];
  const chatModels: ProviderModelSpec[] = models.filter((m) => m.capability_kind === 'chat');
  const providers = providersQuery.data ?? [];
  const secretsByProvider = new Map(
    (settingsQuery.data?.provider_secrets ?? []).map((sec) => [sec.provider_id, sec]),
  );

  const toggleAllowListModel = (model: ProviderModelSpec, checked: boolean) => {
    const key = `${model.provider_id}::${model.model_id}`;
    setAllowList((prev) => {
      const exists = prev.some((item) => selectionKey(item) === key);
      if (checked && !exists) {
        return [...prev, { provider_id: model.provider_id, model_id: model.model_id }];
      }
      if (!checked && exists) {
        return prev.filter((item) => selectionKey(item) !== key);
      }
      return prev;
    });
  };

  if (providersQuery.isLoading || (isAdmin && settingsQuery.isLoading)) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-20 w-full" />
        <Skeleton className="h-64 w-full" />
      </div>
    );
  }

  if (providersQuery.isError) {
    return (
      <ApiErrorState
        title="Could not load AI provider registry from GET /ai/providers"
        error={providersQuery.error}
        onRetry={providersQuery.refetch}
      />
    );
  }

  // Non-Admin (Employee) read-only effective summary + allow-listed model selector
  if (!isAdmin) {
    const prefs = preferencesQuery.data;
    const effectiveEntries = Object.entries(prefs?.effective_models ?? {});
    const allowedList = prefs?.employee_allow_list ?? [];

    return (
      <div className="space-y-4">
        {notice && (
          <div
            role="status"
            className="rounded-md border border-verified/30 bg-verified-tint px-4 py-2 text-xs text-on-verified-tint"
          >
            {notice}
          </div>
        )}
        {errorMsg && (
          <div
            role="alert"
            className="rounded-md border border-conflict/30 bg-conflict-tint px-4 py-2 text-xs text-on-conflict-tint"
          >
            {errorMsg}
          </div>
        )}

        <Card className="p-6 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Cpu className="h-5 w-5 text-deep-teal" aria-hidden="true" />
              <h2 className="text-lg font-semibold text-foreground">Workspace AI models</h2>
            </div>
            <Badge variant="outline">Managed by Admin</Badge>
          </div>
          <p className="text-xs text-muted-foreground">
            Your workspace Admin controls default chat, reasoning, and embedding providers. Below
            are the currently active models across OrgMind capabilities.
          </p>

          <div className="flex flex-wrap gap-2">
            {effectiveEntries.map(([cap, info]) => (
              <ActiveModelBadge
                key={cap}
                providerId={info.provider_id}
                modelId={info.model_id}
                labelPrefix={cap.replace('_', ' ')}
              />
            ))}
          </div>
        </Card>

        <Card className="p-6 space-y-4">
          <h3 className="text-base font-semibold text-foreground">Personal Ask model preference</h3>
          {prefs?.employee_selection_enabled && allowedList.length > 0 ? (
            <div className="space-y-3">
              <p className="text-xs text-muted-foreground">
                Select an Admin-approved model for your Ask questions, or use the organization
                default.
              </p>
              <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
                <Select value={empSelectionKey} onValueChange={setEmpSelectionKey}>
                  <SelectTrigger
                    aria-label="Personal Ask model preference"
                    className="w-full sm:w-80 font-mono text-xs"
                  >
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="org-default">Organization default</SelectItem>
                    {allowedList.map((item) => {
                      const k = selectionKey(item);
                      return (
                        <SelectItem key={k} value={k}>
                          {item.provider_id} · {item.model_id}
                        </SelectItem>
                      );
                    })}
                  </SelectContent>
                </Select>
                <Button
                  type="button"
                  disabled={saveEmployeePreferenceMutation.isPending}
                  onClick={() => saveEmployeePreferenceMutation.mutate()}
                >
                  {saveEmployeePreferenceMutation.isPending ? 'Saving...' : 'Save preference'}
                </Button>
              </div>
            </div>
          ) : (
            <p className="text-xs text-muted-foreground">
              Per-user model selection is currently disabled by your organization Admin. Ask
              queries use the organization default model.
            </p>
          )}
        </Card>
      </div>
    );
  }

  // Admin Settings -> AI Models full management UI
  return (
    <div className="space-y-6" data-testid="admin-ai-models-panel">
      {notice && (
        <div
          role="status"
          className="rounded-md border border-verified/30 bg-verified-tint px-4 py-2 text-xs text-on-verified-tint"
        >
          {notice}
        </div>
      )}
      {errorMsg && (
        <div
          role="alert"
          className="rounded-md border border-conflict/30 bg-conflict-tint px-4 py-2 text-xs text-on-conflict-tint"
        >
          {errorMsg}
        </div>
      )}

      <ModelUsageNotice hostedEnabled={hostedEnabled} disclosureAcknowledged={disclosureAck} />

      {/* Hosted Provider Opt-in & Disclosure Control */}
      <Card className="p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="space-y-0.5">
            <h2 className="text-base font-semibold text-foreground">
              Hosted AI provider opt-in policy
            </h2>
            <p className="text-xs text-muted-foreground">
              Keep Ollama as your zero-cost local default, or explicitly opt into hosted APIs
              (Anthropic Claude, OpenAI GPT, Google Gemini).
            </p>
          </div>
          <Switch
            aria-label="Enable hosted AI providers"
            checked={hostedEnabled}
            onCheckedChange={(checked) => {
              setHostedEnabled(checked);
              if (!checked) setDisclosureAck(false);
            }}
          />
        </div>

        {hostedEnabled && (
          <label className="flex items-start gap-2.5 rounded-md border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-foreground cursor-pointer">
            <Checkbox
              checked={disclosureAck}
              onCheckedChange={(v) => setDisclosureAck(v === true)}
              aria-label="Acknowledge external transfer and billing disclosure"
            />
            <span>
              I acknowledge that sending queries or ingested organizational excerpts to hosted
              providers transfers ACL-authorized text externally and may incur provider charges.
            </span>
          </label>
        )}
      </Card>

      {/* Provider Cards Grid */}
      <section className="space-y-3">
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-lg font-semibold text-foreground">Configured AI providers</h2>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => void providersQuery.refetch()}
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Refresh status</span>
          </Button>
        </div>

        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          {providers.map((prov) => {
            const firstChat = prov.supported_models.find((m) => m.capability_kind === 'chat');
            return (
              <ProviderCard
                key={prov.provider_id}
                provider={prov}
                secretStatus={secretsByProvider.get(prov.provider_id)}
                ollamaBaseUrl={prov.provider_id === 'ollama' ? ollamaBaseUrl : undefined}
                onOllamaBaseUrlChange={
                  prov.provider_id === 'ollama' ? setOllamaBaseUrl : undefined
                }
                apiKeyDraft={apiKeyDrafts[prov.provider_id] ?? ''}
                onApiKeyDraftChange={(val) =>
                  setApiKeyDrafts((prev) => ({ ...prev, [prov.provider_id]: val }))
                }
                onClearApiKey={() => {
                  setClearApiKeys((prev) =>
                    prev.includes(prov.provider_id) ? prev : [...prev, prov.provider_id],
                  );
                  setApiKeyDrafts((prev) => ({ ...prev, [prov.provider_id]: '' }));
                }}
                onTestConnection={() => void handleTestProvider(prov.provider_id)}
                testing={testingProvider === prov.provider_id}
                testResult={testResults[prov.provider_id]}
                testError={testErrors[prov.provider_id]}
                isDefaultChat={defaultChat.provider_id === prov.provider_id}
                onSetOrgChatDefault={
                  firstChat
                    ? () =>
                        setDefaultChat({
                          provider_id: prov.provider_id,
                          model_id: firstChat.model_id,
                        })
                    : undefined
                }
              />
            );
          })}
        </div>
      </section>

      {/* Per-Capability Model Routing (4 chat capabilities + separate embeddings) */}
      <Card className="p-6 space-y-4">
        <div>
          <h2 className="text-lg font-semibold text-foreground">
            Per-capability model assignments
          </h2>
          <p className="text-xs text-muted-foreground">
            Configure reasoning/chat stages independently from vector embeddings. Chat models can
            never be assigned to embeddings.
          </p>
        </div>

        <div className="space-y-3">
          <ModelCapabilitySelect
            id="default-chat-model-select"
            label="Organization default chat model"
            description="Fallback chat model when no per-stage override or employee selection is set."
            capabilityKind="chat"
            value={defaultChat}
            models={models}
            onChange={setDefaultChat}
          />

          {CHAT_CAPABILITY_ROWS.map((row) => (
            <ModelCapabilitySelect
              key={row.key}
              id={`capability-select-${row.key}`}
              label={row.label}
              description={row.description}
              capabilityKind="chat"
              value={capConfigs[row.key]}
              models={models}
              onChange={(next) => setCapConfigs((prev) => ({ ...prev, [row.key]: next }))}
            />
          ))}

          <ModelCapabilitySelect
            id="capability-select-embeddings"
            label="Embeddings"
            description="Dedicated embedding model only (for ChromaDB semantic search & indexing)."
            capabilityKind="embeddings"
            value={capConfigs.embeddings}
            models={models}
            onChange={(next) => {
              setDefaultEmbedding(next);
              setCapConfigs((prev) => ({ ...prev, embeddings: next }));
            }}
          />
        </div>
      </Card>

      {/* Embedding Collection & Safe Re-index */}
      <Card className="p-6 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <Database className="h-5 w-5 text-deep-teal" aria-hidden="true" />
            <h2 className="text-lg font-semibold text-foreground">
              Embedding collection &amp; safe re-indexing
            </h2>
          </div>
          {settingsQuery.data?.active_embedding_collection && (
            <Badge variant="outline" className="font-mono text-xs">
              Active: {settingsQuery.data.active_embedding_collection}
            </Badge>
          )}
        </div>

        <div className="flex items-start gap-2 rounded-md border border-border bg-muted/40 p-3 text-xs text-muted-foreground dark:border-slate-700">
          <ShieldAlert className="h-4 w-4 text-deep-teal shrink-0 mt-0.5" aria-hidden="true" />
          <p>
            Changing embedding models or vector dimensions creates a new versioned Chroma
            collection, re-embeds durable PostgreSQL <span className="font-mono">clean_items</span>{' '}
            in batches with ACL metadata preserved, verifies chunk counts and sanity retrieval,
            and keeps previous collections intact for safe rollback.
          </p>
        </div>

        {reindexResult && (
          <div
            role="status"
            className="rounded-md border border-verified/30 bg-verified-tint p-3 text-xs text-on-verified-tint space-y-1"
          >
            <p className="font-semibold">
              Active collection switched to{' '}
              <span className="font-mono">{reindexResult.active_collection}</span> (
              {reindexResult.dimensions}d)
            </p>
            <p>
              Processed {reindexResult.items_processed} clean items · Verified{' '}
              {reindexResult.verified_chunks} chunks · Sanity query hits:{' '}
              {reindexResult.sanity_query_hits}
              {reindexResult.previous_collection
                ? ` · Previous collection preserved: ${reindexResult.previous_collection}`
                : ''}
            </p>
          </div>
        )}

        <div className="flex justify-end">
          <Button
            type="button"
            variant="outline"
            disabled={reindexMutation.isPending}
            onClick={() => reindexMutation.mutate()}
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${reindexMutation.isPending ? 'animate-spin' : ''}`}
              aria-hidden="true"
            />
            <span>
              {reindexMutation.isPending ? 'Re-indexing...' : 'Migrate & re-index clean items'}
            </span>
          </Button>
        </div>
      </Card>

      {/* Employee Allow-list */}
      <Card className="p-6 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="space-y-0.5">
            <h2 className="text-lg font-semibold text-foreground">
              Employee Ask model selection
            </h2>
            <p className="text-xs text-muted-foreground">
              When enabled, employees may switch their Ask queries only among the approved models
              checked below.
            </p>
          </div>
          <Switch
            aria-label="Enable employee model selection"
            checked={employeeSelectionEnabled}
            onCheckedChange={setEmployeeSelectionEnabled}
          />
        </div>

        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
          {chatModels.map((m) => {
            const k = `${m.provider_id}::${m.model_id}`;
            const checked = allowList.some((item) => selectionKey(item) === k);
            return (
              <label
                key={k}
                className="flex items-center justify-between gap-3 rounded-md border border-border px-3 py-2.5 text-xs cursor-pointer dark:border-slate-700"
              >
                <span className="flex items-center gap-2.5 min-w-0">
                  <Checkbox
                    checked={checked}
                    disabled={!employeeSelectionEnabled}
                    onCheckedChange={(v) => toggleAllowListModel(m, v === true)}
                    aria-label={`Allow employee selection for ${m.provider_id} ${m.model_id}`}
                  />
                  <span className="font-mono truncate">
                    {m.provider_id} · {m.model_id}
                  </span>
                </span>
                <Badge variant={m.is_billable ? 'needsReview' : 'secondary'} className="text-[10px]">
                  {m.is_billable ? 'Hosted' : 'Local'}
                </Badge>
              </label>
            );
          })}
        </div>
      </Card>

      {/* Save Action */}
      <div className="flex justify-end">
        <Button
          type="button"
          disabled={saveSettingsMutation.isPending}
          onClick={() => saveSettingsMutation.mutate()}
        >
          {saveSettingsMutation.isPending ? 'Saving AI settings...' : 'Save AI settings'}
        </Button>
      </div>

      {/* Operational Latency & Usage Telemetry (GET /ai/usage) */}
      <Card className="p-6 space-y-4">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Activity className="h-5 w-5 text-deep-teal" aria-hidden="true" />
            <h2 className="text-lg font-semibold text-foreground">AI call &amp; latency metrics</h2>
          </div>
          {usageQuery.data && (
            <span className="font-mono text-xs text-muted-foreground">
              {usageQuery.data.total_calls} calls · {usageQuery.data.total_errors} errors
            </span>
          )}
        </div>

        {usageQuery.data && usageQuery.data.breakdown.length > 0 ? (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-border text-muted-foreground dark:border-slate-700">
                <tr>
                  <th className="py-2 pr-4">Capability</th>
                  <th className="py-2 pr-4">Provider / Model</th>
                  <th className="py-2 pr-4">Calls (Errors)</th>
                  <th className="py-2 pr-4">Avg / p95 Latency</th>
                  <th className="py-2">Est. Cost</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border dark:divide-slate-700">
                {usageQuery.data.breakdown.map((row) => (
                  <tr key={`${row.capability}:${row.provider_id}:${row.model_id}`}>
                    <td className="py-2 pr-4 font-medium">{row.capability}</td>
                    <td className="py-2 pr-4 font-mono">
                      {row.provider_id} · {row.model_id}
                    </td>
                    <td className="py-2 pr-4 font-mono">
                      {row.total_calls} ({row.error_count})
                    </td>
                    <td className="py-2 pr-4 font-mono">
                      {Math.round(row.avg_latency_ms)} / {Math.round(row.p95_latency_ms)} ms
                    </td>
                    <td className="py-2 font-mono text-muted-foreground">
                      {row.estimated_cost_usd !== null && row.estimated_cost_usd !== undefined
                        ? `$${row.estimated_cost_usd.toFixed(4)}`
                        : row.provider_id === 'ollama'
                          ? '$0.00 (local)'
                          : 'N/A'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="text-xs text-muted-foreground">
            No AI capability invocations recorded yet. Usage counts, latency, and error rates appear
            here without storing prompts or credentials.
          </p>
        )}
      </Card>
    </div>
  );
}

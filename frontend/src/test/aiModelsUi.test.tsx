import type { ReactNode } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { orgMindApi } from '@/api/client';
import { AIModelsSettingsPanel } from '@/components/ai/AIModelsSettingsPanel';
import { ProtectedRoute } from '@/components/auth/ProtectedRoute';
import { AskPage } from '@/pages/AskPage';
import { SettingsPrivacyPage } from '@/pages/SettingsPrivacyPage';
import { useAuthStore } from '@/store/authStore';

function renderWithProviders(ui: ReactNode, initialEntry = '/') {
  const qc = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[initialEntry]}>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
}

const MOCK_PROVIDERS = [
  {
    provider_id: 'ollama',
    display_name: 'Ollama (Local / Self-hosted)',
    capabilities: { chat: true, structured_json: true, streaming: true, embeddings: true },
    supported_models: [
      {
        provider_id: 'ollama',
        model_id: 'qwen2.5:1.5b',
        display_name: 'Qwen 2.5 1.5B',
        capability_kind: 'chat' as const,
        capabilities: ['chat', 'structured_json', 'streaming'],
        dimensions: null,
        is_billable: false,
        available: true,
      },
      {
        provider_id: 'ollama',
        model_id: 'nomic-embed-text:latest',
        display_name: 'Nomic Embed Text (768d)',
        capability_kind: 'embeddings' as const,
        capabilities: ['embeddings'],
        dimensions: 768,
        is_billable: false,
        available: true,
      },
    ],
    supports_json: true,
    supports_streaming: true,
    requires_secret: false,
    is_billable: false,
    availability_status: 'available' as const,
    has_secret: false,
    detail: 'Ollama reachable at http://host.docker.internal:11434',
  },
  {
    provider_id: 'openai',
    display_name: 'OpenAI GPT',
    capabilities: { chat: true, structured_json: true, streaming: true, embeddings: true },
    supported_models: [
      {
        provider_id: 'openai',
        model_id: 'gpt-4o-mini',
        display_name: 'GPT-4o mini',
        capability_kind: 'chat' as const,
        capabilities: ['chat', 'structured_json', 'streaming'],
        dimensions: null,
        is_billable: true,
        available: true,
      },
    ],
    supports_json: true,
    supports_streaming: true,
    requires_secret: true,
    is_billable: true,
    availability_status: 'not_configured' as const,
    has_secret: true,
    detail: 'Hosted key configured (masked).',
  },
];

describe('Phase 14b AI Models Admin Settings & Employee Model Selection UI', () => {
  afterEach(() => {
    cleanup();
  });

  beforeEach(() => {
    useAuthStore.getState().logout();
    vi.restoreAllMocks();
  });

  it('renders Admin AI Models tab with masked credentials, provider tests, capability selectors, reindex & usage', async () => {
    const user = userEvent.setup();
    useAuthStore.getState().setSession('tok-adm', {
      id: 'u-adm',
      name: 'Elena Rostova',
      email: 'elena@acme.com',
      role: 'Admin',
      org_role: 'ADMIN',
      membership_status: 'active',
      workspace_id: 'ws-1',
    });

    vi.spyOn(orgMindApi, 'getWorkspace').mockResolvedValue({
      id: 'ws-1',
      name: 'Acme',
      domain: 'acme.com',
      data_residency: 'eu-central',
      retention_days: 365,
      exclude_direct_messages: true,
      auto_redact_pii: true,
      mirror_source_permissions: true,
      created_at: '2026-12-10T00:00:00Z',
    });
    vi.spyOn(orgMindApi, 'listMembers').mockResolvedValue([]);
    vi.spyOn(orgMindApi, 'listRoles').mockResolvedValue([]);
    vi.spyOn(orgMindApi, 'listPipelineRuns').mockResolvedValue([]);

    vi.spyOn(orgMindApi, 'listAIProviders').mockResolvedValue(MOCK_PROVIDERS);
    vi.spyOn(orgMindApi, 'listAIModels').mockResolvedValue(
      MOCK_PROVIDERS.flatMap((p) => p.supported_models),
    );
    vi.spyOn(orgMindApi, 'getAISettings').mockResolvedValue({
      workspace_id: 'ws-1',
      default_chat_provider: 'ollama',
      default_chat_model: 'qwen2.5:1.5b',
      default_embedding_provider: 'ollama',
      default_embedding_model: 'nomic-embed-text:latest',
      capability_configs: {
        extraction: { provider_id: 'ollama', model_id: 'qwen2.5:1.5b' },
        query_routing: { provider_id: 'ollama', model_id: 'qwen2.5:1.5b' },
        answer_synthesis: { provider_id: 'ollama', model_id: 'qwen2.5:1.5b' },
        citation_verification: { provider_id: 'ollama', model_id: 'qwen2.5:1.5b' },
        embeddings: { provider_id: 'ollama', model_id: 'nomic-embed-text:latest' },
      },
      ollama_base_url: 'http://host.docker.internal:11434',
      hosted_providers_enabled: false,
      hosted_disclosure_acknowledged: false,
      employee_selection_enabled: true,
      employee_allow_list: [{ provider_id: 'ollama', model_id: 'qwen2.5:1.5b' }],
      active_embedding_collection: 'org_chunks_v1_ollama_nomic_embed_text_768d',
      provider_secrets: [
        { provider_id: 'openai', has_secret: true, key_hint: '****z987', source: 'workspace' },
      ],
    });
    vi.spyOn(orgMindApi, 'getAIPreferences').mockResolvedValue({
      workspace_id: 'ws-1',
      employee_selection_enabled: true,
      employee_allow_list: [{ provider_id: 'ollama', model_id: 'qwen2.5:1.5b' }],
      effective_models: {
        answer_synthesis: { provider_id: 'ollama', model_id: 'qwen2.5:1.5b', is_billable: false },
      },
    });
    vi.spyOn(orgMindApi, 'getAIUsage').mockResolvedValue({
      workspace_id: 'ws-1',
      total_calls: 4,
      total_errors: 0,
      breakdown: [
        {
          provider_id: 'ollama',
          model_id: 'qwen2.5:1.5b',
          capability: 'answer_synthesis',
          total_calls: 4,
          success_count: 4,
          error_count: 0,
          avg_latency_ms: 215,
          p95_latency_ms: 340,
          estimated_cost_usd: 0,
        },
      ],
    });

    const testSpy = vi.spyOn(orgMindApi, 'testAIProvider').mockResolvedValue({
      provider_id: 'ollama',
      ok: true,
      latency_ms: 42,
      tested_model: 'qwen2.5:1.5b',
      capability: 'answer_synthesis',
      message: 'Ollama responded OK.',
    });
    const reindexSpy = vi.spyOn(orgMindApi, 'reindexEmbeddings').mockResolvedValue({
      workspace_id: 'ws-1',
      previous_collection: 'org_chunks',
      active_collection: 'org_chunks_v1_ollama_nomic_embed_text_768d',
      provider_id: 'ollama',
      model_id: 'nomic-embed-text:latest',
      dimensions: 768,
      items_processed: 5,
      chunks_upserted: 6,
      verified_chunks: 6,
      sanity_query_hits: 2,
    });

    renderWithProviders(<SettingsPrivacyPage initialTab="ai-models" />, '/settings/ai');

    await waitFor(() =>
      expect(screen.getByTestId('admin-ai-models-panel')).toBeInTheDocument(),
    );
    expect(screen.getByText('****z987 (workspace)')).toBeInTheDocument();
    expect(screen.getByText(/org_chunks_v1_ollama_nomic_embed_text_768d/)).toBeInTheDocument();
    expect(screen.getByText('Local-first Ollama mode active (no external API billing)')).toBeInTheDocument();

    // Test connection on Ollama card
    const testBtns = screen.getAllByRole('button', { name: /Test connection/i });
    await user.click(testBtns[0]);
    await waitFor(() => expect(testSpy).toHaveBeenCalledWith('ollama', expect.any(Object)));
    expect(screen.getByText('Ollama responded OK.')).toBeInTheDocument();

    // Reindex button works & reports counts
    await user.click(screen.getByRole('button', { name: /Migrate & re-index clean items/i }));
    await waitFor(() => expect(reindexSpy).toHaveBeenCalled());
    expect(screen.getByText(/Verified 6 chunks/)).toBeInTheDocument();
  });

  it('blocks /settings/ai for Employees and shows active model + allow-list selector in AskPage', async () => {
    const user = userEvent.setup();
    useAuthStore.getState().setSession('tok-emp', {
      id: 'u-emp',
      name: 'Maya Lin',
      email: 'maya@acme.com',
      role: 'Viewer',
      org_role: 'EMPLOYEE',
      membership_status: 'active',
      workspace_id: 'ws-1',
    });

    // Employee blocked on /settings/ai Admin route guard
    renderWithProviders(
      <Routes>
        <Route
          path="/settings/ai"
          element={
            <ProtectedRoute requiredRole="ADMIN">
              <AIModelsSettingsPanel />
            </ProtectedRoute>
          }
        />
      </Routes>,
      '/settings/ai',
    );
    expect(screen.getByText('Access restricted')).toBeInTheDocument();
    cleanup();

    // In AskPage, Employee sees active model badge & only allow-listed models in selector
    vi.spyOn(orgMindApi, 'getAIPreferences').mockResolvedValue({
      workspace_id: 'ws-1',
      employee_selection_enabled: true,
      employee_allow_list: [
        { provider_id: 'ollama', model_id: 'qwen2.5:1.5b' },
      ],
      preferred_chat_provider: 'ollama',
      preferred_chat_model: 'qwen2.5:1.5b',
      effective_models: {
        answer_synthesis: { provider_id: 'ollama', model_id: 'qwen2.5:1.5b', is_billable: false },
      },
    });
    const streamSpy = vi.spyOn(orgMindApi, 'streamAsk').mockImplementation(
      async (_q, onEvent, _sig, _opts) => {
        onEvent({
          type: 'answer',
          data: {
            workspace_id: 'ws-1',
            query_id: 'q-9',
            answer: 'Verified summary.',
            verified_answer: 'Verified summary.',
            intent: 'general',
            spec_intent_code: 'GENERAL',
            confidence: 0.9,
            key_findings: [],
            supporting_decisions: [],
            evidence: [],
            verified_evidence: [],
            claim_verifications: [],
            unsupported_claims: [],
            partially_supported_claims: [],
            unverifiable_claims: [],
            invalid_reference_claims: [],
            sources: [],
            limitations: [],
            insufficient_evidence: false,
            citation_verification_status: 'verified',
            verification_status: 'verified',
            verification_explanation: '',
            verification_summary: {
              overall_status: 'verified',
              total_claims: 0,
              verified_count: 0,
              partially_supported_count: 0,
              unsupported_count: 0,
              invalid_reference_count: 0,
              unverifiable_count: 0,
              verified_confidence: 1,
              explanation: 'All claims verified.',
            },
            required_retrieval_sources: ['vector'],
            sources_queried: ['vector'],
            partial_failures: [],
            provider_name: 'ollama',
            model_name: 'qwen2.5:1.5b',
            verifier_provider_name: 'ollama',
            verifier_model_name: 'qwen2.5:1.5b',
            latency_ms: 40,
          },
        });
        onEvent({ type: 'done', data: { query_id: 'q-9' } });
      },
    );

    renderWithProviders(<AskPage />, '/ask');
    await waitFor(() =>
      expect(screen.getAllByText(/ollama · qwen2.5:1.5b/).length).toBeGreaterThanOrEqual(1),
    );
    expect(screen.getByLabelText('Ask AI model selector')).toBeInTheDocument();

    await user.type(screen.getByLabelText('Ask OrgMind a question'), 'Why Postgres?');
    await user.click(screen.getByRole('button', { name: 'Ask' }));

    await waitFor(() => expect(streamSpy).toHaveBeenCalled());
    const callArgs = streamSpy.mock.calls[0];
    expect(callArgs[3]).toEqual({ provider: 'ollama', model: 'qwen2.5:1.5b' });
  });
});

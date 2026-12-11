import type { ReactNode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { orgMindApi } from '@/api/client';
import { ProtectedRoute } from '@/components/auth/ProtectedRoute';
import { AskPage } from '@/pages/AskPage';
import { SettingsPrivacyPage } from '@/pages/SettingsPrivacyPage';
import { SourceInspectorPage } from '@/pages/SourceInspectorPage';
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

describe('RBAC ProtectedRoute and interactive Phase 5 screens', () => {
  beforeEach(() => {
    useAuthStore.getState().logout();
    vi.restoreAllMocks();
  });

  it('redirects unauthenticated users to /login and blocks Viewer from Admin-only capability', () => {
    renderWithProviders(
      <Routes>
        <Route
          path="/sources"
          element={
            <ProtectedRoute requiredCapability="manage_sources">
              <div>Sources Admin Panel</div>
            </ProtectedRoute>
          }
        />
        <Route path="/login" element={<div>Login Screen</div>} />
      </Routes>,
      '/sources',
    );
    expect(screen.getByText('Login Screen')).toBeInTheDocument();

    useAuthStore.getState().setSession('tok-viewer', {
      id: 'u-v',
      name: 'Val Viewer',
      email: 'val@acme.io',
      role: 'Viewer',
      workspace_id: 'ws-1',
      workspace_name: 'Acme',
    });

    renderWithProviders(
      <Routes>
        <Route
          path="/sources"
          element={
            <ProtectedRoute requiredCapability="manage_sources">
              <div>Sources Admin Panel</div>
            </ProtectedRoute>
          }
        />
      </Routes>,
      '/sources',
    );
    expect(screen.getByText('Access restricted')).toBeInTheDocument();
    expect(screen.queryByText('Sources Admin Panel')).not.toBeInTheDocument();
  });

  it('renders AskPage SSE stages, verified answer, citations, and unsupported claims', async () => {
    const user = userEvent.setup();
    vi.spyOn(orgMindApi, 'streamAsk').mockImplementation(async (_question, onEvent) => {
      onEvent({
        type: 'stage',
        data: { stage: 'routing', status: 'completed', intent: 'why', spec_intent_code: 'WHY' },
      });
      onEvent({
        type: 'stage',
        data: { stage: 'verifying', status: 'completed', verification_status: 'partially_supported' },
      });
      onEvent({
        type: 'token',
        data: 'OrgMind verified that Stripe was selected for European SEPA support.',
      });
      onEvent({
        type: 'citation',
        data: {
          index: 1,
          source: 'slack',
          source_id: 'msg-stripe-1',
          author: 'Maya Lin',
          snippet: 'Selected Stripe because Adyen lacked SEPA Instant.',
          decision_id: 'dec-1',
          verified: true,
        },
      });
      onEvent({
        type: 'verification',
        data: {
          verification_status: 'partially_supported',
          verification_explanation: '1 claim verified, 1 unsupported claim detected.',
          verified_answer: 'OrgMind verified that Stripe was selected for European SEPA support.',
          verification_summary: {
            overall_status: 'partially_supported',
            total_claims: 2,
            verified_count: 1,
            partially_supported_count: 0,
            unsupported_count: 1,
            invalid_reference_count: 0,
            unverifiable_count: 0,
            verified_confidence: 0.72,
            explanation: 'Unsupported pricing claim omitted.',
          },
          claim_verifications: [],
          unsupported_claims: [
            {
              claim: 'Pricing was reduced by 40%.',
              source_id: 'msg-stripe-1',
              quote: 'Selected Stripe because Adyen lacked SEPA Instant.',
              status: 'unsupported',
              confidence: 0.2,
              explanation: 'No pricing discount figure exists in retrieved evidence.',
              quote_matched: false,
              offsets_valid: false,
              workspace_verified: true,
            },
          ],
          partially_supported_claims: [],
        },
      });
      onEvent({
        type: 'done',
        data: {
          query_id: 'q-42',
          verification_status: 'partially_supported',
          streamed_incrementally: false,
        },
      });
    });

    renderWithProviders(<AskPage />, '/ask');

    const input = screen.getByLabelText('Ask OrgMind a question');
    await user.type(input, 'Why did we select Stripe?');
    await user.click(screen.getByRole('button', { name: /^Ask$/i }));

    await waitFor(() => {
      expect(
        screen.getByText(/OrgMind verified that Stripe was selected for European SEPA support\./i),
      ).toBeInTheDocument();
    });

    expect(screen.getByText('routing')).toBeInTheDocument();
    expect(screen.getByText(/Selected Stripe because Adyen lacked SEPA Instant\./i)).toBeInTheDocument();
    expect(screen.getByText(/Pricing was reduced by 40%\./i)).toBeInTheDocument();
  });

  it('loads workspace governance from GET /workspaces/me and saves via PATCH /workspaces/me', async () => {
    const user = userEvent.setup();
    useAuthStore.getState().setSession('tok-admin', {
      id: 'u-1',
      name: 'Ada Admin',
      email: 'ada@acme.io',
      role: 'Admin',
      workspace_id: 'ws-1',
      workspace_name: 'Acme',
    });

    vi.spyOn(orgMindApi, 'getWorkspace').mockResolvedValue({
      id: 'ws-1',
      name: 'Acme Engineering',
      domain: 'acme.io',
      primary_focus: 'Architecture decisions',
      data_residency: 'eu-central',
      exclude_direct_messages: true,
      auto_redact_pii: true,
      mirror_source_permissions: true,
      retention_days: 365,
      created_at: '2026-01-01T00:00:00Z',
    });
    vi.spyOn(orgMindApi, 'listMembers').mockResolvedValue([
      {
        id: 'u-1',
        name: 'Ada Admin',
        email: 'ada@acme.io',
        role: 'Admin',
        workspace_id: 'ws-1',
      },
    ]);
    vi.spyOn(orgMindApi, 'listRoles').mockResolvedValue([
      {
        id: 'role-admin',
        name: 'Admin',
        description: 'Workspace administrator',
        permissions: ['ask_and_inspect', 'verify_and_edit_decisions', 'manage_sources'],
      },
    ]);
    vi.spyOn(orgMindApi, 'listPipelineRuns').mockResolvedValue([]);
    const updateSpy = vi.spyOn(orgMindApi, 'updateWorkspace').mockResolvedValue({
      id: 'ws-1',
      name: 'Acme Engineering',
      domain: 'acme.io',
      primary_focus: 'Architecture decisions',
      data_residency: 'eu-central',
      exclude_direct_messages: true,
      auto_redact_pii: true,
      mirror_source_permissions: true,
      retention_days: 365,
      created_at: '2026-01-01T00:00:00Z',
    });

    renderWithProviders(<SettingsPrivacyPage />, '/settings');

    await waitFor(() => {
      expect(screen.getByDisplayValue('Acme Engineering')).toBeInTheDocument();
    });

    await user.click(screen.getByRole('button', { name: /Save workspace/i }));
    await waitFor(() => {
      expect(updateSpy).toHaveBeenCalledTimes(1);
    });
  });

  it('resolves cleaned-to-raw offsets in SourceInspectorPage via POST /cleaning/clean-items/{id}/resolve-span', async () => {
    const user = userEvent.setup();
    vi.spyOn(orgMindApi, 'getDecisions').mockResolvedValue([
      {
        id: 'dec-1',
        title: 'Adopt Stripe',
        summary: 'Chose Stripe for payments.',
        rationale: ['Better SEPA APIs'],
        options_considered: [{ name: 'Stripe', selected: true }],
        decided_by: ['Ada'],
        decided_at: '2026-01-01T00:00:00Z',
        status: 'active',
        confidence: 0.9,
        evidence: [
          {
            source: 'slack',
            source_id: 'msg-1',
            snippet: 'We chose Stripe.',
            raw_start: 10,
            raw_end: 26,
          },
        ],
      },
    ]);
    vi.spyOn(orgMindApi, 'getDecision').mockResolvedValue({
      id: 'dec-1',
      title: 'Adopt Stripe',
      summary: 'Chose Stripe for payments.',
      rationale: ['Better SEPA APIs'],
      options_considered: [{ name: 'Stripe', selected: true }],
      decided_by: ['Ada'],
      decided_at: '2026-01-01T00:00:00Z',
      status: 'active',
      confidence: 0.9,
      evidence: [
        {
          source: 'slack',
          source_id: 'msg-1',
          snippet: 'We chose Stripe.',
          raw_start: 10,
          raw_end: 26,
        },
      ],
    });
    vi.spyOn(orgMindApi, 'listCleanItems').mockResolvedValue([
      {
        id: 'clean-1',
        raw_item_id: 'raw-1',
        workspace_id: 'ws-1',
        source: 'slack',
        source_id: 'msg-1',
        cleaned_text: 'We chose Stripe because of SEPA support.',
        source_content_hash: 'h1',
        clean_hash: 'h2',
        access_scope: ['workspace'],
        source_metadata: {},
        offset_map: [{ clean_start: 0, clean_end: 40, raw_start: 18, raw_end: 58, kind: 'text' }],
        redaction_summary: {},
        cleaner_version: '1.0.0',
        status: 'cleaned',
        author: 'Ada',
        created_at: '2026-01-01T00:00:00Z',
        updated_at: '2026-01-01T00:00:00Z',
      },
    ]);
    vi.spyOn(orgMindApi, 'listRawItems').mockResolvedValue([
      {
        id: 'raw-1',
        workspace_id: 'ws-1',
        source: 'slack',
        source_id: 'msg-1',
        raw_text: 'Signature removed We chose Stripe because of SEPA support.',
        content_hash: 'h1',
        access_scope: ['workspace'],
        source_metadata: {},
        author: 'Ada',
        created_at: '2026-01-01T00:00:00Z',
      },
    ]);
    const resolveSpy = vi.spyOn(orgMindApi, 'resolveCleanSpan').mockResolvedValue({
      clean_item_id: 'clean-1',
      raw_item_id: 'raw-1',
      clean_start: 0,
      clean_end: 40,
      raw_start: 18,
      raw_end: 58,
    });

    renderWithProviders(<SourceInspectorPage />, '/inspector?decision_id=dec-1');

    await waitFor(() => {
      expect(screen.getByText(/Verify clean → raw offset mapping/i)).toBeInTheDocument();
    });

    await user.click(screen.getByRole('button', { name: /Resolve raw span/i }));
    await waitFor(() => {
      expect(resolveSpy).toHaveBeenCalledWith('clean-1', 0, 40);
      expect(screen.getByText(/Raw \[18, 58\]/i)).toBeInTheDocument();
    });
  });
});

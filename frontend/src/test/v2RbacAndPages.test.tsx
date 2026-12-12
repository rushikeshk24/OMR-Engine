import type { ReactNode } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { orgMindApi } from '@/api/client';
import { ProtectedRoute } from '@/components/auth/ProtectedRoute';
import { AppShell } from '@/components/layout/AppShell';
import { getMobileTabsForRole, getNavItemsForRole } from '@/components/layout/navigation';
import { RestrictedChip } from '@/components/shared/RestrictedChip';
import { RoleBadge } from '@/components/shared/RoleBadge';
import { SetupChecklist } from '@/components/shared/SetupChecklist';
import { AskPage } from '@/pages/AskPage';
import { DecisionDetailPage } from '@/pages/DecisionDetailPage';
import { MembersPage } from '@/pages/MembersPage';
import { PrivacyRetentionPage } from '@/pages/PrivacyRetentionPage';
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

describe('Phase 12 v2 RBAC guards, role navigation, and components', () => {
  afterEach(() => {
    cleanup();
  });

  beforeEach(() => {
    useAuthStore.getState().logout();
    vi.restoreAllMocks();
  });

  it('tracks org role and membership status in authStore and enforces ProtectedRoute', () => {
    useAuthStore.getState().setSession('tok-emp', {
      id: 'u-emp',
      name: 'Maya Lin',
      email: 'maya@acme.com',
      role: 'Viewer',
      org_role: 'EMPLOYEE',
      membership_status: 'active',
      workspace_id: 'ws-1',
      workspace_name: 'Acme',
    });

    expect(useAuthStore.getState().role).toBe('EMPLOYEE');
    expect(useAuthStore.getState().membershipStatus).toBe('active');
    expect(useAuthStore.getState().isAdmin()).toBe(false);
    expect(useAuthStore.getState().hasRole('EMPLOYEE')).toBe(true);
    expect(useAuthStore.getState().hasRole('ADMIN')).toBe(false);

    renderWithProviders(
      <Routes>
        <Route
          path="/members"
          element={
            <ProtectedRoute requiredRole="ADMIN">
              <div>Admin Members Table</div>
            </ProtectedRoute>
          }
        />
      </Routes>,
      '/members',
    );
    expect(screen.getByText('Access restricted')).toBeInTheDocument();
    expect(screen.queryByText('Admin Members Table')).not.toBeInTheDocument();

    // Deactivated membership redirects to /login
    useAuthStore.getState().setSession('tok-deact', {
      id: 'u-deact',
      name: 'Old User',
      email: 'old@acme.com',
      role: 'Admin',
      org_role: 'ADMIN',
      membership_status: 'deactivated',
      workspace_id: 'ws-1',
      workspace_name: 'Acme',
    });
    expect(useAuthStore.getState().isAuthenticated).toBe(false);

    renderWithProviders(
      <Routes>
        <Route
          path="/sources"
          element={
            <ProtectedRoute requiredRole="ADMIN">
              <div>Sources Admin</div>
            </ProtectedRoute>
          }
        />
        <Route path="/login" element={<div>Login Redirect</div>} />
      </Routes>,
      '/sources',
    );
    expect(screen.getByText('Login Redirect')).toBeInTheDocument();
  });

  it('configures navigation strictly by role and hides Admin links from Employees in AppShell', () => {
    const empNav = getNavItemsForRole('EMPLOYEE').map((i) => i.to);
    expect(empNav).toContain('/dashboard');
    expect(empNav).toContain('/ask');
    expect(empNav).toContain('/decisions');
    expect(empNav).toContain('/graph');
    expect(empNav).toContain('/impact');
    expect(empNav).not.toContain('/sources');
    expect(empNav).not.toContain('/members');
    expect(empNav).not.toContain('/privacy');
    expect(empNav).not.toContain('/audit-log');
    expect(empNav).not.toContain('/identities');
    expect(empNav).not.toContain('/review-queue');

    const adminNav = getNavItemsForRole('ADMIN').map((i) => i.to);
    expect(adminNav).toEqual(
      expect.arrayContaining([
        '/sources',
        '/members',
        '/agents',
        '/review-queue',
        '/privacy',
        '/audit-log',
        '/identities',
      ]),
    );
    expect(getMobileTabsForRole('EMPLOYEE').map((t) => t.to)).not.toContain('/review-queue');
    expect(getMobileTabsForRole('ADMIN').map((t) => t.to)).toContain('/review-queue');

    const rqSpy = vi.spyOn(orgMindApi, 'getReviewQueue').mockResolvedValue([]);
    useAuthStore.getState().setSession('tok-emp', {
      id: 'u-emp',
      name: 'Maya Lin',
      email: 'maya@acme.com',
      role: 'Viewer',
      org_role: 'EMPLOYEE',
      membership_status: 'active',
      workspace_id: 'ws-1',
      workspace_name: 'Acme',
    });

    renderWithProviders(
      <AppShell>
        <div>Workspace Home</div>
      </AppShell>,
      '/dashboard',
    );
    expect(screen.queryByText('Sources')).not.toBeInTheDocument();
    expect(screen.queryByText('Members')).not.toBeInTheDocument();
    expect(rqSpy).not.toHaveBeenCalled();
  });

  it('renders RestrictedChip, RoleBadge, SetupChecklist, and DecisionDetail mixed redaction', async () => {
    renderWithProviders(
      <div>
        <RestrictedChip />
        <RoleBadge role="ADMIN" />
        <RoleBadge role="EMPLOYEE" />
        <SetupChecklist
          hasConnectedSource
          hasConfiguredScope={false}
          hasInvitedMembers={false}
          hasConfiguredPrivacy
        />
      </div>,
    );
    expect(screen.getByText('Restricted source')).toBeInTheDocument();
    expect(screen.getByText('Admin')).toBeInTheDocument();
    expect(screen.getByText('Employee')).toBeInTheDocument();
    expect(screen.getByText('2/4 complete')).toBeInTheDocument();
    cleanup();

    useAuthStore.getState().setSession('tok-emp', {
      id: 'u-emp',
      name: 'Maya Lin',
      email: 'maya@acme.com',
      role: 'Viewer',
      org_role: 'EMPLOYEE',
      membership_status: 'active',
      workspace_id: 'ws-1',
    });

    vi.spyOn(orgMindApi, 'getDecision').mockResolvedValue({
      id: 'dec-mix',
      title: 'Gateway Policy',
      summary: 'Summary',
      rationale: ['Reason'],
      options_considered: [],
      decided_by: ['Elena'],
      decided_at: '2026-07-01',
      status: 'active',
      confidence: 0.9,
      evidence: [
        { restricted: true, label: 'Restricted source' },
        {
          source: 'slack',
          source_id: 'slk-1',
          channel_or_subject: '#eng',
          snippet: 'Public evidence snippet',
        },
      ],
    });

    const user = userEvent.setup();
    renderWithProviders(
      <Routes>
        <Route path="/decisions/:id" element={<DecisionDetailPage />} />
      </Routes>,
      '/decisions/dec-mix',
    );

    await waitFor(() => expect(screen.getByText('Gateway Policy')).toBeInTheDocument());
    await user.click(screen.getByRole('tab', { name: /Evidence/i }));
    expect(screen.getByText('Restricted source')).toBeInTheDocument();
    expect(screen.getByText(/Public evidence snippet/)).toBeInTheDocument();
  });

  it('renders AskPage No accessible information found state with Request access from admin', async () => {
    const user = userEvent.setup();
    useAuthStore.getState().setSession('tok-emp', {
      id: 'u-emp',
      name: 'Maya Lin',
      email: 'maya@acme.com',
      role: 'Viewer',
      org_role: 'EMPLOYEE',
      membership_status: 'active',
      workspace_id: 'ws-1',
      workspace_name: 'Acme Robotics',
    });

    vi.spyOn(orgMindApi, 'streamAsk').mockImplementation(async (_q, onEvent) => {
      onEvent({
        type: 'answer',
        data: {
          workspace_id: 'ws-1',
          query_id: 'q-1',
          answer: 'No accessible information found.',
          verified_answer: 'No accessible information found.',
          intent: 'general',
          spec_intent_code: 'GENERAL',
          confidence: 0,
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
          insufficient_evidence: true,
          citation_verification_status: 'insufficient_evidence',
          verification_status: 'insufficient_evidence',
          verification_explanation: '',
          verification_summary: {
            overall_status: 'insufficient_evidence',
            total_claims: 0,
            verified_count: 0,
            partially_supported_count: 0,
            unsupported_count: 0,
            invalid_reference_count: 0,
            unverifiable_count: 0,
            verified_confidence: 0,
            explanation: '',
          },
          required_retrieval_sources: ['vector'],
          sources_queried: ['vector'],
          partial_failures: [],
          provider_name: 'ollama',
          model_name: 'qwen2.5:1.5b',
          verifier_provider_name: 'ollama',
          verifier_model_name: 'qwen2.5:1.5b',
          latency_ms: 12,
        },
      });
      onEvent({ type: 'done', data: { query_id: 'q-1' } });
    });

    renderWithProviders(<AskPage />, '/ask');
    await user.type(screen.getByLabelText('Ask OrgMind a question'), 'Executive salary memo?');
    await user.click(screen.getByRole('button', { name: 'Ask' }));

    await waitFor(() =>
      expect(screen.getByRole('heading', { name: 'No accessible information found' })).toBeInTheDocument(),
    );
    await user.click(screen.getByRole('button', { name: /Request access from admin/i }));
    expect(screen.getByText(/maya@acme.com/i)).toBeInTheDocument();
  });

  it('renders MembersPage roster & deactivate confirm and PrivacyRetentionPage Who can see what table', async () => {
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

    vi.spyOn(orgMindApi, 'listOrgMembers').mockResolvedValue({
      members: [
        {
          id: 'm-1',
          user_id: 'u-adm',
          workspace_id: 'ws-1',
          name: 'Elena Rostova',
          email: 'elena@acme.com',
          role: 'ADMIN',
          legacy_role: 'Admin',
          status: 'active',
          token_version: 1,
          created_at: '2026-12-10T00:00:00Z',
          updated_at: '2026-12-10T00:00:00Z',
        },
        {
          id: 'm-2',
          user_id: 'u-emp',
          workspace_id: 'ws-1',
          name: 'Maya Lin',
          email: 'maya@acme.com',
          role: 'EMPLOYEE',
          legacy_role: 'Viewer',
          status: 'active',
          token_version: 1,
          created_at: '2026-12-10T00:00:00Z',
          updated_at: '2026-12-10T00:00:00Z',
        },
      ],
      invitations: [],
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

    renderWithProviders(<MembersPage />, '/members');
    await waitFor(() => expect(screen.getByText('Maya Lin')).toBeInTheDocument());
    await user.click(screen.getAllByRole('button', { name: /Deactivate/i })[1]);
    expect(screen.getByText(/Access ends immediately/i)).toBeInTheDocument();

    renderWithProviders(<PrivacyRetentionPage />, '/privacy');
    await waitFor(() => expect(screen.getByText('Who can see what')).toBeInTheDocument());
    expect(screen.getByText('Gmail threads')).toBeInTheDocument();
  });
});

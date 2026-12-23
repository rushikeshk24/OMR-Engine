import { expect, test, type Page } from '@playwright/test';

const TEST_USER = {
  id: 'usr_1',
  name: 'Elena Rostova',
  email: 'elena@acmecorp.com',
  role: 'Admin' as const,
  workspace_id: 'ws_1',
  workspace_name: 'Acme Engineering',
};

const TEST_WORKSPACE = {
  id: 'ws_1',
  name: 'Acme Engineering',
  domain: 'acmecorp.com',
  primary_focus: 'Product & Engineering decisions',
  data_residency: 'eu-central',
  exclude_direct_messages: true,
  auto_redact_pii: true,
  mirror_source_permissions: true,
  retention_days: 365,
  onboarding_completed: true,
};

const TEST_DECISIONS = [
  {
    id: 'dec_001',
    title: 'Adopt Stripe Billing for usage-based metering',
    summary: 'Engineering and Finance standardized on Stripe Billing for real-time usage metering and EU residency.',
    rationale: ['Native idempotent usage webhooks save ~6 engineering weeks', '18% 2-year volume discount'],
    options_considered: [
      { name: 'Stripe Billing (Vendor X)', selected: true },
      { name: 'Vendor Y', selected: false, rejected_because: 'Lacks Frankfurt EU data residency until Q4' },
    ],
    decided_by: ['Marcus Vance', 'Elena Rostova'],
    decided_at: '2026-03-16',
    status: 'active',
    confidence: 0.96,
    tags: ['Billing', 'Vendor'],
    evidence: [
      {
        source: 'slack',
        source_id: 'C123/1710248280',
        span: [0, 95],
        raw_start: 0,
        raw_end: 95,
        author: 'Marcus Vance',
        timestamp: '12 Mar',
        channel_or_subject: '#vendor-eval',
        snippet: 'Stripe Billing supports idempotent usage webhooks out of the box.',
        url: 'https://slack.example.com/archives/C123',
      },
    ],
    dependencies: [
      { id: 'feat_checkout', title: 'Checkout Metering API', relation: 'DEPENDS_ON' },
    ],
    history: [
      { id: 'h1', timestamp: '2026-03-16 14:22 UTC', actor: 'Marcus Vance', action: 'Decision approved' },
    ],
  },
];

async function mockFastApiSpecEndpoints(page: Page) {
  await page.route('**/auth/login', async (route) => {
    if (route.request().resourceType() === 'document') return route.continue();
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        access_token: 'jwt-test-token',
        token_type: 'bearer',
        user: TEST_USER,
      }),
    });
  });

  await page.route('**/auth/me', async (route) => {
    if (route.request().resourceType() === 'document') return route.continue();
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(TEST_USER),
    });
  });

  await page.route('**/workspaces/me', async (route) => {
    if (route.request().resourceType() === 'document') return route.continue();
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(TEST_WORKSPACE),
    });
  });

  await page.route('**/workspaces/members', async (route) => {
    if (route.request().resourceType() === 'document') return route.continue();
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify([TEST_USER]),
    });
  });

  await page.route('**/roles', async (route) => {
    if (route.request().resourceType() === 'document') return route.continue();
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify([
        { name: 'Admin', capabilities: ['ask_and_inspect', 'verify_and_edit_decisions', 'manage_sources'] },
        { name: 'Editor', capabilities: ['ask_and_inspect', 'verify_and_edit_decisions'] },
        { name: 'Viewer', capabilities: ['ask_and_inspect'] },
      ]),
    });
  });

  await page.route('**/sources', async (route) => {
    if (route.request().resourceType() === 'document') return route.continue();
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify([
        {
          id: 'src_slack',
          type: 'slack',
          name: 'Slack',
          status: 'connected',
          scope_summary: '18 channels · Public only',
          last_sync: '2m ago',
          items_ingested: 14820,
          channels_or_labels: ['#vendor-eval', '#arch-rfc'],
        },
        {
          id: 'src_gmail',
          type: 'gmail',
          name: 'Gmail',
          status: 'disconnected',
          scope_summary: 'Shared aliases',
          last_sync: null,
          items_ingested: 0,
        },
      ]),
    });
  });

  await page.route('**/sources/*/connect', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ status: 'connected' }),
    });
  });

  await page.route('**/sources/*/sync', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ status: 'syncing' }),
    });
  });

  await page.route('**/decisions/dec_001', async (route) => {
    if (route.request().resourceType() === 'document') return route.continue();
    if (route.request().method() === 'PATCH') {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ ...TEST_DECISIONS[0], status: 'active' }),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(TEST_DECISIONS[0]),
    });
  });

  await page.route('**/decisions*', async (route) => {
    if (route.request().resourceType() === 'document') return route.continue();
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(TEST_DECISIONS),
    });
  });

  await page.route('**/review-queue*', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify([
        {
          id: 'rq_1',
          decision_id: 'dec_001',
          title: 'Pause self-serve trial extensions',
          reason: 'Inferred from #gtm-ops thread; no formal owner sign-off found.',
          source: 'slack',
          source_label: 'Slack #gtm-ops',
          confidence: 0.68,
          created_at: '45m ago',
        },
      ]),
    });
  });

  await page.route('**/agents/status', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        pipeline_state: 'idle',
        total_items_ingested: 14820,
        celery_worker_available: true,
        neo4j_available: true,
        chromadb_available: true,
        agents: [
          {
            id: 'cleaner',
            name: 'Cleaner',
            status: 'operational',
            config_status: 'configured',
            availability: 'available',
            throughput: '62 msg/s',
            latency_ms: 48,
            processed_count: 140,
            recent_failures: 0,
          },
          {
            id: 'extractor',
            name: 'Extractor',
            status: 'operational',
            config_status: 'configured',
            availability: 'available',
            throughput: '28 msg/s',
            latency_ms: 340,
            processed_count: 42,
            recent_failures: 0,
          },
        ],
        logs: [
          {
            id: 'log_1',
            timestamp: '11:40:02',
            agent: 'Extractor',
            level: 'info',
            message: 'Extracted decision dec_001 from #vendor-eval',
          },
        ],
      }),
    });
  });

  await page.route('**/pipeline/runs*', async (route) => {
    if (route.request().resourceType() === 'document') return route.continue();
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify([]),
    });
  });

  await page.route('**/ask/stream', async (route) => {
    if (route.request().resourceType() === 'document') return route.continue();
    const sseBody = [
      'event: stage\ndata: {"stage":"routing","status":"completed","intent":"why","spec_intent_code":"WHY"}\n\n',
      'event: chain\ndata: [{"step":1,"label":"Context","summary":"Real-time metered billing & EU residency needed."},{"step":2,"label":"Options","summary":"Evaluated Stripe Billing (Vendor X) vs Vendor Y."},{"step":3,"label":"Trade-offs","summary":"Vendor Y lacked Frankfurt EU data residency."},{"step":4,"label":"Decision","summary":"Adopted Stripe Billing (dec_001)."}]\n\n',
      'event: citation\ndata: {"index":1,"source":"slack","source_id":"C123/1710248280","author":"Marcus Vance","timestamp":"12 Mar","channel_or_subject":"#vendor-eval","snippet":"Stripe Billing supports idempotent usage webhooks out of the box.","decision_id":"dec_001","verified":true}\n\n',
      'event: token\ndata: "OrgMind verified that Engineering chose Stripe Billing because it supports native idempotent usage webhooks [1]."\n\n',
      'event: verification\ndata: {"verification_status":"verified","verification_explanation":"All claims matched raw Slack evidence.","verified_answer":"OrgMind verified that Engineering chose Stripe Billing because it supports native idempotent usage webhooks [1].","verification_summary":{"overall_status":"verified","total_claims":1,"verified_count":1,"partially_supported_count":0,"unsupported_count":0,"invalid_reference_count":0,"unverifiable_count":0,"verified_confidence":0.95,"explanation":"All claims verified."},"claim_verifications":[],"unsupported_claims":[],"partially_supported_claims":[]}\n\n',
      'event: confidence\ndata: {"score":0.95,"label":"High"}\n\n',
      'event: done\ndata: {"query_id":"q_001","streamed_incrementally":true}\n\n',
    ].join('');

    await route.fulfill({
      status: 200,
      contentType: 'text/event-stream',
      body: sseBody,
    });
  });

  await page.route('**/graph/stats', async (route) => {
    if (route.request().resourceType() === 'document') return route.continue();
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        workspace_id: 'ws_1',
        total_nodes: 3,
        total_relationships: 2,
        node_counts_by_label: { Decision: 1, Person: 1, Vendor: 1 },
        relationship_counts_by_type: { MADE: 1, ABOUT: 1 },
      }),
    });
  });

  await page.route('**/graph/nodes*', async (route) => {
    if (route.request().resourceType() === 'document') return route.continue();
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify([
        { id: 'dec_001', labels: ['Decision'], properties: { title: 'Adopt Stripe Billing', status: 'active' } },
        { id: 'person_marcus', labels: ['Person'], properties: { name: 'Marcus Vance' } },
        { id: 'vendor_stripe', labels: ['Vendor'], properties: { name: 'Stripe' } },
      ]),
    });
  });

  await page.route('**/graph/relationships*', async (route) => {
    if (route.request().resourceType() === 'document') return route.continue();
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify([
        {
          source_id: 'person_marcus',
          source_labels: ['Person'],
          relationship_type: 'MADE',
          target_id: 'dec_001',
          target_labels: ['Decision'],
          properties: {},
        },
        {
          source_id: 'dec_001',
          source_labels: ['Decision'],
          relationship_type: 'ABOUT',
          target_id: 'vendor_stripe',
          target_labels: ['Vendor'],
          properties: {},
        },
      ]),
    });
  });

  await page.route('**/graph/decisions/*', async (route) => {
    if (route.request().resourceType() === 'document') return route.continue();
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        decision: { id: 'dec_001', labels: ['Decision'], properties: { title: 'Adopt Stripe Billing' } },
        neighbors: [
          { id: 'person_marcus', labels: ['Person'], properties: { name: 'Marcus Vance' } },
          { id: 'vendor_stripe', labels: ['Vendor'], properties: { name: 'Stripe' } },
        ],
        relationships: [
          {
            source_id: 'person_marcus',
            source_labels: ['Person'],
            relationship_type: 'MADE',
            target_id: 'dec_001',
            target_labels: ['Decision'],
            properties: {},
          },
        ],
      }),
    });
  });

  await page.route('**/impact', async (route) => {
    if (route.request().resourceType() === 'document') return route.continue();
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        entity_id: 'dec_001',
        entity_name: 'Adopt Stripe Billing for usage-based metering',
        risk_level: 'High',
        risk_score: 84,
        summary: '3 items affected across Billing and Platform teams.',
        affected_decisions: [
          {
            id: 'dec_002',
            name: 'Deprecate webhook v1',
            category: 'decision',
            impact_type: 'direct',
            risk: 'High',
            relation: 'DEPENDS_ON',
            owner: 'Elena Rostova',
          },
        ],
        affected_teams: [
          {
            id: 'team_billing',
            name: 'Billing Platform',
            category: 'team',
            impact_type: 'indirect',
            risk: 'Medium',
            relation: 'OWNS',
          },
        ],
        affected_documents: [],
        affected_integrations: [],
        risk_factors: [
          {
            name: 'Direct dependent decisions',
            weight: 0.4,
            raw_value: 2,
            contribution: 36,
            description: '2 downstream decisions depend directly on Stripe Billing.',
          },
        ],
      }),
    });
  });

  await page.route('**/cleaning/clean-items*', async (route) => {
    if (route.request().resourceType() === 'document') return route.continue();
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify([
        {
          id: 'clean_1',
          raw_item_id: 'raw_1',
          workspace_id: 'ws_1',
          source: 'slack',
          source_id: 'C123/1710248280',
          cleaned_text: 'Stripe Billing supports idempotent usage webhooks out of the box.',
          source_content_hash: 'h1',
          clean_hash: 'h2',
          access_scope: ['workspace'],
          source_metadata: {},
          offset_map: [{ clean_start: 0, clean_end: 65, raw_start: 0, raw_end: 65, kind: 'text' }],
          redaction_summary: {},
          cleaner_version: '1.0.0',
          status: 'cleaned',
          created_at: '2026-03-16T14:00:00Z',
          updated_at: '2026-03-16T14:00:00Z',
        },
      ]),
    });
  });

  await page.route('**/ingestion/raw-items*', async (route) => {
    if (route.request().resourceType() === 'document') return route.continue();
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify([
        {
          id: 'raw_1',
          workspace_id: 'ws_1',
          source: 'slack',
          source_id: 'C123/1710248280',
          raw_text: 'Stripe Billing supports idempotent usage webhooks out of the box.',
          content_hash: 'h1',
          access_scope: ['workspace'],
          source_metadata: {},
          created_at: '2026-03-16T14:00:00Z',
        },
      ]),
    });
  });
}

test('full 12-screen desktop and mobile verification', async ({ page }) => {
  await mockFastApiSpecEndpoints(page);

  // 1a. Login
  await page.goto('/login');
  await expect(page.getByRole('heading', { name: /Sign in to your workspace/i })).toBeVisible();
  await page.getByLabel('Work email').fill('elena@acmecorp.com');
  await page.getByLabel('Password', { exact: true }).fill('secret');
  await page.getByRole('button', { name: /Sign in to OrgMind/i }).click();

  // 1b. Onboarding Wizard
  await expect(page).toHaveURL(/\/onboarding/);
  await expect(page.getByRole('heading', { name: /Name your workspace/i })).toBeVisible();
  await page.getByRole('button', { name: /Continue to sources/i }).click();
  await page.getByRole('button', { name: /Continue to privacy/i }).click();
  await page.getByRole('button', { name: /Launch OrgMind workspace/i }).click();

  // 3. Dashboard
  await expect(page).toHaveURL(/\/dashboard/);
  await expect(page.getByRole('heading', { name: /Good morning, Elena/i })).toBeVisible();
  await expect(page.getByText('Pause self-serve trial extensions')).toBeVisible();

  // 2. Sources
  await page.goto('/sources');
  await expect(page.getByRole('heading', { name: /Connected Sources/i })).toBeVisible();
  await expect(page.getByText('14,820')).toBeVisible();

  // 4. Ask (SSE streaming + Citation Verifier)
  await page.goto('/ask');
  await page.getByLabel('Ask OrgMind a question').fill('Why did we choose Vendor X?');
  await page.getByRole('button', { name: 'Ask', exact: true }).click();
  await expect(page.getByText(/OrgMind verified that Engineering chose Stripe Billing/i)).toBeVisible();
  await expect(page.getByText(/High confidence · 95%/i)).toBeVisible();

  // 5. Decision Explorer
  await page.goto('/decisions');
  await expect(page.getByRole('heading', { name: /Decision Explorer/i })).toBeVisible();
  await expect(page.getByText('Adopt Stripe Billing for usage-based metering')).toBeVisible();

  // 6. Decision Detail (5 tabs)
  await page.goto('/decisions/dec_001');
  await expect(page.getByRole('heading', { name: /Adopt Stripe Billing for usage-based metering/i })).toBeVisible();
  await page.getByRole('tab', { name: /Evidence/i }).click();
  await expect(page.getByText(/Stripe Billing supports idempotent usage webhooks/i)).toBeVisible();

  // 7. Knowledge Graph + Accessible List View
  await page.goto('/graph');
  await expect(page.getByRole('heading', { name: /Knowledge Graph/i })).toBeVisible();
  await page.getByRole('button', { name: /List view/i }).click();
  await expect(page.getByText('Marcus Vance')).toBeVisible();

  // 8. Impact Analysis
  await page.goto('/impact?entity_id=dec_001');
  await expect(page.getByRole('heading', { name: /What breaks if we change this\?/i })).toBeVisible();
  await expect(page.getByText(/High risk · 84/i)).toBeVisible();

  // 9. Agents Monitor
  await page.goto('/agents');
  await expect(page.getByRole('heading', { name: /Agents Monitor/i })).toBeVisible();
  await expect(page.getByText('62 msg/s')).toBeVisible();

  // 10. Source Inspector
  await page.goto('/inspector?decision_id=dec_001&source_id=C123%2F1710248280');
  await expect(page.getByRole('heading', { name: /Source Inspector/i })).toBeVisible();
  await expect(page.getByText(/Verify clean → raw offset mapping/i)).toBeVisible();

  // 11. Settings & Privacy
  await page.goto('/settings');
  await expect(page.getByRole('heading', { name: /Settings & Privacy/i })).toBeVisible();
  await page.getByRole('tab', { name: /Members & roles/i }).click();
  await expect(page.getByText(/Role-based access matrix/i)).toBeVisible();

  // 12. Mobile Responsive Viewport (<768px)
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/dashboard');
  await expect(page.getByRole('navigation', { name: /Mobile navigation/i })).toBeVisible();
  await page.goto('/ask');
  await expect(page.getByRole('navigation', { name: /Mobile navigation/i })).toBeVisible();
  await page.goto('/decisions/dec_001');
  await expect(page.getByRole('navigation', { name: /Mobile navigation/i })).toBeVisible();
});

test('Phase 12 v2 Admin onboarding, source scope, invite & employee accept journey', async ({ page }) => {
  const adminUser = {
    ...TEST_USER,
    org_role: 'ADMIN' as const,
    membership_status: 'active' as const,
  };
  let activeSessionUser = adminUser;
  let connected = false;
  let invitedEmails: string[] = [];

  await page.route('**/auth/signup-org', async (route) => {
    activeSessionUser = adminUser;
    await route.fulfill({
      status: 201,
      contentType: 'application/json',
      body: JSON.stringify({
        access_token: 'jwt-admin-v2',
        token_type: 'bearer',
        workspace: { ...TEST_WORKSPACE, name: 'Nova Robotics', domain: 'novarobotics.com' },
        user: adminUser,
        membership: {
          id: 'mem-1',
          user_id: adminUser.id,
          workspace_id: 'ws_1',
          name: adminUser.name,
          email: adminUser.email,
          role: 'ADMIN',
          legacy_role: 'Admin',
          status: 'active',
          token_version: 1,
          created_at: '2026-12-12T00:00:00Z',
          updated_at: '2026-12-12T00:00:00Z',
        },
      }),
    });
  });

  await page.route('**/auth/me', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(activeSessionUser),
    });
  });

  await page.route('**/workspaces/me', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ ...TEST_WORKSPACE, name: 'Nova Robotics', domain: 'novarobotics.com' }),
    });
  });

  await page.route('**/sources', async (route) => {
    if (route.request().resourceType() === 'document') return route.continue();
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify([
        {
          id: 'src_slack',
          type: 'slack',
          name: 'Slack',
          status: connected ? 'connected' : 'disconnected',
          scope_summary: connected ? '#vendor-eval (public)' : 'Not connected',
          last_sync: connected ? 'Just now' : null,
          items_ingested: connected ? 42 : 0,
          channels_or_labels: ['#vendor-eval'],
          scope: { channel_ids: ['C_VENDOR'], exclude_private: true },
        },
      ]),
    });
  });

  await page.route('**/sources/*/connect', async (route) => {
    connected = true;
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ status: 'connected', message: 'Connected slack source.' }),
    });
  });

  await page.route('**/sources/*/scope', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        id: 'src_slack',
        type: 'slack',
        name: 'Slack',
        status: 'connected',
        items_ingested: 42,
      }),
    });
  });

  await page.route('**/sources/slack/channels*', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify([
        { id: 'C_VENDOR', name: 'vendor-eval', is_private: false, num_members: 18, topic: 'Vendors' },
      ]),
    });
  });

  await page.route('**/members', async (route) => {
    if (route.request().resourceType() === 'document') return route.continue();
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        members: [
          {
            id: 'mem-1',
            user_id: adminUser.id,
            workspace_id: 'ws_1',
            name: adminUser.name,
            email: adminUser.email,
            role: 'ADMIN',
            legacy_role: 'Admin',
            status: 'active',
            token_version: 1,
            created_at: '2026-12-12T00:00:00Z',
            updated_at: '2026-12-12T00:00:00Z',
          },
        ],
        invitations: invitedEmails.map((em, i) => ({
          id: `inv-${i}`,
          workspace_id: 'ws_1',
          email: em,
          role: 'EMPLOYEE',
          status: 'pending',
          expires_at: '2026-12-19T00:00:00Z',
          created_at: '2026-12-12T00:00:00Z',
        })),
      }),
    });
  });

  await page.route('**/members/invite', async (route) => {
    invitedEmails = ['maya.lin@novarobotics.com'];
    await route.fulfill({
      status: 201,
      contentType: 'application/json',
      body: JSON.stringify({
        invited_count: 1,
        skipped_emails: [],
        invitations: [
          {
            id: 'inv-1',
            workspace_id: 'ws_1',
            email: 'maya.lin@novarobotics.com',
            role: 'EMPLOYEE',
            status: 'pending',
            expires_at: '2026-12-19T00:00:00Z',
            created_at: '2026-12-12T00:00:00Z',
          },
        ],
      }),
    });
  });

  await page.route('**/invitations/*/accept', async (route) => {
    const empUser = {
      id: 'usr_emp',
      name: 'Maya Lin',
      email: 'maya.lin@novarobotics.com',
      role: 'Viewer' as const,
      org_role: 'EMPLOYEE' as const,
      membership_status: 'active' as const,
      workspace_id: 'ws_1',
      workspace_name: 'Nova Robotics',
    };
    activeSessionUser = empUser;
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        access_token: 'jwt-emp-v2',
        token_type: 'bearer',
        user: empUser,
        workspace_name: 'Nova Robotics',
        membership: {
          id: 'mem-2',
          user_id: empUser.id,
          workspace_id: 'ws_1',
          name: empUser.name,
          email: empUser.email,
          role: 'EMPLOYEE',
          legacy_role: 'Viewer',
          status: 'active',
          token_version: 1,
          created_at: '2026-12-12T00:00:00Z',
          updated_at: '2026-12-12T00:00:00Z',
        },
      }),
    });
  });

  await page.route('**/review-queue*', async (route) => {
    await route.fulfill({ status: 200, contentType: 'application/json', body: '[]' });
  });
  await page.route('**/decisions*', async (route) => {
    if (route.request().resourceType() === 'document') return route.continue();
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(TEST_DECISIONS) });
  });

  // 1. Admin creates organization (/signup-org -> /onboarding checklist)
  await page.goto('/signup-org');
  await page.getByLabel('Your name').fill('Elena Rostova');
  await page.getByLabel('Work email').fill('elena@novarobotics.com');
  await page.getByLabel('Password', { exact: true }).fill('StrongAdminPassword!1');
  await page.getByRole('button', { name: /Continue to organization/i }).click();

  await page.getByLabel('Organization name').fill('Nova Robotics');
  await page.getByLabel('Company domain').fill('novarobotics.com');
  await page.getByRole('button', { name: /Create organization/i }).click();
  await expect(page).toHaveURL(/\/onboarding/);
  await expect(page.getByText('Set up OrgMind')).toBeVisible();

  // 2. Admin connects Slack + configures scope (/sources)
  await page.goto('/sources');
  await page.getByRole('button', { name: /Connect Slack/i }).click();
  await expect(page.getByRole('button', { name: /Manage scope/i })).toBeVisible();
  await page.getByRole('button', { name: /Manage scope/i }).click();
  await expect(page.getByText('#vendor-eval', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: /Save scope/i }).click();

  // 3. Admin invites teammate (/members)
  await page.goto('/members');
  await page.getByRole('button', { name: /Invite people/i }).click();
  await page.getByLabel(/Work emails/i).fill('maya.lin@novarobotics.com');
  await page.getByRole('button', { name: /Send invites/i }).click();
  await expect(page.getByText('maya.lin@novarobotics.com')).toBeVisible();

  // 4. Employee accepts invite and lands on Employee Home (no Sources link!)
  await page.goto('/invitations/raw_invite_token_123');
  await page.getByLabel('Full name').fill('Maya Lin');
  await page.getByLabel('Set password', { exact: true }).fill('EmployeePass!1');
  await page.getByRole('button', { name: /Join workspace/i }).click();
  await expect(page).toHaveURL(/\/dashboard/);
  await expect(page.getByRole('heading', { name: /Good morning, Maya/i })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Sources' })).toHaveCount(0);
});

test('Phase 12 v2 Employee restricted Ask, 403 Admin route guard & Mobile smoke test', async ({
  page,
}) => {
  await mockFastApiSpecEndpoints(page);

  const empUser = {
    id: 'usr_emp_2',
    name: 'Devon Viewer',
    email: 'devon@acmecorp.com',
    role: 'Viewer' as const,
    org_role: 'EMPLOYEE' as const,
    membership_status: 'active' as const,
    workspace_id: 'ws_1',
    workspace_name: 'Acme Engineering',
  };

  await page.route('**/auth/login', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        access_token: 'jwt-emp-only',
        token_type: 'bearer',
        user: empUser,
      }),
    });
  });

  await page.route('**/auth/me', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(empUser),
    });
  });

  await page.route('**/ask/stream', async (route) => {
    const sseRestricted = [
      'event: stage\ndata: {"stage":"routing","status":"completed","intent":"general"}\n\n',
      'event: citation\ndata: {"index":1,"source":"restricted","source_id":"restricted","snippet":"Restricted source","verified":false}\n\n',
      'event: token\ndata: "Partial verified context [1]."\n\n',
      'event: answer\ndata: {"verified_answer":"Partial verified context [1].","insufficient_evidence":false,"query_id":"q_r1"}\n\n',
      'event: done\ndata: {"query_id":"q_r1"}\n\n',
    ].join('');
    await route.fulfill({
      status: 200,
      contentType: 'text/event-stream',
      body: sseRestricted,
    });
  });

  // 1. Employee login skips Admin onboarding and lands on Employee Home
  await page.goto('/login');
  await page.getByLabel('Work email').fill('devon@acmecorp.com');
  await page.getByLabel('Password', { exact: true }).fill('secret');
  await page.getByRole('button', { name: /Sign in to OrgMind/i }).click();
  await expect(page).toHaveURL(/\/dashboard/);
  await expect(page.getByRole('heading', { name: /Good morning, Devon/i })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Members' })).toHaveCount(0);

  // 2. Ask renders Restricted source lock chip
  await page.goto('/ask');
  await page.getByLabel('Ask OrgMind a question').fill('Tell me confidential info');
  await page.getByRole('button', { name: 'Ask', exact: true }).click();
  await expect(page.getByText('Restricted source').first()).toBeVisible();

  // 3. Employee blocked cleanly on /members (403 Access restricted)
  await page.goto('/members');
  await expect(page.getByText('Access restricted')).toBeVisible();
  await expect(page.getByText('HTTP 403')).toBeVisible();

  // 4. Mobile smoke test (<768px)
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/dashboard');
  const mobileNav = page.getByRole('navigation', { name: /Mobile navigation/i });
  await expect(mobileNav).toBeVisible();
  await expect(mobileNav.getByRole('link', { name: 'Impact', exact: true })).toBeVisible();
  await page.goto('/ask');
  await expect(mobileNav).toBeVisible();
});

test('Phase 14b AI Models Admin configuration and Employee Ask model selector', async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.setItem(
      'orgmind-auth',
      JSON.stringify({
        state: {
          token: 'jwt-adm-14',
          isAuthenticated: true,
          role: 'ADMIN',
          membershipStatus: 'active',
          user: {
            id: 'u-adm-14',
            name: 'Elena Rostova',
            email: 'elena@acmecorp.com',
            role: 'Admin',
            org_role: 'ADMIN',
            membership_status: 'active',
            workspace_id: 'ws-acme',
            workspace_name: 'Acme Engineering',
          },
        },
        version: 0,
      }),
    );
  });

  await page.route('**/auth/me', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        id: 'u-adm-14',
        name: 'Elena Rostova',
        email: 'elena@acmecorp.com',
        role: 'Admin',
        org_role: 'ADMIN',
        membership_status: 'active',
        workspace_id: 'ws-acme',
        workspace_name: 'Acme Engineering',
      }),
    });
  });

  await page.route('**/workspaces/me', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        id: 'ws-acme',
        name: 'Acme Engineering',
        domain: 'acmecorp.com',
        data_residency: 'eu-central',
        retention_days: 365,
        exclude_direct_messages: true,
        auto_redact_pii: true,
        mirror_source_permissions: true,
        created_at: '2026-12-10T00:00:00Z',
      }),
    });
  });
  await page.route('**/workspaces/members', (r) => r.fulfill({ status: 200, contentType: 'application/json', body: '[]' }));
  await page.route('**/roles', (r) => r.fulfill({ status: 200, contentType: 'application/json', body: '[]' }));
  await page.route('**/pipeline/runs**', (r) => r.fulfill({ status: 200, contentType: 'application/json', body: '[]' }));

  await page.route('**/ai/providers**', async (route) => {
    if (route.request().method() === 'POST') {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          provider_id: 'ollama',
          ok: true,
          latency_ms: 19,
          tested_model: 'qwen2.5:1.5b',
          capability: 'answer_synthesis',
          message: 'Ollama responded OK.',
        }),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        providers: [
          {
            provider_id: 'ollama',
            display_name: 'Ollama (Local / Self-hosted)',
            capabilities: { chat: true, structured_json: true, streaming: true, embeddings: true },
            supported_models: [
              {
                provider_id: 'ollama',
                model_id: 'qwen2.5:1.5b',
                display_name: 'Qwen 2.5 1.5B',
                capability_kind: 'chat',
                capabilities: ['chat', 'structured_json', 'streaming'],
                dimensions: null,
                is_billable: false,
                available: true,
              },
              {
                provider_id: 'ollama',
                model_id: 'nomic-embed-text:latest',
                display_name: 'Nomic Embed Text (768d)',
                capability_kind: 'embeddings',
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
            availability_status: 'available',
            has_secret: false,
            detail: 'Local Ollama online',
          },
        ],
      }),
    });
  });

  await page.route('**/ai/models**', (r) =>
    r.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        models: [
          {
            provider_id: 'ollama',
            model_id: 'qwen2.5:1.5b',
            display_name: 'Qwen 2.5 1.5B',
            capability_kind: 'chat',
            capabilities: ['chat', 'structured_json', 'streaming'],
            dimensions: null,
            is_billable: false,
            available: true,
          },
          {
            provider_id: 'ollama',
            model_id: 'nomic-embed-text:latest',
            display_name: 'Nomic Embed Text (768d)',
            capability_kind: 'embeddings',
            capabilities: ['embeddings'],
            dimensions: 768,
            is_billable: false,
            available: true,
          },
        ],
      }),
    }),
  );

  await page.route('**/ai/settings', (r) =>
    r.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        workspace_id: 'ws-acme',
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
        provider_secrets: [],
      }),
    }),
  );

  await page.route('**/ai/usage', (r) =>
    r.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ workspace_id: 'ws-acme', total_calls: 0, total_errors: 0, breakdown: [] }),
    }),
  );

  await page.route('**/ai/preferences', (r) =>
    r.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        workspace_id: 'ws-acme',
        employee_selection_enabled: true,
        employee_allow_list: [{ provider_id: 'ollama', model_id: 'qwen2.5:1.5b' }],
        effective_models: {
          answer_synthesis: { provider_id: 'ollama', model_id: 'qwen2.5:1.5b', is_billable: false },
        },
      }),
    }),
  );

  await page.goto('/settings/ai');
  await expect(page.getByTestId('admin-ai-models-panel')).toBeVisible();
  await expect(page.getByText(/Local-first Ollama mode active/i)).toBeVisible();
  await page.getByRole('button', { name: /Test connection/i }).first().click();
  await expect(page.getByText('Ollama responded OK.')).toBeVisible();

  await page.goto('/ask');
  await expect(page.getByLabel('Ask AI model selector')).toBeVisible();
  await expect(page.getByText(/ollama · qwen2.5:1.5b/).first()).toBeVisible();
});

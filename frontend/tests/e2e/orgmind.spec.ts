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

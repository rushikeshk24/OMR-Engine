import { expect, test, type Page } from '@playwright/test';

const TEST_USER = {
  id: 'usr_1',
  name: 'Elena Rostova',
  email: 'elena@acmecorp.com',
  role: 'Admin' as const,
  workspace_id: 'ws_1',
  workspace_name: 'Acme Engineering',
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

  await page.route('**/review-queue', async (route) => {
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
        pipeline_state: 'running',
        agents: [
          { id: 'collector', name: 'Collector', status: 'healthy', throughput: '62 msg/s', latency_ms: 48 },
          { id: 'extractor', name: 'Extractor', status: 'healthy', throughput: '28 msg/s', latency_ms: 340 },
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

  await page.route('**/ask', async (route) => {
    if (route.request().resourceType() === 'document') return route.continue();
    const sseBody = [
      'event: chain\ndata: [{"step":1,"label":"Context","summary":"Real-time metered billing & EU residency needed."},{"step":2,"label":"Options","summary":"Evaluated Stripe Billing (Vendor X) vs Vendor Y."},{"step":3,"label":"Trade-offs","summary":"Vendor Y lacked Frankfurt EU data residency."},{"step":4,"label":"Decision","summary":"Adopted Stripe Billing (dec_001)."}]\n\n',
      'event: citation\ndata: {"index":1,"source":"slack","source_id":"C123/1710248280","author":"Marcus Vance","timestamp":"12 Mar","channel_or_subject":"#vendor-eval","snippet":"Stripe Billing supports idempotent usage webhooks out of the box.","decision_id":"dec_001"}\n\n',
      'event: token\ndata: "OrgMind verified that Engineering chose Stripe Billing because it supports native idempotent usage webhooks [1]."\n\n',
      'event: confidence\ndata: {"score":0.95,"label":"High"}\n\n',
      'event: done\ndata: {"query_id":"q_001"}\n\n',
    ].join('');

    await route.fulfill({
      status: 200,
      contentType: 'text/event-stream',
      body: sseBody,
    });
  });

  await page.route('**/graph*', async (route) => {
    if (route.request().resourceType() === 'document') return route.continue();
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        center: 'dec_001',
        depth: 2,
        nodes: [
          { id: 'dec_001', label: 'Adopt Stripe Billing', type: 'decision', code: 'DEC-1' },
          { id: 'person_marcus', label: 'Marcus Vance', type: 'person', code: 'MV' },
          { id: 'vendor_stripe', label: 'Stripe', type: 'vendor', code: 'VND' },
        ],
        edges: [
          { id: 'e1', source: 'person_marcus', target: 'dec_001', label: 'MADE' },
          { id: 'e2', source: 'dec_001', target: 'vendor_stripe', label: 'ABOUT' },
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
          { id: 'dec_002', name: 'Deprecate webhook v1', category: 'decision', risk: 'High', relation: 'DEPENDS_ON', owner: 'Elena Rostova' },
        ],
        affected_teams: [
          { id: 'team_billing', name: 'Billing Platform', category: 'team', risk: 'Medium', relation: 'OWNS' },
        ],
        affected_documents: [],
        affected_integrations: [],
      }),
    });
  });

  await page.route('**/feedback', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ status: 'recorded', id: 'fb_1' }),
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

  // 4. Ask (SSE streaming)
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
  await expect(page.getByText(/Span A · Decision/i)).toBeVisible();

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

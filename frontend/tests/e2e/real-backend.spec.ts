import { expect, test } from '@playwright/test';

const RUN_REAL = process.env.ORGMIND_REAL_BACKEND === '1';

test.describe('Real FastAPI backend full-stack E2E', () => {
  test.skip(!RUN_REAL, 'Set ORGMIND_REAL_BACKEND=1 against a live FastAPI server on port 8000');

  test('signup-org -> Admin AI Models (/settings/ai) live Ollama test -> invite member -> Ask', async ({
    page,
  }) => {
    const uniqueSuffix = Date.now().toString().slice(-6);
    const domain = `live${uniqueSuffix}.com`;
    const adminEmail = `alice.${uniqueSuffix}@${domain}`;

    // 1. Real Organization Signup against FastAPI POST /auth/signup-org (2-step wizard)
    await page.goto('/signup-org');
    await page.getByLabel('Your name').fill('Alice Admin');
    await page.getByLabel('Work email').fill(adminEmail);
    await page.getByLabel('Password', { exact: true }).fill('LiveAdminPass!2026');
    await page.getByRole('button', { name: /Continue to organization/i }).click();

    await page.getByLabel('Organization name').fill(`Live E2E Org ${uniqueSuffix}`);
    await page.getByLabel('Company domain').fill(domain);
    await page.getByRole('button', { name: /Create organization/i }).click();

    await expect(page).toHaveURL(/\/onboarding|\/dashboard/, { timeout: 15_000 });

    // 2. Navigate to real Admin Settings -> AI Models (/settings/ai)
    await page.goto('/settings/ai');
    await expect(page.getByTestId('admin-ai-models-panel')).toBeVisible();
    await expect(page.getByText(/org_chunks_v1_ollama_nomic_embed_text_768d/)).toBeVisible();

    // Verify localStorage never contains raw API keys
    const storedAuth = await page.evaluate(() => localStorage.getItem('orgmind-auth') || '');
    expect(storedAuth).not.toContain('sk-');
    expect(storedAuth).not.toContain('TOKEN_ENCRYPTION_KEY');

    // Update Ollama URL to host loopback & test real connection against backend + Ollama
    await page.getByLabel('Ollama endpoint URL').fill('http://127.0.0.1:11434');
    await page.getByRole('button', { name: /Test connection/i }).first().click();
    await expect(page.getByText(/Connected to Ollama/i)).toBeVisible({
      timeout: 20_000,
    });

    // Save settings via real PUT /ai/settings
    await page.getByRole('button', { name: /Save AI settings/i }).click();
    await expect(page.getByText('AI provider & model settings saved.')).toBeVisible();

    // 3. Invite an employee via real POST /members/invite
    await page.goto('/members');
    await page.getByRole('button', { name: /Invite people/i }).click();
    await page.getByLabel(/Work emails/i).fill(`bob.${uniqueSuffix}@${domain}`);
    await page.getByRole('button', { name: /Send invites/i }).click();
    await expect(page.getByText(`bob.${uniqueSuffix}@${domain}`)).toBeVisible();

    // 4. Verify Ask page connects to real /ai/preferences (shows active model badge cleanly)
    await page.goto('/ask');
    await expect(page.getByText(/ollama · qwen2.5:1.5b/).first()).toBeVisible();
  });
});

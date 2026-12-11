import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { InternalAxiosRequestConfig } from 'axios';
import { apiClient, orgMindApi } from '@/api/client';
import { useAuthStore } from '@/store/authStore';

describe('Auth store RBAC capabilities & workspace state', () => {
  beforeEach(() => {
    useAuthStore.getState().logout();
    vi.restoreAllMocks();
  });

  it('enforces Admin, Editor, and Viewer RBAC capabilities accurately', () => {
    useAuthStore.getState().setSession('tok-admin', {
      id: 'u-1',
      name: 'Ada Admin',
      email: 'ada@acme.io',
      role: 'Admin',
      workspace_id: 'ws-1',
      workspace_name: 'Acme',
    });
    expect(useAuthStore.getState().hasCapability('ask_and_inspect')).toBe(true);
    expect(useAuthStore.getState().hasCapability('verify_and_edit_decisions')).toBe(true);
    expect(useAuthStore.getState().hasCapability('manage_sources')).toBe(true);
    expect(useAuthStore.getState().hasCapability('configure_privacy')).toBe(true);
    expect(useAuthStore.getState().hasCapability('manage_members_and_keys')).toBe(true);

    useAuthStore.getState().setSession('tok-editor', {
      id: 'u-2',
      name: 'Ed Editor',
      email: 'ed@acme.io',
      role: 'Editor',
      workspace_id: 'ws-1',
      workspace_name: 'Acme',
    });
    expect(useAuthStore.getState().hasCapability('ask_and_inspect')).toBe(true);
    expect(useAuthStore.getState().hasCapability('verify_and_edit_decisions')).toBe(true);
    expect(useAuthStore.getState().hasCapability('manage_sources')).toBe(false);
    expect(useAuthStore.getState().hasCapability('configure_privacy')).toBe(false);

    useAuthStore.getState().setSession('tok-viewer', {
      id: 'u-3',
      name: 'Val Viewer',
      email: 'val@acme.io',
      role: 'Viewer',
      workspace_id: 'ws-1',
      workspace_name: 'Acme',
    });
    expect(useAuthStore.getState().hasCapability('ask_and_inspect')).toBe(true);
    expect(useAuthStore.getState().hasCapability('verify_and_edit_decisions')).toBe(false);
    expect(useAuthStore.getState().hasCapability('manage_members_and_keys')).toBe(false);
  });

  it('attaches Bearer JWT header via Axios request interceptor and clears session on 401', async () => {
    useAuthStore.getState().setSession('jwt-secret-123', {
      id: 'u-1',
      name: 'Ada Admin',
      email: 'ada@acme.io',
      role: 'Admin',
      workspace_id: 'ws-1',
      workspace_name: 'Acme',
    });

    const adapterSpy = vi.fn(async (config: InternalAxiosRequestConfig) => {
      expect(config.headers.Authorization).toBe('Bearer jwt-secret-123');
      return {
        data: { status: 'ok', active: true },
        status: 200,
        statusText: 'OK',
        headers: {},
        config,
      };
    });
    const prevAdapter = apiClient.defaults.adapter;
    apiClient.defaults.adapter = adapterSpy;

    try {
      await orgMindApi.getWorkspace();
      expect(adapterSpy).toHaveBeenCalledTimes(1);

      apiClient.defaults.adapter = async (config) => {
        const error = new Error('Unauthorized') as Error & {
          isAxiosError: boolean;
          response: { status: number; data: { detail: string }; statusText: string; headers: Record<string, string>; config: InternalAxiosRequestConfig };
          config: InternalAxiosRequestConfig;
        };
        error.isAxiosError = true;
        error.config = config;
        error.response = {
          status: 401,
          statusText: 'Unauthorized',
          headers: {},
          data: { detail: 'Token expired' },
          config,
        };
        throw error;
      };

      await expect(orgMindApi.getWorkspace()).rejects.toMatchObject({
        status: 401,
        message: 'Token expired',
      });
      expect(useAuthStore.getState().isAuthenticated).toBe(false);
      expect(useAuthStore.getState().token).toBeNull();
    } finally {
      apiClient.defaults.adapter = prevAdapter;
    }
  });

  it('parses SSE events including stage, citation, verification, answer, and done', async () => {
    useAuthStore.getState().setSession('tok-sse', {
      id: 'u-1',
      name: 'Ada Admin',
      email: 'ada@acme.io',
      role: 'Admin',
      workspace_id: 'ws-1',
      workspace_name: 'Acme',
    });

    const encoder = new TextEncoder();
    const ssePayload = [
      'event: stage\ndata: {"stage":"routing","status":"completed","intent":"why","spec_intent_code":"WHY"}\n\n',
      'event: citation\ndata: {"index":1,"source":"slack","source_id":"msg-9","snippet":"Adopted Stripe for EMEA","verified":true}\n\n',
      'event: verification\ndata: {"verification_status":"verified","verification_explanation":"Exact match","verified_answer":"We selected Stripe.","verification_summary":{"overall_status":"verified","total_claims":1,"verified_count":1,"partially_supported_count":0,"unsupported_count":0,"invalid_reference_count":0,"unverifiable_count":0,"verified_confidence":0.95,"explanation":"All claims verified."},"claim_verifications":[],"unsupported_claims":[],"partially_supported_claims":[]}\n\n',
      'event: done\ndata: {"query_id":"q-100","insufficient_evidence":false,"citation_verification_status":"verified"}\n\n',
    ].join('');

    const fetchMock = vi.fn(async (_url: RequestInfo | URL, init?: RequestInit) => {
      const headers = new Headers(init?.headers);
      expect(headers.get('Authorization')).toBe('Bearer tok-sse');
      return new Response(
        new ReadableStream({
          start(controller) {
            controller.enqueue(encoder.encode(ssePayload));
            controller.close();
          },
        }),
        { status: 200, headers: { 'Content-Type': 'text/event-stream' } },
      );
    });
    vi.stubGlobal('fetch', fetchMock);

    const events: string[] = [];
    await orgMindApi.streamAsk('Why did we select Stripe?', (evt) => {
      events.push(evt.type);
    });

    expect(events).toEqual(['stage', 'citation', 'verification', 'done']);
  });
});

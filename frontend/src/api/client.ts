import { useAuthStore } from '@/store/authStore';
import type {
  AgentsStatusResponse,
  AskStreamEvent,
  Decision,
  DecisionPatchPayload,
  FeedbackPayload,
  GraphResponse,
  ImpactReport,
  LoginRequest,
  LoginResponse,
  ReviewQueueItem,
  SourceConnector,
  SourceType,
} from '@/types/orgmind';

const API_BASE = (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/$/, '') ?? '';

export class ApiError extends Error {
  status: number;
  detail?: unknown;

  constructor(message: string, status: number, detail?: unknown) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
  }
}

async function requestJson<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = useAuthStore.getState().token;
  const headers = new Headers(init.headers);
  if (!headers.has('Content-Type') && init.body) {
    headers.set('Content-Type', 'application/json');
  }
  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }

  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers,
  });

  if (response.status === 401) {
    useAuthStore.getState().logout();
  }

  if (!response.ok) {
    let detail: unknown;
    try {
      detail = await response.json();
    } catch {
      detail = await response.text().catch(() => undefined);
    }
    const msg =
      typeof detail === 'object' && detail !== null && 'detail' in detail
        ? String((detail as { detail: unknown }).detail)
        : `Request failed with status ${response.status}`;
    throw new ApiError(msg, response.status, detail);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  return (await response.json()) as T;
}

export const orgMindApi = {
  // POST /auth/login
  login: (payload: LoginRequest) =>
    requestJson<LoginResponse>('/auth/login', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  // GET /sources
  getSources: () => requestJson<SourceConnector[]>('/sources'),

  // POST /sources/{type}/connect
  connectSource: (type: SourceType | string, body?: Record<string, unknown>) =>
    requestJson<{ authorization_url?: string; source?: SourceConnector; status?: string }>(
      `/sources/${encodeURIComponent(type)}/connect`,
      {
        method: 'POST',
        body: body ? JSON.stringify(body) : undefined,
      },
    ),

  // POST /sources/{id}/sync
  syncSource: (id: string) =>
    requestJson<{ status: string; synced_at?: string; items_ingested?: number }>(
      `/sources/${encodeURIComponent(id)}/sync`,
      { method: 'POST' },
    ),

  // GET /decisions
  getDecisions: (params?: {
    q?: string;
    date_range?: string;
    tag?: string;
    status?: string;
    source?: string;
    team?: string;
  }) => {
    const sp = new URLSearchParams();
    if (params) {
      for (const [k, v] of Object.entries(params)) {
        if (v && v !== 'all') sp.set(k, v);
      }
    }
    const qs = sp.toString();
    return requestJson<Decision[]>(`/decisions${qs ? `?${qs}` : ''}`);
  },

  // GET /decisions/{id}
  getDecision: (id: string) => requestJson<Decision>(`/decisions/${encodeURIComponent(id)}`),

  // PATCH /decisions/{id}
  patchDecision: (id: string, payload: DecisionPatchPayload) =>
    requestJson<Decision>(`/decisions/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),

  // GET /graph?center=&depth=
  getGraph: (center = '', depth = 2) => {
    const sp = new URLSearchParams();
    if (center) sp.set('center', center);
    sp.set('depth', String(depth));
    return requestJson<GraphResponse>(`/graph?${sp.toString()}`);
  },

  // POST /impact
  runImpactAnalysis: (entityId: string, depth = 2) =>
    requestJson<ImpactReport>('/impact', {
      method: 'POST',
      body: JSON.stringify({ entity_id: entityId, depth }),
    }),

  // GET /agents/status
  getAgentsStatus: () => requestJson<AgentsStatusResponse>('/agents/status'),

  // GET /review-queue
  getReviewQueue: () => requestJson<ReviewQueueItem[]>('/review-queue'),

  // POST /feedback
  submitFeedback: (payload: FeedbackPayload) =>
    requestJson<{ status: string; id?: string }>('/feedback', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  // POST /ask (Server-Sent Events streaming)
  streamAsk: async (
    question: string,
    onEvent: (event: AskStreamEvent) => void,
    signal?: AbortSignal,
  ): Promise<void> => {
    const token = useAuthStore.getState().token;
    const headers = new Headers({
      'Content-Type': 'application/json',
      Accept: 'text/event-stream',
    });
    if (token) {
      headers.set('Authorization', `Bearer ${token}`);
    }

    const response = await fetch(`${API_BASE}/ask`, {
      method: 'POST',
      headers,
      body: JSON.stringify({ question }),
      signal,
    });

    if (response.status === 401) {
      useAuthStore.getState().logout();
    }

    if (!response.ok || !response.body) {
      const msg = await response.text().catch(() => `Ask request failed (${response.status})`);
      throw new ApiError(msg || `Ask request failed (${response.status})`, response.status);
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';

    const dispatchBlock = (block: string) => {
      const lines = block.split(/\r?\n/);
      let eventType = 'message';
      const dataLines: string[] = [];

      for (const line of lines) {
        if (line.startsWith('event:')) {
          eventType = line.slice(6).trim();
        } else if (line.startsWith('data:')) {
          dataLines.push(line.slice(5).trimStart());
        }
      }

      if (dataLines.length === 0) return;
      const rawData = dataLines.join('\n');

      try {
        const parsed = JSON.parse(rawData) as unknown;
        if (
          typeof parsed === 'object' &&
          parsed !== null &&
          'type' in parsed &&
          eventType === 'message'
        ) {
          onEvent(parsed as AskStreamEvent);
          return;
        }
        onEvent({ type: eventType, data: parsed } as AskStreamEvent);
      } catch {
        if (eventType === 'token' || eventType === 'message') {
          onEvent({ type: 'token', data: rawData });
        } else if (eventType === 'done') {
          onEvent({ type: 'done' });
        }
      }
    };

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      const parts = buffer.split(/\r?\n\r?\n/);
      buffer = parts.pop() ?? '';
      for (const part of parts) {
        if (part.trim()) dispatchBlock(part);
      }
    }

    if (buffer.trim()) {
      dispatchBlock(buffer);
    }
  },
};

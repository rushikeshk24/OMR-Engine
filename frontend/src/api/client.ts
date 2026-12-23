import axios, { AxiosError, type AxiosRequestConfig } from 'axios';
import { useAuthStore } from '@/store/authStore';
import type {
  AcceptInvitePayload,
  AcceptInviteResponse,
  AgentsStatusResponse,
  AIReindexPayload,
  AIReindexResponse,
  AIUsageSummary,
  AskStreamEvent,
  AuditLogRecord,
  BackendGraphNode,
  BackendGraphRelationship,
  CleanItemRecord,
  Decision,
  DecisionPatchPayload,
  DecisionStatus,
  DecisionSubgraphResponse,
  GoogleOrgConnectPayload,
  GoogleOrgConnectResponse,
  GraphEdgeData,
  GraphEntityType,
  GraphNodeData,
  GraphResponse,
  GraphStatsResponse,
  IdentitiesListResponse,
  IdentityLinkPayload,
  ImpactReport,
  LoginRequest,
  LoginResponse,
  MemberCreatePayload,
  MemberPatchPayload,
  MembersInvitePayload,
  MembersInviteResponse,
  MembersListResponse,
  MemberSummary,
  PersonIdentityRecord,
  PipelineRunRecord,
  ProviderMetadata,
  ProviderModelSpec,
  ProviderTestPayload,
  ProviderTestResponse,
  RawItemRecord,
  ReviewQueueItem,
  RoleRecord,
  SignupOrgPayload,
  SignupOrgResponse,
  SlackChannelRecord,
  SourceConnector,
  SourceDisconnectResponse,
  SourceScopeUpdatePayload,
  SourceType,
  UserAIPreferences,
  UserAIPreferencesUpdate,
  WorkspaceAISettings,
  WorkspaceAISettingsUpdate,
  SpanResolutionResult,
  TranscriptUploadResponse,
  User,
  UserRole,
  WorkspaceRecord,
  WorkspaceUpdatePayload,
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

export const apiClient = axios.create({
  baseURL: API_BASE,
  timeout: 30_000,
});

apiClient.interceptors.request.use((config) => {
  const token = useAuthStore.getState().token;
  if (token) {
    config.headers = config.headers ?? {};
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

apiClient.interceptors.response.use(
  (resp) => resp,
  (err: AxiosError) => {
    const status = err.response?.status ?? 0;
    if (status === 401) {
      useAuthStore.getState().logout();
    }
    const detail = err.response?.data;
    const msg =
      typeof detail === 'object' && detail !== null && 'detail' in detail
        ? String((detail as { detail: unknown }).detail)
        : err.message || `Request failed with status ${status || 'network error'}`;
    return Promise.reject(new ApiError(msg, status, detail));
  },
);

async function requestJson<T>(path: string, config: AxiosRequestConfig = {}): Promise<T> {
  const resp = await apiClient.request<T>({ url: path, ...config });
  return resp.data;
}

function mapNeo4jNodeToGraphNode(node: BackendGraphNode): GraphNodeData {
  const labels = node.labels.map((l) => l.toLowerCase());
  let type: GraphEntityType = 'feature';
  if (labels.includes('decision')) type = 'decision';
  else if (labels.includes('person')) type = 'person';
  else if (labels.includes('team')) type = 'team';
  else if (labels.includes('vendor')) type = 'vendor';
  else if (labels.includes('project')) type = 'project';
  else if (labels.includes('document') || labels.includes('message')) type = 'document';

  const props = node.properties ?? {};
  const label = String(
    props.title ?? props.name ?? props.channel_or_subject ?? props.source_id ?? node.id,
  );
  const rawStatus = typeof props.status === 'string' ? props.status : undefined;
  const status =
    rawStatus && ['active', 'superseded', 'disputed', 'needs_review'].includes(rawStatus)
      ? (rawStatus as DecisionStatus)
      : undefined;

  const metadata: Record<string, string | number | boolean> = {};
  for (const [k, v] of Object.entries(props)) {
    if (typeof v === 'string' || typeof v === 'number' || typeof v === 'boolean') {
      metadata[k] = v;
    }
  }

  return {
    id: node.id,
    label,
    type,
    code: node.labels[0]?.slice(0, 3).toUpperCase(),
    subtitle: typeof props.source === 'string' ? props.source : node.labels[0],
    status,
    confidence: typeof props.confidence === 'number' ? props.confidence : undefined,
    summary: typeof props.summary === 'string' ? props.summary : undefined,
    metadata,
  };
}

function mapRelToGraphEdge(rel: BackendGraphRelationship, idx: number): GraphEdgeData {
  return {
    id: `${rel.source_id}-${rel.relationship_type}-${rel.target_id}-${idx}`,
    source: rel.source_id,
    target: rel.target_id,
    label: rel.relationship_type,
  };
}

export const orgMindApi = {
  // Authentication & Identity
  login: (payload: LoginRequest) =>
    requestJson<LoginResponse>('/auth/login', {
      method: 'POST',
      data: payload,
    }),

  signupOrg: (payload: SignupOrgPayload) =>
    requestJson<SignupOrgResponse>('/auth/signup-org', {
      method: 'POST',
      data: payload,
    }),

  acceptInvite: (token: string, payload: AcceptInvitePayload) =>
    requestJson<AcceptInviteResponse>(`/invitations/${encodeURIComponent(token)}/accept`, {
      method: 'POST',
      data: payload,
    }),

  getMe: () => requestJson<User>('/auth/me'),

  // Org Members & Invitations (Phase 8, ADMIN-only writes/list)
  listOrgMembers: () => requestJson<MembersListResponse>('/members'),

  inviteMembers: (payload: MembersInvitePayload) =>
    requestJson<MembersInviteResponse>('/members/invite', {
      method: 'POST',
      data: payload,
    }),

  inviteMembersCsv: (file: File) => {
    const form = new FormData();
    form.append('file', file);
    return requestJson<MembersInviteResponse>('/members/invite', {
      method: 'POST',
      data: form,
      headers: { 'Content-Type': 'multipart/form-data' },
    });
  },

  patchMember: (memberId: string, payload: MemberPatchPayload) =>
    requestJson<MemberSummary>(`/members/${encodeURIComponent(memberId)}`, {
      method: 'PATCH',
      data: payload,
    }),

  deleteMember: (memberId: string) =>
    requestJson<{ status: string; member_id: string }>(
      `/members/${encodeURIComponent(memberId)}`,
      { method: 'DELETE' },
    ),

  // Audit Log (ADMIN-only)
  listAuditLogs: (params?: { action?: string; actor_user_id?: string; limit?: number; offset?: number }) =>
    requestJson<AuditLogRecord[]>('/audit-log', { params }),

  // Identity Mapping (Phase 10, ADMIN-only)
  listIdentities: (status?: 'matched' | 'external') =>
    requestJson<IdentitiesListResponse>('/identities', {
      params: status ? { status } : undefined,
    }),

  linkIdentity: (payload: IdentityLinkPayload) =>
    requestJson<PersonIdentityRecord>('/identities/link', {
      method: 'POST',
      data: payload,
    }),

  // Workspaces, Privacy & RBAC Members
  getWorkspace: () => requestJson<WorkspaceRecord>('/workspaces/me'),

  updateWorkspace: (payload: WorkspaceUpdatePayload) =>
    requestJson<WorkspaceRecord>('/workspaces/me', {
      method: 'PATCH',
      data: payload,
    }),

  listRoles: () => requestJson<RoleRecord[]>('/roles'),

  listMembers: () => requestJson<User[]>('/workspaces/members'),

  addMember: (payload: MemberCreatePayload) =>
    requestJson<User>('/workspaces/members', {
      method: 'POST',
      data: payload,
    }),

  updateMemberRole: (userId: string, role_name: UserRole) =>
    requestJson<User>(`/workspaces/members/${encodeURIComponent(userId)}/role`, {
      method: 'PATCH',
      data: { role_name },
    }),

  // Sources & Ingestion
  getSources: () => requestJson<SourceConnector[]>('/sources'),

  connectSource: (type: SourceType | string, body?: Record<string, unknown>) =>
    requestJson<{ authorization_url?: string; source?: SourceConnector; status?: string; message?: string }>(
      `/sources/${encodeURIComponent(type)}/connect`,
      {
        method: 'POST',
        data: body ?? {},
      },
    ),

  syncSource: (id: string, incremental = true) =>
    requestJson<{ status: string; task_id?: string; synced_at?: string; items_ingested?: number }>(
      `/sources/${encodeURIComponent(id)}/sync`,
      { method: 'POST', data: { incremental } },
    ),

  listSlackChannels: (excludePrivate = false) =>
    requestJson<SlackChannelRecord[]>('/sources/slack/channels', {
      params: { exclude_private: excludePrivate },
    }),

  connectGoogleOrg: (payload: GoogleOrgConnectPayload) =>
    requestJson<GoogleOrgConnectResponse>('/sources/google/connect-org', {
      method: 'POST',
      data: payload,
    }),

  updateSourceScope: (sourceId: string, payload: SourceScopeUpdatePayload) =>
    requestJson<SourceConnector>(`/sources/${encodeURIComponent(sourceId)}/scope`, {
      method: 'PUT',
      data: payload,
    }),

  disconnectSource: (sourceId: string) =>
    requestJson<SourceDisconnectResponse>(
      `/sources/${encodeURIComponent(sourceId)}/disconnect`,
      { method: 'POST' },
    ),

  uploadTranscript: (file: File, title?: string) => {
    const form = new FormData();
    form.append('file', file);
    if (title?.trim()) {
      form.append('title', title.trim());
    }
    return requestJson<TranscriptUploadResponse>('/sources/meetings/upload', {
      method: 'POST',
      data: form,
      headers: { 'Content-Type': 'multipart/form-data' },
    });
  },

  ingestSynthetic: (count = 12, seed = 42, async_mode = false) =>
    requestJson<{ items_received?: number; items_inserted?: number; status?: string; task_id?: string }>(
      '/ingestion/synthetic',
      { method: 'POST', data: { count, seed, async_mode } },
    ),

  listRawItems: (params?: { source?: string; limit?: number }) =>
    requestJson<RawItemRecord[]>('/ingestion/raw-items', { params }),

  // Cleaner / Provenance Inspector
  listCleanItems: (params?: { source?: string; limit?: number }) =>
    requestJson<CleanItemRecord[]>('/cleaning/clean-items', { params }),

  getCleanItem: (cleanItemId: string) =>
    requestJson<CleanItemRecord>(`/cleaning/clean-items/${encodeURIComponent(cleanItemId)}`),

  resolveCleanSpan: (cleanItemId: string, cleanStart: number, cleanEnd: number) =>
    requestJson<SpanResolutionResult>(
      `/cleaning/clean-items/${encodeURIComponent(cleanItemId)}/resolve-span`,
      { params: { clean_start: cleanStart, clean_end: cleanEnd } },
    ),

  // Decisions & Review Queue
  getDecisions: (params?: {
    q?: string;
    tag?: string;
    status?: string;
    limit?: number;
  }) => {
    const query: Record<string, string | number> = {};
    if (params?.q) query.q = params.q;
    if (params?.tag && params.tag !== 'all') query.tag = params.tag;
    if (params?.status && params.status !== 'all') query.status = params.status;
    if (params?.limit) query.limit = params.limit;
    return requestJson<Decision[]>('/decisions', { params: query });
  },

  getDecision: (id: string) => requestJson<Decision>(`/decisions/${encodeURIComponent(id)}`),

  patchDecision: (id: string, payload: DecisionPatchPayload) =>
    requestJson<Decision>(`/decisions/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      data: payload,
    }),

  getReviewQueue: () =>
    requestJson<ReviewQueueItem[]>('/review-queue', { params: { status: 'pending' } }),

  // Knowledge Graph (real /graph/nodes, /graph/relationships, /graph/decisions/{id}, /graph/stats)
  getGraphStats: () => requestJson<GraphStatsResponse>('/graph/stats'),

  buildGraph: (decisionIds?: string[]) =>
    requestJson<{ decisions_processed: number; nodes_upserted: number; relationships_upserted: number }>(
      '/graph/build',
      { method: 'POST', data: decisionIds ? { decision_ids: decisionIds } : {} },
    ),

  getGraph: async (center = '', depth = 2): Promise<GraphResponse> => {
    const cleanCenter = center.trim();
    if (cleanCenter) {
      try {
        const sub = await requestJson<DecisionSubgraphResponse>(
          `/graph/decisions/${encodeURIComponent(cleanCenter)}`,
        );
        const nodeMap = new Map<string, GraphNodeData>();
        nodeMap.set(sub.decision.id, mapNeo4jNodeToGraphNode(sub.decision));
        for (const n of sub.neighbors) {
          nodeMap.set(n.id, mapNeo4jNodeToGraphNode(n));
        }
        const edges = sub.relationships.map(mapRelToGraphEdge);

        // Expand neighbor Decisions up to requested depth if depth > 1
        if (depth > 1) {
          const neighborDecIds = sub.neighbors
            .filter((n) => n.labels.includes('Decision'))
            .map((n) => n.id)
            .slice(0, 6);
          const secondHops = await Promise.allSettled(
            neighborDecIds.map((nid) =>
              requestJson<DecisionSubgraphResponse>(`/graph/decisions/${encodeURIComponent(nid)}`),
            ),
          );
          for (const hopRes of secondHops) {
            if (hopRes.status !== 'fulfilled') continue;
            nodeMap.set(hopRes.value.decision.id, mapNeo4jNodeToGraphNode(hopRes.value.decision));
            for (const n of hopRes.value.neighbors) {
              if (!nodeMap.has(n.id)) nodeMap.set(n.id, mapNeo4jNodeToGraphNode(n));
            }
            for (const rel of hopRes.value.relationships) {
              edges.push(mapRelToGraphEdge(rel, edges.length));
            }
          }
        }
        return { center: cleanCenter, depth, nodes: Array.from(nodeMap.values()), edges };
      } catch (err) {
        // If centered entity isn't a Decision ID, fall back to listing matching workspace graph nodes + relationships
        if (!(err instanceof ApiError && err.status === 404)) {
          throw err;
        }
      }
    }

    const [rawNodes, rawRels] = await Promise.all([
      requestJson<BackendGraphNode[]>('/graph/nodes', {
        params: { q: cleanCenter || undefined, limit: 150 },
      }),
      requestJson<BackendGraphRelationship[]>('/graph/relationships', {
        params: { limit: 300 },
      }),
    ]);

    const nodes = rawNodes.map(mapNeo4jNodeToGraphNode);
    const idSet = new Set(nodes.map((n) => n.id));
    const edges = rawRels
      .filter((r) => !cleanCenter || (idSet.has(r.source_id) && idSet.has(r.target_id)))
      .map(mapRelToGraphEdge);
    return { center: cleanCenter || undefined, depth, nodes, edges };
  },

  // Impact Analysis (POST /impact)
  runImpactAnalysis: (entityId: string, depth = 2) =>
    requestJson<ImpactReport>('/impact', {
      method: 'POST',
      data: { entity_id: entityId, depth },
    }),

  // Agents Monitor & Orchestration Pipeline
  getAgentsStatus: () => requestJson<AgentsStatusResponse>('/agents/status'),

  listPipelineRuns: (limit = 20) =>
    requestJson<PipelineRunRecord[]>('/pipeline/runs', { params: { limit } }),

  runPipelineSync: (limit = 100, force = false) =>
    requestJson<PipelineRunRecord>('/pipeline/run', {
      method: 'POST',
      data: { limit, force },
    }),

  runPipelineAsync: (limit = 100, force = false) =>
    requestJson<{ status: string; run_id: string; task_id: string }>('/pipeline/run/async', {
      method: 'POST',
      data: { limit, force },
    }),

  resumePipelineRun: (runId: string) =>
    requestJson<PipelineRunRecord>(`/pipeline/runs/${encodeURIComponent(runId)}/resume`, {
      method: 'POST',
      data: {},
    }),

  // POST /ask/stream (Server-Sent Events streaming)
  streamAsk: async (
    question: string,
    onEvent: (event: AskStreamEvent) => void,
    signal?: AbortSignal,
    options?: { provider?: string; model?: string },
  ): Promise<void> => {
    const token = useAuthStore.getState().token;
    const headers = new Headers({
      'Content-Type': 'application/json',
      Accept: 'text/event-stream',
    });
    if (token) {
      headers.set('Authorization', `Bearer ${token}`);
    }

    const requestBody: Record<string, string> = { question };
    if (options?.provider && options?.model) {
      requestBody.provider = options.provider;
      requestBody.model = options.model;
    }

    const response = await fetch(`${API_BASE}/ask/stream`, {
      method: 'POST',
      headers,
      body: JSON.stringify(requestBody),
      signal,
    });

    if (response.status === 401) {
      useAuthStore.getState().logout();
    }

    if (!response.ok || !response.body) {
      let msg = `Ask request failed (${response.status})`;
      try {
        const jsonErr = (await response.json()) as { detail?: unknown };
        if (jsonErr?.detail) msg = String(jsonErr.detail);
      } catch {
        const txt = await response.text().catch(() => '');
        if (txt) msg = txt;
      }
      throw new ApiError(msg, response.status);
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

  // Spec §18: AI Provider & Model Configuration endpoints
  listAIProviders: async (probeOllama = true): Promise<ProviderMetadata[]> => {
    const data = await requestJson<{ providers: ProviderMetadata[] }>('/ai/providers', {
      params: { probe_ollama: probeOllama },
    });
    return data.providers ?? [];
  },

  listAIModels: async (params?: {
    capability?: string;
    available_only?: boolean;
    probe_ollama?: boolean;
  }): Promise<ProviderModelSpec[]> => {
    const data = await requestJson<{ models: ProviderModelSpec[] }>('/ai/models', { params });
    return data.models ?? [];
  },

  getAISettings: () => requestJson<WorkspaceAISettings>('/ai/settings'),

  updateAISettings: (payload: WorkspaceAISettingsUpdate) =>
    requestJson<WorkspaceAISettings>('/ai/settings', { method: 'PUT', data: payload }),

  testAIProvider: (providerId: string, payload?: ProviderTestPayload) =>
    requestJson<ProviderTestResponse>(
      `/ai/providers/${encodeURIComponent(providerId)}/test`,
      { method: 'POST', data: payload ?? {} },
    ),

  reindexEmbeddings: (payload?: AIReindexPayload) =>
    requestJson<AIReindexResponse>('/ai/embeddings/reindex', {
      method: 'POST',
      data: payload ?? {},
    }),

  getAIUsage: () => requestJson<AIUsageSummary>('/ai/usage'),

  getAIPreferences: () => requestJson<UserAIPreferences>('/ai/preferences'),

  updateAIPreferences: (payload: UserAIPreferencesUpdate) =>
    requestJson<UserAIPreferences>('/ai/preferences', { method: 'PUT', data: payload }),
};

export type UserRole = 'Admin' | 'Editor' | 'Viewer';

export type RbacCapability =
  | 'ask_and_inspect'
  | 'verify_and_edit_decisions'
  | 'manage_sources'
  | 'configure_privacy'
  | 'manage_members_and_keys';

export interface User {
  id: string;
  name: string;
  email: string;
  role: UserRole;
  workspace_id: string;
  workspace_name?: string;
  avatar_initials?: string;
}

export interface LoginRequest {
  email: string;
  password: string;
  provider?: 'password' | 'google' | 'slack';
}

export interface LoginResponse {
  access_token: string;
  token_type: string;
  user: User;
}

export type SourceType = 'slack' | 'gmail' | 'drive' | 'docs' | 'meetings' | 'jira';

export interface SourceConnector {
  id: string;
  type: SourceType;
  name: string;
  status: 'connected' | 'disconnected' | 'syncing' | 'error';
  scope_summary?: string;
  last_sync?: string | null;
  items_ingested: number;
  channels_or_labels?: string[];
  excluded_channels_or_labels?: string[];
  auto_sync_interval?: string;
  webhook_live?: boolean;
}

export interface EvidenceItem {
  id?: string;
  source: SourceType | string;
  source_id: string;
  span?: [number, number];
  url?: string;
  author?: string;
  timestamp?: string;
  channel_or_subject?: string;
  snippet?: string;
  raw_messages?: Array<{
    id: string;
    author: string;
    initials?: string;
    timestamp: string;
    content: string;
    highlight_ranges?: Array<{ start: number; end: number; span_label: string }>;
  }>;
}

export interface OptionConsidered {
  name: string;
  selected?: boolean;
  rejected_because?: string;
}

export interface DecisionDependency {
  id: string;
  title: string;
  relation: 'DEPENDS_ON' | 'ABOUT' | 'SUPERSEDES' | string;
  type?: string;
  status?: string;
}

export interface DecisionHistoryEntry {
  id: string;
  timestamp: string;
  actor: string;
  action: string;
  details?: string;
}

export type DecisionStatus = 'active' | 'superseded' | 'disputed' | 'needs_review';

export interface Decision {
  id: string;
  title: string;
  summary: string;
  rationale: string[];
  options_considered: OptionConsidered[];
  decided_by: string[];
  decided_at: string;
  status: DecisionStatus;
  confidence: number;
  tags?: string[];
  team?: string;
  evidence: EvidenceItem[];
  dependencies?: DecisionDependency[];
  history?: DecisionHistoryEntry[];
  raw_text?: string;
}

export interface DecisionPatchPayload {
  action?: 'approve' | 'edit' | 'reject';
  status?: DecisionStatus;
  title?: string;
  summary?: string;
  rationale?: string[];
}

export interface ReviewQueueItem {
  id: string;
  decision_id: string;
  title: string;
  summary?: string;
  reason?: string;
  source: SourceType | string;
  source_label?: string;
  confidence: number;
  created_at: string;
  status?: string;
}

export interface ReasoningStep {
  step: number;
  label: string; // Context / Requirement -> Options -> Trade-offs -> Decision
  summary: string;
}

export interface CitationEvent {
  index: number;
  source: SourceType | string;
  source_id: string;
  author?: string;
  timestamp?: string;
  channel_or_subject?: string;
  snippet: string;
  url?: string;
  decision_id?: string;
}

export type AskStreamEvent =
  | { type: 'token'; data: string }
  | { type: 'chain'; data: ReasoningStep[] }
  | { type: 'citation'; data: CitationEvent }
  | { type: 'confidence'; data: { score: number; label: 'High' | 'Medium' | 'Low' } }
  | { type: 'done'; data?: { query_id?: string } }
  | { type: 'error'; data: { message: string } };

export type GraphEntityType = 'person' | 'decision' | 'feature' | 'project' | 'document' | 'vendor' | 'team';

export interface GraphNodeData {
  id: string;
  label: string;
  type: GraphEntityType;
  code?: string;
  subtitle?: string;
  status?: DecisionStatus;
  confidence?: number;
  summary?: string;
  metadata?: Record<string, string | number | boolean>;
}

export interface GraphEdgeData {
  id: string;
  source: string;
  target: string;
  label: string;
}

export interface GraphResponse {
  center?: string;
  depth?: number;
  nodes: GraphNodeData[];
  edges: GraphEdgeData[];
}

export type RiskLevel = 'High' | 'Medium' | 'Low';

export interface ImpactAffectedItem {
  id: string;
  name: string;
  category: 'decision' | 'team' | 'document' | 'integration';
  risk: RiskLevel;
  relation: string;
  owner?: string;
  summary?: string;
  url?: string;
}

export interface ImpactReport {
  entity_id: string;
  entity_name: string;
  risk_level: RiskLevel;
  risk_score: number;
  summary: string;
  affected_decisions: ImpactAffectedItem[];
  affected_teams: ImpactAffectedItem[];
  affected_documents: ImpactAffectedItem[];
  affected_integrations: ImpactAffectedItem[];
}

export interface AgentStageMetric {
  id: string;
  name: string;
  status: 'healthy' | 'degraded' | 'paused' | 'error';
  throughput: string;
  latency_ms: number;
  queue_depth?: number;
  last_error?: string | null;
}

export interface AgentLogEntry {
  id: string;
  timestamp: string;
  agent: string;
  level: 'info' | 'warn' | 'error';
  message: string;
  source?: string;
}

export interface AgentsStatusResponse {
  pipeline_state: 'running' | 'paused' | 'degraded';
  total_items_ingested?: number;
  agents: AgentStageMetric[];
  logs: AgentLogEntry[];
}

export interface FeedbackPayload {
  target_type: 'answer' | 'decision' | 'citation';
  target_id: string;
  reason: string;
  comment?: string;
}

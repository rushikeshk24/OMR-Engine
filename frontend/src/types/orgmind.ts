export type UserRole = 'Admin' | 'Editor' | 'Viewer';
export type OrgRole = 'ADMIN' | 'EMPLOYEE';
export type MembershipStatus = 'active' | 'deactivated';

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
  org_role?: OrgRole | null;
  membership_status?: MembershipStatus | null;
  workspace_id: string;
  workspace_name?: string | null;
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

export interface RoleRecord {
  id: string;
  name: UserRole | string;
  description: string;
  permissions: string[];
}

export interface WorkspaceRecord {
  id: string;
  name: string;
  domain?: string | null;
  primary_focus?: string | null;
  data_residency: 'eu-central' | 'us-east' | string;
  retention_days: number;
  exclude_direct_messages: boolean;
  auto_redact_pii: boolean;
  mirror_source_permissions: boolean;
  created_at: string;
}

export interface WorkspaceUpdatePayload {
  name?: string;
  domain?: string;
  primary_focus?: string;
  data_residency?: string;
  retention_days?: number;
  exclude_direct_messages?: boolean;
  auto_redact_pii?: boolean;
  mirror_source_permissions?: boolean;
}

export interface MemberCreatePayload {
  name: string;
  email: string;
  password: string;
  role_name: UserRole;
}

export type SourceType = 'slack' | 'gmail' | 'drive' | 'docs' | 'meetings' | 'jira';

export interface SyncStateSummary {
  status: string;
  sync_mode: string;
  cursor?: string | null;
  last_items_synced: number;
  last_synced_at?: string | null;
  last_error?: string | null;
}

export interface SourceConnector {
  id: string;
  workspace_id?: string;
  type: SourceType | string;
  name: string;
  owner_type?: string;
  connected_by?: string | null;
  auth_mode?: 'bot_token' | 'org_delegated' | 'admin_oauth' | string;
  status: 'connected' | 'disconnected' | 'syncing' | 'error' | string;
  scope_summary?: string | null;
  scope?: Record<string, unknown>;
  last_sync?: string | null;
  last_sync_at?: string | null;
  items_ingested: number;
  channels_or_labels?: string[];
  excluded_channels_or_labels?: string[];
  has_credentials?: boolean;
  sync_state?: SyncStateSummary | null;
}

export interface SourceScopeUpdatePayload {
  channel_ids?: string[];
  exclude_private?: boolean;
  users?: string[];
  groups?: string[];
  gmail_labels?: string[];
  drive_folders?: string[];
  include_meet_transcripts?: boolean;
  excluded_channels_or_labels?: string[];
}

export interface SlackChannelRecord {
  id: string;
  name: string;
  is_private: boolean;
  num_members: number;
  topic: string;
}

export interface GoogleOrgConnectPayload {
  auth_mode: 'org_delegated' | 'admin_oauth';
  service_account_json?: Record<string, unknown> | string | null;
  use_env_credentials?: boolean;
  delegated_admin_email?: string | null;
  services?: Array<'gmail' | 'drive' | 'meet'>;
  scope?: SourceScopeUpdatePayload;
  redirect_uri?: string;
}

export interface GoogleOrgConnectResponse {
  status: string;
  auth_mode: string;
  authorization_url?: string | null;
  state?: string | null;
  message?: string | null;
  source: SourceConnector;
  sources: SourceConnector[];
}

export interface SourceDisconnectResponse {
  status: string;
  source_id: string;
  raw_items_deleted: number;
  clean_items_deleted: number;
  message: string;
}

export interface TranscriptUploadResponse {
  connection_id: string;
  file_name: string;
  ingested_count: number;
  duplicate_count: number;
  item_ids: string[];
}

export interface RawItemRecord {
  id: string;
  workspace_id: string;
  connection_id?: string | null;
  source: string;
  source_id: string;
  author?: string | null;
  channel_or_subject?: string | null;
  url?: string | null;
  raw_text: string;
  content_hash: string;
  access_scope: string[];
  source_metadata: Record<string, unknown>;
  source_timestamp?: string | null;
  created_at: string;
}

export interface OffsetSegment {
  clean_start: number;
  clean_end: number;
  raw_start: number;
  raw_end: number;
  kind: string;
}

export interface CleanItemRecord {
  id: string;
  workspace_id: string;
  raw_item_id: string;
  connection_id?: string | null;
  source: string;
  source_id: string;
  author?: string | null;
  channel_or_subject?: string | null;
  url?: string | null;
  cleaned_text: string;
  source_content_hash: string;
  clean_hash: string;
  access_scope: string[];
  source_metadata: Record<string, unknown>;
  source_timestamp?: string | null;
  offset_map: OffsetSegment[];
  redaction_summary: Record<string, number>;
  cleaner_version: string;
  status: string;
  created_at: string;
  updated_at: string;
}

export interface SpanResolutionResult {
  clean_item_id: string;
  raw_item_id: string;
  clean_start: number;
  clean_end: number;
  raw_start: number;
  raw_end: number;
}

export interface EvidenceItem {
  id?: string;
  source: SourceType | string;
  source_id: string;
  span?: [number, number];
  raw_start?: number | null;
  raw_end?: number | null;
  clean_start?: number | null;
  clean_end?: number | null;
  url?: string | null;
  author?: string | null;
  timestamp?: string | null;
  channel_or_subject?: string | null;
  snippet?: string;
  quote?: string;
  claim?: string;
  raw_messages?: Array<{
    id: string;
    author: string;
    initials?: string;
    timestamp: string;
    content: string;
    highlight_ranges?: Array<{ start: number; end: number; span_label: string }>;
  }>;
}

export interface RestrictedEvidenceItem {
  restricted: true;
  label?: string;
}

export type DecisionEvidenceEntry = EvidenceItem | RestrictedEvidenceItem;

export function isRestrictedEvidence(entry: unknown): entry is RestrictedEvidenceItem {
  return (
    typeof entry === 'object' &&
    entry !== null &&
    'restricted' in entry &&
    Boolean((entry as { restricted?: unknown }).restricted)
  );
}

export interface OptionConsidered {
  name: string;
  selected?: boolean;
  rejected_because?: string | null;
}

export interface DecisionDependency {
  id: string;
  title?: string;
  relation: 'DEPENDS_ON' | 'ABOUT' | 'SUPERSEDES' | string;
  type?: string;
  status?: string;
}

export interface DecisionHistoryEntry {
  id?: string;
  timestamp: string;
  actor: string;
  action: string;
  details?: string;
}

export type DecisionStatus = 'active' | 'superseded' | 'disputed' | 'needs_review';

export interface Decision {
  id: string;
  workspace_id?: string;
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
  evidence: DecisionEvidenceEntry[];
  dependencies?: DecisionDependency[];
  history?: DecisionHistoryEntry[];
  cluster_key?: string | null;
  linker_version?: string | null;
  candidate_ids?: string[];
  created_at?: string;
  updated_at?: string;
}

export interface DecisionPatchPayload {
  action?: 'approve' | 'edit' | 'reject';
  status?: 'active' | 'superseded' | 'disputed';
  title?: string;
  summary?: string;
  rationale?: string[];
}

export interface ReviewQueueItem {
  id: string;
  workspace_id?: string;
  decision_id: string;
  title: string;
  summary?: string;
  reason?: string | null;
  source: SourceType | string;
  source_label?: string | null;
  confidence: number;
  created_at: string;
  status?: string;
}

export interface ReasoningStep {
  step: number;
  label: string;
  summary: string;
}

export interface CitationEvent {
  index: number;
  source: SourceType | string;
  source_id: string;
  author?: string | null;
  timestamp?: string | null;
  channel_or_subject?: string | null;
  snippet: string;
  url?: string | null;
  decision_id?: string | null;
  raw_start?: number | null;
  raw_end?: number | null;
  verified?: boolean;
}

export interface ClaimVerificationResult {
  claim: string;
  source_id: string;
  source?: string | null;
  quote: string;
  decision_id?: string | null;
  status: 'verified' | 'partially_supported' | 'unsupported' | 'invalid_reference' | 'unverifiable' | string;
  semantic_label?: string | null;
  confidence: number;
  explanation: string;
  quote_matched: boolean;
  offsets_valid: boolean;
  workspace_verified: boolean;
  clean_start?: number | null;
  clean_end?: number | null;
  raw_start?: number | null;
  raw_end?: number | null;
}

export interface AskVerificationSummary {
  overall_status: string;
  total_claims: number;
  verified_count: number;
  partially_supported_count: number;
  unsupported_count: number;
  invalid_reference_count: number;
  unverifiable_count: number;
  verified_confidence: number;
  explanation: string;
}

export interface AskVerificationEventData {
  verification_status: string;
  verification_explanation: string;
  verified_answer: string;
  verification_summary: AskVerificationSummary;
  claim_verifications: ClaimVerificationResult[];
  unsupported_claims: ClaimVerificationResult[];
  partially_supported_claims: ClaimVerificationResult[];
  unverifiable_claims?: ClaimVerificationResult[];
  invalid_reference_claims?: ClaimVerificationResult[];
}

export interface AskStageEventData {
  stage: 'routing' | 'retrieval' | 'synthesizing' | 'verifying' | string;
  status: 'started' | 'completed' | string;
  intent?: string;
  spec_intent_code?: string;
  required_retrieval_sources?: string[];
  sources_queried?: string[];
  decisions_included?: number;
  chunks_included?: number;
  partial_failures?: string[];
  streamed_incrementally?: boolean;
  insufficient_evidence?: boolean;
  verification_status?: string;
  verified_claims?: number;
  unsupported_claims?: number;
}

export interface AskResponsePayload {
  workspace_id: string;
  query_id: string;
  answer: string;
  verified_answer: string;
  intent: string;
  spec_intent_code: string;
  confidence: number;
  key_findings: string[];
  supporting_decisions: Array<Record<string, unknown>>;
  evidence: EvidenceItem[];
  verified_evidence: EvidenceItem[];
  claim_verifications: ClaimVerificationResult[];
  unsupported_claims: ClaimVerificationResult[];
  partially_supported_claims: ClaimVerificationResult[];
  unverifiable_claims: ClaimVerificationResult[];
  invalid_reference_claims: ClaimVerificationResult[];
  sources: Array<Record<string, unknown>>;
  limitations: string[];
  insufficient_evidence: boolean;
  citation_verification_status: string;
  verification_status: string;
  verification_explanation: string;
  verification_summary: AskVerificationSummary;
  required_retrieval_sources: string[];
  sources_queried: string[];
  partial_failures: string[];
  provider_name: string;
  model_name: string;
  verifier_provider_name: string;
  verifier_model_name: string;
  latency_ms: number;
  streamed_incrementally?: boolean;
}

export type AskStreamEvent =
  | { type: 'stage'; data: AskStageEventData }
  | { type: 'token'; data: string }
  | { type: 'chain'; data: ReasoningStep[] }
  | { type: 'citation'; data: CitationEvent }
  | { type: 'verification'; data: AskVerificationEventData }
  | { type: 'confidence'; data: { score: number; label: 'High' | 'Medium' | 'Low' | string } }
  | { type: 'answer'; data: AskResponsePayload }
  | { type: 'done'; data?: { query_id?: string; verification_status?: string; streamed_incrementally?: boolean } }
  | { type: 'error'; data: { status_code?: number; error_type?: string; message: string } };

export type GraphEntityType = 'person' | 'decision' | 'feature' | 'project' | 'document' | 'vendor' | 'team';

export interface BackendGraphNode {
  id: string;
  labels: string[];
  properties: Record<string, unknown>;
}

export interface BackendGraphRelationship {
  source_id: string;
  source_labels: string[];
  relationship_type: string;
  target_id: string;
  target_labels: string[];
  properties: Record<string, unknown>;
}

export interface DecisionSubgraphResponse {
  decision: BackendGraphNode;
  neighbors: BackendGraphNode[];
  relationships: BackendGraphRelationship[];
}

export interface GraphStatsResponse {
  workspace_id: string;
  total_nodes: number;
  total_relationships: number;
  node_counts_by_label: Record<string, number>;
  relationship_counts_by_type: Record<string, number>;
}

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

export interface ImpactHop {
  from_id: string;
  from_label: string;
  from_name: string;
  relationship_type: string;
  to_id: string;
  to_label: string;
  to_name: string;
  direction_from_source: string;
}

export interface ImpactReference {
  source: string;
  source_id: string;
  url?: string | null;
  author?: string | null;
  timestamp?: string | null;
  claim?: string | null;
  raw_start?: number | null;
  raw_end?: number | null;
}

export interface ImpactRiskFactor {
  name: string;
  weight: number;
  raw_value: number;
  contribution: number;
  description: string;
}

export interface ImpactAffectedItem {
  id: string;
  name: string;
  node_label?: string;
  category: 'decision' | 'team' | 'document' | 'integration' | string;
  impact_type?: 'direct' | 'indirect' | string;
  is_inferred?: boolean;
  hop_distance?: number;
  risk: RiskLevel;
  risk_score?: number;
  relation: string;
  owner?: string | null;
  summary?: string | null;
  explanation?: string;
  url?: string | null;
  relationship_path?: ImpactHop[];
  supporting_references?: ImpactReference[];
}

export interface ImpactReport {
  workspace_id?: string;
  entity_id: string;
  entity_name: string;
  entity_label?: string;
  depth?: number;
  risk_level: RiskLevel;
  risk_score: number;
  normalized_risk_score?: number;
  summary: string;
  affected_decisions: ImpactAffectedItem[];
  affected_teams: ImpactAffectedItem[];
  affected_documents: ImpactAffectedItem[];
  affected_integrations: ImpactAffectedItem[];
  affected_projects?: ImpactAffectedItem[];
  affected_features?: ImpactAffectedItem[];
  risk_factors?: ImpactRiskFactor[];
  relationship_paths?: ImpactHop[][];
  supporting_references?: ImpactReference[];
  direct_impact_count?: number;
  indirect_impact_count?: number;
  supported_impact_count?: number;
  inferred_impact_count?: number;
  analyzer_version?: string;
}

export interface AgentStageMetric {
  id: string;
  name: string;
  status: string;
  config_status?: string;
  availability?: string;
  throughput: string;
  latency_ms: number;
  processed_count?: number;
  recent_failures?: number;
  last_success_at?: string | null;
  last_error?: string | null;
}

export interface AgentLogEntry {
  id: string;
  timestamp: string;
  agent: string;
  level: 'info' | 'warn' | 'error' | string;
  message: string;
  source?: string | null;
}

export interface AgentsStatusResponse {
  workspace_id?: string;
  pipeline_state: string;
  total_items_ingested?: number;
  celery_worker_available?: boolean;
  neo4j_available?: boolean;
  chromadb_available?: boolean;
  agents: AgentStageMetric[];
  logs: AgentLogEntry[];
}

export interface PipelineRunRecord {
  id: string;
  workspace_id: string;
  trigger_mode: string;
  current_stage: string;
  pipeline_status: string;
  graph_build_status: string;
  embedding_status: string;
  completed_stages: string[];
  raw_item_ids: string[];
  decision_ids: string[];
  retry_count: number;
  errors: Array<Record<string, unknown>>;
  started_at?: string | null;
  completed_at?: string | null;
  created_at: string;
}

export interface MemberSummary {
  id: string;
  user_id: string;
  workspace_id: string;
  name: string;
  email: string;
  role: OrgRole;
  legacy_role: string;
  status: MembershipStatus;
  token_version: number;
  created_at: string;
  updated_at: string;
}

export interface InvitationSummary {
  id: string;
  workspace_id: string;
  email: string;
  role: OrgRole;
  status: 'pending' | 'accepted' | 'expired';
  expires_at: string;
  accepted_at?: string | null;
  created_at: string;
}

export interface SignupOrgPayload {
  org_name: string;
  domain: string;
  admin_name: string;
  admin_email: string;
  admin_password: string;
}

export interface SignupOrgResponse {
  access_token: string;
  token_type: string;
  workspace: WorkspaceRecord;
  user: User;
  membership: MemberSummary;
}

export interface MembersListResponse {
  members: MemberSummary[];
  invitations: InvitationSummary[];
}

export interface MembersInvitePayload {
  invites?: Array<{ email: string; role: OrgRole }>;
  emails?: string[];
  role?: OrgRole;
}

export interface MembersInviteResponse {
  invited_count: number;
  skipped_emails: string[];
  invitations: InvitationSummary[];
}

export interface MemberPatchPayload {
  role?: OrgRole;
  status?: MembershipStatus;
  action?: 'deactivate' | 'reactivate';
}

export interface AcceptInvitePayload {
  name: string;
  password?: string;
  sso_provider?: string;
  sso_subject?: string;
}

export interface AcceptInviteResponse {
  access_token: string;
  token_type: string;
  user: User;
  membership: MemberSummary;
  workspace_name: string;
}

export interface PersonIdentityRecord {
  id: string;
  workspace_id: string;
  person_id: string;
  provider: string;
  external_id: string;
  email?: string | null;
  display_name?: string | null;
  status: 'matched' | 'external';
  created_at: string;
}

export interface IdentitiesListResponse {
  total: number;
  matched: PersonIdentityRecord[];
  unmatched: PersonIdentityRecord[];
  items: PersonIdentityRecord[];
}

export interface IdentityLinkPayload {
  identity_id: string;
  target_user_id?: string;
  target_person_id?: string;
  email?: string;
}

export interface AuditLogRecord {
  id: string;
  workspace_id: string;
  actor_user_id?: string | null;
  actor_name?: string | null;
  actor_email?: string | null;
  action: string;
  resource_type: string;
  resource_id?: string | null;
  details: Record<string, unknown>;
  ip_address?: string | null;
  created_at: string;
}

export type AICapabilityName =
  | 'extraction'
  | 'query_routing'
  | 'answer_synthesis'
  | 'citation_verification'
  | 'embeddings';

export type AIAvailabilityStatus = 'available' | 'unavailable' | 'not_configured' | 'disabled';

export interface ProviderCapabilityFlags {
  chat: boolean;
  structured_json: boolean;
  streaming: boolean;
  embeddings: boolean;
}

export interface ProviderModelSpec {
  provider_id: string;
  model_id: string;
  display_name: string;
  capability_kind: 'chat' | 'embeddings';
  capabilities: string[];
  dimensions?: number | null;
  is_billable: boolean;
  available: boolean;
}

export interface ProviderMetadata {
  provider_id: string;
  display_name: string;
  capabilities: ProviderCapabilityFlags;
  supported_models: ProviderModelSpec[];
  supports_json: boolean;
  supports_streaming: boolean;
  requires_secret: boolean;
  is_billable: boolean;
  availability_status: AIAvailabilityStatus;
  has_secret: boolean;
  detail?: string | null;
}

export interface CapabilityModelSelection {
  provider_id: string;
  model_id: string;
}

export interface ProviderSecretStatus {
  provider_id: string;
  has_secret: boolean;
  key_hint?: string | null;
  source: 'workspace' | 'env' | 'none' | string;
}

export interface WorkspaceAISettings {
  workspace_id: string;
  default_chat_provider: string;
  default_chat_model: string;
  default_embedding_provider: string;
  default_embedding_model: string;
  capability_configs: Record<string, CapabilityModelSelection>;
  ollama_base_url: string;
  hosted_providers_enabled: boolean;
  hosted_disclosure_acknowledged: boolean;
  hosted_disclosure_acknowledged_at?: string | null;
  employee_selection_enabled: boolean;
  employee_allow_list: CapabilityModelSelection[];
  active_embedding_collection: string;
  provider_secrets: ProviderSecretStatus[];
}

export interface WorkspaceAISettingsUpdate {
  default_chat_provider?: string;
  default_chat_model?: string;
  default_embedding_provider?: string;
  default_embedding_model?: string;
  capability_configs?: Partial<Record<AICapabilityName, CapabilityModelSelection>>;
  ollama_base_url?: string;
  hosted_providers_enabled?: boolean;
  hosted_disclosure_acknowledged?: boolean;
  employee_selection_enabled?: boolean;
  employee_allow_list?: CapabilityModelSelection[];
  api_keys?: Record<string, string>;
  clear_api_keys?: string[];
}

export interface ProviderTestPayload {
  model_id?: string;
  capability?: AICapabilityName;
  ollama_base_url?: string;
}

export interface ProviderTestResponse {
  provider_id: string;
  ok: boolean;
  latency_ms: number;
  tested_model: string;
  capability: string;
  message: string;
}

export interface AIReindexPayload {
  provider_id?: string;
  model_id?: string;
  batch_size?: number;
}

export interface AIReindexResponse {
  workspace_id: string;
  previous_collection?: string | null;
  active_collection: string;
  provider_id: string;
  model_id: string;
  dimensions: number;
  items_processed: number;
  chunks_upserted: number;
  verified_chunks: number;
  sanity_query_hits: number;
}

export interface AIUsageBreakdownItem {
  provider_id: string;
  model_id: string;
  capability: string;
  total_calls: number;
  success_count: number;
  error_count: number;
  avg_latency_ms: number;
  p95_latency_ms: number;
  estimated_cost_usd?: number | null;
}

export interface AIUsageSummary {
  workspace_id: string;
  total_calls: number;
  total_errors: number;
  breakdown: AIUsageBreakdownItem[];
}

export interface EffectiveCapabilityModel {
  provider_id: string;
  model_id: string;
  is_billable?: boolean;
}

export interface UserAIPreferences {
  workspace_id: string;
  employee_selection_enabled: boolean;
  employee_allow_list: CapabilityModelSelection[];
  preferred_chat_provider?: string | null;
  preferred_chat_model?: string | null;
  effective_models: Record<string, EffectiveCapabilityModel>;
}

export interface UserAIPreferencesUpdate {
  preferred_chat_provider?: string | null;
  preferred_chat_model?: string | null;
}

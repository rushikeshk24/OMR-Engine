import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Building2,
  CheckCircle2,
  DatabaseZap,
  FileText,
  Hash,
  Mail,
  Play,
  RefreshCw,
  ShieldCheck,
  SlidersHorizontal,
  Unplug,
  Upload,
  Video,
  XCircle,
} from 'lucide-react';
import { orgMindApi } from '@/api/client';
import { ApiErrorState, EmptyState } from '@/components/shared/EmptyState';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Checkbox } from '@/components/ui/checkbox';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { Skeleton } from '@/components/ui/skeleton';
import { Switch } from '@/components/ui/switch';
import { useAuthStore } from '@/store/authStore';
import type { SourceConnector, SourceType } from '@/types/orgmind';

const SUPPORTED_CONNECTORS: Array<{ type: SourceType; title: string; subtitle: string }> = [
  { type: 'slack', title: 'Slack', subtitle: 'Public & selected private channels (bot token)' },
  { type: 'gmail', title: 'Gmail', subtitle: 'Org-delegated mailboxes & selected labels' },
  { type: 'drive', title: 'Google Drive', subtitle: 'Shared drives, RFCs, docs & folders' },
  { type: 'meetings', title: 'Meeting Transcripts', subtitle: 'Google Meet & .txt/.vtt transcripts' },
];

export function SourcesPage() {
  const queryClient = useQueryClient();
  const canManageSources = useAuthStore((s) => s.hasCapability('manage_sources'));

  // Scope modal state (PUT /sources/{id}/scope)
  const [scopeSource, setScopeSource] = useState<SourceConnector | null>(null);
  const [selectedChannels, setSelectedChannels] = useState<string[]>([]);
  const [customChannels, setCustomChannels] = useState('');
  const [excludePrivate, setExcludePrivate] = useState(true);
  const [scopeUsers, setScopeUsers] = useState('');
  const [scopeGroups, setScopeGroups] = useState('');
  const [scopeLabels, setScopeLabels] = useState('');
  const [scopeFolders, setScopeFolders] = useState('');
  const [includeMeet, setIncludeMeet] = useState(true);

  // Google org connect modal (POST /sources/google/connect-org)
  const [googleOrgOpen, setGoogleOrgOpen] = useState(false);
  const [googleAuthMode, setGoogleAuthMode] = useState<'org_delegated' | 'admin_oauth'>('org_delegated');
  const [delegatedAdminEmail, setDelegatedAdminEmail] = useState('');
  const [useEnvCreds, setUseEnvCreds] = useState(true);

  // Disconnect confirmation dialog
  const [disconnectTarget, setDisconnectTarget] = useState<SourceConnector | null>(null);

  // Transcript upload state
  const [transcriptOpen, setTranscriptOpen] = useState(false);
  const [transcriptFile, setTranscriptFile] = useState<File | null>(null);
  const [transcriptTitle, setTranscriptTitle] = useState('');
  const [actionMessage, setActionMessage] = useState<string | null>(null);

  const { data: sources, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['sources'],
    queryFn: orgMindApi.getSources,
    retry: false,
  });

  const slackChannelsQuery = useQuery({
    queryKey: ['slack-channels', excludePrivate],
    queryFn: () => orgMindApi.listSlackChannels(excludePrivate),
    enabled: Boolean(scopeSource && scopeSource.type.toLowerCase() === 'slack'),
    retry: false,
  });

  const connectMutation = useMutation({
    mutationFn: (type: SourceType | string) => orgMindApi.connectSource(type),
    onSuccess: (res, type) => {
      if (res.authorization_url) {
        window.open(res.authorization_url, '_blank', 'noopener,noreferrer');
        setActionMessage(`Started OAuth connection flow for ${type}.`);
      } else {
        setActionMessage(res.message || `Connected ${type} source.`);
      }
      void queryClient.invalidateQueries({ queryKey: ['sources'] });
    },
    onError: (err) => {
      setActionMessage(err instanceof Error ? err.message : 'Failed to start connector.');
    },
  });

  const googleOrgMutation = useMutation({
    mutationFn: () =>
      orgMindApi.connectGoogleOrg({
        auth_mode: googleAuthMode,
        use_env_credentials: useEnvCreds,
        delegated_admin_email: delegatedAdminEmail.trim() || undefined,
        services: ['gmail', 'drive', 'meet'],
        scope: { include_meet_transcripts: true },
      }),
    onSuccess: (res) => {
      setGoogleOrgOpen(false);
      setActionMessage(res.message || `Google Workspace (${res.auth_mode}) configured.`);
      void queryClient.invalidateQueries({ queryKey: ['sources'] });
    },
    onError: (err) => {
      setActionMessage(err instanceof Error ? err.message : 'Google org configuration failed.');
    },
  });

  const scopeMutation = useMutation({
    mutationFn: () => {
      if (!scopeSource) throw new Error('No source selected');
      const parseList = (raw: string) =>
        raw
          .split(',')
          .map((x) => x.trim())
          .filter(Boolean);
      const mergedChannels = Array.from(
        new Set([...selectedChannels, ...parseList(customChannels)]),
      );
      return orgMindApi.updateSourceScope(scopeSource.id, {
        channel_ids: mergedChannels,
        exclude_private: excludePrivate,
        users: parseList(scopeUsers),
        groups: parseList(scopeGroups),
        gmail_labels: parseList(scopeLabels),
        drive_folders: parseList(scopeFolders),
        include_meet_transcripts: includeMeet,
      });
    },
    onSuccess: () => {
      setActionMessage(`Scope rules saved for ${scopeSource?.name ?? 'connector'}.`);
      setScopeSource(null);
      void queryClient.invalidateQueries({ queryKey: ['sources'] });
    },
    onError: (err) => {
      setActionMessage(err instanceof Error ? err.message : 'Failed to update source scope.');
    },
  });

  const disconnectMutation = useMutation({
    mutationFn: (id: string) => orgMindApi.disconnectSource(id),
    onSuccess: (res) => {
      setDisconnectTarget(null);
      setActionMessage(res.message || `Disconnected ${res.source_id}.`);
      void queryClient.invalidateQueries({ queryKey: ['sources'] });
    },
    onError: (err) => {
      setDisconnectTarget(null);
      setActionMessage(err instanceof Error ? err.message : 'Failed to disconnect source.');
    },
  });

  const syncMutation = useMutation({
    mutationFn: (id: string) => orgMindApi.syncSource(id),
    onSuccess: (res, id) => {
      setActionMessage(`Sync ${res.status || 'queued'} for source ${id}.`);
      void queryClient.invalidateQueries({ queryKey: ['sources'] });
    },
    onError: (err) => {
      setActionMessage(err instanceof Error ? err.message : 'Sync request failed.');
    },
  });

  const uploadMutation = useMutation({
    mutationFn: ({ file, title }: { file: File; title?: string }) =>
      orgMindApi.uploadTranscript(file, title),
    onSuccess: (res) => {
      setActionMessage(
        `Uploaded ${res.file_name}: ${res.ingested_count} ingested, ${res.duplicate_count} duplicates skipped.`,
      );
      setTranscriptFile(null);
      setTranscriptTitle('');
      setTranscriptOpen(false);
      void queryClient.invalidateQueries({ queryKey: ['sources'] });
    },
    onError: (err) => {
      setActionMessage(err instanceof Error ? err.message : 'Transcript upload failed.');
    },
  });

  const syntheticMutation = useMutation({
    mutationFn: () => orgMindApi.ingestSynthetic(12, 42, false),
    onSuccess: (res) => {
      setActionMessage(
        `Synthetic dataset ingested (${res.items_inserted ?? 0} new raw items inserted).`,
      );
      void queryClient.invalidateQueries({ queryKey: ['sources'] });
      void queryClient.invalidateQueries({ queryKey: ['agents-status'] });
    },
    onError: (err) => {
      setActionMessage(err instanceof Error ? err.message : 'Synthetic ingestion failed.');
    },
  });

  const pipelineMutation = useMutation({
    mutationFn: () => orgMindApi.runPipelineAsync(100, false),
    onSuccess: (res) => {
      setActionMessage(`Pipeline queued (run_id=${res.run_id}, task_id=${res.task_id}).`);
      void queryClient.invalidateQueries({ queryKey: ['pipeline-runs'] });
      void queryClient.invalidateQueries({ queryKey: ['agents-status'] });
    },
    onError: (err) => {
      setActionMessage(err instanceof Error ? err.message : 'Failed to queue pipeline run.');
    },
  });

  const openScopeModal = (connector: SourceConnector) => {
    const sc = (connector.scope ?? {}) as Record<string, unknown>;
    const chanIds = Array.isArray(sc.channel_ids)
      ? sc.channel_ids.map(String)
      : connector.channels_or_labels ?? [];
    setScopeSource(connector);
    setSelectedChannels(chanIds);
    setCustomChannels('');
    setExcludePrivate(typeof sc.exclude_private === 'boolean' ? sc.exclude_private : true);
    setScopeUsers(Array.isArray(sc.users) ? sc.users.map(String).join(', ') : '');
    setScopeGroups(Array.isArray(sc.groups) ? sc.groups.map(String).join(', ') : '');
    setScopeLabels(Array.isArray(sc.gmail_labels) ? sc.gmail_labels.map(String).join(', ') : '');
    setScopeFolders(Array.isArray(sc.drive_folders) ? sc.drive_folders.map(String).join(', ') : '');
    setIncludeMeet(
      typeof sc.include_meet_transcripts === 'boolean' ? sc.include_meet_transcripts : true,
    );
  };

  const toggleChannel = (ch: string) => {
    setSelectedChannels((prev) =>
      prev.includes(ch) ? prev.filter((item) => item !== ch) : [...prev, ch],
    );
  };

  const renderIcon = (type: string) => {
    switch (type.toLowerCase()) {
      case 'slack':
        return <Hash className="h-5 w-5 text-source-slack" aria-hidden="true" />;
      case 'gmail':
        return <Mail className="h-5 w-5 text-source-gmail" aria-hidden="true" />;
      case 'meetings':
      case 'meet':
        return <Video className="h-5 w-5 text-source-meetings" aria-hidden="true" />;
      default:
        return <FileText className="h-5 w-5 text-source-docs" aria-hidden="true" />;
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-[28px] font-semibold tracking-tight text-foreground">
            Connected Sources
          </h1>
          <p className="text-sm text-muted-foreground">
            Organization-owned read-only connectors and ingestion scope rules (Admin only).
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            disabled={!canManageSources}
            onClick={() => setGoogleOrgOpen(true)}
          >
            <Building2 className="h-4 w-4" aria-hidden="true" />
            <span>Configure Google Org</span>
          </Button>
          <Button
            variant="outline"
            size="sm"
            disabled={!canManageSources}
            onClick={() => setTranscriptOpen(true)}
          >
            <Upload className="h-4 w-4" aria-hidden="true" />
            <span>Upload transcript (.txt/.vtt)</span>
          </Button>
          <Button
            variant="outline"
            size="sm"
            disabled={!canManageSources || syntheticMutation.isPending}
            onClick={() => syntheticMutation.mutate()}
          >
            <DatabaseZap className="h-4 w-4" aria-hidden="true" />
            <span>{syntheticMutation.isPending ? 'Ingesting...' : 'Load demo items'}</span>
          </Button>
          <Button
            size="sm"
            disabled={!canManageSources || pipelineMutation.isPending}
            onClick={() => pipelineMutation.mutate()}
          >
            <Play className="h-4 w-4" aria-hidden="true" />
            <span>{pipelineMutation.isPending ? 'Queuing...' : 'Run pipeline'}</span>
          </Button>
          <Button
            variant="outline"
            size="sm"
            disabled={!canManageSources || !sources?.length}
            onClick={() => sources?.[0] && openScopeModal(sources[0])}
          >
            <SlidersHorizontal className="h-4 w-4" aria-hidden="true" />
            <span>Choose scope</span>
          </Button>
        </div>
      </div>

      <Card className="flex flex-wrap items-center justify-between gap-3 border-deep-teal/25 bg-deep-teal/5 p-4 dark:border-[#419DA8]/30 dark:bg-[#419DA8]/10">
        <div className="flex items-center gap-2.5 text-sm text-foreground">
          <ShieldCheck className="h-5 w-5 text-deep-teal dark:text-[#419DA8]" aria-hidden="true" />
          <span>
            <strong>Workspace-owned · Read-only.</strong> Connectors stay active even if the Admin
            who configured them leaves, and retrieval respects per-source ACLs.
          </span>
        </div>
        <span className="font-mono text-xs text-muted-foreground">
          {sources
            ? `${sources.filter((s) => s.status === 'connected').length} of ${sources.length} active`
            : 'Org Connectors'}
        </span>
      </Card>

      {actionMessage && (
        <div
          role="status"
          className="rounded-md border border-border bg-card px-4 py-2.5 text-xs text-foreground"
        >
          {actionMessage}
        </div>
      )}

      {isLoading ? (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
          {[1, 2, 3].map((n) => (
            <Skeleton key={n} className="h-48 w-full rounded-card" />
          ))}
        </div>
      ) : isError ? (
        <div className="space-y-4">
          <ApiErrorState
            title="Could not load connectors from GET /sources"
            error={error}
            onRetry={refetch}
          />
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-4">
            {SUPPORTED_CONNECTORS.map((c) => (
              <Card key={c.type} className="p-5 flex flex-col justify-between gap-4">
                <div className="space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="inline-flex items-center gap-2 font-semibold">
                      {renderIcon(c.type)} {c.title}
                    </span>
                    <Badge variant="outline">Offline</Badge>
                  </div>
                  <p className="text-xs text-muted-foreground">{c.subtitle}</p>
                </div>
                <Button
                  size="sm"
                  disabled={!canManageSources || connectMutation.isPending}
                  onClick={() => connectMutation.mutate(c.type)}
                >
                  Connect {c.title}
                </Button>
              </Card>
            ))}
          </div>
        </div>
      ) : !sources || sources.length === 0 ? (
        <EmptyState
          title="No sources connected yet"
          description="Connect Slack, Gmail, or Google Drive with read-only scopes so OrgMind can passively capture decisions and rationale."
          actionLabel="Connect Slack"
          onAction={() => connectMutation.mutate('slack')}
        />
      ) : (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
          {sources.map((src) => {
            const connected = src.status === 'connected' || src.status === 'syncing';
            return (
              <Card key={src.id} className="flex flex-col justify-between gap-4 p-5">
                <div className="space-y-3">
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex items-center gap-2.5">
                      <span className="flex h-10 w-10 items-center justify-center rounded-md bg-slate-100 dark:bg-slate-800">
                        {renderIcon(src.type)}
                      </span>
                      <div>
                        <h2 className="text-base font-semibold text-foreground">{src.name}</h2>
                        <p className="text-xs text-muted-foreground">
                          {src.scope_summary || 'Workspace-owned connector'}
                        </p>
                      </div>
                    </div>
                    {connected ? (
                      <Badge variant="verified">
                        <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                        <span>{src.status === 'syncing' ? 'Syncing' : 'Connected'}</span>
                      </Badge>
                    ) : (
                      <Badge variant="secondary">
                        <XCircle className="h-3 w-3" aria-hidden="true" />
                        <span className="capitalize">{src.status}</span>
                      </Badge>
                    )}
                  </div>

                  <div className="grid grid-cols-2 gap-2 rounded-md bg-slate-50 p-3 text-xs dark:bg-slate-800/60">
                    <div>
                      <span className="text-muted-foreground block">Last sync</span>
                      <span className="font-mono font-medium text-foreground">
                        {src.last_sync || 'Never'}
                      </span>
                    </div>
                    <div>
                      <span className="text-muted-foreground block">Items ingested</span>
                      <span className="font-mono font-medium text-foreground">
                        {src.items_ingested.toLocaleString()}
                      </span>
                    </div>
                  </div>
                  {src.auth_mode && (
                    <p className="font-mono text-[11px] text-muted-foreground">
                      Mode: {src.auth_mode} · Owner: {src.owner_type || 'workspace'}
                    </p>
                  )}
                  {src.sync_state?.last_error && (
                    <p className="rounded-sm bg-conflict-tint px-2.5 py-1.5 font-mono text-[11px] text-on-conflict-tint">
                      {src.sync_state.last_error}
                    </p>
                  )}
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  {connected ? (
                    <>
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={!canManageSources}
                        onClick={() => openScopeModal(src)}
                      >
                        Manage scope
                      </Button>
                      <Button
                        size="sm"
                        disabled={!canManageSources || syncMutation.isPending}
                        onClick={() => syncMutation.mutate(src.id)}
                      >
                        <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>Sync now</span>
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        disabled={!canManageSources || disconnectMutation.isPending}
                        aria-label={`Disconnect ${src.name}`}
                        onClick={() => setDisconnectTarget(src)}
                      >
                        <Unplug className="h-3.5 w-3.5 text-conflict" aria-hidden="true" />
                      </Button>
                    </>
                  ) : (
                    <Button
                      size="sm"
                      className="w-full"
                      disabled={!canManageSources || connectMutation.isPending}
                      onClick={() => connectMutation.mutate(src.type)}
                    >
                      Connect {src.name}
                    </Button>
                  )}
                </div>
              </Card>
            );
          })}
        </div>
      )}

      {/* Source Scope Modal (PUT /sources/{id}/scope) */}
      <Dialog open={Boolean(scopeSource)} onOpenChange={(o) => !o && setScopeSource(null)}>
        <DialogContent className="max-w-lg">
          <DialogHeader>
            <DialogTitle>Choose what OrgMind reads — {scopeSource?.name}</DialogTitle>
            <DialogDescription>
              Sync reads strictly within this scope (`PUT /sources/&#123;id&#125;/scope`).
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-4 max-h-[65vh] overflow-y-auto pr-1">
            {scopeSource?.type.toLowerCase() === 'slack' ? (
              <>
                <div className="flex items-center justify-between gap-3 rounded-md border border-border p-3 dark:border-slate-700">
                  <div>
                    <p className="text-xs font-medium text-foreground">Exclude private channels</p>
                    <p className="text-[11px] text-muted-foreground">
                      Skip private Slack channels even when bot is invited.
                    </p>
                  </div>
                  <Switch
                    checked={excludePrivate}
                    onCheckedChange={setExcludePrivate}
                    aria-label="Exclude private channels"
                  />
                </div>

                {slackChannelsQuery.data && slackChannelsQuery.data.length > 0 && (
                  <div className="space-y-2">
                    <p className="text-xs font-medium text-foreground">Workspace Slack channels</p>
                    {slackChannelsQuery.data.map((ch) => (
                      <label
                        key={ch.id}
                        className="flex items-center justify-between rounded-md border border-border p-2.5 text-xs cursor-pointer dark:border-slate-700"
                      >
                        <span>
                          <span className="font-mono font-medium">#{ch.name}</span>{' '}
                          <span className="text-muted-foreground">
                            ({ch.id}) · {ch.num_members} members
                          </span>
                        </span>
                        <Checkbox
                          checked={selectedChannels.includes(ch.id)}
                          onCheckedChange={() => toggleChannel(ch.id)}
                        />
                      </label>
                    ))}
                  </div>
                )}

                <div className="space-y-1.5">
                  <label htmlFor="scope-chan-ids" className="text-xs font-medium text-foreground">
                    Channel IDs (comma-separated)
                  </label>
                  <Input
                    id="scope-chan-ids"
                    value={customChannels}
                    onChange={(e) => setCustomChannels(e.target.value)}
                    placeholder="C01VENDOR, C02ENGARCH"
                  />
                </div>
              </>
            ) : (
              <>
                <div className="space-y-1.5">
                  <label htmlFor="scope-users" className="text-xs font-medium text-foreground">
                    Users (comma-separated emails)
                  </label>
                  <Input
                    id="scope-users"
                    value={scopeUsers}
                    onChange={(e) => setScopeUsers(e.target.value)}
                    placeholder="alice@acmecorp.com, bob@acmecorp.com"
                  />
                </div>
                <div className="space-y-1.5">
                  <label htmlFor="scope-groups" className="text-xs font-medium text-foreground">
                    Google Groups
                  </label>
                  <Input
                    id="scope-groups"
                    value={scopeGroups}
                    onChange={(e) => setScopeGroups(e.target.value)}
                    placeholder="engineering@acmecorp.com, leadership@acmecorp.com"
                  />
                </div>
                <div className="space-y-1.5">
                  <label htmlFor="scope-labels" className="text-xs font-medium text-foreground">
                    Gmail Labels
                  </label>
                  <Input
                    id="scope-labels"
                    value={scopeLabels}
                    onChange={(e) => setScopeLabels(e.target.value)}
                    placeholder="INBOX, Decisions, Architecture"
                  />
                </div>
                <div className="space-y-1.5">
                  <label htmlFor="scope-folders" className="text-xs font-medium text-foreground">
                    Drive Folders
                  </label>
                  <Input
                    id="scope-folders"
                    value={scopeFolders}
                    onChange={(e) => setScopeFolders(e.target.value)}
                    placeholder="Engineering RFCs, Vendor Evaluations"
                  />
                </div>
                <div className="flex items-center justify-between gap-3 rounded-md border border-border p-3 dark:border-slate-700">
                  <span className="text-xs font-medium text-foreground">
                    Include Google Meet transcripts
                  </span>
                  <Switch
                    checked={includeMeet}
                    onCheckedChange={setIncludeMeet}
                    aria-label="Include Meet transcripts"
                  />
                </div>
              </>
            )}
          </div>

          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setScopeSource(null)}>
              Cancel
            </Button>
            <Button disabled={scopeMutation.isPending} onClick={() => scopeMutation.mutate()}>
              {scopeMutation.isPending ? 'Saving...' : 'Save scope'}
            </Button>
          </div>
        </DialogContent>
      </Dialog>

      {/* Google Workspace Org-Delegated Connect Dialog */}
      <Dialog open={googleOrgOpen} onOpenChange={setGoogleOrgOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle>Connect Google Workspace</DialogTitle>
            <DialogDescription>
              Configure domain-wide delegation (`org_delegated`) or single Admin OAuth fallback (`POST
              /sources/google/connect-org`).
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-4">
            <div className="space-y-1.5">
              <label htmlFor="google-mode" className="text-xs font-medium text-foreground">
                Auth mode
              </label>
              <Select
                value={googleAuthMode}
                onValueChange={(v) => setGoogleAuthMode(v as 'org_delegated' | 'admin_oauth')}
              >
                <SelectTrigger id="google-mode" aria-label="Google auth mode">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="org_delegated">
                    Org Delegated (Service Account DWD)
                  </SelectItem>
                  <SelectItem value="admin_oauth">Admin OAuth fallback</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-1.5">
              <label htmlFor="delegated-admin" className="text-xs font-medium text-foreground">
                Delegated admin email (optional)
              </label>
              <Input
                id="delegated-admin"
                value={delegatedAdminEmail}
                onChange={(e) => setDelegatedAdminEmail(e.target.value)}
                placeholder="admin@acmecorp.com"
              />
            </div>
            <div className="flex items-center justify-between gap-2 rounded-md border border-border p-3 dark:border-slate-700">
              <span className="text-xs text-foreground">Use backend environment credentials</span>
              <Switch
                checked={useEnvCreds}
                onCheckedChange={setUseEnvCreds}
                aria-label="Use backend environment credentials"
              />
            </div>
          </div>
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setGoogleOrgOpen(false)}>
              Cancel
            </Button>
            <Button
              disabled={googleOrgMutation.isPending}
              onClick={() => googleOrgMutation.mutate()}
            >
              {googleOrgMutation.isPending ? 'Connecting...' : 'Connect Google'}
            </Button>
          </div>
        </DialogContent>
      </Dialog>

      {/* Disconnect Confirmation Dialog */}
      <Dialog open={Boolean(disconnectTarget)} onOpenChange={(o) => !o && setDisconnectTarget(null)}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle>Disconnect {disconnectTarget?.name}?</DialogTitle>
            <DialogDescription>
              Encrypted connector credentials will be revoked immediately (`POST
              /sources/&#123;id&#125;/disconnect`).
            </DialogDescription>
          </DialogHeader>
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setDisconnectTarget(null)}>
              Cancel
            </Button>
            <Button
              variant="destructive"
              disabled={disconnectMutation.isPending}
              onClick={() => disconnectTarget && disconnectMutation.mutate(disconnectTarget.id)}
            >
              Disconnect source
            </Button>
          </div>
        </DialogContent>
      </Dialog>

      {/* Transcript Upload Dialog */}
      <Dialog open={transcriptOpen} onOpenChange={setTranscriptOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Upload meeting transcript (.txt / .vtt)</DialogTitle>
            <DialogDescription>
              Uploads and normalizes the transcript via POST /sources/meetings/upload.
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-3">
            <div className="space-y-1">
              <label htmlFor="transcript-title" className="text-xs font-medium text-foreground">
                Meeting title (optional)
              </label>
              <Input
                id="transcript-title"
                value={transcriptTitle}
                onChange={(e) => setTranscriptTitle(e.target.value)}
                placeholder="e.g. Q3 Billing Vendor Sync"
              />
            </div>
            <input
              type="file"
              accept=".txt,.vtt"
              aria-label="Select meeting transcript file"
              onChange={(e) => setTranscriptFile(e.target.files?.[0] ?? null)}
              className="block w-full text-sm text-muted-foreground file:mr-3 file:rounded-md file:border-0 file:bg-deep-teal file:px-3 file:py-1.5 file:text-xs file:font-medium file:text-white"
            />
            {transcriptFile && (
              <p className="font-mono text-xs text-foreground">Selected: {transcriptFile.name}</p>
            )}
          </div>
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setTranscriptOpen(false)}>
              Cancel
            </Button>
            <Button
              disabled={!transcriptFile || uploadMutation.isPending}
              onClick={() => {
                if (transcriptFile) {
                  uploadMutation.mutate({ file: transcriptFile, title: transcriptTitle });
                }
              }}
            >
              {uploadMutation.isPending ? 'Uploading...' : 'Ingest transcript'}
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}

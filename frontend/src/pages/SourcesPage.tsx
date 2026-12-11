import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  CheckCircle2,
  DatabaseZap,
  FileText,
  Hash,
  Mail,
  Play,
  RefreshCw,
  ShieldCheck,
  SlidersHorizontal,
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
import { Skeleton } from '@/components/ui/skeleton';
import { useAuthStore } from '@/store/authStore';
import type { SourceConnector, SourceType } from '@/types/orgmind';

const SUPPORTED_CONNECTORS: Array<{ type: SourceType; title: string; subtitle: string }> = [
  { type: 'slack', title: 'Slack', subtitle: 'Public channels & threads (read-only OAuth)' },
  { type: 'gmail', title: 'Gmail', subtitle: 'Shared aliases & labels via History API' },
  { type: 'drive', title: 'Google Drive', subtitle: 'Shared drives, RFCs, and docs' },
  { type: 'meetings', title: 'Meeting Transcripts', subtitle: 'Uploaded .txt and .vtt transcripts' },
];

export function SourcesPage() {
  const queryClient = useQueryClient();
  const canManageSources = useAuthStore((s) => s.hasCapability('manage_sources'));

  const [rulesModalSource, setRulesModalSource] = useState<SourceConnector | null>(null);
  const [selectedChannels, setSelectedChannels] = useState<string[]>([]);
  const [transcriptOpen, setTranscriptOpen] = useState(false);
  const [transcriptFile, setTranscriptFile] = useState<File | null>(null);
  const [transcriptTitle, setTranscriptTitle] = useState('');
  const [actionMessage, setActionMessage] = useState<string | null>(null);

  const { data: sources, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['sources'],
    queryFn: orgMindApi.getSources,
    retry: false,
  });

  const connectMutation = useMutation({
    mutationFn: (type: SourceType | string) => orgMindApi.connectSource(type),
    onSuccess: (res, type) => {
      if (res.authorization_url) {
        window.open(res.authorization_url, '_blank', 'noopener,noreferrer');
        setActionMessage(`Started OAuth connection flow for ${type}.`);
      } else {
        setActionMessage(`Connected ${type} source.`);
      }
      void queryClient.invalidateQueries({ queryKey: ['sources'] });
    },
    onError: (err) => {
      setActionMessage(err instanceof Error ? err.message : 'Failed to start connector OAuth.');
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

  const openRulesModal = (connector: SourceConnector) => {
    setRulesModalSource(connector);
    setSelectedChannels(connector.channels_or_labels ?? []);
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
            Manage read-only knowledge streams feeding your organizational memory graph.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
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
            onClick={() => sources?.[0] && openRulesModal(sources[0])}
          >
            <SlidersHorizontal className="h-4 w-4" aria-hidden="true" />
            <span>Channel &amp; label rules</span>
          </Button>
        </div>
      </div>

      {/* Read-only trust banner */}
      <Card className="flex flex-wrap items-center justify-between gap-3 border-deep-teal/25 bg-deep-teal/5 p-4 dark:border-[#419DA8]/30 dark:bg-[#419DA8]/10">
        <div className="flex items-center gap-2.5 text-sm text-foreground">
          <ShieldCheck className="h-5 w-5 text-deep-teal dark:text-[#419DA8]" aria-hidden="true" />
          <span>
            <strong>Passive collection — read-only access.</strong> OrgMind never posts, edits, or
            messages on your behalf.
          </span>
        </div>
        <span className="font-mono text-xs text-muted-foreground">
          {sources ? `${sources.filter((s) => s.status === 'connected').length} of ${sources.length} active` : 'OAuth 2.0'}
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
          <ApiErrorState title="Could not load connectors from GET /sources" error={error} onRetry={refetch} />
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-4">
            {SUPPORTED_CONNECTORS.map((c) => (
              <Card key={c.type} className="p-5 flex flex-col justify-between gap-4">
                <div className="space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="inline-flex items-center gap-2 font-semibold">{renderIcon(c.type)} {c.title}</span>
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
                          {src.scope_summary || 'Read-only connector'}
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
                        onClick={() => openRulesModal(src)}
                      >
                        Select channels / labels
                      </Button>
                      <Button
                        size="sm"
                        disabled={!canManageSources || syncMutation.isPending}
                        onClick={() => syncMutation.mutate(src.id)}
                      >
                        <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>Sync now</span>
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

      {/* Channel / Label Picker Modal */}
      <Dialog open={Boolean(rulesModalSource)} onOpenChange={(o) => !o && setRulesModalSource(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Configure included sources — {rulesModalSource?.name}</DialogTitle>
            <DialogDescription>
              Private channels and excluded labels are skipped by default (`spec.md` §11).
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-2.5 max-h-64 overflow-y-auto">
            {(rulesModalSource?.channels_or_labels ?? []).length === 0 ? (
              <p className="text-xs text-muted-foreground">
                No channels or labels reported by backend for this source yet.
              </p>
            ) : (
              (rulesModalSource?.channels_or_labels ?? []).map((item) => (
                <label
                  key={item}
                  className="flex items-center justify-between rounded-md border border-border p-2.5 text-sm cursor-pointer dark:border-slate-700"
                >
                  <span className="font-mono text-xs">{item}</span>
                  <Checkbox
                    checked={selectedChannels.includes(item)}
                    onCheckedChange={() => toggleChannel(item)}
                  />
                </label>
              ))
            )}
          </div>
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setRulesModalSource(null)}>
              Close
            </Button>
            <Button
              onClick={() => {
                if (rulesModalSource) {
                  syncMutation.mutate(rulesModalSource.id);
                }
                setRulesModalSource(null);
              }}
            >
              Save &amp; Sync
            </Button>
          </div>
        </DialogContent>
      </Dialog>

      {/* Transcript Upload Dialog (FR14) */}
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

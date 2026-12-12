import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Lock, Save, Shield } from 'lucide-react';
import { orgMindApi } from '@/api/client';
import { ApiErrorState } from '@/components/shared/EmptyState';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { Skeleton } from '@/components/ui/skeleton';
import { Switch } from '@/components/ui/switch';
import { useUiStore } from '@/store/uiStore';

const WHO_CAN_SEE_WHAT = [
  {
    source: 'Slack public channels',
    whoSees: 'All active workspace members (Admin & Employee)',
    controlledBy: 'Org connector scope (`visibility: "org"`)',
  },
  {
    source: 'Slack private channels & DMs',
    whoSees: 'Explicit channel members resolved via Identity Mapping only',
    controlledBy: 'Channel member list (`person_ids`) + Exclude private toggle',
  },
  {
    source: 'Gmail threads',
    whoSees: 'Sender + To / CC participants only (Admin is NOT a super-reader)',
    controlledBy: 'Thread headers (`person_ids`) + selected Gmail labels',
  },
  {
    source: 'Google Drive (domain / team shared)',
    whoSees: 'Domain-wide or matching Google Group members',
    controlledBy: 'Drive ACL (`visibility: "org"` or `group_ids`)',
  },
  {
    source: 'Google Drive (restricted file)',
    whoSees: 'Explicit shared individuals only',
    controlledBy: 'Drive file sharing (`person_ids`)',
  },
  {
    source: 'Google Meet transcripts',
    whoSees: 'Meeting organizer & calendar attendees only',
    controlledBy: 'Calendar attendee emails (`person_ids`)',
  },
];

export function PrivacyRetentionPage() {
  const queryClient = useQueryClient();
  const { governance, updateGovernance } = useUiStore();
  const [savedNotice, setSavedNotice] = useState<string | null>(null);
  const [errorNotice, setErrorNotice] = useState<string | null>(null);

  const workspaceQuery = useQuery({
    queryKey: ['workspace'],
    queryFn: orgMindApi.getWorkspace,
    retry: false,
  });

  useEffect(() => {
    const ws = workspaceQuery.data;
    if (!ws) return;
    updateGovernance({
      workspaceName: ws.name,
      domain: ws.domain ?? '',
      primaryFocus: ws.primary_focus ?? 'Product & Engineering decisions',
      dataResidency: ws.data_residency === 'us-east' ? 'us-east' : 'eu-central',
      excludeDirectMessages: ws.exclude_direct_messages,
      autoRedactPii: ws.auto_redact_pii,
      mirrorSourcePermissions: ws.mirror_source_permissions,
      retentionDays: String(ws.retention_days),
    });
  }, [workspaceQuery.data, updateGovernance]);

  const saveMutation = useMutation({
    mutationFn: () =>
      orgMindApi.updateWorkspace({
        data_residency: governance.dataResidency,
        retention_days: Number(governance.retentionDays) || 365,
        exclude_direct_messages: governance.excludeDirectMessages,
        auto_redact_pii: governance.autoRedactPii,
        mirror_source_permissions: governance.mirrorSourcePermissions,
      }),
    onSuccess: () => {
      setErrorNotice(null);
      setSavedNotice('Privacy & retention policy updated via PATCH /workspaces/me.');
      void queryClient.invalidateQueries({ queryKey: ['workspace'] });
    },
    onError: (err) => {
      setErrorNotice(err instanceof Error ? err.message : 'Unable to save privacy policy.');
    },
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-[28px] font-semibold tracking-tight text-foreground">
            Privacy &amp; retention
          </h1>
          <p className="text-sm text-muted-foreground">
            Configure PII redaction, retention windows, ACL enforcement, and workspace data residency.
          </p>
        </div>

        <Button onClick={() => saveMutation.mutate()} disabled={saveMutation.isPending}>
          <Save className="h-4 w-4" aria-hidden="true" />
          <span>{saveMutation.isPending ? 'Saving...' : 'Save policy'}</span>
        </Button>
      </div>

      {savedNotice && (
        <div
          role="status"
          className="rounded-card border border-verified/30 bg-verified-tint/50 px-4 py-2.5 text-xs text-on-verified-tint dark:bg-verified/15 dark:text-green-300"
        >
          {savedNotice}
        </div>
      )}

      {errorNotice && (
        <div
          role="alert"
          className="rounded-card border border-conflict/30 bg-conflict-tint px-4 py-2.5 text-xs text-on-conflict-tint dark:bg-conflict/20 dark:text-red-300"
        >
          {errorNotice}
        </div>
      )}

      {workspaceQuery.isError && (
        <ApiErrorState
          title="Could not load workspace privacy settings"
          error={workspaceQuery.error}
          onRetry={workspaceQuery.refetch}
        />
      )}

      {workspaceQuery.isLoading ? (
        <Skeleton className="h-56 w-full" />
      ) : (
        <Card className="p-6 space-y-5">
          <div className="flex items-center justify-between gap-2 border-b border-border pb-3 dark:border-slate-700">
            <h2 className="text-lg font-semibold text-foreground flex items-center gap-2">
              <Shield className="h-5 w-5 text-deep-teal" aria-hidden="true" />
              <span>Ingestion &amp; PII controls</span>
            </h2>
            <Badge variant="verified">Zero-training guarantee</Badge>
          </div>

          <div className="flex items-center justify-between gap-4 border-b border-border pb-4 dark:border-slate-700">
            <div>
              <p className="text-sm font-medium text-foreground">Automatic PII redaction</p>
              <p className="text-xs text-muted-foreground">
                Email addresses, phone numbers, and secret tokens are scrubbed before indexing or LLM
                calls.
              </p>
            </div>
            <Switch
              checked={governance.autoRedactPii}
              onCheckedChange={(v) => updateGovernance({ autoRedactPii: v })}
              aria-label="Automatic PII redaction"
            />
          </div>

          <div className="flex items-center justify-between gap-4 border-b border-border pb-4 dark:border-slate-700">
            <div>
              <p className="text-sm font-medium text-foreground">Exclude direct messages</p>
              <p className="text-xs text-muted-foreground">
                Skip 1:1 DMs and personal folders across Slack and Gmail connectors.
              </p>
            </div>
            <Switch
              checked={governance.excludeDirectMessages}
              onCheckedChange={(v) => updateGovernance({ excludeDirectMessages: v })}
              aria-label="Exclude direct messages"
            />
          </div>

          <div className="flex items-center justify-between gap-4 border-b border-border pb-4 dark:border-slate-700">
            <div>
              <p className="text-sm font-medium text-foreground">Enforce source ACL mirroring</p>
              <p className="text-xs text-muted-foreground">
                Filter ChromaDB, Neo4j, and SQL retrieval inside queries using resolved `access_scope`.
              </p>
            </div>
            <Switch
              checked={governance.mirrorSourcePermissions}
              onCheckedChange={(v) => updateGovernance({ mirrorSourcePermissions: v })}
              aria-label="Enforce source ACL mirroring"
            />
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div className="space-y-1.5">
              <label htmlFor="privacy-residency" className="text-xs font-medium text-foreground">
                Data residency region
              </label>
              <Select
                value={governance.dataResidency}
                onValueChange={(v) =>
                  updateGovernance({ dataResidency: v as 'eu-central' | 'us-east' })
                }
              >
                <SelectTrigger id="privacy-residency" aria-label="Data residency">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="eu-central">EU Central (Frankfurt)</SelectItem>
                  <SelectItem value="us-east">US East (N. Virginia)</SelectItem>
                </SelectContent>
              </Select>
            </div>

            <div className="space-y-1.5">
              <label htmlFor="privacy-retention" className="text-xs font-medium text-foreground">
                Retention period (days)
              </label>
              <Select
                value={governance.retentionDays}
                onValueChange={(v) => updateGovernance({ retentionDays: v })}
              >
                <SelectTrigger id="privacy-retention" aria-label="Retention period">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="90">90 days</SelectItem>
                  <SelectItem value="180">180 days</SelectItem>
                  <SelectItem value="365">365 days</SelectItem>
                  <SelectItem value="730">730 days</SelectItem>
                </SelectContent>
              </Select>
            </div>
          </div>
        </Card>
      )}

      {/* Who can see what matrix (spec §6.2 & design.md) */}
      <Card className="p-6 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-lg font-semibold text-foreground flex items-center gap-2">
              <Lock className="h-4 w-4 text-deep-teal" aria-hidden="true" />
              <span>Who can see what</span>
            </h2>
            <p className="text-xs text-muted-foreground">
              Admins configure connectors and policies, but follow the exact same source-level ACLs
              when querying OrgMind.
            </p>
          </div>
          <Badge variant="outline" className="font-mono">
            Admin ≠ super-reader
          </Badge>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-border text-xs text-muted-foreground dark:border-slate-700">
              <tr>
                <th className="py-2.5 pr-4 font-medium">Source type</th>
                <th className="py-2.5 pr-4 font-medium">Who can see it</th>
                <th className="py-2.5 font-medium">Enforced by</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border dark:divide-slate-700">
              {WHO_CAN_SEE_WHAT.map((row) => (
                <tr key={row.source}>
                  <td className="py-3 pr-4 font-medium text-foreground">{row.source}</td>
                  <td className="py-3 pr-4 text-xs text-foreground">{row.whoSees}</td>
                  <td className="py-3 font-mono text-xs text-muted-foreground">
                    {row.controlledBy}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}

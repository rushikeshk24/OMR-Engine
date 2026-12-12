import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowLeft, ArrowRight, CheckCircle2, FileText, Hash, Mail, Network, Sparkles, Video } from 'lucide-react';
import { ApiError, orgMindApi } from '@/api/client';
import { SetupChecklist } from '@/components/shared/SetupChecklist';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Checkbox } from '@/components/ui/checkbox';
import { Input } from '@/components/ui/input';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { useAuthStore } from '@/store/authStore';
import { useUiStore } from '@/store/uiStore';
import { cn } from '@/lib/utils';
import type { SourceType } from '@/types/orgmind';

const STEPS = [
  { id: 1, label: 'Name workspace' },
  { id: 2, label: 'Connect sources' },
  { id: 3, label: 'Set privacy rules' },
];

const WIZARD_CONNECTORS: Array<{
  type: SourceType;
  title: string;
  description: string;
  Icon: typeof Hash;
}> = [
  {
    type: 'slack',
    title: 'Slack',
    description: 'Index public channels & decision threads with read-only scopes.',
    Icon: Hash,
  },
  {
    type: 'gmail',
    title: 'Gmail',
    description: 'Index shared team aliases & vendor threads (never personal drafts).',
    Icon: Mail,
  },
  {
    type: 'drive',
    title: 'Google Drive / Docs',
    description: 'Index engineering RFCs, specs, and architecture decision records.',
    Icon: FileText,
  },
  {
    type: 'meetings',
    title: 'Meetings (Transcripts)',
    description: 'Upload .txt or .vtt transcripts to extract rationale and owners.',
    Icon: Video,
  },
];

export function OnboardingPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const updateUserWorkspace = useAuthStore((s) => s.updateUserWorkspace);
  const canManageSources = useAuthStore((s) => s.hasCapability('manage_sources'));
  const canConfigurePrivacy = useAuthStore((s) => s.hasCapability('configure_privacy'));
  const { governance, updateGovernance, setOnboardingCompleted } = useUiStore();
  const [step, setStep] = useState(1);
  const [connectError, setConnectError] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);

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

  const { data: sources } = useQuery({
    queryKey: ['sources'],
    queryFn: orgMindApi.getSources,
    retry: false,
  });

  const connectMutation = useMutation({
    mutationFn: (type: SourceType) => orgMindApi.connectSource(type),
    onSuccess: (res) => {
      setConnectError(null);
      if (res.authorization_url) {
        window.open(res.authorization_url, '_blank', 'noopener,noreferrer');
      }
      void queryClient.invalidateQueries({ queryKey: ['sources'] });
    },
    onError: (err) => {
      setConnectError(err instanceof Error ? err.message : 'Unable to start source connection.');
    },
  });

  const saveWorkspaceMutation = useMutation({
    mutationFn: () =>
      orgMindApi.updateWorkspace({
        name: governance.workspaceName.trim() || undefined,
        domain: governance.domain.trim() || undefined,
        primary_focus: governance.primaryFocus,
        data_residency: governance.dataResidency,
        retention_days: Number(governance.retentionDays) || 365,
        exclude_direct_messages: governance.excludeDirectMessages,
        auto_redact_pii: governance.autoRedactPii,
        mirror_source_permissions: governance.mirrorSourcePermissions,
      }),
    onSuccess: (ws) => {
      setSaveError(null);
      updateUserWorkspace(ws.name);
      void queryClient.invalidateQueries({ queryKey: ['workspace'] });
      setOnboardingCompleted(true);
      navigate('/dashboard');
    },
    onError: (err) => {
      if (err instanceof ApiError && err.status === 403) {
        // Non-admin users can finish local onboarding view without admin PATCH permission
        setOnboardingCompleted(true);
        navigate('/dashboard');
        return;
      }
      setSaveError(err instanceof Error ? err.message : 'Unable to save workspace preferences.');
    },
  });

  const handleFinish = () => {
    if (canConfigurePrivacy) {
      saveWorkspaceMutation.mutate();
      return;
    }
    updateUserWorkspace(governance.workspaceName);
    setOnboardingCompleted(true);
    navigate('/dashboard');
  };

  return (
    <div className="min-h-screen bg-org-bg px-4 py-8 dark:bg-org-dark-bg sm:px-6">
      <div className="mx-auto max-w-3xl space-y-6">
        {/* Header */}
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <span className="flex h-9 w-9 items-center justify-center rounded-md bg-deep-teal text-white">
              <Network className="h-5 w-5" aria-hidden="true" />
            </span>
            <span className="text-lg font-semibold text-foreground">OrgMind Workspace Setup</span>
          </div>
          <Button variant="ghost" size="sm" onClick={() => navigate('/dashboard')}>
            Skip to Dashboard
          </Button>
        </div>

        {/* First-run Admin Setup Checklist */}
        <SetupChecklist
          hasConnectedSource={Boolean(sources?.some((s) => s.status === 'connected'))}
          hasConfiguredScope={Boolean(
            sources?.some((s) => (s.channels_or_labels?.length ?? 0) > 0),
          )}
          hasInvitedMembers={false}
          hasConfiguredPrivacy={Boolean(governance.autoRedactPii)}
        />

        {/* Stepper */}
        <nav aria-label="Setup steps" className="grid grid-cols-3 gap-3">
          {STEPS.map((s) => {
            const active = s.id === step;
            const done = s.id < step;
            return (
              <button
                key={s.id}
                type="button"
                onClick={() => setStep(s.id)}
                className={cn(
                  'flex items-center gap-2 rounded-card border p-3 text-left text-xs font-medium transition-colors',
                  active
                    ? 'border-deep-teal bg-deep-teal/10 text-deep-teal dark:text-[#419DA8]'
                    : done
                      ? 'border-verified/40 bg-verified-tint/50 text-on-verified-tint dark:text-emerald-300'
                      : 'border-border bg-card text-muted-foreground',
                )}
              >
                <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-card font-mono text-xs font-semibold shadow-sm">
                  {done ? '✓' : s.id}
                </span>
                <span className="truncate">{s.label}</span>
              </button>
            );
          })}
        </nav>

        {/* Step 1: Name workspace */}
        {step === 1 && (
          <Card className="p-6 space-y-5">
            <div className="space-y-1">
              <h1 className="text-2xl font-semibold text-foreground">Name your workspace</h1>
              <p className="text-sm text-muted-foreground">
                This creates your organization&apos;s private memory graph and citation namespace.
              </p>
            </div>

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div className="space-y-1.5">
                <label htmlFor="ws-name" className="text-xs font-medium text-foreground">
                  Workspace name
                </label>
                <Input
                  id="ws-name"
                  value={governance.workspaceName}
                  onChange={(e) => updateGovernance({ workspaceName: e.target.value })}
                  placeholder="e.g. Acme Corp"
                />
              </div>

              <div className="space-y-1.5">
                <label htmlFor="ws-domain" className="text-xs font-medium text-foreground">
                  Company domain
                </label>
                <Input
                  id="ws-domain"
                  value={governance.domain}
                  onChange={(e) => updateGovernance({ domain: e.target.value })}
                  placeholder="company.com"
                />
              </div>
            </div>

            <div className="space-y-1.5">
              <label className="text-xs font-medium text-foreground">Primary focus</label>
              <Select
                value={governance.primaryFocus}
                onValueChange={(v) => updateGovernance({ primaryFocus: v })}
              >
                <SelectTrigger>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="Product & Engineering decisions">
                    Product &amp; Engineering decisions
                  </SelectItem>
                  <SelectItem value="Company-wide organizational memory">
                    Company-wide organizational memory
                  </SelectItem>
                  <SelectItem value="Operations & Vendor governance">
                    Operations &amp; Vendor governance
                  </SelectItem>
                </SelectContent>
              </Select>
            </div>

            <div className="flex items-center justify-between pt-2">
              <span className="font-mono text-xs text-muted-foreground">Step 1 of 3</span>
              <Button onClick={() => setStep(2)}>
                <span>Continue to sources</span>
                <ArrowRight className="h-4 w-4" />
              </Button>
            </div>
          </Card>
        )}

        {/* Step 2: Connect sources */}
        {step === 2 && (
          <Card className="p-6 space-y-5">
            <div className="space-y-1">
              <h2 className="text-xl font-semibold text-foreground">Connect knowledge sources</h2>
              <p className="text-sm text-muted-foreground">
                OrgMind passively indexes public channels, threads, docs, and meeting transcripts
                with read-only permissions.
              </p>
            </div>

            {connectError && (
              <p className="rounded-md border border-needs-review/30 bg-needs-review-tint px-3 py-2 text-xs text-on-needs-review-tint">
                {connectError}
              </p>
            )}

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              {WIZARD_CONNECTORS.map(({ type, title, description, Icon }) => {
                const live = sources?.find((s) => s.type === type);
                const connected = live?.status === 'connected';
                return (
                  <div
                    key={type}
                    className="flex flex-col justify-between gap-3 rounded-card border border-border p-4 dark:border-slate-700"
                  >
                    <div className="space-y-1.5">
                      <div className="flex items-center justify-between">
                        <span className="inline-flex items-center gap-2 font-semibold text-sm">
                          <Icon className="h-4 w-4 text-deep-teal" aria-hidden="true" />
                          {title}
                        </span>
                        {connected && (
                          <Badge variant="verified">
                            <CheckCircle2 className="h-3 w-3" />
                            Connected
                          </Badge>
                        )}
                      </div>
                      <p className="text-xs text-muted-foreground">{description}</p>
                    </div>
                    <Button
                      size="sm"
                      variant={connected ? 'outline' : 'default'}
                      disabled={!canManageSources || connectMutation.isPending}
                      onClick={() => connectMutation.mutate(type)}
                    >
                      {connected ? 'Reconnect' : 'Connect'}
                    </Button>
                  </div>
                );
              })}
            </div>

            <div className="flex items-center justify-between pt-2">
              <Button variant="outline" onClick={() => setStep(1)}>
                <ArrowLeft className="h-4 w-4" />
                <span>Back</span>
              </Button>
              <Button onClick={() => setStep(3)}>
                <span>Continue to privacy</span>
                <ArrowRight className="h-4 w-4" />
              </Button>
            </div>
          </Card>
        )}

        {/* Step 3: Set privacy & retention rules */}
        {step === 3 && (
          <Card className="p-6 space-y-5">
            <div className="space-y-1">
              <h2 className="text-xl font-semibold text-foreground">
                Set privacy &amp; retention rules
              </h2>
              <p className="text-sm text-muted-foreground">
                Control what OrgMind excludes from indexing before the first sync begins.
              </p>
            </div>

            <div className="space-y-3">
              <label className="flex items-start gap-3 rounded-card border border-border p-3.5 cursor-pointer dark:border-slate-700">
                <Checkbox
                  checked={governance.excludeDirectMessages}
                  onCheckedChange={(v) => updateGovernance({ excludeDirectMessages: Boolean(v) })}
                />
                <div>
                  <p className="text-sm font-medium text-foreground">
                    Exclude direct messages &amp; 1:1 emails
                  </p>
                  <p className="text-xs text-muted-foreground">
                    Only index public channels, shared aliases, and team folders.
                  </p>
                </div>
              </label>

              <label className="flex items-start gap-3 rounded-card border border-border p-3.5 cursor-pointer dark:border-slate-700">
                <Checkbox
                  checked={governance.autoRedactPii}
                  onCheckedChange={(v) => updateGovernance({ autoRedactPii: Boolean(v) })}
                />
                <div>
                  <p className="text-sm font-medium text-foreground">
                    Automatic PII &amp; secret redaction
                  </p>
                  <p className="text-xs text-muted-foreground">
                    Scrub API keys, salaries, and personal identifiers before LLM extraction.
                  </p>
                </div>
              </label>

              <label className="flex items-start gap-3 rounded-card border border-border p-3.5 cursor-pointer dark:border-slate-700">
                <Checkbox
                  checked={governance.mirrorSourcePermissions}
                  onCheckedChange={(v) => updateGovernance({ mirrorSourcePermissions: Boolean(v) })}
                />
                <div>
                  <p className="text-sm font-medium text-foreground">
                    Source-level permission mirroring
                  </p>
                  <p className="text-xs text-muted-foreground">
                    Users only receive citations from channels and docs they can access in source
                    tools.
                  </p>
                </div>
              </label>
            </div>

            {saveError && (
              <p role="alert" className="rounded-md border border-conflict/30 bg-conflict-tint px-3 py-2 text-xs text-on-conflict-tint">
                {saveError}
              </p>
            )}

            <div className="flex items-center justify-between pt-2">
              <Button variant="outline" onClick={() => setStep(2)}>
                <ArrowLeft className="h-4 w-4" />
                <span>Back</span>
              </Button>
              <Button onClick={handleFinish} disabled={saveWorkspaceMutation.isPending}>
                <Sparkles className="h-4 w-4" />
                <span>{saveWorkspaceMutation.isPending ? 'Saving...' : 'Launch OrgMind workspace'}</span>
              </Button>
            </div>
          </Card>
        )}
      </div>
    </div>
  );
}

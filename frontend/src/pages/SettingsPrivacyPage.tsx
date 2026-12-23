import { useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CheckCircle2, KeyRound, Minus, Shield, UserPlus } from 'lucide-react';
import { orgMindApi } from '@/api/client';
import { AIModelsSettingsPanel } from '@/components/ai/AIModelsSettingsPanel';
import { ApiErrorState } from '@/components/shared/EmptyState';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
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
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { useAuthStore } from '@/store/authStore';
import { useUiStore } from '@/store/uiStore';
import type { UserRole } from '@/types/orgmind';

const RBAC_MATRIX = [
  { capability: 'Ask OrgMind & inspect source citations', admin: true, editor: true, viewer: true },
  { capability: 'Verify, edit, or flag extracted decisions', admin: true, editor: true, viewer: false },
  { capability: 'Connect or disconnect knowledge sources', admin: true, editor: false, viewer: false },
  { capability: 'Configure PII redaction & retention rules', admin: true, editor: false, viewer: false },
  { capability: 'Manage members, audit log & API keys', admin: true, editor: false, viewer: false },
];

export function SettingsPrivacyPage({ initialTab }: { initialTab?: string } = {}) {
  const [searchParams] = useSearchParams();
  const queryClient = useQueryClient();
  const user = useAuthStore((s) => s.user);
  const updateUserWorkspace = useAuthStore((s) => s.updateUserWorkspace);
  const canConfigurePrivacy = useAuthStore((s) => s.hasCapability('configure_privacy'));
  const canManageMembers = useAuthStore((s) => s.hasCapability('manage_members_and_keys'));
  const { governance, updateGovernance } = useUiStore();
  const [savedNotice, setSavedNotice] = useState<string | null>(null);
  const [errorNotice, setErrorNotice] = useState<string | null>(null);
  const tabFromUrl = searchParams.get('tab');
  const [activeTab, setActiveTab] = useState(tabFromUrl || initialTab || 'workspace');

  useEffect(() => {
    if (tabFromUrl) {
      setActiveTab(tabFromUrl);
    } else if (initialTab) {
      setActiveTab(initialTab);
    }
  }, [tabFromUrl, initialTab]);

  const [newName, setNewName] = useState('');
  const [newEmail, setNewEmail] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [newRole, setNewRole] = useState<UserRole>('Viewer');

  const workspaceQuery = useQuery({
    queryKey: ['workspace'],
    queryFn: orgMindApi.getWorkspace,
    retry: false,
  });

  const membersQuery = useQuery({
    queryKey: ['workspace-members'],
    queryFn: orgMindApi.listMembers,
    retry: false,
  });

  const rolesQuery = useQuery({
    queryKey: ['roles'],
    queryFn: orgMindApi.listRoles,
    retry: false,
  });

  const runsQuery = useQuery({
    queryKey: ['pipeline-runs'],
    queryFn: () => orgMindApi.listPipelineRuns(10),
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

  const updateWorkspaceMutation = useMutation({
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
      setErrorNotice(null);
      setSavedNotice('Workspace & privacy settings persisted via PATCH /workspaces/me.');
      updateUserWorkspace(ws.name);
      void queryClient.invalidateQueries({ queryKey: ['workspace'] });
    },
    onError: (err) => {
      setSavedNotice(null);
      setErrorNotice(err instanceof Error ? err.message : 'Unable to save workspace settings.');
    },
  });

  const addMemberMutation = useMutation({
    mutationFn: () =>
      orgMindApi.addMember({
        name: newName.trim(),
        email: newEmail.trim(),
        password: newPassword,
        role_name: newRole,
      }),
    onSuccess: (member) => {
      setErrorNotice(null);
      setSavedNotice(`Added ${member.name} (${member.role}) to workspace.`);
      setNewName('');
      setNewEmail('');
      setNewPassword('');
      void queryClient.invalidateQueries({ queryKey: ['workspace-members'] });
    },
    onError: (err) => {
      setSavedNotice(null);
      setErrorNotice(err instanceof Error ? err.message : 'Unable to create member.');
    },
  });

  const updateRoleMutation = useMutation({
    mutationFn: ({ userId, role }: { userId: string; role: UserRole }) =>
      orgMindApi.updateMemberRole(userId, role),
    onSuccess: (member) => {
      setErrorNotice(null);
      setSavedNotice(`Updated ${member.name}'s role to ${member.role}.`);
      void queryClient.invalidateQueries({ queryKey: ['workspace-members'] });
    },
    onError: (err) => {
      setSavedNotice(null);
      setErrorNotice(err instanceof Error ? err.message : 'Unable to update member role.');
    },
  });

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-[28px] font-semibold tracking-tight text-foreground">
          Settings &amp; Privacy
        </h1>
        <p className="text-sm text-muted-foreground">
          Manage workspace governance, role-based access, PII redaction rules, and execution audit
          visibility.
        </p>
      </div>

      {savedNotice && (
        <div
          role="status"
          className="rounded-md border border-verified/30 bg-verified-tint px-4 py-2 text-xs text-on-verified-tint"
        >
          {savedNotice}
        </div>
      )}

      {errorNotice && (
        <div
          role="alert"
          className="rounded-md border border-conflict/30 bg-conflict-tint px-4 py-2 text-xs text-on-conflict-tint"
        >
          {errorNotice}
        </div>
      )}

      {workspaceQuery.isError && (
        <ApiErrorState
          title="Could not load workspace from GET /workspaces/me"
          error={workspaceQuery.error}
          onRetry={workspaceQuery.refetch}
        />
      )}

      {/* Tabs: Workspace | Members | Privacy | Audit | AI Models | API keys */}
      <Tabs value={activeTab} onValueChange={setActiveTab} className="w-full">
        <TabsList className="w-full justify-start flex-wrap">
          <TabsTrigger value="workspace">Workspace</TabsTrigger>
          <TabsTrigger value="members">Members &amp; roles</TabsTrigger>
          <TabsTrigger value="privacy">Privacy</TabsTrigger>
          <TabsTrigger value="audit">Audit log</TabsTrigger>
          <TabsTrigger value="ai-models" data-testid="tab-ai-models">
            AI Models
          </TabsTrigger>
          <TabsTrigger value="api">API keys</TabsTrigger>
        </TabsList>

        <TabsContent value="workspace" className="space-y-4">
          <Card className="p-6 space-y-4">
            <h2 className="text-lg font-semibold text-foreground">Workspace profile</h2>
            {workspaceQuery.isLoading ? (
              <Skeleton className="h-24 w-full" />
            ) : (
              <>
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                  <div className="space-y-1.5">
                    <label htmlFor="settings-ws-name" className="text-xs font-medium">
                      Workspace name
                    </label>
                    <Input
                      id="settings-ws-name"
                      disabled={!canConfigurePrivacy}
                      value={governance.workspaceName}
                      onChange={(e) => updateGovernance({ workspaceName: e.target.value })}
                    />
                  </div>
                  <div className="space-y-1.5">
                    <label htmlFor="settings-ws-domain" className="text-xs font-medium">
                      Company domain
                    </label>
                    <Input
                      id="settings-ws-domain"
                      disabled={!canConfigurePrivacy}
                      value={governance.domain}
                      onChange={(e) => updateGovernance({ domain: e.target.value })}
                    />
                  </div>
                  <div className="space-y-1.5">
                    <label className="text-xs font-medium">Data residency region</label>
                    <Select
                      disabled={!canConfigurePrivacy}
                      value={governance.dataResidency}
                      onValueChange={(v: 'eu-central' | 'us-east') =>
                        updateGovernance({ dataResidency: v })
                      }
                    >
                      <SelectTrigger>
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="eu-central">EU-Central (Frankfurt)</SelectItem>
                        <SelectItem value="us-east">US-East (Virginia)</SelectItem>
                      </SelectContent>
                    </Select>
                  </div>
                  <div className="space-y-1.5">
                    <label className="text-xs font-medium">Workspace ID</label>
                    <Input
                      readOnly
                      value={workspaceQuery.data?.id ?? user?.workspace_id ?? ''}
                      className="font-mono text-xs text-muted-foreground"
                    />
                  </div>
                </div>
                <div className="flex justify-end">
                  <Button
                    disabled={!canConfigurePrivacy || updateWorkspaceMutation.isPending}
                    onClick={() => updateWorkspaceMutation.mutate()}
                  >
                    {updateWorkspaceMutation.isPending ? 'Saving...' : 'Save workspace'}
                  </Button>
                </div>
              </>
            )}
          </Card>
        </TabsContent>

        <TabsContent value="members" className="space-y-4">
          <Card className="p-6 space-y-5">
            <div className="flex items-center justify-between">
              <h2 className="text-lg font-semibold text-foreground">Workspace members &amp; RBAC</h2>
              <Badge variant="secondary" className="font-mono">
                Role: {user?.role ?? 'Viewer'}
              </Badge>
            </div>

            {/* Real Member List (GET /workspaces/members) */}
            <div className="space-y-2">
              {membersQuery.isLoading ? (
                <Skeleton className="h-20 w-full" />
              ) : (membersQuery.data ?? []).length === 0 && user ? (
                <div className="flex items-center justify-between rounded-md border border-border p-3 text-sm dark:border-slate-700">
                  <div>
                    <p className="font-semibold text-foreground">{user.name}</p>
                    <p className="text-xs text-muted-foreground">{user.email}</p>
                  </div>
                  <Badge variant="outline">{user.role}</Badge>
                </div>
              ) : (
                (membersQuery.data ?? []).map((m) => (
                  <div
                    key={m.id}
                    className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-border p-3 text-sm dark:border-slate-700"
                  >
                    <div>
                      <p className="font-semibold text-foreground">{m.name}</p>
                      <p className="text-xs text-muted-foreground">{m.email}</p>
                    </div>
                    {canManageMembers && m.id !== user?.id ? (
                      <Select
                        value={m.role}
                        onValueChange={(val: UserRole) =>
                          updateRoleMutation.mutate({ userId: m.id, role: val })
                        }
                      >
                        <SelectTrigger className="w-32" aria-label={`Role for ${m.email}`}>
                          <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectItem value="Admin">Admin</SelectItem>
                          <SelectItem value="Editor">Editor</SelectItem>
                          <SelectItem value="Viewer">Viewer</SelectItem>
                        </SelectContent>
                      </Select>
                    ) : (
                      <Badge variant="outline">{m.role}</Badge>
                    )}
                  </div>
                ))
              )}
            </div>

            {/* Admin-only Add Member form (POST /workspaces/members) */}
            {canManageMembers && (
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  if (newName.trim() && newEmail.trim() && newPassword.length >= 8) {
                    addMemberMutation.mutate();
                  }
                }}
                className="space-y-3 border-t border-border pt-4 dark:border-slate-700"
              >
                <h3 className="flex items-center gap-2 text-sm font-semibold text-foreground">
                  <UserPlus className="h-4 w-4 text-deep-teal" aria-hidden="true" />
                  <span>Add workspace member</span>
                </h3>
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-4">
                  <Input
                    value={newName}
                    onChange={(e) => setNewName(e.target.value)}
                    placeholder="Full name"
                    aria-label="New member name"
                  />
                  <Input
                    type="email"
                    value={newEmail}
                    onChange={(e) => setNewEmail(e.target.value)}
                    placeholder="Email"
                    aria-label="New member email"
                  />
                  <Input
                    type="password"
                    value={newPassword}
                    onChange={(e) => setNewPassword(e.target.value)}
                    placeholder="Password (8+ chars)"
                    aria-label="New member password"
                  />
                  <div className="flex gap-2">
                    <Select value={newRole} onValueChange={(v: UserRole) => setNewRole(v)}>
                      <SelectTrigger aria-label="New member role">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="Admin">Admin</SelectItem>
                        <SelectItem value="Editor">Editor</SelectItem>
                        <SelectItem value="Viewer">Viewer</SelectItem>
                      </SelectContent>
                    </Select>
                    <Button
                      type="submit"
                      disabled={
                        !newName.trim() ||
                        !newEmail.trim() ||
                        newPassword.length < 8 ||
                        addMemberMutation.isPending
                      }
                    >
                      Add
                    </Button>
                  </div>
                </div>
              </form>
            )}

            <div className="space-y-2 pt-2 border-t border-border dark:border-slate-700">
              <div className="flex items-center justify-between">
                <h3 className="text-sm font-semibold text-foreground">Role-based access matrix</h3>
                {rolesQuery.data && (
                  <span className="font-mono text-xs text-muted-foreground">
                    {rolesQuery.data.length} roles registered
                  </span>
                )}
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-border text-muted-foreground dark:border-slate-700">
                    <tr>
                      <th className="py-2 pr-4 font-medium">Capability</th>
                      <th className="py-2 px-3 font-medium text-center">Admin</th>
                      <th className="py-2 px-3 font-medium text-center">Editor</th>
                      <th className="py-2 px-3 font-medium text-center">Viewer</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border dark:divide-slate-700">
                    {RBAC_MATRIX.map((row) => (
                      <tr key={row.capability}>
                        <td className="py-2.5 pr-4 text-foreground">{row.capability}</td>
                        {[row.admin, row.editor, row.viewer].map((ok, i) => (
                          <td key={i} className="py-2.5 px-3 text-center">
                            {ok ? (
                              <CheckCircle2
                                className="mx-auto h-4 w-4 text-verified"
                                aria-label="Allowed"
                              />
                            ) : (
                              <Minus
                                className="mx-auto h-4 w-4 text-muted-foreground"
                                aria-label="Not allowed"
                              />
                            )}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </Card>
        </TabsContent>

        <TabsContent value="privacy" className="space-y-4">
          <Card className="p-6 space-y-4">
            <div className="flex items-center gap-2">
              <Shield className="h-5 w-5 text-deep-teal" aria-hidden="true" />
              <h2 className="text-lg font-semibold text-foreground">Privacy &amp; PII redaction</h2>
            </div>

            <div className="space-y-4">
              <div className="flex items-center justify-between gap-4">
                <div>
                  <p className="text-sm font-medium text-foreground">
                    Automatic PII &amp; secret redaction
                  </p>
                  <p className="text-xs text-muted-foreground">
                    Cleaner/PII agent scrubs personal emails, phones, and secrets before LLM calls.
                  </p>
                </div>
                <Switch
                  disabled={!canConfigurePrivacy}
                  checked={governance.autoRedactPii}
                  onCheckedChange={(v) => updateGovernance({ autoRedactPii: v })}
                />
              </div>

              <div className="flex items-center justify-between gap-4">
                <div>
                  <p className="text-sm font-medium text-foreground">
                    Exclude direct messages &amp; private channels
                  </p>
                  <p className="text-xs text-muted-foreground">
                    Private channels and labelled mail excluded by default unless Admin opts in.
                  </p>
                </div>
                <Switch
                  disabled={!canConfigurePrivacy}
                  checked={governance.excludeDirectMessages}
                  onCheckedChange={(v) => updateGovernance({ excludeDirectMessages: v })}
                />
              </div>

              <div className="flex items-center justify-between gap-4">
                <div>
                  <p className="text-sm font-medium text-foreground">
                    Permission-aware (ACL) retrieval
                  </p>
                  <p className="text-xs text-muted-foreground">
                    Answers only cite sources accessible to the authenticated user.
                  </p>
                </div>
                <Switch
                  disabled={!canConfigurePrivacy}
                  checked={governance.mirrorSourcePermissions}
                  onCheckedChange={(v) => updateGovernance({ mirrorSourcePermissions: v })}
                />
              </div>

              <div className="flex items-center justify-between gap-4 pt-2 border-t border-border dark:border-slate-700">
                <div>
                  <p className="text-sm font-medium text-foreground">Data retention window</p>
                  <p className="text-xs text-muted-foreground">
                    Retention policy enforced at workspace governance level.
                  </p>
                </div>
                <Select
                  disabled={!canConfigurePrivacy}
                  value={governance.retentionDays}
                  onValueChange={(v) => updateGovernance({ retentionDays: v })}
                >
                  <SelectTrigger className="w-36">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="90">90 days</SelectItem>
                    <SelectItem value="180">180 days</SelectItem>
                    <SelectItem value="365">365 days</SelectItem>
                  </SelectContent>
                </Select>
              </div>
            </div>

            <div className="flex justify-end pt-2">
              <Button
                disabled={!canConfigurePrivacy || updateWorkspaceMutation.isPending}
                onClick={() => updateWorkspaceMutation.mutate()}
              >
                {updateWorkspaceMutation.isPending ? 'Saving...' : 'Save privacy policy'}
              </Button>
            </div>
          </Card>
        </TabsContent>

        <TabsContent value="audit">
          <Card className="p-6 space-y-4">
            <h2 className="text-lg font-semibold text-foreground">
              Security &amp; pipeline audit summary
            </h2>
            <p className="text-xs text-muted-foreground">
              Authentication, queries, citations, member edits, and impact runs are written to
              PostgreSQL `audit_log`. Below are recent durable pipeline runs from `GET /pipeline/runs`.
            </p>
            {runsQuery.data && runsQuery.data.length > 0 ? (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-border text-muted-foreground">
                    <tr>
                      <th className="py-2 pr-4">Run</th>
                      <th className="py-2 pr-4">Trigger</th>
                      <th className="py-2 pr-4">Status</th>
                      <th className="py-2">Created</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {runsQuery.data.map((r) => (
                      <tr key={r.id}>
                        <td className="py-2 pr-4 font-mono">{r.id.slice(0, 12)}</td>
                        <td className="py-2 pr-4">{r.trigger_mode}</td>
                        <td className="py-2 pr-4 font-mono">{r.pipeline_status}</td>
                        <td className="py-2 font-mono text-muted-foreground">{r.created_at}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="text-xs text-muted-foreground">No pipeline runs recorded yet.</p>
            )}
          </Card>
        </TabsContent>

        <TabsContent value="ai-models" className="space-y-4">
          <AIModelsSettingsPanel />
        </TabsContent>

        <TabsContent value="api">
          <Card className="p-6 space-y-3">
            <div className="flex items-center gap-2">
              <KeyRound className="h-5 w-5 text-deep-teal" aria-hidden="true" />
              <h2 className="text-lg font-semibold text-foreground">Backend provider credentials</h2>
            </div>
            <p className="text-sm text-muted-foreground">
              Workspace LLM API keys configured under the AI Models tab are encrypted server-side
              using Fernet (`TOKEN_ENCRYPTION_KEY`) and never returned to browser clients. Environment
              secrets (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, OAuth client
              secrets) remain server-only in `.env`.
            </p>
          </Card>
        </TabsContent>
      </Tabs>
    </div>
  );
}

import { useState } from 'react';
import { CheckCircle2, KeyRound, Minus, Shield } from 'lucide-react';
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
import { Switch } from '@/components/ui/switch';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { useAuthStore } from '@/store/authStore';
import { useUiStore } from '@/store/uiStore';

const RBAC_MATRIX = [
  { capability: 'Ask OrgMind & inspect source citations', admin: true, editor: true, viewer: true },
  { capability: 'Verify, edit, or flag extracted decisions', admin: true, editor: true, viewer: false },
  { capability: 'Connect or disconnect knowledge sources', admin: true, editor: false, viewer: false },
  { capability: 'Configure PII redaction & retention rules', admin: true, editor: false, viewer: false },
  { capability: 'Manage members, audit log & API keys', admin: true, editor: false, viewer: false },
];

export function SettingsPrivacyPage() {
  const user = useAuthStore((s) => s.user);
  const canConfigurePrivacy = useAuthStore((s) => s.hasCapability('configure_privacy'));
  const canManageMembers = useAuthStore((s) => s.hasCapability('manage_members_and_keys'));
  const { governance, updateGovernance } = useUiStore();
  const [savedNotice, setSavedNotice] = useState<string | null>(null);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-[28px] font-semibold tracking-tight text-foreground">
          Settings &amp; Privacy
        </h1>
        <p className="text-sm text-muted-foreground">
          Manage workspace governance, role-based access, PII redaction rules, audit logs, and API
          keys.
        </p>
      </div>

      {savedNotice && (
        <div role="status" className="rounded-md border border-verified/30 bg-verified-tint px-4 py-2 text-xs text-on-verified-tint">
          {savedNotice}
        </div>
      )}

      {/* 5 Tabs per design.md §5: Workspace | Members | Privacy | Audit | API */}
      <Tabs defaultValue="workspace" className="w-full">
        <TabsList className="w-full justify-start">
          <TabsTrigger value="workspace">Workspace</TabsTrigger>
          <TabsTrigger value="members">Members &amp; roles</TabsTrigger>
          <TabsTrigger value="privacy">Privacy</TabsTrigger>
          <TabsTrigger value="audit">Audit log</TabsTrigger>
          <TabsTrigger value="api">API keys</TabsTrigger>
        </TabsList>

        <TabsContent value="workspace" className="space-y-4">
          <Card className="p-6 space-y-4">
            <h2 className="text-lg font-semibold text-foreground">Workspace profile</h2>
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
            </div>
            <div className="flex justify-end">
              <Button
                disabled={!canConfigurePrivacy}
                onClick={() => setSavedNotice('Workspace preferences saved locally.')}
              >
                Save workspace
              </Button>
            </div>
          </Card>

          <Card className="flex flex-wrap items-center justify-between gap-4 border-conflict/30 p-5">
            <div>
              <h3 className="text-base font-semibold text-conflict">Delete workspace</h3>
              <p className="text-xs text-muted-foreground">
                Permanently purge all indexed decision nodes and citations (`spec.md` FR13).
              </p>
            </div>
            <Button variant="destructive" disabled={!canManageMembers}>
              Delete workspace
            </Button>
          </Card>
        </TabsContent>

        <TabsContent value="members" className="space-y-4">
          <Card className="p-6 space-y-4">
            <div className="flex items-center justify-between">
              <h2 className="text-lg font-semibold text-foreground">Current session &amp; RBAC</h2>
              <Badge variant="secondary" className="font-mono">
                Role: {user?.role ?? 'Viewer'}
              </Badge>
            </div>
            {user && (
              <div className="flex items-center justify-between rounded-md border border-border p-3 text-sm dark:border-slate-700">
                <div>
                  <p className="font-semibold text-foreground">{user.name}</p>
                  <p className="text-xs text-muted-foreground">{user.email}</p>
                </div>
                <Badge variant="outline">{user.role}</Badge>
              </div>
            )}

            <div className="space-y-2 pt-2">
              <h3 className="text-sm font-semibold text-foreground">Role-based access matrix</h3>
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
                    Automatically purge raw items older than the selected window.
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
          </Card>
        </TabsContent>

        <TabsContent value="audit">
          <Card className="p-6 space-y-2">
            <h2 className="text-lg font-semibold text-foreground">Security &amp; admin audit log</h2>
            <p className="text-sm text-muted-foreground">
              Every query and administrative change is written to PostgreSQL `audit_log` once the
              FastAPI backend is connected (`spec.md` §6.3, §11).
            </p>
          </Card>
        </TabsContent>

        <TabsContent value="api">
          <Card className="p-6 space-y-3">
            <div className="flex items-center gap-2">
              <KeyRound className="h-5 w-5 text-deep-teal" aria-hidden="true" />
              <h2 className="text-lg font-semibold text-foreground">API keys</h2>
            </div>
            <p className="text-sm text-muted-foreground">
              Workspace API key management will bind to the backend key management service when
              Phase 1–4 endpoints are deployed.
            </p>
          </Card>
        </TabsContent>
      </Tabs>
    </div>
  );
}

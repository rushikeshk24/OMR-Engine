import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Mail,
  Search,
  Trash2,
  Upload,
  UserCheck,
  UserMinus,
  UserPlus,
} from 'lucide-react';
import { orgMindApi } from '@/api/client';
import { ApiErrorState, EmptyState } from '@/components/shared/EmptyState';
import { RoleBadge } from '@/components/shared/RoleBadge';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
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
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { useAuthStore } from '@/store/authStore';
import type { MemberSummary, OrgRole } from '@/types/orgmind';

export function MembersPage() {
  const queryClient = useQueryClient();
  const currentUser = useAuthStore((s) => s.user);

  const [tab, setTab] = useState<'all' | 'active' | 'invited' | 'deactivated'>('all');
  const [search, setSearch] = useState('');
  const [notice, setNotice] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  // Invite modal state
  const [inviteOpen, setInviteOpen] = useState(false);
  const [inviteEmailsRaw, setInviteEmailsRaw] = useState('');
  const [inviteRole, setInviteRole] = useState<OrgRole>('EMPLOYEE');
  const [csvFile, setCsvFile] = useState<File | null>(null);

  // Confirm deactivate/reactivate or delete dialog state
  const [confirmTarget, setConfirmTarget] = useState<{
    member: MemberSummary;
    mode: 'deactivate' | 'reactivate' | 'delete';
  } | null>(null);

  const membersQuery = useQuery({
    queryKey: ['org-members'],
    queryFn: orgMindApi.listOrgMembers,
    retry: false,
  });

  const inviteMutation = useMutation({
    mutationFn: async () => {
      if (csvFile) {
        return orgMindApi.inviteMembersCsv(csvFile);
      }
      const emails = inviteEmailsRaw
        .split(/[\s,;]+/)
        .map((e) => e.trim())
        .filter((e) => e.includes('@'));
      if (emails.length === 0) {
        throw new Error('Enter at least one valid email or upload a .csv file.');
      }
      return orgMindApi.inviteMembers({ emails, role: inviteRole });
    },
    onSuccess: (res) => {
      setActionError(null);
      setNotice(
        `Sent ${res.invited_count} invite(s).${
          res.skipped_emails.length ? ` Skipped existing: ${res.skipped_emails.join(', ')}.` : ''
        }`,
      );
      setInviteEmailsRaw('');
      setCsvFile(null);
      setInviteOpen(false);
      void queryClient.invalidateQueries({ queryKey: ['org-members'] });
    },
    onError: (err) => {
      setActionError(err instanceof Error ? err.message : 'Failed to send invites.');
    },
  });

  const patchMutation = useMutation({
    mutationFn: ({
      memberId,
      role,
      action,
    }: {
      memberId: string;
      role?: OrgRole;
      action?: 'deactivate' | 'reactivate';
    }) => orgMindApi.patchMember(memberId, { role, action }),
    onSuccess: () => {
      setActionError(null);
      setNotice('Member access updated.');
      setConfirmTarget(null);
      void queryClient.invalidateQueries({ queryKey: ['org-members'] });
    },
    onError: (err) => {
      setActionError(err instanceof Error ? err.message : 'Unable to update member.');
      setConfirmTarget(null);
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (memberId: string) => orgMindApi.deleteMember(memberId),
    onSuccess: () => {
      setActionError(null);
      setNotice('Member removed from workspace.');
      setConfirmTarget(null);
      void queryClient.invalidateQueries({ queryKey: ['org-members'] });
    },
    onError: (err) => {
      setActionError(err instanceof Error ? err.message : 'Unable to remove member.');
      setConfirmTarget(null);
    },
  });

  const members = membersQuery.data?.members ?? [];
  const invitations = membersQuery.data?.invitations ?? [];
  const q = search.trim().toLowerCase();

  const filteredMembers = members.filter((m) => {
    if (tab === 'active' && m.status !== 'active') return false;
    if (tab === 'deactivated' && m.status !== 'deactivated') return false;
    if (tab === 'invited') return false;
    if (!q) return true;
    return m.name.toLowerCase().includes(q) || m.email.toLowerCase().includes(q);
  });

  const filteredInvites = invitations.filter((inv) => {
    if (tab === 'active' || tab === 'deactivated') return false;
    if (tab === 'invited' && inv.status !== 'pending') return false;
    if (!q) return true;
    return inv.email.toLowerCase().includes(q);
  });

  const activeCount = members.filter((m) => m.status === 'active').length;
  const deactivatedCount = members.filter((m) => m.status === 'deactivated').length;
  const pendingInvitesCount = invitations.filter((i) => i.status === 'pending').length;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-[28px] font-semibold tracking-tight text-foreground">Members</h1>
          <p className="text-sm text-muted-foreground">
            Manage workspace roles, pending invitations, and immediate access revocation.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="outline"
            onClick={() => {
              setActionError(null);
              setInviteOpen(true);
            }}
          >
            <Upload className="h-4 w-4" aria-hidden="true" />
            <span>Import CSV</span>
          </Button>
          <Button
            onClick={() => {
              setActionError(null);
              setCsvFile(null);
              setInviteOpen(true);
            }}
          >
            <UserPlus className="h-4 w-4" aria-hidden="true" />
            <span>Invite people</span>
          </Button>
        </div>
      </div>

      {notice && (
        <div
          role="status"
          className="rounded-card border border-verified/30 bg-verified-tint/50 px-4 py-2.5 text-xs text-on-verified-tint dark:bg-verified/15 dark:text-green-300"
        >
          {notice}
        </div>
      )}

      {actionError && (
        <div
          role="alert"
          className="rounded-card border border-conflict/30 bg-conflict-tint px-4 py-2.5 text-xs text-on-conflict-tint dark:bg-conflict/20 dark:text-red-300"
        >
          {actionError}
        </div>
      )}

      {membersQuery.isError && (
        <ApiErrorState
          title="Could not load workspace members"
          error={membersQuery.error}
          onRetry={membersQuery.refetch}
        />
      )}

      <Card className="p-4 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <Tabs value={tab} onValueChange={(v) => setTab(v as typeof tab)}>
            <TabsList>
              <TabsTrigger value="all">
                All ({members.length + pendingInvitesCount})
              </TabsTrigger>
              <TabsTrigger value="active">Active ({activeCount})</TabsTrigger>
              <TabsTrigger value="invited">Invited ({pendingInvitesCount})</TabsTrigger>
              <TabsTrigger value="deactivated">Deactivated ({deactivatedCount})</TabsTrigger>
            </TabsList>
          </Tabs>

          <div className="relative w-full sm:w-64">
            <Search
              className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-muted-foreground"
              aria-hidden="true"
            />
            <Input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search name or email..."
              aria-label="Search workspace members"
              className="pl-9"
            />
          </div>
        </div>

        {membersQuery.isLoading ? (
          <div className="space-y-3">
            <Skeleton className="h-12 w-full" />
            <Skeleton className="h-12 w-full" />
            <Skeleton className="h-12 w-full" />
          </div>
        ) : filteredMembers.length === 0 && filteredInvites.length === 0 ? (
          <EmptyState
            title="No matching members or invitations"
            description="Invite teammates with their company email or import a CSV roster."
            actionLabel="Invite people"
            onAction={() => setInviteOpen(true)}
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-border text-xs text-muted-foreground dark:border-slate-700">
                <tr>
                  <th className="py-2.5 pr-4 font-medium">Name</th>
                  <th className="py-2.5 pr-4 font-medium">Email</th>
                  <th className="py-2.5 pr-4 font-medium">Role</th>
                  <th className="py-2.5 pr-4 font-medium">Status</th>
                  <th className="py-2.5 text-right font-medium">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border dark:divide-slate-700">
                {filteredMembers.map((member) => {
                  const isSelf = member.user_id === currentUser?.id;
                  return (
                    <tr key={member.id}>
                      <td className="py-3 pr-4 font-medium text-foreground">
                        {member.name}
                        {isSelf && (
                          <span className="ml-2 font-mono text-[11px] text-muted-foreground">
                            (You)
                          </span>
                        )}
                      </td>
                      <td className="py-3 pr-4 font-mono text-xs text-muted-foreground">
                        {member.email}
                      </td>
                      <td className="py-3 pr-4">
                        <div className="flex items-center gap-2">
                          <Select
                            value={member.role}
                            disabled={patchMutation.isPending}
                            onValueChange={(nextRole) =>
                              patchMutation.mutate({
                                memberId: member.id,
                                role: nextRole as OrgRole,
                              })
                            }
                          >
                            <SelectTrigger
                              className="h-8 w-[124px]"
                              aria-label={`Change role for ${member.name}`}
                            >
                              <SelectValue />
                            </SelectTrigger>
                            <SelectContent>
                              <SelectItem value="ADMIN">ADMIN</SelectItem>
                              <SelectItem value="EMPLOYEE">EMPLOYEE</SelectItem>
                            </SelectContent>
                          </Select>
                          <RoleBadge role={member.role} />
                        </div>
                      </td>
                      <td className="py-3 pr-4">
                        <Badge variant={member.status === 'active' ? 'verified' : 'conflict'}>
                          {member.status === 'active' ? 'Active' : 'Deactivated'}
                        </Badge>
                      </td>
                      <td className="py-3 text-right">
                        <div className="inline-flex items-center gap-1.5">
                          {member.status === 'active' ? (
                            <Button
                              type="button"
                              size="sm"
                              variant="outline"
                              onClick={() =>
                                setConfirmTarget({ member, mode: 'deactivate' })
                              }
                            >
                              <UserMinus className="h-3.5 w-3.5" aria-hidden="true" />
                              <span>Deactivate</span>
                            </Button>
                          ) : (
                            <Button
                              type="button"
                              size="sm"
                              variant="outline"
                              onClick={() =>
                                setConfirmTarget({ member, mode: 'reactivate' })
                              }
                            >
                              <UserCheck className="h-3.5 w-3.5" aria-hidden="true" />
                              <span>Reactivate</span>
                            </Button>
                          )}
                          <Button
                            type="button"
                            size="icon"
                            variant="ghost"
                            aria-label={`Remove ${member.name}`}
                            onClick={() => setConfirmTarget({ member, mode: 'delete' })}
                          >
                            <Trash2 className="h-4 w-4 text-conflict" aria-hidden="true" />
                          </Button>
                        </div>
                      </td>
                    </tr>
                  );
                })}

                {filteredInvites.map((inv) => (
                  <tr key={inv.id} className="bg-slate-50/40 dark:bg-slate-800/30">
                    <td className="py-3 pr-4 text-xs text-muted-foreground italic">Pending invite</td>
                    <td className="py-3 pr-4 font-mono text-xs text-foreground">{inv.email}</td>
                    <td className="py-3 pr-4">
                      <RoleBadge role={inv.role} />
                    </td>
                    <td className="py-3 pr-4">
                      <Badge variant={inv.status === 'pending' ? 'needsReview' : 'secondary'}>
                        {inv.status}
                      </Badge>
                    </td>
                    <td className="py-3 text-right font-mono text-[11px] text-muted-foreground">
                      Expires {new Date(inv.expires_at).toLocaleDateString()}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      {/* Invite People + CSV Import Modal */}
      <Dialog open={inviteOpen} onOpenChange={setInviteOpen}>
        <DialogContent className="max-w-lg">
          <DialogHeader>
            <DialogTitle>Invite people</DialogTitle>
            <DialogDescription>
              Add teammates by email or import a CSV roster (columns: <code>email</code>, optional{' '}
              <code>role</code>). Single-use invite tokens expire in 7 days.
            </DialogDescription>
          </DialogHeader>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              inviteMutation.mutate();
            }}
            className="space-y-4"
          >
            <div className="space-y-1.5">
              <label htmlFor="invite-emails" className="text-xs font-medium text-foreground">
                Work emails (comma or newline separated)
              </label>
              <textarea
                id="invite-emails"
                rows={3}
                value={inviteEmailsRaw}
                onChange={(e) => setInviteEmailsRaw(e.target.value)}
                disabled={Boolean(csvFile)}
                placeholder="rachel@acmecorp.com, omar@acmecorp.com"
                className="w-full rounded-input border border-input bg-card p-2.5 text-sm text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-deep-teal disabled:opacity-50"
              />
            </div>

            <div className="space-y-1.5">
              <label htmlFor="invite-role" className="text-xs font-medium text-foreground">
                Role
              </label>
              <Select
                value={inviteRole}
                onValueChange={(v) => setInviteRole(v as OrgRole)}
                disabled={Boolean(csvFile)}
              >
                <SelectTrigger id="invite-role" aria-label="Invited role">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="EMPLOYEE">
                    EMPLOYEE — Can ask questions &amp; view permitted decisions
                  </SelectItem>
                  <SelectItem value="ADMIN">
                    ADMIN — Can connect sources, invite members &amp; set privacy rules
                  </SelectItem>
                </SelectContent>
              </Select>
            </div>

            <div className="rounded-card border border-dashed border-border p-3.5 space-y-2 dark:border-slate-700">
              <div className="flex items-center justify-between text-xs font-medium text-foreground">
                <span>Or upload CSV file (.csv)</span>
                {csvFile && (
                  <button
                    type="button"
                    onClick={() => setCsvFile(null)}
                    className="text-deep-teal hover:underline"
                  >
                    Clear file
                  </button>
                )}
              </div>
              <Input
                type="file"
                accept=".csv"
                aria-label="Import invites CSV"
                onChange={(e) => setCsvFile(e.target.files?.[0] ?? null)}
              />
            </div>

            <div className="flex items-center justify-end gap-2">
              <Button type="button" variant="outline" onClick={() => setInviteOpen(false)}>
                Cancel
              </Button>
              <Button type="submit" disabled={inviteMutation.isPending}>
                <Mail className="h-4 w-4" aria-hidden="true" />
                <span>{inviteMutation.isPending ? 'Sending...' : 'Send invites'}</span>
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>

      {/* Deactivate / Reactivate / Remove Confirmation Dialog */}
      <Dialog open={Boolean(confirmTarget)} onOpenChange={(o) => !o && setConfirmTarget(null)}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle>
              {confirmTarget?.mode === 'deactivate'
                ? `Deactivate ${confirmTarget.member.name}?`
                : confirmTarget?.mode === 'reactivate'
                  ? `Reactivate ${confirmTarget.member.name}?`
                  : `Remove ${confirmTarget?.member.name}?`}
            </DialogTitle>
            <DialogDescription>
              {confirmTarget?.mode === 'deactivate'
                ? 'Access ends immediately and existing JWT sessions are revoked. Captured organizational knowledge and decisions remain intact.'
                : confirmTarget?.mode === 'reactivate'
                  ? 'This member will regain sign-in access using their assigned organization role.'
                  : 'Removing a member revokes workspace membership immediately. The last Admin cannot be removed.'}
            </DialogDescription>
          </DialogHeader>
          <div className="flex items-center justify-end gap-2 pt-2">
            <Button type="button" variant="outline" onClick={() => setConfirmTarget(null)}>
              Cancel
            </Button>
            <Button
              type="button"
              variant={confirmTarget?.mode === 'reactivate' ? 'default' : 'destructive'}
              disabled={patchMutation.isPending || deleteMutation.isPending}
              onClick={() => {
                if (!confirmTarget) return;
                if (confirmTarget.mode === 'delete') {
                  deleteMutation.mutate(confirmTarget.member.id);
                } else {
                  patchMutation.mutate({
                    memberId: confirmTarget.member.id,
                    action: confirmTarget.mode,
                  });
                }
              }}
            >
              Confirm
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}

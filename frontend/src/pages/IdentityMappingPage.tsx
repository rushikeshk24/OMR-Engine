import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CheckCircle2, Fingerprint, Link2, Search } from 'lucide-react';
import { orgMindApi } from '@/api/client';
import { ApiErrorState, EmptyState } from '@/components/shared/EmptyState';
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
import type { PersonIdentityRecord } from '@/types/orgmind';

export function IdentityMappingPage() {
  const queryClient = useQueryClient();

  const [tab, setTab] = useState<'all' | 'matched' | 'external'>('all');
  const [search, setSearch] = useState('');
  const [linkingTarget, setLinkingTarget] = useState<PersonIdentityRecord | null>(null);
  const [selectedUserId, setSelectedUserId] = useState('');
  const [manualEmail, setManualEmail] = useState('');
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const identitiesQuery = useQuery({
    queryKey: ['identities'],
    queryFn: () => orgMindApi.listIdentities(),
    retry: false,
  });

  const membersQuery = useQuery({
    queryKey: ['org-members'],
    queryFn: orgMindApi.listOrgMembers,
    retry: false,
  });

  const linkMutation = useMutation({
    mutationFn: () => {
      if (!linkingTarget) throw new Error('No identity selected');
      return orgMindApi.linkIdentity({
        identity_id: linkingTarget.id,
        target_user_id: selectedUserId || undefined,
        email: manualEmail.trim() || undefined,
      });
    },
    onSuccess: () => {
      setErrorMsg(null);
      setNotice('Identity linked and ACL scopes refreshed.');
      setLinkingTarget(null);
      setSelectedUserId('');
      setManualEmail('');
      void queryClient.invalidateQueries({ queryKey: ['identities'] });
    },
    onError: (err) => {
      setErrorMsg(err instanceof Error ? err.message : 'Unable to link identity.');
    },
  });

  const matched = identitiesQuery.data?.matched ?? [];
  const unmatched = identitiesQuery.data?.unmatched ?? [];
  const items = identitiesQuery.data?.items ?? [];
  const members = membersQuery.data?.members ?? [];

  const q = search.trim().toLowerCase();
  const visible = items.filter((item) => {
    if (tab !== 'all' && item.status !== tab) return false;
    if (!q) return true;
    return (
      (item.display_name ?? '').toLowerCase().includes(q) ||
      (item.email ?? '').toLowerCase().includes(q) ||
      item.external_id.toLowerCase().includes(q) ||
      item.provider.toLowerCase().includes(q)
    );
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-[28px] font-semibold tracking-tight text-foreground">
            Identity mapping
          </h1>
          <p className="text-sm text-muted-foreground">
            Match Slack, Google Workspace, and Meet identities by company email so ACL checks stay
            accurate.
          </p>
        </div>

        <Badge variant={unmatched.length > 0 ? 'needsReview' : 'verified'} className="font-mono">
          {unmatched.length} unmatched · {matched.length} matched
        </Badge>
      </div>

      {notice && (
        <div
          role="status"
          className="rounded-card border border-verified/30 bg-verified-tint/50 px-4 py-2.5 text-xs text-on-verified-tint dark:bg-verified/15 dark:text-green-300"
        >
          {notice}
        </div>
      )}

      {errorMsg && (
        <div
          role="alert"
          className="rounded-card border border-conflict/30 bg-conflict-tint px-4 py-2.5 text-xs text-on-conflict-tint dark:bg-conflict/20 dark:text-red-300"
        >
          {errorMsg}
        </div>
      )}

      {identitiesQuery.isError && (
        <ApiErrorState
          title="Could not load identity mappings"
          error={identitiesQuery.error}
          onRetry={identitiesQuery.refetch}
        />
      )}

      <Card className="p-4 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <Tabs value={tab} onValueChange={(v) => setTab(v as typeof tab)}>
            <TabsList>
              <TabsTrigger value="all">All ({items.length})</TabsTrigger>
              <TabsTrigger value="matched">Matched ({matched.length})</TabsTrigger>
              <TabsTrigger value="external">Unmatched ({unmatched.length})</TabsTrigger>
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
              placeholder="Search email or external ID..."
              aria-label="Search person identities"
              className="pl-9"
            />
          </div>
        </div>

        {identitiesQuery.isLoading ? (
          <div className="space-y-3">
            <Skeleton className="h-12 w-full" />
            <Skeleton className="h-12 w-full" />
          </div>
        ) : visible.length === 0 ? (
          <EmptyState
            title="No identities recorded yet"
            description="Identities are resolved automatically as Slack messages, Gmail threads, Drive docs, and Meet transcripts are ingested."
            actionLabel="Go to Sources"
            actionTo="/sources"
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-border text-xs text-muted-foreground dark:border-slate-700">
                <tr>
                  <th className="py-2.5 pr-4 font-medium">Display name</th>
                  <th className="py-2.5 pr-4 font-medium">Company email</th>
                  <th className="py-2.5 pr-4 font-medium">Provider</th>
                  <th className="py-2.5 pr-4 font-medium">External ID</th>
                  <th className="py-2.5 pr-4 font-medium">Status</th>
                  <th className="py-2.5 text-right font-medium">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border dark:divide-slate-700">
                {visible.map((row) => (
                  <tr key={row.id}>
                    <td className="py-3 pr-4 font-medium text-foreground">
                      <span className="inline-flex items-center gap-1.5">
                        <Fingerprint className="h-3.5 w-3.5 text-deep-teal" aria-hidden="true" />
                        {row.display_name || 'External user'}
                      </span>
                    </td>
                    <td className="py-3 pr-4 font-mono text-xs text-muted-foreground">
                      {row.email || '—'}
                    </td>
                    <td className="py-3 pr-4 font-mono text-xs uppercase">{row.provider}</td>
                    <td className="py-3 pr-4 font-mono text-xs text-muted-foreground">
                      {row.external_id}
                    </td>
                    <td className="py-3 pr-4">
                      <Badge variant={row.status === 'matched' ? 'verified' : 'needsReview'}>
                        {row.status === 'matched' ? (
                          <span className="inline-flex items-center gap-1">
                            <CheckCircle2 className="h-3 w-3" aria-hidden="true" /> Matched
                          </span>
                        ) : (
                          'External / Unmatched'
                        )}
                      </Badge>
                    </td>
                    <td className="py-3 text-right">
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        onClick={() => {
                          setErrorMsg(null);
                          setLinkingTarget(row);
                          setManualEmail(row.email ?? '');
                        }}
                      >
                        <Link2 className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>{row.status === 'matched' ? 'Relink' : 'Link user'}</span>
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <Dialog open={Boolean(linkingTarget)} onOpenChange={(o) => !o && setLinkingTarget(null)}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle>Link external identity</DialogTitle>
            <DialogDescription>
              Map{' '}
              <code className="font-mono text-xs">
                {linkingTarget?.provider}:{linkingTarget?.external_id}
              </code>{' '}
              to a workspace user so private source permissions follow them accurately.
            </DialogDescription>
          </DialogHeader>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              linkMutation.mutate();
            }}
            className="space-y-4"
          >
            <div className="space-y-1.5">
              <label htmlFor="link-member-select" className="text-xs font-medium text-foreground">
                Workspace member
              </label>
              <Select value={selectedUserId} onValueChange={setSelectedUserId}>
                <SelectTrigger id="link-member-select" aria-label="Select workspace member">
                  <SelectValue placeholder="Choose a workspace member..." />
                </SelectTrigger>
                <SelectContent>
                  {members.map((m) => (
                    <SelectItem key={m.user_id} value={m.user_id}>
                      {m.name} ({m.email})
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>

            <div className="space-y-1.5">
              <label htmlFor="link-email-input" className="text-xs font-medium text-foreground">
                Or match by email
              </label>
              <Input
                id="link-email-input"
                type="email"
                value={manualEmail}
                onChange={(e) => setManualEmail(e.target.value)}
                placeholder="teammate@acmecorp.com"
              />
            </div>

            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" onClick={() => setLinkingTarget(null)}>
                Cancel
              </Button>
              <Button
                type="submit"
                disabled={linkMutation.isPending || (!selectedUserId && !manualEmail.trim())}
              >
                {linkMutation.isPending ? 'Linking...' : 'Save mapping'}
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}

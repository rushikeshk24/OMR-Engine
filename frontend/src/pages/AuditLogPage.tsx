import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Download, History, Search } from 'lucide-react';
import { orgMindApi } from '@/api/client';
import { ApiErrorState, EmptyState } from '@/components/shared/EmptyState';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Skeleton } from '@/components/ui/skeleton';

export function AuditLogPage() {
  const [actionFilter, setActionFilter] = useState('');
  const [search, setSearch] = useState('');

  const auditQuery = useQuery({
    queryKey: ['audit-log', actionFilter],
    queryFn: () =>
      orgMindApi.listAuditLogs({
        action: actionFilter.trim() || undefined,
        limit: 200,
      }),
    retry: false,
  });

  const logs = auditQuery.data ?? [];
  const q = search.trim().toLowerCase();
  const filtered = logs.filter((row) => {
    if (!q) return true;
    return (
      row.action.toLowerCase().includes(q) ||
      (row.actor_name ?? '').toLowerCase().includes(q) ||
      (row.actor_email ?? '').toLowerCase().includes(q) ||
      row.resource_type.toLowerCase().includes(q) ||
      (row.resource_id ?? '').toLowerCase().includes(q)
    );
  });

  const exportCsv = () => {
    const header = 'timestamp,actor_name,actor_email,action,resource_type,resource_id,ip_address';
    const rows = filtered.map((r) =>
      [
        r.created_at,
        JSON.stringify(r.actor_name ?? 'System'),
        JSON.stringify(r.actor_email ?? ''),
        JSON.stringify(r.action),
        JSON.stringify(r.resource_type),
        JSON.stringify(r.resource_id ?? ''),
        JSON.stringify(r.ip_address ?? ''),
      ].join(','),
    );
    const blob = new Blob([[header, ...rows].join('\n')], { type: 'text/csv;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'orgmind-audit-log.csv';
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-[28px] font-semibold tracking-tight text-foreground">Audit log</h1>
          <p className="text-sm text-muted-foreground">
            Workspace-isolated record of source connections, member permissions, and queries.
          </p>
        </div>

        <Button type="button" variant="outline" disabled={filtered.length === 0} onClick={exportCsv}>
          <Download className="h-4 w-4" aria-hidden="true" />
          <span>Export CSV</span>
        </Button>
      </div>

      {auditQuery.isError && (
        <ApiErrorState
          title="Could not load audit log"
          error={auditQuery.error}
          onRetry={auditQuery.refetch}
        />
      )}

      <Card className="p-4 space-y-4">
        <div className="flex flex-wrap items-center gap-3">
          <div className="relative flex-1 min-w-[220px]">
            <Search
              className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-muted-foreground"
              aria-hidden="true"
            />
            <Input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Filter by actor, action, or target..."
              aria-label="Search audit events"
              className="pl-9"
            />
          </div>
          <Input
            value={actionFilter}
            onChange={(e) => setActionFilter(e.target.value)}
            placeholder="Action prefix (e.g. members, source, query)"
            aria-label="Filter by action"
            className="w-full sm:w-64"
          />
        </div>

        {auditQuery.isLoading ? (
          <div className="space-y-3">
            <Skeleton className="h-12 w-full" />
            <Skeleton className="h-12 w-full" />
          </div>
        ) : filtered.length === 0 ? (
          <EmptyState
            title="No audit events recorded"
            description="Administrative changes, connector syncs, and queries appear here automatically."
            actionLabel="Go to Home"
            actionTo="/dashboard"
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-border text-muted-foreground dark:border-slate-700">
                <tr>
                  <th className="py-2.5 pr-4 font-medium">Time</th>
                  <th className="py-2.5 pr-4 font-medium">Actor</th>
                  <th className="py-2.5 pr-4 font-medium">Action</th>
                  <th className="py-2.5 pr-4 font-medium">Target</th>
                  <th className="py-2.5 pr-4 font-medium">IP</th>
                  <th className="py-2.5 font-medium">Details</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border dark:divide-slate-700">
                {filtered.map((row) => (
                  <tr key={row.id}>
                    <td className="py-3 pr-4 font-mono whitespace-nowrap text-muted-foreground">
                      {new Date(row.created_at).toLocaleString()}
                    </td>
                    <td className="py-3 pr-4 text-foreground">
                      <p className="font-medium">{row.actor_name || 'System'}</p>
                      {row.actor_email && (
                        <p className="font-mono text-[11px] text-muted-foreground">
                          {row.actor_email}
                        </p>
                      )}
                    </td>
                    <td className="py-3 pr-4">
                      <Badge variant="outline" className="font-mono">
                        <History className="mr-1 h-3 w-3" aria-hidden="true" />
                        {row.action}
                      </Badge>
                    </td>
                    <td className="py-3 pr-4 font-mono text-muted-foreground">
                      {row.resource_type}
                      {row.resource_id ? ` · ${row.resource_id.slice(0, 12)}` : ''}
                    </td>
                    <td className="py-3 pr-4 font-mono text-muted-foreground">
                      {row.ip_address || '—'}
                    </td>
                    <td className="py-3 font-mono text-[11px] text-muted-foreground">
                      {Object.keys(row.details || {}).length > 0
                        ? JSON.stringify(row.details)
                        : '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}

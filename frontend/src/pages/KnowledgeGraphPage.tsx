import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Background,
  Controls,
  MiniMap,
  ReactFlow,
  useEdgesState,
  useNodesState,
  type Edge,
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import { List, Network, RefreshCw, Search } from 'lucide-react';
import { orgMindApi } from '@/api/client';
import { ApiErrorState, EmptyState } from '@/components/shared/EmptyState';
import { GraphNodeShape, type OrgFlowNode } from '@/components/shared/GraphNodeShape';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Checkbox } from '@/components/ui/checkbox';
import { Input } from '@/components/ui/input';
import { Skeleton } from '@/components/ui/skeleton';
import { Slider } from '@/components/ui/slider';
import { useAuthStore } from '@/store/authStore';
import type { GraphEntityType, GraphNodeData } from '@/types/orgmind';

const NODE_TYPES = { orgEntity: GraphNodeShape };

const ALL_ENTITY_TYPES: Array<{ type: GraphEntityType; label: string; shape: string }> = [
  { type: 'person', label: 'People', shape: 'circle' },
  { type: 'decision', label: 'Decisions', shape: 'diamond' },
  { type: 'feature', label: 'Features / Projects', shape: 'square' },
  { type: 'document', label: 'Documents', shape: 'page' },
  { type: 'vendor', label: 'Vendors', shape: 'hexagon' },
];

export function KnowledgeGraphPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const initialCenter = searchParams.get('center') ?? '';
  const queryClient = useQueryClient();
  const canManageSources = useAuthStore((s) => s.hasCapability('manage_sources'));

  const [centerId, setCenterId] = useState(initialCenter);
  const [searchInput, setSearchInput] = useState(initialCenter);
  const [depth, setDepth] = useState(2);
  const [viewMode, setViewMode] = useState<'graph' | 'list'>('graph');
  const [enabledTypes, setEnabledTypes] = useState<Set<GraphEntityType>>(
    new Set(['person', 'decision', 'feature', 'project', 'document', 'vendor', 'team']),
  );
  const [selectedNode, setSelectedNode] = useState<GraphNodeData | null>(null);
  const [buildNotice, setBuildNotice] = useState<string | null>(null);

  const [nodes, setNodes, onNodesChange] = useNodesState<OrgFlowNode>([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>([]);

  const { data: graphData, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['graph', centerId, depth],
    queryFn: () => orgMindApi.getGraph(centerId, depth),
    retry: false,
  });

  const statsQuery = useQuery({
    queryKey: ['graph-stats'],
    queryFn: orgMindApi.getGraphStats,
    retry: false,
  });

  const buildMutation = useMutation({
    mutationFn: () => orgMindApi.buildGraph(),
    onSuccess: (res) => {
      setBuildNotice(
        `Graph rebuilt: ${res.decisions_processed} decisions, ${res.nodes_upserted} nodes, ${res.relationships_upserted} relationships.`,
      );
      void queryClient.invalidateQueries({ queryKey: ['graph'] });
      void queryClient.invalidateQueries({ queryKey: ['graph-stats'] });
    },
    onError: (err) => {
      setBuildNotice(err instanceof Error ? err.message : 'Graph rebuild failed.');
    },
  });

  const filteredRawNodes = useMemo(() => {
    const raw = graphData?.nodes ?? [];
    const q = searchInput.trim().toLowerCase();
    return raw.filter((n) => {
      const normalizedType = n.type === 'project' ? 'feature' : n.type === 'team' ? 'person' : n.type;
      const typeOk = enabledTypes.has(n.type) || enabledTypes.has(normalizedType);
      const searchOk = !q || n.label.toLowerCase().includes(q) || n.id.toLowerCase().includes(q);
      return typeOk && searchOk;
    });
  }, [enabledTypes, graphData?.nodes, searchInput]);

  useEffect(() => {
    const visibleIds = new Set(filteredRawNodes.map((n) => n.id));
    const count = filteredRawNodes.length || 1;
    const radius = Math.max(160, count * 28);

    const flowNodes: OrgFlowNode[] = filteredRawNodes.map((n, i) => {
      const isCenter = centerId && n.id === centerId;
      const angle = (2 * Math.PI * i) / count;
      return {
        id: n.id,
        type: 'orgEntity',
        position: isCenter
          ? { x: 340, y: 240 }
          : {
              x: 340 + Math.cos(angle) * radius,
              y: 240 + Math.sin(angle) * radius,
            },
        data: { ...n },
      };
    });

    const flowEdges: Edge[] = (graphData?.edges ?? [])
      .filter((e) => visibleIds.has(e.source) && visibleIds.has(e.target))
      .map((e) => ({
        id: e.id,
        source: e.source,
        target: e.target,
        label: e.label,
        animated: e.label.toLowerCase().includes('depend'),
        style: { stroke: '#0E7C86', strokeWidth: 1.75 },
        labelStyle: { fontSize: 10, fontFamily: 'Spline Sans Mono, monospace' },
      }));

    setNodes(flowNodes);
    setEdges(flowEdges);
  }, [centerId, filteredRawNodes, graphData?.edges, setEdges, setNodes]);

  const toggleType = (type: GraphEntityType) => {
    setEnabledTypes((prev) => {
      const next = new Set(prev);
      if (next.has(type)) {
        next.delete(type);
        if (type === 'feature') next.delete('project');
        if (type === 'person') next.delete('team');
      } else {
        next.add(type);
        if (type === 'feature') next.add('project');
        if (type === 'person') next.add('team');
      }
      return next;
    });
  };

  const handleNodeClick = useCallback((_: unknown, node: OrgFlowNode) => {
    setSelectedNode(node.data);
  }, []);

  const handleNodeDoubleClick = useCallback(
    (_: unknown, node: OrgFlowNode) => {
      setCenterId(node.id);
      setSearchParams({ center: node.id });
    },
    [setSearchParams],
  );

  return (
    <div className="space-y-5">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-[28px] font-semibold tracking-tight text-foreground">
            Knowledge Graph
          </h1>
          <p className="text-sm text-muted-foreground">
            Click a node for details, double-click to expand neighbors, drag to pin.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {statsQuery.data && (
            <Badge variant="outline" className="font-mono">
              {statsQuery.data.total_nodes} nodes · {statsQuery.data.total_relationships} edges
            </Badge>
          )}
          {canManageSources && (
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={buildMutation.isPending}
              onClick={() => buildMutation.mutate()}
            >
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{buildMutation.isPending ? 'Rebuilding...' : 'Rebuild graph'}</span>
            </Button>
          )}
          {/* Accessible Text / List Alternative Toggle (design.md §9) */}
          <div className="inline-flex rounded-md border border-border bg-card p-1 dark:border-slate-700">
            <Button
              type="button"
              size="sm"
              variant={viewMode === 'graph' ? 'default' : 'ghost'}
              onClick={() => setViewMode('graph')}
            >
              <Network className="h-4 w-4" aria-hidden="true" />
              <span>Graph</span>
            </Button>
            <Button
              type="button"
              size="sm"
              variant={viewMode === 'list' ? 'default' : 'ghost'}
              onClick={() => setViewMode('list')}
            >
              <List className="h-4 w-4" aria-hidden="true" />
              <span>List view</span>
            </Button>
          </div>
        </div>
      </div>

      {buildNotice && (
        <div role="status" className="rounded-md border border-border bg-card px-4 py-2 text-xs">
          {buildNotice}
        </div>
      )}

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12 items-start">
        {/* Left Filter Sidebar */}
        <Card className="p-4 space-y-5 lg:col-span-3">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              setCenterId(searchInput.trim());
            }}
            className="space-y-2"
          >
            <label htmlFor="graph-search" className="text-xs font-medium text-muted-foreground">
              Center node / filter
            </label>
            <div className="relative">
              <Search className="absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" />
              <Input
                id="graph-search"
                value={searchInput}
                onChange={(e) => setSearchInput(e.target.value)}
                placeholder="Search Stripe, RFC, Marcus..."
                className="pl-8"
              />
            </div>
          </form>

          <div className="space-y-2.5">
            <span className="text-xs font-medium text-muted-foreground block">Node types</span>
            {ALL_ENTITY_TYPES.map((item) => (
              <label
                key={item.type}
                className="flex items-center justify-between text-sm cursor-pointer"
              >
                <span className="text-foreground">
                  {item.label}{' '}
                  <span className="text-xs text-muted-foreground">({item.shape})</span>
                </span>
                <Checkbox
                  checked={enabledTypes.has(item.type)}
                  onCheckedChange={() => toggleType(item.type)}
                />
              </label>
            ))}
          </div>

          <div className="space-y-2 pt-3 border-t border-border dark:border-slate-700">
            <div className="flex items-center justify-between text-xs">
              <span className="text-muted-foreground">Graph depth</span>
              <span className="font-mono font-medium text-deep-teal dark:text-[#419DA8]">
                {depth} {depth === 1 ? 'hop' : 'hops'}
              </span>
            </div>
            <Slider
              aria-label="Graph traversal depth"
              min={1}
              max={3}
              step={1}
              value={[depth]}
              onValueChange={(v) => setDepth(v[0] ?? 2)}
            />
          </div>
        </Card>

        {/* Center Interactive Graph or Accessible List */}
        <div className="lg:col-span-6">
          {isLoading ? (
            <Skeleton className="h-[540px] w-full rounded-card" />
          ) : isError ? (
            <ApiErrorState
              title="Could not load graph from Neo4j (/graph/nodes)"
              error={error}
              onRetry={refetch}
            />
          ) : filteredRawNodes.length === 0 ? (
            <EmptyState
              title="No graph nodes available"
              description="Connect a source and extract decisions to populate the Neo4j knowledge graph."
            />
          ) : viewMode === 'graph' ? (
            <Card className="h-[540px] overflow-hidden">
              <ReactFlow
                nodes={nodes}
                edges={edges}
                nodeTypes={NODE_TYPES}
                onNodesChange={onNodesChange}
                onEdgesChange={onEdgesChange}
                onNodeClick={handleNodeClick}
                onNodeDoubleClick={handleNodeDoubleClick}
                fitView
                nodesDraggable
              >
                <Background gap={20} size={1} />
                <Controls />
                <MiniMap zoomable pannable />
              </ReactFlow>
            </Card>
          ) : (
            <Card className="p-4 space-y-3" aria-label="Accessible knowledge graph list view">
              <h2 className="text-sm font-semibold text-foreground">
                Graph entities ({filteredRawNodes.length})
              </h2>
              <ul className="divide-y divide-border dark:divide-slate-700">
                {filteredRawNodes.map((n) => (
                  <li key={n.id} className="flex items-center justify-between py-2.5 text-sm">
                    <button
                      type="button"
                      onClick={() => setSelectedNode(n)}
                      className="text-left font-medium text-foreground hover:text-deep-teal"
                    >
                      {n.label}
                    </button>
                    <Badge variant="outline" className="font-mono capitalize">
                      {n.type}
                    </Badge>
                  </li>
                ))}
              </ul>
            </Card>
          )}
        </div>

        {/* Right Node Details Inspector */}
        <Card className="p-5 space-y-4 lg:col-span-3">
          <h2 className="text-base font-semibold text-foreground">Node details</h2>
          {!selectedNode ? (
            <p className="text-xs text-muted-foreground leading-relaxed">
              Select any node in the graph or list view to inspect its relationships, linked
              decisions, and impact radius.
            </p>
          ) : (
            <div className="space-y-3">
              <div className="flex items-center justify-between gap-2">
                <Badge variant="secondary" className="capitalize font-mono">
                  {selectedNode.type}
                </Badge>
                <span className="font-mono text-xs text-muted-foreground">{selectedNode.id}</span>
              </div>
              <h3 className="text-lg font-semibold text-foreground">{selectedNode.label}</h3>
              {selectedNode.summary && (
                <p className="text-xs text-muted-foreground leading-relaxed">
                  {selectedNode.summary}
                </p>
              )}
              <div className="flex flex-col gap-2 pt-2">
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => {
                    setCenterId(selectedNode.id);
                    setSearchParams({ center: selectedNode.id });
                  }}
                >
                  Expand neighbors
                </Button>
                {selectedNode.type === 'decision' && (
                  <Button asChild size="sm">
                    <Link to={`/decisions/${encodeURIComponent(selectedNode.id)}`}>
                      Open decision detail
                    </Link>
                  </Button>
                )}
                <Button asChild size="sm" variant="coral">
                  <Link to={`/impact?entity_id=${encodeURIComponent(selectedNode.id)}`}>
                    Run Impact Analysis
                  </Link>
                </Button>
              </div>
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}

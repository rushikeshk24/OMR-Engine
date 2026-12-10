import { Handle, Position, type Node, type NodeProps } from '@xyflow/react';
import { FileText } from 'lucide-react';
import { cn } from '@/lib/utils';
import type { GraphNodeData } from '@/types/orgmind';

export type OrgFlowNode = Node<GraphNodeData & Record<string, unknown>, 'orgEntity'>;

export function GraphNodeShape({ data, selected }: NodeProps<OrgFlowNode>) {
  const type = data.type;
  const ring = selected ? 'ring-2 ring-deep-teal ring-offset-2' : '';

  if (type === 'person' || type === 'team') {
    const initials = data.label
      .split(/\s+/)
      .map((p) => p[0])
      .join('')
      .slice(0, 2)
      .toUpperCase();
    return (
      <div className="flex flex-col items-center gap-1.5">
        <Handle type="target" position={Position.Left} className="!bg-deep-teal" />
        <div
          aria-label={`Person node: ${data.label}`}
          className={cn(
            'flex h-12 w-12 items-center justify-center rounded-full border-2 border-white bg-deep-teal text-xs font-semibold text-white shadow-sm',
            ring,
          )}
        >
          {data.code || initials}
        </div>
        <span className="max-w-[120px] truncate rounded bg-card/90 px-1.5 py-0.5 text-[11px] font-medium text-foreground shadow-sm">
          {data.label}
        </span>
        <Handle type="source" position={Position.Right} className="!bg-deep-teal" />
      </div>
    );
  }

  if (type === 'decision') {
    return (
      <div className="flex flex-col items-center gap-2">
        <Handle type="target" position={Position.Left} className="!bg-accent-coral" />
        <div
          aria-label={`Decision node: ${data.label}`}
          className={cn(
            'flex h-12 w-12 rotate-45 items-center justify-center rounded-md border-2 border-white bg-accent-coral text-on-accent-coral shadow-sm',
            ring,
          )}
        >
          <span className="-rotate-45 font-mono text-[10px] font-semibold">
            {data.code || 'DEC'}
          </span>
        </div>
        <span className="max-w-[140px] truncate rounded bg-card/90 px-1.5 py-0.5 text-[11px] font-semibold text-foreground shadow-sm">
          {data.label}
        </span>
        <Handle type="source" position={Position.Right} className="!bg-accent-coral" />
      </div>
    );
  }

  if (type === 'document') {
    return (
      <div className="flex flex-col items-center gap-1.5">
        <Handle type="target" position={Position.Left} className="!bg-source-docs" />
        <div
          aria-label={`Document node: ${data.label}`}
          className={cn(
            'flex h-12 w-10 flex-col items-center justify-center rounded-md border-2 border-white bg-source-docs text-white shadow-sm',
            ring,
          )}
        >
          <FileText className="h-5 w-5" aria-hidden="true" />
        </div>
        <span className="max-w-[130px] truncate rounded bg-card/90 px-1.5 py-0.5 text-[11px] font-medium text-foreground shadow-sm">
          {data.label}
        </span>
        <Handle type="source" position={Position.Right} className="!bg-source-docs" />
      </div>
    );
  }

  if (type === 'vendor') {
    return (
      <div className="flex flex-col items-center gap-1.5">
        <Handle type="target" position={Position.Left} className="!bg-source-slack" />
        <div
          aria-label={`Vendor node: ${data.label}`}
          className={cn('relative flex h-12 w-12 items-center justify-center', ring)}
        >
          <svg viewBox="0 0 48 48" className="h-12 w-12 drop-shadow-sm" aria-hidden="true">
            <polygon
              points="24,2 44,13 44,35 24,46 4,35 4,13"
              fill="#611F69"
              stroke="#FFFFFF"
              strokeWidth="2.5"
            />
          </svg>
          <span className="absolute font-mono text-[10px] font-semibold text-white">
            {data.code || 'VND'}
          </span>
        </div>
        <span className="max-w-[120px] truncate rounded bg-card/90 px-1.5 py-0.5 text-[11px] font-medium text-foreground shadow-sm">
          {data.label}
        </span>
        <Handle type="source" position={Position.Right} className="!bg-source-slack" />
      </div>
    );
  }

  // feature / project (square)
  return (
    <div className="flex flex-col items-center gap-1.5">
      <Handle type="target" position={Position.Left} className="!bg-verified" />
      <div
        aria-label={`${type} node: ${data.label}`}
        className={cn(
          'flex h-12 w-12 items-center justify-center rounded-md border-2 border-white bg-verified font-mono text-[10px] font-semibold text-white shadow-sm',
          ring,
        )}
      >
        {data.code || (type === 'feature' ? 'FEAT' : 'PROJ')}
      </div>
      <span className="max-w-[130px] truncate rounded bg-card/90 px-1.5 py-0.5 text-[11px] font-medium text-foreground shadow-sm">
        {data.label}
      </span>
      <Handle type="source" position={Position.Right} className="!bg-verified" />
    </div>
  );
}

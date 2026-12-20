import { useRef, useState } from 'react';
import type { PointerEvent as ReactPointerEvent } from 'react';
import type { AgentSummary, RoadmapNode } from '../api/types';
import { NODE_WIDTH, NodeCard } from './NodeCard';

interface Props {
  nodes: RoadmapNode[];
  onOpenAgent: (agentId: string) => void;
}

const NODE_HEIGHT = 124;
const GAP_X = 110;
const GAP_Y = 28;
const PAD = 32;

interface PositionedNode extends RoadmapNode {
  x: number;
  y: number;
}

function layoutNodes(nodes: RoadmapNode[]): PositionedNode[] {
  const ids = new Set(nodes.map((node) => node.id));
  const levels = new Map<string, number>();
  const visiting = new Set<string>();

  const levelOf = (id: string): number => {
    const cached = levels.get(id);
    if (cached !== undefined) return cached;
    if (visiting.has(id)) return 0;
    visiting.add(id);
    const node = nodes.find((item) => item.id === id);
    const deps = (node?.depends_on ?? []).filter((dep) => ids.has(dep));
    const level =
      deps.length === 0 ? 0 : Math.max(...deps.map(levelOf)) + 1;
    visiting.delete(id);
    levels.set(id, level);
    return level;
  };

  const byLevel = new Map<number, RoadmapNode[]>();
  for (const node of nodes) {
    const level = levelOf(node.id);
    const bucket = byLevel.get(level) ?? [];
    bucket.push(node);
    byLevel.set(level, bucket);
  }

  const positioned: PositionedNode[] = [];
  for (const [level, bucket] of [...byLevel.entries()].sort(
    (a, b) => a[0] - b[0],
  )) {
    bucket.forEach((node, index) => {
      positioned.push({
        ...node,
        x: PAD + level * (NODE_WIDTH + GAP_X),
        y: PAD + index * (NODE_HEIGHT + GAP_Y),
      });
    });
  }
  return positioned;
}

function edgePath(source: PositionedNode, target: PositionedNode): string {
  const x1 = source.x + NODE_WIDTH;
  const y1 = source.y + NODE_HEIGHT / 2;
  const x2 = target.x;
  const y2 = target.y + NODE_HEIGHT / 2;
  const dx = Math.max(40, (x2 - x1) * 0.5);
  return `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`;
}

export function RoadmapView({ nodes, onOpenAgent }: Props) {
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [dragging, setDragging] = useState(false);
  const dragRef = useRef<{
    pointerId: number;
    startX: number;
    startY: number;
    originX: number;
    originY: number;
  } | null>(null);

  if (nodes.length === 0) {
    return <div className="empty-state">此任务还没有路线图。</div>;
  }

  const positioned = layoutNodes(nodes);
  const byId = new Map(positioned.map((node) => [node.id, node]));
  const width =
    Math.max(...positioned.map((node) => node.x)) + NODE_WIDTH + PAD;
  const height =
    Math.max(...positioned.map((node) => node.y)) + NODE_HEIGHT + PAD;
  const agents = new Map<string, AgentSummary>();
  nodes.forEach((node) =>
    node.agents.forEach((agent) => agents.set(agent.id, agent)),
  );

  const onPointerDown = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (event.button !== 0) return;
    const target = event.target as HTMLElement;
    if (target.closest('button')) return;
    event.currentTarget.setPointerCapture(event.pointerId);
    dragRef.current = {
      pointerId: event.pointerId,
      startX: event.clientX,
      startY: event.clientY,
      originX: pan.x,
      originY: pan.y,
    };
    setDragging(true);
  };

  const onPointerMove = (event: ReactPointerEvent<HTMLDivElement>) => {
    const drag = dragRef.current;
    if (!drag || drag.pointerId !== event.pointerId) return;
    setPan({
      x: drag.originX + (event.clientX - drag.startX),
      y: drag.originY + (event.clientY - drag.startY),
    });
  };

  const endDrag = (event: ReactPointerEvent<HTMLDivElement>) => {
    const drag = dragRef.current;
    if (!drag || drag.pointerId !== event.pointerId) return;
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
    dragRef.current = null;
    setDragging(false);
  };

  return (
    <div
      className={`roadmap-scroll ${dragging ? 'dragging' : ''}`}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={endDrag}
      onPointerCancel={endDrag}
    >
      <div className="roadmap-legend">
        <span className="legend-item legend-pending">待处理</span>
        <span className="legend-item legend-working">进行中</span>
        <span className="legend-item legend-failed">失败</span>
        <span className="legend-item legend-done">已完成</span>
        <span className="roadmap-hint">拖动空白处平移画布</span>
        <button
          type="button"
          className="roadmap-reset"
          onClick={() => setPan({ x: 0, y: 0 })}
        >
          重置视图
        </button>
      </div>
      <div
        className="roadmap-canvas"
        style={{
          width,
          height,
          transform: `translate(${pan.x}px, ${pan.y}px)`,
        }}
      >
        <svg className="roadmap-edges" width={width} height={height}>
          <defs>
            <marker
              id="arrow"
              viewBox="0 0 10 10"
              refX="8"
              refY="5"
              markerWidth="7"
              markerHeight="7"
              orient="auto-start-reverse"
            >
              <path d="M 0 0 L 10 5 L 0 10 z" fill="#4b5563" />
            </marker>
          </defs>
          {positioned.flatMap((node) =>
            node.depends_on.flatMap((depId) => {
              const source = byId.get(depId);
              if (!source) return [];
              return (
                <path
                  key={`${depId}-${node.id}`}
                  d={edgePath(source, node)}
                  className={`roadmap-edge ${node.status === 'failed' ? 'edge-failed' : ''}`}
                  markerEnd="url(#arrow)"
                />
              );
            }),
          )}
        </svg>
        {positioned.map((node) => (
          <NodeCard
            key={node.id}
            node={node}
            x={node.x}
            y={node.y}
            onOpenAgent={onOpenAgent}
          />
        ))}
      </div>
    </div>
  );
}

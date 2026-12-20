import type { RoadmapNode } from '../api/types';

export const NODE_WIDTH = 240;

interface Props {
  node: RoadmapNode;
  x: number;
  y: number;
  onOpenAgent: (agentId: string) => void;
}

function StatusIcon({ status }: { status: RoadmapNode['status'] }) {
  if (status === 'done') {
    return (
      <svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true">
        <path
          fill="none"
          stroke="currentColor"
          strokeWidth="2.4"
          strokeLinecap="round"
          strokeLinejoin="round"
          d="M3 8.5 6.5 12 13 4.5"
        />
      </svg>
    );
  }
  if (status === 'failed') {
    return (
      <svg viewBox="0 0 16 16" width="12" height="12" aria-hidden="true">
        <path
          fill="none"
          stroke="currentColor"
          strokeWidth="2.4"
          strokeLinecap="round"
          d="M3.5 3.5l9 9m0-9-9 9"
        />
      </svg>
    );
  }
  return null;
}

export function NodeCard({ node, x, y, onOpenAgent }: Props) {
  return (
    <div
      className={`node-card status-${node.status}`}
      style={{ left: x, top: y, width: NODE_WIDTH }}
    >
      <div className="node-head">
        <span className="status-icon">
          <StatusIcon status={node.status} />
        </span>
        <span className="node-title">{node.title}</span>
      </div>
      <div className="node-desc">{node.description}</div>
      {node.agents.length > 0 && (
        <div className="node-agents">
          {node.agents.map((agent) => (
            <button
              key={agent.id}
              type="button"
              className={`agent-chip agent-${agent.status}`}
              onClick={() => onOpenAgent(agent.id)}
              title={`打开 ${agent.display_name}（${{idle:'空闲',working:'工作中',paused:'已暂停',failed:'失败',done:'已完成',waiting_input:'等待输入',waiting_human:'等待人类',cancelled:'已取消',max_rounds:'已达轮次上限'}[agent.status] ?? agent.status}）`}
            >
              <span className="agent-dot" />
              {agent.display_name}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

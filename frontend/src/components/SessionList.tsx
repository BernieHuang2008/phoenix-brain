import type { SessionMeta } from '../api/types';
import { formatSessionTime } from '../lib/format';

interface Props {
  sessions: SessionMeta[];
  selectedId: string | null;
  onSelect: (sessionId: string) => void;
}

export function SessionList({ sessions, selectedId, onSelect }: Props) {
  return (
    <div className="session-list">
      <div className="sidebar-heading">
        <span>任务</span>
        <span className="sidebar-count">{sessions.length}</span>
      </div>
      <div className="session-items">
        {sessions.map((session) => (
          <button
            key={session.id}
            type="button"
            className={`session-item ${session.id === selectedId ? 'active' : ''}`}
            onClick={() => onSelect(session.id)}
            title={session.goal || session.title}
          >
            <span className="session-title">{session.title}</span>
            <span className="session-time">
              {formatSessionTime(session.created_at)}
            </span>
          </button>
        ))}
        {sessions.length === 0 && (
          <div className="sidebar-empty">还没有任务</div>
        )}
      </div>
    </div>
  );
}

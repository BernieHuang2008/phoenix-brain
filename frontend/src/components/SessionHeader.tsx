import { useState } from 'react';
import type { AgentSummary, SessionMeta, UsageSummary } from '../api/types';
import { formatSessionTime } from '../lib/format';

interface Props {
  session: SessionMeta;
  leader?: AgentSummary;
  usage?: UsageSummary | null;
  onSave: (input: { title: string; goal: string }) => Promise<void>;
  onOpenAgent?: (agentId: string) => void;
  onCancelSession?: () => Promise<void>;
}

export function SessionHeader({
  session,
  leader,
  usage,
  onSave,
  onOpenAgent,
  onCancelSession,
}: Props) {
  const [editing, setEditing] = useState(false);
  const [title, setTitle] = useState(session.title);
  const [goal, setGoal] = useState(session.goal);
  const [saving, setSaving] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const startEdit = () => {
    setTitle(session.title);
    setGoal(session.goal);
    setError(null);
    setEditing(true);
  };

  const save = async () => {
    if (!title.trim()) {
      setError('标题不能为空');
      return;
    }
    setSaving(true);
    try {
      await onSave({ title: title.trim(), goal: goal.trim() });
      setEditing(false);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSaving(false);
    }
  };

  if (editing) {
    return (
      <div className="session-header editing">
        <div className="session-edit-form">
          <input
            className="text-input"
            value={title}
            onChange={(event) => setTitle(event.target.value)}
            placeholder="标题"
            autoFocus
          />
          <textarea
            className="text-input goal-input"
            value={goal}
            onChange={(event) => setGoal(event.target.value)}
            placeholder="简介"
            rows={2}
          />
          {error && <div className="inline-error">{error}</div>}
        </div>
        <div className="session-edit-actions">
          <button
            type="button"
            className="control-button"
            onClick={() => void save()}
            disabled={saving}
          >
            {saving ? '保存中...' : '保存'}
          </button>
          <button
            type="button"
            className="back-button"
            onClick={() => setEditing(false)}
            disabled={saving}
          >
            取消
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="session-header">
      <div>
        <h1>{session.title}</h1>
        <p>{session.goal || '暂无简介'}</p>
      </div>
      <div className="session-meta">
        {session.project && (
          <span className="tag">项目: {session.project}</span>
        )}
        {session.tags.map((tag) => (
          <span key={tag} className="tag">
            {tag}
          </span>
        ))}
        {usage && usage.calls > 0 && (
          <span
            className="tag cost-tag"
            title={`${usage.calls} calls · prompt ${usage.prompt_tokens} · completion ${usage.completion_tokens} · cache hit ${usage.cache_hit_tokens}${usage.pricing_unknown_calls ? ` · ${usage.pricing_unknown_calls} unpriced` : ''}`}
          >
            ${usage.cost_usd.toFixed(6)}
          </span>
        )}
        {leader && onOpenAgent && (
          <button
            type="button"
            className="leader-chip"
            onClick={() => onOpenAgent(leader.id)}
            title="打开任务负责人"
          >
            负责人 · {leader.display_name}
          </button>
        )}
        <span className="tag muted">
          {formatSessionTime(session.created_at)}
        </span>
        <button type="button" className="back-button small" onClick={startEdit}>
          编辑
        </button>
        {onCancelSession &&
          !['done', 'cancelled', 'failed'].includes(session.status) && (
            <button
              type="button"
              className="danger-button small"
              disabled={cancelling}
              onClick={() => {
                if (!window.confirm('确定要取消此任务及其所有代理吗？')) return;
                setCancelling(true);
                void onCancelSession()
                  .catch((err: unknown) =>
                    setError(err instanceof Error ? err.message : String(err)),
                  )
                  .finally(() => setCancelling(false));
              }}
            >
              {cancelling ? '...' : '取消任务'}
            </button>
          )}
      </div>
    </div>
  );
}

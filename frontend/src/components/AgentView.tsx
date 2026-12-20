import { useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { api } from '../api/client';
import { subscribeRealtime } from '../api/realtime';
import type { AgentDetailResponse, TranscriptEntry } from '../api/types';
import { formatClock } from '../lib/format';

interface Props {
  sessionId: string;
  agentId: string;
  onBack: () => void;
}

const TYPE_LABELS: Record<string, string> = {
  user_message: '你',
  assistant_message: '代理',
  thinking: '思考',
  tool_call: '工具调用',
  tool_result: '工具结果',
  agent_created: '事件',
  agent_status: '状态',
  agent_message: '消息',
  error: '错误',
  container: '容器',
  container_removed: '容器',
  timeout: '超时',
  cancelled: '已取消',
  question_asked: '提问',
  question_answered: '回答',
  dispatch: '调度',
  warning: '警告',
};

const ROLE_LABELS: Record<string, string> = {
  leader: '负责人',
  subagent: '子代理',
  expert: '专家',
};

const STATUS_LABELS: Record<string, string> = {
  idle: '空闲',
  working: '工作中',
  paused: '已暂停',
  failed: '失败',
  done: '已完成',
  waiting_input: '等待输入',
  waiting_human: '等待人类',
  cancelled: '已取消',
  max_rounds: '已达轮次上限',
};

function entryKey(entry: TranscriptEntry): string {
  return `${entry.timestamp}|${entry.type}|${String(entry.tool_call_id ?? '')}|${entry.content.slice(0, 120)}`;
}

function EntryView({ entry }: { entry: TranscriptEntry }) {
  const tool = typeof entry.tool === 'string' ? entry.tool : null;
  const args = entry.args;
  return (
    <div className={`transcript-entry entry-${entry.type}`}>
      <div className="entry-head">
        <span className="entry-type">{TYPE_LABELS[entry.type] ?? entry.type}</span>
        <span className="entry-time">{formatClock(entry.timestamp)}</span>
      </div>
      {tool && <div className="entry-tool">{tool}</div>}
      {args != null && <pre className="entry-pre">{JSON.stringify(args, null, 2)}</pre>}
      {entry.content && <div className="entry-content">{entry.content}</div>}
    </div>
  );
}

export function AgentView({ sessionId, agentId, onBack }: Props) {
  const [detail, setDetail] = useState<AgentDetailResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState('');
  const [sending, setSending] = useState(false);
  const [atBottom, setAtBottom] = useState(true);
  const [hasNewMessages, setHasNewMessages] = useState(false);

  const transcriptRef = useRef<HTMLDivElement | null>(null);
  const autoScrollRef = useRef(true);
  const prevLenRef = useRef(0);

  const load = async () => {
    try {
      const data = await api.getAgent(sessionId, agentId);
      setDetail(data);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  // Reset only when switching to a different agent; periodic refresh must not
  // unmount the transcript or reset the scroll position.
  useEffect(() => {
    setDetail(null);
    setError(null);
    setAtBottom(true);
    setHasNewMessages(false);
    autoScrollRef.current = true;
    prevLenRef.current = 0;
    let alive = true;
    const loadData = async () => {
      try {
        const data = await api.getAgent(sessionId, agentId);
        if (!alive) return;
        setDetail(data);
        setError(null);
      } catch (err) {
        if (alive) setError(err instanceof Error ? err.message : String(err));
      }
    };
    void loadData();
    const timer = window.setInterval(() => void loadData(), 15000);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionId, agentId]);

  // Incremental push updates from the server WebSocket.
  useEffect(() => {
    return subscribeRealtime((event) => {
      if (event.session_id !== sessionId) return;
      if (event.type === 'agent_entry' && event.agent_id === agentId && event.entry) {
        const incoming = event.entry;
        setDetail((prev) => {
          if (!prev) return prev;
          if (prev.transcript.some((entry) => entryKey(entry) === entryKey(incoming))) {
            return prev;
          }
          return { ...prev, transcript: [...prev.transcript, incoming] };
        });
      } else if (
        event.type === 'agent_changed' &&
        event.agent_id === agentId &&
        typeof event.status === 'string'
      ) {
        const status = event.status;
        setDetail((prev) =>
          prev
            ? {
                ...prev,
                agent: { ...prev.agent, status },
                meta: { ...prev.meta, status },
              }
            : prev,
        );
      }
    });
  }, [sessionId, agentId]);

  // Follow new messages only while the user is already at the bottom.
  useEffect(() => {
    const length = detail?.transcript.length ?? 0;
    if (length > prevLenRef.current) {
      if (autoScrollRef.current) {
        window.requestAnimationFrame(() => {
          const el = transcriptRef.current;
          if (el) el.scrollTop = el.scrollHeight;
        });
      } else {
        setHasNewMessages(true);
      }
    }
    prevLenRef.current = length;
  }, [detail?.transcript.length]);

  const handleScroll = () => {
    const el = transcriptRef.current;
    if (!el) return;
    const distance = el.scrollHeight - el.scrollTop - el.clientHeight;
    const nearBottom = distance <= 64;
    autoScrollRef.current = nearBottom;
    setAtBottom(nearBottom);
    if (nearBottom) setHasNewMessages(false);
  };

  const jumpToBottom = (smooth = false) => {
    const el = transcriptRef.current;
    autoScrollRef.current = true;
    setAtBottom(true);
    setHasNewMessages(false);
    if (!el) return;
    if (smooth) {
      el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' });
    } else {
      el.scrollTop = el.scrollHeight;
    }
  };

  const togglePause = async () => {
    if (!detail) return;
    try {
      if (detail.agent.status === 'paused') {
        await api.resumeAgent(sessionId, agentId);
      } else {
        await api.pauseAgent(sessionId, agentId);
      }
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const cancel = async () => {
    try {
      await api.cancelAgent(sessionId, agentId);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const text = message.trim();
    if (!text || sending) return;
    setSending(true);
    try {
      await api.sendMessage(sessionId, agentId, text);
      setMessage('');
      jumpToBottom();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSending(false);
    }
  };

  if (error && !detail) {
    return (
      <div className="agent-view">
        <button type="button" className="back-button" onClick={onBack}>
          返回路线图
        </button>
        <div className="error-banner">{error}</div>
      </div>
    );
  }

  if (!detail) {
    return <div className="empty-state">正在加载代理...</div>;
  }

  const paused = detail.agent.status === 'paused';
  const finished = ['done', 'failed', 'cancelled', 'max_rounds'].includes(detail.agent.status);

  return (
    <div className="agent-view">
      <div className="agent-header">
        <button type="button" className="back-button" onClick={onBack}>
          返回路线图
        </button>
        <div className="agent-identity">
          <span className="agent-name">{detail.agent.display_name}</span>
          <span className={`status-pill pill-${detail.agent.status}`}>
            {STATUS_LABELS[detail.agent.status] ?? detail.agent.status}
          </span>
          <span className="agent-role">{ROLE_LABELS[detail.agent.role] ?? detail.agent.role}</span>
          {detail.agent.role !== 'leader' && (
            <span className="agent-role">
              轮次上限 {detail.meta.max_rounds ?? detail.agent.max_rounds ?? 25}
            </span>
          )}
        </div>
        <button
          type="button"
          className="control-button"
          onClick={() => void togglePause()}
          disabled={finished}
        >
          {paused ? '继续' : '暂停'}
        </button>
        <button
          type="button"
          className="danger-button"
          onClick={() => void cancel()}
          disabled={finished}
        >
          取消
        </button>
      </div>

      {error && <div className="error-banner">{error}</div>}

      <div className="transcript-wrap">
        <div
          className="transcript"
          ref={transcriptRef}
          onScroll={handleScroll}
        >
          {detail.transcript.map((entry, index) => (
            <EntryView key={`${entry.timestamp}-${index}`} entry={entry} />
          ))}
        </div>
        {!atBottom && (
          <button
            type="button"
            className="jump-bottom-button"
            onClick={() => jumpToBottom(true)}
          >
            {hasNewMessages ? '有新消息，回到底部' : '回到底部'}
          </button>
        )}
      </div>

      <form className="message-form" onSubmit={submit}>
        <input
          className="message-input"
          value={message}
          onChange={(event) => setMessage(event.target.value)}
          placeholder={`给 ${detail.agent.display_name} 发送消息...`}
          disabled={sending}
        />
        <button type="submit" className="control-button" disabled={sending || !message.trim()}>
          发送
        </button>
      </form>
    </div>
  );
}

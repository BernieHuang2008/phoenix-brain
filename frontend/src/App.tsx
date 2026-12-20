import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from './api/client';
import { subscribeRealtime } from './api/realtime';
import type {
  FinalReply,
  Health,
  Question,
  SessionDetail,
  SessionMeta,
  UsageSummary,
} from './api/types';
import { ActivityBar } from './components/ActivityBar';
import { AgentView } from './components/AgentView';
import { DispatchBox } from './components/DispatchBox';
import { KnowledgeView } from './components/KnowledgeView';
import { PromptsView } from './components/PromptsView';
import { QuestionPanel } from './components/QuestionPanel';
import { ReplyView } from './components/ReplyView';
import { RoadmapView } from './components/RoadmapView';
import { SessionHeader } from './components/SessionHeader';
import { SessionList } from './components/SessionList';
import { SettingsView } from './components/SettingsView';
import { StatusBar } from './components/StatusBar';

type Page = 'tasks' | 'settings' | 'prompts' | 'knowledge';
type View =
  | { kind: 'session' }
  | { kind: 'agent'; sessionId: string; agentId: string };

export default function App() {
  const [health, setHealth] = useState<Health | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [sessions, setSessions] = useState<SessionMeta[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<SessionDetail | null>(null);
  const [view, setView] = useState<View>({ kind: 'session' });
  const [page, setPage] = useState<Page>('tasks');
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [pendingQuestions, setPendingQuestions] = useState<Question[]>([]);
  const [liveTick, setLiveTick] = useState(0);
  const [sessionTab, setSessionTab] = useState<'roadmap' | 'reply'>('roadmap');
  const [reply, setReply] = useState<FinalReply | null>(null);
  const [usage, setUsage] = useState<UsageSummary | null>(null);
  const replyShownFor = useRef<string | null>(null);

  useEffect(() => {
    let debounceTimer: number | null = null;
    const unsubscribe = subscribeRealtime(() => {
      if (debounceTimer !== null) window.clearTimeout(debounceTimer);
      debounceTimer = window.setTimeout(() => {
        setLiveTick((tick) => tick + 1);
      }, 250);
    });
    return () => {
      unsubscribe();
      if (debounceTimer !== null) window.clearTimeout(debounceTimer);
    };
  }, []);

  const loadHealth = useCallback(async () => {
    try {
      setHealth(await api.health());
      setHealthError(null);
    } catch (err) {
      setHealth(null);
      setHealthError(err instanceof Error ? err.message : String(err));
    }
  }, []);

  useEffect(() => {
    void loadHealth();
    const timer = window.setInterval(() => void loadHealth(), 15000);
    return () => window.clearInterval(timer);
  }, [loadHealth]);

  useEffect(() => {
    let alive = true;
    const load = async () => {
      try {
        const data = await api.listQuestions('pending');
        if (alive) setPendingQuestions(data);
      } catch {
        // ignore polling errors
      }
    };
    void load();
    const timer = window.setInterval(() => void load(), 10000);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, [liveTick]);

  useEffect(() => {
    let alive = true;
    const load = async () => {
      try {
        const data = await api.listSessions();
        if (!alive) return;
        setSessions(data);
        setSelectedId((prev) => prev ?? data[0]?.id ?? null);
      } catch (err) {
        if (alive) setError(err instanceof Error ? err.message : String(err));
      }
    };
    void load();
    const timer = window.setInterval(() => void load(), 15000);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, [liveTick]);

  useEffect(() => {
    if (!selectedId || page !== 'tasks' || view.kind !== 'session') return;
    let alive = true;
    const load = async () => {
      try {
        const data = await api.getSession(selectedId);
        if (!alive) return;
        setDetail(data);
        setError(null);
      } catch (err) {
        if (alive) setError(err instanceof Error ? err.message : String(err));
      }
    };
    void load();
    const timer = window.setInterval(() => void load(), 10000);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, [selectedId, page, view.kind, liveTick]);

  useEffect(() => {
    setSessionTab('roadmap');
    setReply(null);
    setUsage(null);
    replyShownFor.current = null;
  }, [selectedId]);

  useEffect(() => {
    if (!selectedId || page !== 'tasks') {
      setReply(null);
      return;
    }
    let alive = true;
    api
      .getSessionUsage(selectedId)
      .then((data) => {
        if (alive) setUsage(data);
      })
      .catch(() => undefined);
    api
      .getSessionReply(selectedId)
      .then((data) => {
        if (!alive) return;
        setReply(data);
        if (data && replyShownFor.current !== selectedId) {
          replyShownFor.current = selectedId;
          setSessionTab('reply');
        }
      })
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [selectedId, page, liveTick]);

  const openAgent = (agentId: string) => {
    if (!selectedId) return;
    setView({ kind: 'agent', sessionId: selectedId, agentId });
  };

  const selectSession = (sessionId: string) => {
    setPage('tasks');
    setSelectedId(sessionId);
    setView({ kind: 'session' });
  };

  const handleTaskCreated = async (sessionId: string) => {
    try {
      const data = await api.listSessions();
      setSessions(data);
    } catch {
      // ignore refresh errors; polling will retry
    }
    setPage('tasks');
    setView({ kind: 'session' });
    setSelectedId(sessionId);
  };

  const answerQuestion = async (question: Question, answer: string) => {
    await api.answerQuestion(question.session_id, question.id, answer);
    setPendingQuestions(await api.listQuestions('pending'));
  };

  const saveSession = async (input: { title: string; goal: string }) => {
    if (!selectedId) return;
    await api.updateSession(selectedId, input);
    const data = await api.getSession(selectedId);
    setDetail(data);
  };

  const tasksClick = () => {
    if (page === 'tasks') {
      setSidebarOpen((open) => !open);
    } else {
      setPage('tasks');
      setSidebarOpen(true);
    }
  };

  const runningAgents =
    detail?.agents.filter((agent) => agent.status === 'working').length ?? 0;

  return (
    <div className="app-shell">
      <div className="workspace">
        <ActivityBar
          active={page}
          sidebarOpen={sidebarOpen}
          onTasksClick={tasksClick}
          onSettingsClick={() => setPage('settings')}
          onPromptsClick={() => setPage('prompts')}
          onKnowledgeClick={() => setPage('knowledge')}
        />
        {sidebarOpen && (
          <aside className="sidebar">
            <DispatchBox onTaskCreated={(id) => void handleTaskCreated(id)} />
            <SessionList
              sessions={sessions}
              selectedId={selectedId}
              onSelect={selectSession}
            />
          </aside>
        )}
        <main className="editor-area">
          {page === 'tasks' && pendingQuestions.length > 0 && (
            <QuestionPanel
              questions={pendingQuestions}
              onAnswer={answerQuestion}
            />
          )}
          {page === 'settings' ? (
            <SettingsView />
          ) : page === 'prompts' ? (
            <PromptsView />
          ) : page === 'knowledge' ? (
            <KnowledgeView />
          ) : view.kind === 'agent' ? (
            <AgentView
              sessionId={view.sessionId}
              agentId={view.agentId}
              onBack={() => setView({ kind: 'session' })}
            />
          ) : detail ? (
            <>
              <div className="editor-tabbar">
                <button
                  type="button"
                  className={`editor-tab ${sessionTab === 'roadmap' ? 'active' : ''}`}
                  onClick={() => setSessionTab('roadmap')}
                >
                  {detail.session.title} · 路线图
                </button>
                {reply && (
                  <button
                    type="button"
                    className={`editor-tab ${sessionTab === 'reply' ? 'active' : ''}`}
                    onClick={() => setSessionTab('reply')}
                  >
                    最终回复
                  </button>
                )}
              </div>
              <SessionHeader
                key={detail.session.id}
                session={detail.session}
                leader={detail.agents.find((agent) => agent.role === 'leader')}
                usage={usage}
                onSave={saveSession}
                onOpenAgent={openAgent}
                onCancelSession={async () => {
                  if (!selectedId) return;
                  await api.cancelSession(selectedId);
                  setDetail(await api.getSession(selectedId));
                }}
              />
              {error && <div className="error-banner">{error}</div>}
              <div className="editor-body">
                {sessionTab === 'reply' && reply ? (
                  <ReplyView
                    key={detail.session.id}
                    reply={reply}
                    title={detail.session.title}
                  />
                ) : (
                  <RoadmapView
                    key={detail.session.id}
                    nodes={detail.roadmap.nodes}
                    onOpenAgent={openAgent}
                  />
                )}
              </div>
            </>
          ) : (
            <div className="empty-state">
              {error ?? '请从左侧选择一个任务。'}
            </div>
          )}
        </main>
      </div>
      <StatusBar
        health={health}
        runningAgents={runningAgents}
        error={healthError}
      />
    </div>
  );
}

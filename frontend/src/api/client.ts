import type {
  AgentDetailResponse,
  AgentSummary,
  DispatchResult,
  ExpertiseDetail,
  ExpertiseMeta,
  FinalReply,
  Health,
  ModelInput,
  ModelPublic,
  PromptInfo,
  Question,
  SessionDetail,
  SkillDetail,
  SkillEnvResponse,
  SkillMeta,
  SessionMeta,
  TranscriptEntry,
  UsageSummary,
} from './types';

const ACCESS_KEY_STORAGE = 'phoenix_access_key';

export function getAccessKey(): string {
  try {
    return window.localStorage.getItem(ACCESS_KEY_STORAGE) ?? '';
  } catch {
    return '';
  }
}

export function setAccessKey(value: string): void {
  try {
    if (value.trim()) {
      window.localStorage.setItem(ACCESS_KEY_STORAGE, value.trim());
    } else {
      window.localStorage.removeItem(ACCESS_KEY_STORAGE);
    }
  } catch {
    // ignore storage errors
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const key = getAccessKey();
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(key ? { 'X-Access-Key': key } : {}),
  };
  if (init?.headers) {
    const extra = new Headers(init.headers);
    extra.forEach((value, name) => {
      headers[name] = value;
    });
  }
  const res = await fetch(`/api${path}`, {
    ...init,
    headers,
  });
  if (!res.ok) {
    const body = await res.text();
    throw new Error(`${res.status} ${res.statusText}: ${body}`);
  }
  return (await res.json()) as T;
}

export const api = {
  health: () => request<Health>('/health'),
  listSessions: () => request<SessionMeta[]>('/sessions'),
  getSession: (sessionId: string) =>
    request<SessionDetail>(`/sessions/${sessionId}`),
  getSessionReply: (sessionId: string) =>
    request<FinalReply | null>(`/sessions/${sessionId}/reply`),
  getSessionUsage: (sessionId: string) =>
    request<UsageSummary>(`/sessions/${sessionId}/usage`),
  updateSession: (sessionId: string, input: { title?: string; goal?: string }) =>
    request<SessionMeta>(`/sessions/${sessionId}`, {
      method: 'PATCH',
      body: JSON.stringify(input),
    }),
  getAgent: (sessionId: string, agentId: string) =>
    request<AgentDetailResponse>(`/agents/${sessionId}/${agentId}`),
  pauseAgent: (sessionId: string, agentId: string) =>
    request<AgentSummary>(`/agents/${sessionId}/${agentId}/pause`, {
      method: 'POST',
    }),
  resumeAgent: (sessionId: string, agentId: string) =>
    request<AgentSummary>(`/agents/${sessionId}/${agentId}/resume`, {
      method: 'POST',
    }),
  cancelAgent: (sessionId: string, agentId: string) =>
    request<AgentSummary>(`/agents/${sessionId}/${agentId}/cancel`, {
      method: 'POST',
    }),
  cancelSession: (sessionId: string) =>
    request<{ ok: boolean; cancelled_agents: string[] }>(
      `/sessions/${sessionId}/cancel`,
      { method: 'POST' },
    ),
  sendMessage: (sessionId: string, agentId: string, content: string) =>
    request<TranscriptEntry>(`/agents/${sessionId}/${agentId}/messages`, {
      method: 'POST',
      body: JSON.stringify({ content }),
    }),
  listPrompts: () => request<PromptInfo[]>('/prompts'),
  listExpertise: (q?: string) =>
    request<ExpertiseMeta[]>(q ? `/expertise?q=${encodeURIComponent(q)}` : '/expertise'),
  getExpertise: (expertiseId: string) =>
    request<ExpertiseDetail>(`/expertise/${encodeURIComponent(expertiseId)}`),
  createExpertise: (input: {
    id: string;
    name?: string;
    description?: string;
    tags?: string[];
    triggers?: string[];
    project?: string | null;
    guide?: string;
    environment?: Record<string, unknown> | null;
  }) =>
    request<ExpertiseDetail>('/expertise', {
      method: 'POST',
      body: JSON.stringify(input),
    }),
  updateExpertise: (
    expertiseId: string,
    input: {
      name?: string;
      description?: string;
      tags?: string[];
      triggers?: string[];
      project?: string | null;
      guide?: string;
      environment?: Record<string, unknown> | null;
    },
  ) =>
    request<ExpertiseDetail>(`/expertise/${encodeURIComponent(expertiseId)}`, {
      method: 'PATCH',
      body: JSON.stringify(input),
    }),
  deleteExpertise: (expertiseId: string) =>
    request<{ ok: boolean }>(`/expertise/${encodeURIComponent(expertiseId)}`, {
      method: 'DELETE',
    }),
  listSkills: () => request<SkillMeta[]>('/skills'),
  getSkill: (name: string) =>
    request<SkillDetail>(`/skills/${encodeURIComponent(name)}`),
  createSkill: (input: {
    name: string;
    description?: string;
    when_to_use?: string;
    body?: string;
  }) =>
    request<SkillDetail>('/skills', {
      method: 'POST',
      body: JSON.stringify(input),
    }),
  updateSkill: (
    name: string,
    input: { description?: string; when_to_use?: string; body?: string },
  ) =>
    request<SkillDetail>(`/skills/${encodeURIComponent(name)}`, {
      method: 'PATCH',
      body: JSON.stringify(input),
    }),
  deleteSkill: (name: string) =>
    request<{ ok: boolean }>(`/skills/${encodeURIComponent(name)}`, {
      method: 'DELETE',
    }),
  reflectSession: (sessionId: string) =>
    request<Record<string, unknown>>(`/sessions/${sessionId}/reflect`, {
      method: 'POST',
    }),
  dispatch: (message: string, modelId?: string) =>
    request<DispatchResult>('/dispatch', {
      method: 'POST',
      body: JSON.stringify({ message, model_id: modelId ?? null }),
    }),
  listQuestions: (status?: string) =>
    request<Question[]>(status ? `/questions?status=${status}` : '/questions'),
  answerQuestion: (sessionId: string, questionId: string, answer: string) =>
    request<Question>(`/sessions/${sessionId}/questions/${questionId}/answer`, {
      method: 'POST',
      body: JSON.stringify({ answer }),
    }),
  getSkillEnv: () => request<SkillEnvResponse>('/settings/skill-env'),
  updateSkillEnv: (values: Record<string, string>) =>
    request<SkillEnvResponse>('/settings/skill-env', {
      method: 'PUT',
      body: JSON.stringify({ values }),
    }),
  listModels: () => request<ModelPublic[]>('/settings/models'),
  createModel: (input: ModelInput) =>
    request<ModelPublic>('/settings/models', {
      method: 'POST',
      body: JSON.stringify(input),
    }),
  updateModel: (modelId: string, input: Partial<ModelInput>) =>
    request<ModelPublic>(`/settings/models/${modelId}`, {
      method: 'PATCH',
      body: JSON.stringify(input),
    }),
  deleteModel: (modelId: string) =>
    request<{ ok: boolean }>(`/settings/models/${modelId}`, {
      method: 'DELETE',
    }),
};

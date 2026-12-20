export type RoadmapNodeStatus = 'pending' | 'working' | 'failed' | 'done';

export interface SessionMeta {
  id: string;
  title: string;
  goal: string;
  status: string;
  created_at: string;
  updated_at: string;
  project: string | null;
  tags: string[];
}

export interface AgentSummary {
  id: string;
  display_name: string;
  status: string;
  expert_name: string | null;
  role: string;
  node_id?: string | null;
  max_rounds?: number | null;
}

export interface RoadmapNode {
  id: string;
  title: string;
  description: string;
  status: RoadmapNodeStatus;
  agent_ids: string[];
  depends_on: string[];
  position?: { x: number; y: number } | null;
  agents: AgentSummary[];
}

export interface RoadmapView {
  nodes: RoadmapNode[];
}

export interface SessionDetail {
  session: SessionMeta;
  roadmap: RoadmapView;
  agents: AgentSummary[];
}

export interface TranscriptEntry {
  type: string;
  content: string;
  timestamp: string;
  [key: string]: unknown;
}

export interface AgentMeta {
  id: string;
  session_id: string;
  expert_name: string | null;
  role: string;
  status: string;
  created_at: string;
  updated_at: string;
  max_rounds?: number | null;
}

export interface AgentDetailResponse {
  agent: AgentSummary;
  meta: AgentMeta;
  transcript: TranscriptEntry[];
}

export interface Health {
  status: string;
  data_dir: string;
  docker?: boolean;
}

export type ThinkingEffort = 'off' | 'low' | 'medium' | 'high';
export type ModelProvider = 'auto' | 'deepseek' | 'openai';

export interface ModelPublic {
  id: string;
  name: string;
  api_base: string;
  model: string;
  provider: ModelProvider;
  thinking_effort: ThinkingEffort;
  max_tokens: number;
  temperature: number | null;
  enabled: boolean;
  is_default: boolean;
  api_key_set: boolean;
  api_key_hint: string;
  created_at: string;
  updated_at: string;
}

export interface ModelInput {
  name: string;
  api_base: string;
  model: string;
  provider: ModelProvider;
  api_key?: string;
  thinking_effort: ThinkingEffort;
  max_tokens: number;
  temperature: number | null;
  enabled: boolean;
  is_default: boolean;
}

export interface PromptInfo {
  id: string;
  module: string;
  name: string;
  path: string;
  content: string;
  placeholders: string[];
}

export interface Question {
  id: string;
  session_id: string;
  leader_id: string | null;
  agent_id: string | null;
  question: string;
  context: string;
  options: string[];
  blocking: boolean;
  status: 'pending' | 'answered' | 'cancelled';
  answer: string;
  created_at: string;
  answered_at: string | null;
  kind?: string;
  meta?: Record<string, unknown>;
}

export type DispatchResult =
  | { kind: 'chat'; answer: string; model?: string }
  | { kind: 'task'; session: SessionMeta; leader?: { id: string; role: string }; model?: string };

export interface ExpertiseMeta {
  id: string;
  name: string;
  description: string;
  kind: string;
  tags: string[];
  triggers: string[];
  project: string | null;
  created_at: string;
  updated_at: string;
}

export interface ExpertiseDetail extends ExpertiseMeta {
  guide: string;
  environment: Record<string, unknown> | null;
}

export interface SkillMeta {
  name: string;
  description: string;
  when_to_use: string;
  scripts: string[];
  resources: string[];
  updated_at: string;
}

export interface SkillDetail extends SkillMeta {
  body: string;
  raw: string;
}

export interface FinalReply {
  content: string;
  is_html: boolean;
  agent_id: string | null;
  created_at: string;
}


export interface UsageSummary {
  calls: number;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  cache_hit_tokens: number;
  cache_miss_tokens: number;
  reasoning_tokens: number;
  cost_usd: number;
  pricing_unknown_calls: number;
  currency: string;
}


export interface SkillEnvField {
  key: string;
  label: string;
  secret: boolean;
  configured: boolean;
  hint: string;
  value: string | null;
}

export interface SkillEnvResponse {
  fields: SkillEnvField[];
}

import { useEffect, useState } from 'react';
import { api, getAccessKey, setAccessKey } from '../api/client';
import type {
  ModelInput,
  ModelProvider,
  ModelPublic,
  SkillEnvField,
  ThinkingEffort,
} from '../api/types';

interface RowProps {
  model?: ModelPublic;
  draft?: boolean;
  onSave: (input: ModelInput) => Promise<void>;
  onDelete?: () => Promise<void>;
  onCancel?: () => void;
}

const EFFORTS: ThinkingEffort[] = ['off', 'low', 'medium', 'high'];
const PROVIDERS: ModelProvider[] = ['auto', 'deepseek', 'openai'];
const PROVIDER_LABELS: Record<ModelProvider, string> = {
  auto: '自动',
  deepseek: 'DeepSeek',
  openai: 'OpenAI',
};
const EFFORT_LABELS: Record<ThinkingEffort, string> = {
  off: '关闭',
  low: '低',
  medium: '中',
  high: '高',
};

function ModelRow({ model, draft = false, onSave, onDelete, onCancel }: RowProps) {
  const [name, setName] = useState(model?.name ?? '新模型');
  const [apiBase, setApiBase] = useState(
    model?.api_base ?? 'https://api.deepseek.com',
  );
  const [modelName, setModelName] = useState(model?.model ?? 'deepseek-flash');
  const [provider, setProvider] = useState<ModelProvider>(
    model?.provider ?? 'auto',
  );
  const [apiKey, setApiKey] = useState('');
  const [effort, setEffort] = useState<ThinkingEffort>(
    model?.thinking_effort ?? 'medium',
  );
  const [maxTokens, setMaxTokens] = useState(String(model?.max_tokens ?? 4096));
  const [temperature, setTemperature] = useState(
    model?.temperature == null ? '' : String(model.temperature),
  );
  const [enabled, setEnabled] = useState(model?.enabled ?? true);
  const [isDefault, setIsDefault] = useState(model?.is_default ?? false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const save = async () => {
    const input: ModelInput = {
      name: name.trim(),
      api_base: apiBase.trim(),
      model: modelName.trim(),
      provider,
      thinking_effort: effort,
      max_tokens: Number(maxTokens) || 4096,
      temperature: temperature.trim() === '' ? null : Number(temperature),
      enabled,
      is_default: isDefault,
    };
    if (apiKey.trim()) input.api_key = apiKey.trim();
    setSaving(true);
    try {
      await onSave(input);
      setApiKey('');
      setError(null);
      if (draft) onCancel?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSaving(false);
    }
  };

  const remove = async () => {
    if (!onDelete) return;
    setSaving(true);
    try {
      await onDelete();
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setSaving(false);
    }
  };

  const keyPlaceholder = model?.api_key_set
    ? `configured (${model.api_key_hint})`
    : 'sk-...';

  return (
    <div className="model-row-wrap">
      <div className={`model-row ${draft ? 'draft' : ''}`}>
        <input
          className="table-input"
          value={name}
          onChange={(event) => setName(event.target.value)}
          placeholder="显示名称"
        />
        <input
          className="table-input"
          value={apiBase}
          onChange={(event) => setApiBase(event.target.value)}
          placeholder="https://api.deepseek.com"
        />
        <input
          className="table-input"
          value={modelName}
          onChange={(event) => setModelName(event.target.value)}
          placeholder="deepseek-flash"
        />
        <select
          className="table-input"
          value={provider}
          onChange={(event) => setProvider(event.target.value as ModelProvider)}
          title="API 格式"
        >
          {PROVIDERS.map((item) => (
            <option key={item} value={item}>
              {PROVIDER_LABELS[item]}
            </option>
          ))}
        </select>
        <input
          className="table-input"
          type="password"
          value={apiKey}
          onChange={(event) => setApiKey(event.target.value)}
          placeholder={keyPlaceholder}
          autoComplete="off"
        />
        <select
          className="table-input"
          value={effort}
          onChange={(event) => setEffort(event.target.value as ThinkingEffort)}
        >
          {EFFORTS.map((item) => (
            <option key={item} value={item}>
              {EFFORT_LABELS[item]}
            </option>
          ))}
        </select>
        <input
          className="table-input"
          type="number"
          min={-1}
          title="最大 Token，-1 表示不限制"
          value={maxTokens}
          onChange={(event) => setMaxTokens(event.target.value)}
        />
        <input
          className="table-input"
          type="number"
          step={0.1}
          min={0}
          max={2}
          value={temperature}
          onChange={(event) => setTemperature(event.target.value)}
          placeholder="默认"
        />
        <label className="check-cell" title="默认模型">
          <input
            type="checkbox"
            checked={isDefault}
            onChange={(event) => setIsDefault(event.target.checked)}
          />
        </label>
        <label className="check-cell" title="启用">
          <input
            type="checkbox"
            checked={enabled}
            onChange={(event) => setEnabled(event.target.checked)}
          />
        </label>
        <div className="row-actions">
          <button
            type="button"
            className="control-button small"
            onClick={() => void save()}
            disabled={
              saving || !name.trim() || !apiBase.trim() || !modelName.trim()
            }
          >
            {saving ? '...' : draft ? '添加' : '保存'}
          </button>
          {draft ? (
            <button
              type="button"
              className="back-button small"
              onClick={onCancel}
              disabled={saving}
            >
              取消
            </button>
          ) : (
            <button
              type="button"
              className="danger-button small"
              onClick={() => void remove()}
              disabled={saving}
            >
              删除
            </button>
          )}
        </div>
      </div>
      {error && <div className="row-error">{error}</div>}
    </div>
  );
}

export function SettingsView() {
  const [models, setModels] = useState<ModelPublic[]>([]);
  const [adding, setAdding] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [accessKeyInput, setAccessKeyInput] = useState(getAccessKey());
  const [accessSaved, setAccessSaved] = useState(false);
  const [skillFields, setSkillFields] = useState<SkillEnvField[]>([]);
  const [skillDraft, setSkillDraft] = useState<Record<string, string>>({});
  const [skillSaved, setSkillSaved] = useState(false);
  const [skillError, setSkillError] = useState<string | null>(null);

  const load = async () => {
    try {
      setModels(await api.listModels());
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const loadSkillEnv = async () => {
    try {
      const data = await api.getSkillEnv();
      setSkillFields(data.fields);
      setSkillDraft((prev) => {
        const next: Record<string, string> = {};
        for (const field of data.fields) {
          next[field.key] = field.secret
            ? prev[field.key] ?? ''
            : prev[field.key] ?? field.value ?? '';
        }
        return next;
      });
      setSkillError(null);
    } catch (err) {
      setSkillError(err instanceof Error ? err.message : String(err));
    }
  };

  useEffect(() => {
    void load();
    void loadSkillEnv();
  }, []);

  const saveSkillEnv = async () => {
    const values: Record<string, string> = {};
    for (const field of skillFields) {
      const value = (skillDraft[field.key] ?? '').trim();
      if (field.secret) {
        if (value) values[field.key] = value;
      } else {
        values[field.key] = value;
      }
    }
    try {
      const data = await api.updateSkillEnv(values);
      setSkillFields(data.fields);
      setSkillDraft((prev) => {
        const next = { ...prev };
        for (const field of data.fields) {
          if (field.secret) next[field.key] = '';
        }
        return next;
      });
      setSkillSaved(true);
      setSkillError(null);
    } catch (err) {
      setSkillError(err instanceof Error ? err.message : String(err));
    }
  };

  const create = async (input: ModelInput) => {
    await api.createModel(input);
    await load();
  };

  const update = async (modelId: string, input: ModelInput) => {
    await api.updateModel(modelId, input);
    await load();
  };

  const remove = async (modelId: string) => {
    await api.deleteModel(modelId);
    await load();
  };

  return (
    <div className="settings-view">
      <div className="settings-header">
        <div>
          <h1>模型</h1>
          <p>
            用于调度和子代理的 OpenAI / DeepSeek 兼容接口。每一行是一个可选模型。
          </p>
        </div>
        <button
          type="button"
          className="control-button"
          onClick={() => setAdding(true)}
          disabled={adding}
        >
          添加模型
        </button>
      </div>

      <div className="access-card">
        <div>
          <div className="access-title">服务器访问密钥</div>
          <div className="access-hint">
            请求时通过 X-Access-Key 发送。若服务器未设置 ACCESS_KEY 可留空。
          </div>
        </div>
        <div className="access-form">
          <input
            className="table-input"
            type="password"
            value={accessKeyInput}
            onChange={(event) => {
              setAccessKeyInput(event.target.value);
              setAccessSaved(false);
            }}
            placeholder="来自 .env.local 的 ACCESS_KEY"
            autoComplete="off"
          />
          <button
            type="button"
            className="control-button small"
            onClick={() => {
              setAccessKey(accessKeyInput);
              setAccessSaved(true);
            }}
          >
            {accessSaved ? '已保存' : '保存'}
          </button>
        </div>
      </div>

      <div className="access-card skill-env-card">
        <div>
          <div className="access-title">技能密钥与环境变量</div>
          <div className="access-hint">
            在创建代理容器时注入，供 DeepSeek ASR、PaddleOCR 等技能使用。设置 CREDENTIAL_SECRET 后密钥会加密保存。
          </div>
        </div>
        <div className="skill-env-fields">
          {skillFields.map((field) => (
            <label key={field.key} className="skill-env-field">
              <span>{field.label}</span>
              <input
                className="table-input"
                type={field.secret ? 'password' : 'text'}
                value={skillDraft[field.key] ?? ''}
                onChange={(event) => {
                  setSkillDraft({ ...skillDraft, [field.key]: event.target.value });
                  setSkillSaved(false);
                }}
                placeholder={
                  field.secret && field.configured
                    ? `configured (${field.hint})`
                    : field.secret
                      ? 'not configured'
                      : ''
                }
                autoComplete="off"
              />
            </label>
          ))}
          <div className="skill-env-actions">
            <button
              type="button"
              className="control-button small"
              onClick={() => void saveSkillEnv()}
            >
              {skillSaved ? '已保存' : '保存技能密钥'}
            </button>
            {skillError && <span className="inline-error">{skillError}</span>}
          </div>
        </div>
      </div>

      {error && <div className="error-banner">{error}</div>}

      <div className="model-table-scroll">
        <div className="model-table">
          <div className="model-row model-row-head">
            <span>名称</span>
            <span>API 地址</span>
            <span>模型</span>
            <span>接口格式</span>
            <span>API Key</span>
            <span>思考强度</span>
            <span>最大 Token（-1 不限）</span>
            <span>温度</span>
            <span>默认</span>
            <span>启用</span>
            <span>操作</span>
          </div>
          {adding && (
            <ModelRow
              draft
              onSave={create}
              onCancel={() => setAdding(false)}
            />
          )}
          {models.map((model) => (
            <ModelRow
              key={model.id}
              model={model}
              onSave={(input) => update(model.id, input)}
              onDelete={() => remove(model.id)}
            />
          ))}
          {models.length === 0 && !adding && (
            <div className="settings-empty">
              还没有配置模型。添加一个即可启用 AI 调度。
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

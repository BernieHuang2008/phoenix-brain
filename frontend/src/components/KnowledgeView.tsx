import { useCallback, useEffect, useState } from 'react';
import { api } from '../api/client';
import type {
  ExpertiseDetail,
  ExpertiseMeta,
  SkillDetail,
  SkillMeta,
} from '../api/types';

type Tab = 'expertise' | 'skills';

interface ExpertiseForm {
  mode: 'create' | 'edit';
  id: string;
  name: string;
  description: string;
  tags: string;
  triggers: string;
  project: string;
  guide: string;
  environment: string;
}

const splitList = (value: string) =>
  value
    .split(',')
    .map((item) => item.trim())
    .filter(Boolean);

export function KnowledgeView() {
  const [tab, setTab] = useState<Tab>('expertise');
  const [expertise, setExpertise] = useState<ExpertiseMeta[]>([]);
  const [selectedExpertiseId, setSelectedExpertiseId] = useState<string | null>(null);
  const [expertiseDetail, setExpertiseDetail] = useState<ExpertiseDetail | null>(null);
  const [expertiseForm, setExpertiseForm] = useState<ExpertiseForm | null>(null);
  const [skills, setSkills] = useState<SkillMeta[]>([]);
  const [selectedSkillName, setSelectedSkillName] = useState<string | null>(null);
  const [skillDetail, setSkillDetail] = useState<SkillDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const loadAll = useCallback(async () => {
    try {
      const [expertiseData, skillData] = await Promise.all([
        api.listExpertise(),
        api.listSkills(),
      ]);
      setExpertise(expertiseData);
      setSkills(skillData);
      setSelectedExpertiseId((prev) =>
        prev && expertiseData.some((item) => item.id === prev)
          ? prev
          : expertiseData[0]?.id ?? null,
      );
      setSelectedSkillName((prev) =>
        prev && skillData.some((item) => item.name === prev)
          ? prev
          : skillData[0]?.name ?? null,
      );
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  useEffect(() => {
    if (!selectedExpertiseId) {
      setExpertiseDetail(null);
      return;
    }
    api
      .getExpertise(selectedExpertiseId)
      .then(setExpertiseDetail)
      .catch((err: unknown) =>
        setError(err instanceof Error ? err.message : String(err)),
      );
  }, [selectedExpertiseId, expertise]);

  useEffect(() => {
    if (!selectedSkillName) {
      setSkillDetail(null);
      return;
    }
    api
      .getSkill(selectedSkillName)
      .then(setSkillDetail)
      .catch((err: unknown) =>
        setError(err instanceof Error ? err.message : String(err)),
      );
  }, [selectedSkillName, skills]);

  const openNewExpertise = () => {
    setExpertiseForm({
      mode: 'create',
      id: '',
      name: '',
      description: '',
      tags: '',
      triggers: '',
      project: '',
      guide: '',
      environment: '',
    });
  };

  const openEditExpertise = () => {
    if (!expertiseDetail) return;
    setExpertiseForm({
      mode: 'edit',
      id: expertiseDetail.id,
      name: expertiseDetail.name,
      description: expertiseDetail.description,
      tags: expertiseDetail.tags.join(', '),
      triggers: expertiseDetail.triggers.join(', '),
      project: expertiseDetail.project ?? '',
      guide: expertiseDetail.guide,
      environment: expertiseDetail.environment
        ? JSON.stringify(expertiseDetail.environment, null, 2)
        : '',
    });
  };

  const saveExpertise = async () => {
    if (!expertiseForm) return;
    setSaving(true);
    try {
      let environment: Record<string, unknown> | null = null;
      if (expertiseForm.environment.trim()) {
        environment = JSON.parse(expertiseForm.environment) as Record<string, unknown>;
      }
      const base = {
        name: expertiseForm.name.trim() || expertiseForm.id.trim(),
        description: expertiseForm.description.trim(),
        tags: splitList(expertiseForm.tags),
        triggers: splitList(expertiseForm.triggers),
        project: expertiseForm.project.trim() || null,
        guide: expertiseForm.guide,
        environment,
      };
      let saved: ExpertiseDetail;
      if (expertiseForm.mode === 'create') {
        saved = await api.createExpertise({ id: expertiseForm.id.trim(), ...base });
      } else {
        saved = await api.updateExpertise(expertiseForm.id, base);
      }
      setExpertiseForm(null);
      setSelectedExpertiseId(saved.id);
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSaving(false);
    }
  };

  const removeExpertise = async () => {
    if (!expertiseDetail) return;
    if (!window.confirm(`确定删除经验 ${expertiseDetail.id} 吗？`)) return;
    try {
      await api.deleteExpertise(expertiseDetail.id);
      setSelectedExpertiseId(null);
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  return (
    <div className="knowledge-view">
      <div className="settings-header">
        <div>
          <h1>知识库</h1>
          <p>
            从已完成任务中沉淀的经验，以及由 AI 自动生成或修改的技能包。
          </p>
        </div>
        <div className="knowledge-tabs">
          <button
            type="button"
            className={`tab-button ${tab === 'expertise' ? 'active' : ''}`}
            onClick={() => setTab('expertise')}
          >
            经验 ({expertise.length})
          </button>
          <button
            type="button"
            className={`tab-button ${tab === 'skills' ? 'active' : ''}`}
            onClick={() => setTab('skills')}
          >
            技能 ({skills.length})
          </button>
          {tab === 'expertise' && (
            <button type="button" className="control-button small" onClick={openNewExpertise}>
              新建
            </button>
          )}
        </div>
      </div>

      {error && <div className="error-banner">{error}</div>}

      {tab === 'expertise' ? (
        <div className="prompts-body">
          <div className="prompts-list">
            {expertise.map((item) => (
              <button
                key={item.id}
                type="button"
                className={`prompt-item ${item.id === selectedExpertiseId ? 'active' : ''}`}
                onClick={() => {
                  setSelectedExpertiseId(item.id);
                  setExpertiseForm(null);
                }}
              >
                <span className="prompt-module">
                  {item.kind}
                  {item.project ? ` · ${item.project}` : ''}
                </span>
                <span className="prompt-name">{item.name}</span>
                <span className="knowledge-desc">{item.description}</span>
              </button>
            ))}
            {expertise.length === 0 && (
              <div className="sidebar-empty">
                还没有经验。可手动创建，或等待任务结束后自动反思生成。
              </div>
            )}
          </div>
          <div className="prompts-content">
            {expertiseForm ? (
              <div className="editor-form">
                <div className="editor-form-title">
                  {expertiseForm.mode === 'create' ? '新建经验' : `编辑 ${expertiseForm.id}`}
                </div>
                <div className="form-grid">
                  <label className="form-field">
                    <span>ID（领域标识或 P_项目）</span>
                    <input
                      className="table-input"
                      value={expertiseForm.id}
                      disabled={expertiseForm.mode === 'edit'}
                      onChange={(e) =>
                        setExpertiseForm({ ...expertiseForm, id: e.target.value })
                      }
                      placeholder="例如 bluetooth 或 P_phoenix_brain"
                    />
                  </label>
                  <label className="form-field">
                    <span>名称</span>
                    <input
                      className="table-input"
                      value={expertiseForm.name}
                      onChange={(e) =>
                        setExpertiseForm({ ...expertiseForm, name: e.target.value })
                      }
                    />
                  </label>
                  <label className="form-field form-full">
                    <span>描述</span>
                    <input
                      className="table-input"
                      value={expertiseForm.description}
                      onChange={(e) =>
                        setExpertiseForm({ ...expertiseForm, description: e.target.value })
                      }
                    />
                  </label>
                  <label className="form-field">
                    <span>标签（逗号分隔）</span>
                    <input
                      className="table-input"
                      value={expertiseForm.tags}
                      onChange={(e) =>
                        setExpertiseForm({ ...expertiseForm, tags: e.target.value })
                      }
                    />
                  </label>
                  <label className="form-field">
                    <span>触发词（逗号分隔）</span>
                    <input
                      className="table-input"
                      value={expertiseForm.triggers}
                      onChange={(e) =>
                        setExpertiseForm({ ...expertiseForm, triggers: e.target.value })
                      }
                    />
                  </label>
                  <label className="form-field">
                    <span>项目（可选）</span>
                    <input
                      className="table-input"
                      value={expertiseForm.project}
                      onChange={(e) =>
                        setExpertiseForm({ ...expertiseForm, project: e.target.value })
                      }
                    />
                  </label>
                </div>
                <label className="form-field">
                  <span>指南（Markdown）</span>
                  <textarea
                    className="text-input form-textarea"
                    rows={12}
                    value={expertiseForm.guide}
                    onChange={(e) =>
                      setExpertiseForm({ ...expertiseForm, guide: e.target.value })
                    }
                  />
                </label>
                <label className="form-field">
                  <span>默认环境（JSON，可选）</span>
                  <textarea
                    className="text-input form-textarea"
                    rows={5}
                    value={expertiseForm.environment}
                    onChange={(e) =>
                      setExpertiseForm({ ...expertiseForm, environment: e.target.value })
                    }
                    placeholder='{"image":"ubuntu:24.04","packages":["bluez"]}'
                  />
                </label>
                <div className="form-actions">
                  <button
                    type="button"
                    className="control-button small"
                    onClick={() => void saveExpertise()}
                    disabled={saving || !expertiseForm.id.trim()}
                  >
                    {saving ? '保存中...' : '保存'}
                  </button>
                  <button
                    type="button"
                    className="back-button small"
                    onClick={() => setExpertiseForm(null)}
                  >
                    取消
                  </button>
                </div>
              </div>
            ) : expertiseDetail ? (
              <>
                <div className="prompt-detail-head">
                  <div>
                    <div className="prompt-detail-name">{expertiseDetail.name}</div>
                    <div className="prompt-detail-path">{expertiseDetail.id}</div>
                  </div>
                  <div className="prompt-placeholders">
                    {expertiseDetail.tags.map((tag) => (
                      <span key={tag} className="placeholder-chip">
                        {tag}
                      </span>
                    ))}
                    <button type="button" className="back-button small" onClick={openEditExpertise}>
                      编辑
                    </button>
                    <button type="button" className="danger-button small" onClick={() => void removeExpertise()}>
                      删除
                    </button>
                  </div>
                </div>
                <p className="knowledge-description">
                  {expertiseDetail.description || '暂无描述'}
                </p>
                <pre className="prompt-content">
                  {expertiseDetail.guide || '（暂无指南）'}
                </pre>
                <div className="knowledge-section-title">默认环境</div>
                <pre className="prompt-content">
                  {expertiseDetail.environment
                    ? JSON.stringify(expertiseDetail.environment, null, 2)
                    : '（默认最小基线配置）'}
                </pre>
              </>
            ) : (
              <div className="empty-state">请选择一条经验查看。</div>
            )}
          </div>
        </div>
      ) : (
        <div className="prompts-body">
          <div className="prompts-list">
            {skills.map((skill) => (
              <button
                key={skill.name}
                type="button"
                className={`prompt-item ${skill.name === selectedSkillName ? 'active' : ''}`}
                onClick={() => setSelectedSkillName(skill.name)}
              >
                <span className="prompt-module">技能</span>
                <span className="prompt-name">{skill.name}</span>
                <span className="knowledge-desc">{skill.description}</span>
              </button>
            ))}
            {skills.length === 0 && (
              <div className="sidebar-empty">
                还没有技能。AI 会通过反思或工具自动创建和更新技能。
              </div>
            )}
          </div>
          <div className="prompts-content">
            {skillDetail ? (
              <>
                <div className="prompt-detail-head">
                  <div>
                    <div className="prompt-detail-name">{skillDetail.name}</div>
                    <div className="prompt-detail-path">
                      data/skills/{skillDetail.name}/SKILL.md
                    </div>
                  </div>
                  <div className="prompt-placeholders">
                    {skillDetail.scripts.map((script) => (
                      <span key={script} className="placeholder-chip">
                        scripts/{script}
                      </span>
                    ))}
                    {skillDetail.resources.map((resource) => (
                      <span key={resource} className="placeholder-chip">
                        resources/{resource}
                      </span>
                    ))}
                  </div>
                </div>
                <p className="knowledge-description">
                  {skillDetail.description}
                  {skillDetail.when_to_use ? ` — ${skillDetail.when_to_use}` : ''}
                </p>
                <pre className="prompt-content">{skillDetail.body}</pre>
              </>
            ) : (
              <div className="empty-state">请选择一个技能查看。</div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

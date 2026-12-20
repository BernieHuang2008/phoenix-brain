import { useEffect, useState } from 'react';
import { api } from '../api/client';
import type { PromptInfo } from '../api/types';

export function PromptsView() {
  const [prompts, setPrompts] = useState<PromptInfo[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const load = async () => {
      try {
        const data = await api.listPrompts();
        setPrompts(data);
        setSelectedId((prev) => prev ?? data[0]?.id ?? null);
        setError(null);
      } catch (err) {
        setError(err instanceof Error ? err.message : String(err));
      }
    };
    void load();
  }, []);

  const selected = prompts.find((item) => item.id === selectedId) ?? null;

  return (
    <div className="prompts-view">
      <div className="settings-header">
        <div>
          <h1>提示词</h1>
          <p>
            来自各模块 prompts/ 目录的所有提示词，集中展示供审核。
          </p>
        </div>
        <span className="prompt-count">{prompts.length} 个提示词</span>
      </div>

      {error && <div className="error-banner">{error}</div>}

      <div className="prompts-body">
        <div className="prompts-list">
          {prompts.map((prompt) => (
            <button
              key={prompt.id}
              type="button"
              className={`prompt-item ${prompt.id === selectedId ? 'active' : ''}`}
              onClick={() => setSelectedId(prompt.id)}
            >
              <span className="prompt-module">{prompt.module}</span>
              <span className="prompt-name">{prompt.name}</span>
            </button>
          ))}
          {prompts.length === 0 && !error && (
            <div className="sidebar-empty">没有找到提示词</div>
          )}
        </div>

        <div className="prompts-content">
          {selected ? (
            <>
              <div className="prompt-detail-head">
                <div>
                  <div className="prompt-detail-name">{selected.name}</div>
                  <div className="prompt-detail-path">{selected.path}</div>
                </div>
                {selected.placeholders.length > 0 && (
                  <div className="prompt-placeholders">
                    {selected.placeholders.map((key) => (
                      <span key={key} className="placeholder-chip">
                        {`{{${key}}}`}
                      </span>
                    ))}
                  </div>
                )}
              </div>
              <pre className="prompt-content">{selected.content}</pre>
            </>
          ) : (
            <div className="empty-state">请选择一个提示词查看。</div>
          )}
        </div>
      </div>
    </div>
  );
}

interface Props {
  active: 'tasks' | 'settings' | 'prompts' | 'knowledge';
  sidebarOpen: boolean;
  onTasksClick: () => void;
  onSettingsClick: () => void;
  onPromptsClick: () => void;
  onKnowledgeClick: () => void;
}

export function ActivityBar({
  active,
  sidebarOpen,
  onTasksClick,
  onSettingsClick,
  onPromptsClick,
  onKnowledgeClick,
}: Props) {
  return (
    <nav className="activity-bar" aria-label="导航">
      <button
        type="button"
        className={`activity-button ${active === 'tasks' && sidebarOpen ? 'active' : ''}`}
        title="任务"
        aria-label="任务"
        onClick={onTasksClick}
      >
        <svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true">
          <path
            fill="currentColor"
            d="M4 5h16v2H4V5zm0 6h10v2H4v-2zm0 6h16v2H4v-2zm13-7.5 1.8 1.8 3.2-3.4 1.4 1.4-4.6 4.8-3.2-3.2 1.4-1.4z"
          />
        </svg>
      </button>
      <button
        type="button"
        className={`activity-button ${active === 'prompts' ? 'active' : ''}`}
        title="提示词"
        aria-label="提示词"
        onClick={onPromptsClick}
      >
        <svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true">
          <path
            fill="currentColor"
            d="M5 4h14a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1zm1 2v12h12V6H6zm2 2h8v1.6H8V8zm0 3h8v1.6H8V11zm0 3h5v1.6H8V14z"
          />
        </svg>
      </button>
      <button
        type="button"
        className={`activity-button ${active === 'knowledge' ? 'active' : ''}`}
        title="知识库"
        aria-label="知识库"
        onClick={onKnowledgeClick}
      >
        <svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true">
          <path
            fill="currentColor"
            d="M5 4h6a3 3 0 0 1 3 3v12a3 3 0 0 0-3-3H5V4zm14 0h-5v12h5V4zM5 20h6v-2H5v2zm9-2v2h5v-2h-5z"
          />
        </svg>
      </button>
      <button
        type="button"
        className={`activity-button ${active === 'settings' ? 'active' : ''}`}
        title="设置"
        aria-label="设置"
        onClick={onSettingsClick}
      >
        <svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true">
          <path
            fill="currentColor"
            d="M19.4 13a7.8 7.8 0 0 0 .1-1 7.8 7.8 0 0 0-.1-1l2-1.6a.5.5 0 0 0 .1-.6l-1.9-3.3a.5.5 0 0 0-.6-.2l-2.4 1a7.3 7.3 0 0 0-1.7-1l-.4-2.6a.5.5 0 0 0-.5-.4h-3.8a.5.5 0 0 0-.5.4l-.4 2.6a7.3 7.3 0 0 0-1.7 1l-2.4-1a.5.5 0 0 0-.6.2L2.5 8.8a.5.5 0 0 0 .1.6L4.6 11a7.8 7.8 0 0 0 0 2l-2 1.6a.5.5 0 0 0-.1.6l1.9 3.3a.5.5 0 0 0 .6.2l2.4-1a7.3 7.3 0 0 0 1.7 1l.4 2.6a.5.5 0 0 0 .5.4h3.8a.5.5 0 0 0 .5-.4l.4-2.6a7.3 7.3 0 0 0 1.7-1l2.4 1a.5.5 0 0 0 .6-.2l1.9-3.3a.5.5 0 0 0-.1-.6L19.4 13zM12 15.5A3.5 3.5 0 1 1 12 8.5a3.5 3.5 0 0 1 0 7z"
          />
        </svg>
      </button>
    </nav>
  );
}

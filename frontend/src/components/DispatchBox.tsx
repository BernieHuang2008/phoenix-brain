import { useState } from 'react';
import type { FormEvent, KeyboardEvent } from 'react';
import { api } from '../api/client';

interface Props {
  onTaskCreated: (sessionId: string) => void;
}

export function DispatchBox({ onTaskCreated }: Props) {
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [answer, setAnswer] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const runDispatch = async () => {
    const text = message.trim();
    if (!text || busy) return;
    setBusy(true);
    setError(null);
    try {
      const result = await api.dispatch(text);
      if (result.kind === 'chat') {
        setAnswer(result.answer);
        setMessage('');
      } else {
        setAnswer(null);
        setMessage('');
        onTaskCreated(result.session.id);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    void runDispatch();
  };

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === 'Enter' && (event.metaKey || event.ctrlKey)) {
      event.preventDefault();
      void runDispatch();
    }
  };

  return (
    <div className="dispatch-box">
      <form className="dispatch-form" onSubmit={submit}>
        <textarea
          className="dispatch-input"
          value={message}
          onChange={(event) => setMessage(event.target.value)}
          placeholder="派发任务或提问..."
          rows={2}
          disabled={busy}
          onKeyDown={onKeyDown}
        />
        <button
          type="submit"
          className="control-button small"
          disabled={busy || !message.trim()}
        >
          {busy ? '...' : '派发'}
        </button>
      </form>
      {answer && (
        <div className="dispatch-answer">
          <div className="dispatch-answer-head">
            <span>快速回答</span>
            <button
              type="button"
              className="dispatch-close"
              onClick={() => setAnswer(null)}
            >
              ×
            </button>
          </div>
          {answer}
        </div>
      )}
      {error && <div className="row-error">{error}</div>}
    </div>
  );
}

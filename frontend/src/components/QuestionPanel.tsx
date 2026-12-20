import { useState } from 'react';
import type { Question } from '../api/types';

interface Props {
  questions: Question[];
  onAnswer: (question: Question, answer: string) => Promise<void>;
}

function QuestionCard({
  question,
  onAnswer,
}: {
  question: Question;
  onAnswer: (question: Question, answer: string) => Promise<void>;
}) {
  const [text, setText] = useState('');
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (answer: string) => {
    const cleaned = answer.trim();
    if (!cleaned || sending) return;
    setSending(true);
    try {
      await onAnswer(question, cleaned);
      setText('');
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSending(false);
    }
  };

  return (
    <div className="question-card">
      <div className="question-head">
        <span className="question-label">
          {question.kind === 'host_mount_request'
            ? '宿主机挂载授权请求'
            : '任务负责人提问'}
        </span>
        <span className={`question-badge ${question.blocking ? 'blocking' : ''}`}>
          {question.blocking ? '阻塞' : '非阻塞'}
        </span>
      </div>
      <div className="question-text">{question.question}</div>
      {question.context && <div className="question-context">{question.context}</div>}
      {question.options.length > 0 && (
        <div className="question-options">
          {question.options.map((option) => (
            <button
              key={option}
              type="button"
              className="option-button"
              disabled={sending}
              onClick={() => void submit(option)}
            >
              {option}
            </button>
          ))}
        </div>
      )}
      <form
        className="question-form"
        onSubmit={(event) => {
          event.preventDefault();
          void submit(text);
        }}
      >
        <input
          className="message-input"
          value={text}
          onChange={(event) => setText(event.target.value)}
          placeholder="输入你的回答..."
          disabled={sending}
        />
        <button
          type="submit"
          className="control-button small"
          disabled={sending || !text.trim()}
        >
          {sending ? '发送中...' : '回答'}
        </button>
      </form>
      {error && <div className="inline-error">{error}</div>}
    </div>
  );
}

export function QuestionPanel({ questions, onAnswer }: Props) {
  if (questions.length === 0) return null;
  return (
    <div className="question-panel">
      {questions.map((question) => (
        <QuestionCard key={question.id} question={question} onAnswer={onAnswer} />
      ))}
    </div>
  );
}

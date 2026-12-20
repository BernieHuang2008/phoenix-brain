import type { FinalReply } from '../api/types';

interface Props {
  reply: FinalReply;
  title: string;
}

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function withBase(content: string): string {
  const base = `<base href="${window.location.origin}/">`;
  if (/<head[^>]*>/i.test(content)) {
    return content.replace(/<head[^>]*>/i, (match) => `${match}${base}`);
  }
  if (/<html[^>]*>/i.test(content)) {
    return content.replace(/<html[^>]*>/i, (match) => `${match}<head>${base}</head>`);
  }
  return `<!DOCTYPE html><html><head><meta charset="utf-8">${base}</head><body>${content}</body></html>`;
}

function buildDocument(reply: FinalReply): string {
  if (reply.is_html) return withBase(reply.content);
  const body = `<pre style="white-space:pre-wrap;word-break:break-word;font-family:ui-monospace,monospace;font-size:13px;line-height:1.6;padding:16px;color:#ddd;background:#1e1e1e;margin:0;">${escapeHtml(reply.content)}</pre>`;
  return withBase(`<!DOCTYPE html><html><head><meta charset="utf-8"><style>body{margin:0;background:#1e1e1e;}</style></head><body>${body}</body></html>`);
}

export function ReplyView({ reply, title }: Props) {
  const documentHtml = buildDocument(reply);

  const download = () => {
    const blob = new Blob([documentHtml], { type: 'text/html;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    const safeTitle = title.replace(/[^\w\u4e00-\u9fff-]+/g, '_').slice(0, 40) || 'reply';
    anchor.href = url;
    anchor.download = `${safeTitle}-reply.html`;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="reply-view">
      <div className="reply-toolbar">
        <div>
          <span className="reply-title">最终回复</span>
          <span className="reply-meta">
            以 {reply.is_html ? 'HTML' : '文本'} 预览
          </span>
        </div>
        <button type="button" className="control-button small" onClick={download}>
          下载 HTML
        </button>
      </div>
      <iframe
        className="reply-frame"
        title="最终回复"
        sandbox="allow-scripts allow-forms allow-popups allow-downloads"
        srcDoc={documentHtml}
      />
    </div>
  );
}

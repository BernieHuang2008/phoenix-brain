import type { Health } from '../api/types';

interface Props {
  health: Health | null;
  runningAgents: number;
  error: string | null;
}

export function StatusBar({ health, runningAgents, error }: Props) {
  return (
    <footer className="status-bar">
      <span className={`status-dot ${health ? 'online' : 'offline'}`} />
      <span>{health ? '后端已连接' : error ? '后端离线' : '连接中...'}</span>
      <span className="status-gap" />
      <span>{runningAgents} 个运行中</span>
      {health && (
        <span className={`docker-status ${health.docker === false ? 'offline' : 'online'}`}>
          Docker {health.docker === false ? '未连接' : '正常'}
        </span>
      )}
      {health && <span className="status-data">{health.data_dir}</span>}
    </footer>
  );
}

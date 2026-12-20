import { getAccessKey } from './client';
import type { TranscriptEntry } from './types';

export interface RealtimeEvent {
  type: string;
  session_id?: string;
  agent_id?: string;
  status?: string;
  entry?: TranscriptEntry;
  [key: string]: unknown;
}

type Listener = (event: RealtimeEvent) => void;

const listeners = new Set<Listener>();
let socket: WebSocket | null = null;
let reconnectTimer: number | null = null;
let started = false;

function connect() {
  if (socket && (socket.readyState === WebSocket.OPEN || socket.readyState === WebSocket.CONNECTING)) {
    return;
  }
  const proto = window.location.protocol === 'https:' ? 'wss' : 'ws';
  const key = getAccessKey();
  const query = key ? `?key=${encodeURIComponent(key)}` : '';
  const url = `${proto}://${window.location.host}/api/ws${query}`;
  const ws = new WebSocket(url);
  socket = ws;
  ws.onmessage = (event) => {
    let data: RealtimeEvent;
    try {
      data = JSON.parse(String(event.data)) as RealtimeEvent;
    } catch {
      return;
    }
    if (data.type === 'pong') return;
    for (const listener of [...listeners]) {
      try {
        listener(data);
      } catch {
        // ignore listener errors
      }
    }
  };
  ws.onclose = () => {
    if (socket === ws) socket = null;
    if (listeners.size === 0) return;
    if (reconnectTimer !== null) window.clearTimeout(reconnectTimer);
    reconnectTimer = window.setTimeout(() => {
      reconnectTimer = null;
      connect();
    }, 3000);
  };
  ws.onerror = () => {
    ws.close();
  };
}

export function subscribeRealtime(listener: Listener): () => void {
  listeners.add(listener);
  if (!started) {
    started = true;
    connect();
  } else if (!socket) {
    connect();
  }
  return () => {
    listeners.delete(listener);
    if (listeners.size === 0 && reconnectTimer !== null) {
      window.clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
  };
}

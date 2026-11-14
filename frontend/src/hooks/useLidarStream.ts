import { useState, useEffect, useRef, useCallback } from 'react';
import { LidarState, AppConfig, PortInfo, ProfileSummary, MonitorInfo } from '../types';

export function isMessageStale(
  lastInstance: string | null,
  lastSeq: number,
  newInstance?: string,
  newSeq?: number
): boolean {
  if (!newInstance || typeof newSeq !== 'number') return false;
  if (lastInstance === null || lastInstance !== newInstance) {
    return false; // New instance, not stale
  }
  return newSeq <= lastSeq;
}

export function useLidarStream() {
  const [state, setState] = useState<LidarState | null>(null);
  const [config, setConfig] = useState<AppConfig | null>(null);
  const [presets, setPresets] = useState<string[]>([]);
  const [profiles, setProfiles] = useState<ProfileSummary[]>([]);
  const [isConnected, setIsConnected] = useState(false);
  const [ports, setPorts] = useState<PortInfo[]>([]);
  const [monitors, setMonitors] = useState<MonitorInfo[]>([]);
  const [recordings, setRecordings] = useState<{ filename: string; size: number; path: string }[]>([]);

  const wsRef = useRef<WebSocket | null>(null);
  const reconnectTimeoutRef = useRef<any>(null);
  const lastServerInstanceIdRef = useRef<string | null>(null);
  const lastSeenSeqRef = useRef<number>(-1);
  const connectionIdRef = useRef<number>(0);

  const connect = useCallback(() => {
    connectionIdRef.current += 1;
    const currentConnectionId = connectionIdRef.current;

    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const host = (window.location.port && window.location.port !== '8080')
      ? `${window.location.hostname || '127.0.0.1'}:8080`
      : window.location.host;
    const wsUrl = `${protocol}//${host}/ws`;

    const ws = new WebSocket(wsUrl);
    wsRef.current = ws;

    ws.onopen = () => {
      if (currentConnectionId !== connectionIdRef.current) return;
      setIsConnected(true);
      // Request initial config and port list
      ws.send(JSON.stringify({ action: 'get_config' }));
      ws.send(JSON.stringify({ action: 'list_ports' }));
      ws.send(JSON.stringify({ action: 'list_monitors' }));
      ws.send(JSON.stringify({ action: 'list_recordings' }));
      ws.send(JSON.stringify({ action: 'profile_list' }));
    };

    ws.onmessage = (event) => {
      if (currentConnectionId !== connectionIdRef.current) {
        return; // Zombie connection message, drop!
      }
      try {
        const data = JSON.parse(event.data);
        if (data.type === 'state') {
          const sInstance = data.server_instance_id;
          const seq = data.seq;
          if (sInstance && typeof seq === 'number') {
            if (isMessageStale(lastServerInstanceIdRef.current, lastSeenSeqRef.current, sInstance, seq)) {
              return; // Stale or duplicate message, drop!
            }
            lastServerInstanceIdRef.current = sInstance;
            lastSeenSeqRef.current = seq;
          }
          setState(data as LidarState);
        } else if (data.type === 'init' || data.action === 'get_config') {
          if (data.config) setConfig(data.config);
          if (data.presets) setPresets(data.presets);
          if (data.profiles) setProfiles(data.profiles);
          if (data.monitors) setMonitors(data.monitors);
        } else if (data.action === 'list_monitors') {
          if (data.monitors) setMonitors(data.monitors);
        } else if (data.action === 'list_ports') {
          if (data.ports) setPorts(data.ports);
        } else if (data.action === 'list_recordings') {
          if (data.recordings) setRecordings(data.recordings);
        } else if (data.action === 'set_preset' || data.action === 'update_config') {
          if (data.config) setConfig(data.config);
        } else if (data.action === 'connect_serial' || data.action === 'set_source') {
          if (data.config) setConfig(data.config);
          if (data.state) setState(data.state as LidarState);
        } else if (data.action === 'profile_list' || data.action === 'profile_save' || data.action === 'profile_delete') {
          if (data.profiles) setProfiles(data.profiles);
        } else if (data.action === 'profile_load') {
          if (data.config) setConfig(data.config);
        } else if (data.action === 'cal_accept') {
          if (data.config) setConfig(data.config);
          if (data.profiles) setProfiles(data.profiles);
        }
      } catch (err) {
        console.error('[WS] Parse error:', err);
      }
    };

    ws.onclose = () => {
      if (currentConnectionId !== connectionIdRef.current) return;
      setIsConnected(false);
      reconnectTimeoutRef.current = setTimeout(() => {
        connect();
      }, 1500);
    };

    ws.onerror = () => {
      ws.close();
    };
  }, []);

  useEffect(() => {
    connect();
    return () => {
      if (reconnectTimeoutRef.current) clearTimeout(reconnectTimeoutRef.current);
      if (wsRef.current) wsRef.current.close();
    };
  }, [connect]);

  const sendCommand = useCallback((cmd: Record<string, any>) => {
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify(cmd));
    }
  }, []);

  return {
    state,
    config,
    presets,
    profiles,
    isConnected,
    ports,
    monitors,
    recordings,
    sendCommand,
  };
}

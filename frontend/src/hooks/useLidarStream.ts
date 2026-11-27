import { useState, useEffect, useRef, useCallback } from 'react';
import {
  LidarState,
  AppConfig,
  PortInfo,
  ProfileSummary,
  MonitorInfo,
  SensorMasterCalibration,
  TelemetrySummary,
  UINotification,
} from '../types';

export function isMessageStale(
  lastInstance: string | null,
  lastSeq: number,
  newInstance?: string,
  newSeq?: number
): boolean {
  if (!newInstance || typeof newSeq !== 'number') return false;
  if (lastInstance === null || lastInstance !== newInstance) {
    return false;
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
  const [sensorMaster, setSensorMaster] = useState<SensorMasterCalibration | null>(null);
  const [pointerLogs, setPointerLogs] = useState<any[]>([]);
  const [telemetrySnapshot, setTelemetrySnapshot] = useState<TelemetrySummary | null>(null);
  const [notifications, setNotifications] = useState<UINotification[]>([]);
  const [lastSavedAt, setLastSavedAt] = useState<number | null>(null);
  const [profileWarnings, setProfileWarnings] = useState<string[]>([]);

  const wsRef = useRef<WebSocket | null>(null);
  const reconnectTimeoutRef = useRef<any>(null);
  const lastServerInstanceIdRef = useRef<string | null>(null);
  const lastSeenSeqRef = useRef<number>(-1);
  const connectionIdRef = useRef<number>(0);
  const notifIdRef = useRef<number>(1);

  const pushNotification = useCallback((level: UINotification['level'], message: string) => {
    if (!message) return;
    const id = notifIdRef.current++;
    setNotifications((prev) => [{ id, level, message, timestamp: Date.now() }, ...prev].slice(0, 6));
  }, []);

  const dismissNotification = useCallback((id: number) => {
    setNotifications((prev) => prev.filter((n) => n.id !== id));
  }, []);

  const clearProfileWarnings = useCallback(() => {
    setProfileWarnings([]);
  }, []);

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
      ws.send(JSON.stringify({ action: 'get_config' }));
      ws.send(JSON.stringify({ action: 'list_ports' }));
      ws.send(JSON.stringify({ action: 'list_monitors' }));
      ws.send(JSON.stringify({ action: 'list_recordings' }));
      ws.send(JSON.stringify({ action: 'profile_list' }));
      ws.send(JSON.stringify({ action: 'sensor_master_get' }));
    };

    ws.onmessage = (event) => {
      if (currentConnectionId !== connectionIdRef.current) {
        return;
      }
      try {
        const data = JSON.parse(event.data);
        if (data.type === 'state') {
          const sInstance = data.server_instance_id;
          const seq = data.seq;
          if (sInstance && typeof seq === 'number') {
            if (isMessageStale(lastServerInstanceIdRef.current, lastSeenSeqRef.current, sInstance, seq)) {
              return;
            }
            lastServerInstanceIdRef.current = sInstance;
            lastSeenSeqRef.current = seq;
          }
          setState(data as LidarState);
          return;
        }

        if (data.type === 'init' || data.action === 'get_config') {
          if (data.config) setConfig(data.config);
          if (data.presets) setPresets(data.presets);
          if (data.profiles) setProfiles(data.profiles);
          if (data.monitors) setMonitors(data.monitors);
          return;
        }

        if (data.status === 'error' && data.message) {
          pushNotification('error', data.message);
        }

        if (Array.isArray(data.warnings) && data.warnings.length > 0) {
          if (data.action === 'profile_load') {
            setProfileWarnings(data.warnings);
          }
          data.warnings.forEach((w: string) => pushNotification('warning', w));
        } else if (data.action === 'profile_load' && data.status === 'ok') {
          setProfileWarnings([]);
        }

        const persistingActions = new Set([
          'update_config',
          'set_preset',
          'cal_accept',
          'manual_grid_save',
          'pointer_set_mode',
          'sensor_master_set',
          'profile_save',
          'profile_load',
          'set_dry_run',
          'set_prediction',
        ]);
        if (data.action && persistingActions.has(data.action) && data.status === 'ok') {
          setLastSavedAt(Date.now());
        }

        if (data.action === 'list_monitors' && data.monitors) {
          setMonitors(data.monitors);
        } else if (data.action === 'list_ports' && data.ports) {
          setPorts(data.ports);
        } else if (data.action === 'list_recordings' && data.recordings) {
          setRecordings(data.recordings);
        } else if (data.action === 'sensor_master_get' || data.action === 'sensor_master_set') {
          if (data.calibration) setSensorMaster(data.calibration);
          if (data.config) setConfig(data.config);
          if (data.action === 'sensor_master_set' && data.status === 'ok') {
            pushNotification('success', 'Intrinsic sensor calibration saved.');
          }
        } else if (data.action === 'set_preset' || data.action === 'update_config') {
          if (data.config) setConfig(data.config);
          if (data.manual_grid) {
            setState((prev) => (prev ? { ...prev, manual_grid: data.manual_grid } : prev));
          }
          if (data.action === 'set_preset' && data.status === 'ok') {
            pushNotification('success', `Loaded preset: ${data.config?.preset_name ?? ''}`);
          }
        } else if (data.action === 'connect_serial' || data.action === 'set_source' || data.action === 'disconnect_serial') {
          if (data.config) setConfig(data.config);
          if (data.state) setState(data.state as LidarState);
        } else if (data.action === 'profile_list' || data.action === 'profile_save' || data.action === 'profile_delete') {
          if (data.profiles) setProfiles(data.profiles);
          if (data.config) setConfig(data.config);
          if (data.action === 'profile_save' && data.status === 'ok') {
            pushNotification('success', 'Calibration profile saved to disk.');
          }
        } else if (data.action === 'profile_load') {
          if (data.config) setConfig(data.config);
          if (data.manual_grid) {
            setState((prev) => (prev ? { ...prev, manual_grid: data.manual_grid } : prev));
          }
          if (data.status === 'ok') {
            pushNotification('success', `Loaded profile '${data.profile?.profile_name ?? ''}'.`);
          }
        } else if (data.action === 'cal_accept') {
          if (data.config) setConfig(data.config);
          if (data.profiles) setProfiles(data.profiles);
          if (data.manual_grid) {
            setState((prev) => (prev ? { ...prev, manual_grid: data.manual_grid } : prev));
          }
          if (data.status === 'ok') {
            pushNotification('success', 'Calibration accepted and saved.');
          }
        } else if (
          data.action &&
          (data.action === 'cal_start' ||
            data.action === 'cal_feed_point' ||
            data.action === 'cal_toggle_auto_capture' ||
            data.action === 'cal_retry_point' ||
            data.action === 'cal_cancel' ||
            data.action === 'cal_compute') &&
          data.session
        ) {
          setState((prev) => (prev ? { ...prev, calibration_session: data.session } : prev));
        } else if (data.action === 'bg_clear') {
          if (data.status === 'ok') {
            pushNotification('info', 'Static background baseline cleared.');
          }
        } else if (data.action === 'pointer_set_mode' || data.action === 'pointer_emergency_stop' || data.action === 'pointer_reset_emergency') {
          if (data.config) setConfig(data.config);
          if (data.pointer) {
            setState((prev) => (prev ? { ...prev, pointer: data.pointer } : prev));
          }
        } else if (data.action === 'pointer_get_logs' && data.logs) {
          setPointerLogs(data.logs);
        } else if (data.action === 'get_telemetry' && data.telemetry) {
          setTelemetrySnapshot(data.telemetry);
        } else if (data.action === 'test_udp' && data.message) {
          pushNotification(data.status === 'ok' ? 'success' : 'error', data.message);
        } else if (data.action === 'export_telemetry' && data.status === 'ok') {
          pushNotification('success', `Telemetry exported to ${data.path}`);
        } else if (data.action && data.action.startsWith('manual_grid_') && data.manual_grid) {
          setState((prev) => (prev ? { ...prev, manual_grid: data.manual_grid } : prev));
          if (data.action === 'manual_grid_save' && data.status === 'ok') {
            pushNotification('success', 'Fine-tuning grid offsets saved.');
          }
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
  }, [pushNotification]);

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
    sensorMaster,
    pointerLogs,
    telemetrySnapshot,
    notifications,
    lastSavedAt,
    profileWarnings,
    dismissNotification,
    clearProfileWarnings,
    sendCommand,
  };
}

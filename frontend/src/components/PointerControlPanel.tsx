import React, { useState, useEffect } from 'react';
import { LidarState, PointerState, AppConfig } from '../types';
import {
  MousePointer,
  AlertOctagon,
  ShieldCheck,
  ShieldAlert,
  Play,
  Pause,
  Sliders,
  Activity,
  CheckCircle,
  RotateCcw,
  Zap,
} from 'lucide-react';

interface PointerControlPanelProps {
  state: LidarState | null;
  config?: AppConfig | null;
  onSendCommand: (cmd: Record<string, any>) => void;
}

export const PointerControlPanel: React.FC<PointerControlPanelProps> = ({ state, config, onSendCommand }) => {
  const pointer: PointerState | undefined = state?.pointer;

  const [smoothing, setSmoothing] = useState<number>(0.35);
  const [speed, setSpeed] = useState<number>(1.0);
  const [dwellSec, setDwellSec] = useState<number>(0.8);
  const [deadZone, setDeadZone] = useState<number>(12);
  const [allowEdge, setAllowEdge] = useState<boolean>(false);

  useEffect(() => {
    if (config && config.outputs) {
      if (config.outputs.mouse_smoothing_factor !== undefined) setSmoothing(config.outputs.mouse_smoothing_factor);
      if (config.outputs.mouse_pointer_speed !== undefined) setSpeed(config.outputs.mouse_pointer_speed);
      if (config.outputs.mouse_dwell_duration_sec !== undefined) setDwellSec(config.outputs.mouse_dwell_duration_sec);
      if (config.outputs.mouse_edge_dead_zone_px !== undefined) setDeadZone(config.outputs.mouse_edge_dead_zone_px);
    }
  }, [config]);

  const handleTogglePointer = (enabled: boolean) => {
    onSendCommand({
      action: 'pointer_set_mode',
      pointer_enabled: enabled,
    });
  };

  const handleToggleClick = (enabled: boolean) => {
    onSendCommand({
      action: 'pointer_set_mode',
      click_enabled: enabled,
    });
  };

  const handleToggleSafeMode = (safe: boolean) => {
    onSendCommand({
      action: 'pointer_set_mode',
      safe_test_mode: safe,
    });
  };

  const handleEmergencyStop = () => {
    onSendCommand({ action: 'pointer_emergency_stop', reason: 'Operator UI Emergency Button' });
  };

  const handleResetEmergency = () => {
    onSendCommand({ action: 'pointer_reset_emergency' });
  };

  const handleApplySettings = () => {
    onSendCommand({
      action: 'pointer_set_mode',
      smoothing_factor: smoothing,
      pointer_speed: speed,
      dwell_duration_sec: dwellSec,
      edge_dead_zone_px: deadZone,
      allow_edge_clicks: allowEdge,
    });
  };

  const getStateBadgeColor = (st?: string) => {
    switch (st) {
      case 'HOVERING': return '#38bdf8';
      case 'CANDIDATE': return '#f59e0b';
      case 'PRESSED': return '#00ffaa';
      case 'DRAGGING': return '#a855f7';
      case 'RELEASED': return '#94a3b8';
      case 'STALE': return '#f97316';
      case 'BLOCKED': return '#f43f5e';
      default: return 'var(--text-tertiary)';
    }
  };

  return (
    <div style={{ maxWidth: 1080, margin: '0 auto', padding: '0 24px' }}>
      {/* Top Banner: Prominent Emergency Stop & Safety Notice */}
      <div
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          backgroundColor: pointer?.emergency_stop ? 'rgba(244, 63, 94, 0.2)' : 'var(--bg-surface)',
          padding: '20px 28px',
          borderRadius: 12,
          border: `2px solid ${pointer?.emergency_stop ? '#f43f5e' : 'var(--border-subtle)'}`,
          marginBottom: 24,
        }}
      >
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <AlertOctagon size={24} color={pointer?.emergency_stop ? '#f43f5e' : '#f59e0b'} />
            <h2 style={{ fontSize: 20, fontWeight: 800 }}>
              {pointer?.emergency_stop ? 'EMERGENCY STOP ENGAGED' : 'Windows Pointer & Touch Interaction'}
            </h2>
          </div>
          <p style={{ fontSize: 13, color: 'var(--text-secondary)', marginTop: 4 }}>
            {pointer?.emergency_stop
              ? 'Pointer output and click generation are frozen. Press Reset to restore normal operator controls.'
              : 'Maps calibrated screen coordinates to Windows desktop cursor. Pointer and clicks are disabled by default for safety.'}
          </p>
        </div>

        {pointer?.emergency_stop ? (
          <button
            onClick={handleResetEmergency}
            style={{
              padding: '12px 24px',
              backgroundColor: '#10b981',
              borderRadius: 8,
              color: '#fff',
              fontSize: 14,
              fontWeight: 800,
              display: 'flex',
              alignItems: 'center',
              gap: 8,
            }}
          >
            <RotateCcw size={18} /> Reset Emergency Stop
          </button>
        ) : (
          <button
            onClick={handleEmergencyStop}
            title="Press ESC or F12 anytime to trigger emergency stop"
            style={{
              padding: '14px 28px',
              backgroundColor: '#f43f5e',
              borderRadius: 8,
              color: '#fff',
              fontSize: 15,
              fontWeight: 900,
              letterSpacing: '0.04em',
              display: 'flex',
              alignItems: 'center',
              gap: 10,
              boxShadow: '0 0 20px rgba(244, 63, 94, 0.4)',
            }}
          >
            <AlertOctagon size={20} /> EMERGENCY STOP [ESC]
          </button>
        )}
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: '1.1fr 1fr', gap: 24 }}>
        {/* Left Column: Safety Master Switches & Live State */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
          {/* Master Toggles Card */}
          <div
            style={{
              backgroundColor: 'var(--bg-surface)',
              padding: 24,
              borderRadius: 12,
              border: '1px solid var(--border-subtle)',
              display: 'flex',
              flexDirection: 'column',
              gap: 16,
            }}
          >
            <h3 style={{ fontSize: 16, fontWeight: 700 }}>Master Operating Switches</h3>

            {/* Pointer Enable */}
            <div
              style={{
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                padding: 14,
                backgroundColor: 'var(--bg-base)',
                borderRadius: 8,
              }}
            >
              <div>
                <span style={{ fontWeight: 600, fontSize: 14 }}>Enable Pointer Movement</span>
                <p style={{ fontSize: 11, color: 'var(--text-tertiary)', marginTop: 2 }}>
                  Controls Windows cursor position using calibrated touch plane.
                </p>
              </div>
              <input
                type="checkbox"
                checked={pointer?.pointer_enabled || false}
                disabled={pointer?.emergency_stop}
                onChange={(e) => handleTogglePointer(e.target.checked)}
                style={{ width: 20, height: 20, cursor: 'pointer' }}
              />
            </div>

            {/* Click Generation Enable */}
            <div
              style={{
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                padding: 14,
                backgroundColor: 'var(--bg-base)',
                borderRadius: 8,
              }}
            >
              <div>
                <span style={{ fontWeight: 600, fontSize: 14 }}>Enable Click & Drag Generation</span>
                <p style={{ fontSize: 11, color: 'var(--text-tertiary)', marginTop: 2 }}>
                  Generates left-click events when hand dwells on an interactive element.
                </p>
              </div>
              <input
                type="checkbox"
                checked={pointer?.click_enabled || false}
                disabled={pointer?.emergency_stop}
                onChange={(e) => handleToggleClick(e.target.checked)}
                style={{ width: 20, height: 20, cursor: 'pointer' }}
              />
            </div>

            {/* Safe Test Mode Toggle */}
            <div
              style={{
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                padding: 14,
                backgroundColor: pointer?.safe_test_mode ? 'rgba(56, 189, 248, 0.08)' : 'rgba(245, 158, 11, 0.08)',
                border: `1px solid ${pointer?.safe_test_mode ? '#38bdf8' : '#f59e0b'}`,
                borderRadius: 8,
              }}
            >
              <div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                  {pointer?.safe_test_mode ? (
                    <ShieldCheck size={16} color="#38bdf8" />
                  ) : (
                    <ShieldAlert size={16} color="#f59e0b" />
                  )}
                  <span style={{ fontWeight: 700, fontSize: 13, color: pointer?.safe_test_mode ? '#38bdf8' : '#f59e0b' }}>
                    {pointer?.safe_test_mode ? 'Safe Simulation Mode' : 'Live Windows OS Mouse Mode'}
                  </span>
                </div>
                <p style={{ fontSize: 11, color: 'var(--text-secondary)', marginTop: 2 }}>
                  {pointer?.safe_test_mode
                    ? 'Simulates cursor & clicks visually on-screen without moving the Windows desktop cursor.'
                    : 'Dispatches real hardware cursor events to Windows applications.'}
                </p>
              </div>
              <button
                onClick={() => handleToggleSafeMode(!pointer?.safe_test_mode)}
                style={{
                  padding: '6px 12px',
                  borderRadius: 6,
                  fontSize: 11,
                  fontWeight: 700,
                  backgroundColor: pointer?.safe_test_mode ? '#38bdf8' : '#f59e0b',
                  color: '#000',
                }}
              >
                {pointer?.safe_test_mode ? 'Go Live' : 'Test Mode'}
              </button>
            </div>
          </div>

          {/* Live Interaction Status Card */}
          <div
            style={{
              backgroundColor: 'var(--bg-surface)',
              padding: 24,
              borderRadius: 12,
              border: '1px solid var(--border-subtle)',
              display: 'flex',
              flexDirection: 'column',
              gap: 16,
            }}
          >
            <h3 style={{ fontSize: 16, fontWeight: 700 }}>Real-Time Interaction State</h3>

            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
              <span style={{ fontSize: 12, color: 'var(--text-secondary)' }}>Current Gesture Status:</span>
              <div
                style={{
                  padding: '6px 16px',
                  borderRadius: 20,
                  fontSize: 13,
                  fontWeight: 800,
                  backgroundColor: 'rgba(0,0,0,0.4)',
                  color: getStateBadgeColor(pointer?.interaction_state),
                  border: `2px solid ${getStateBadgeColor(pointer?.interaction_state)}`,
                }}
              >
                {pointer?.interaction_state || 'IDLE'}
              </div>
            </div>

            {/* Dwell Progress Bar */}
            <div>
              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11, marginBottom: 4 }}>
                <span style={{ color: 'var(--text-tertiary)' }}>DWELL CLICK PROGRESS</span>
                <span className="mono" style={{ color: '#00ffaa' }}>
                  {Math.round((pointer?.dwell_progress || 0) * 100)}%
                </span>
              </div>
              <div style={{ width: '100%', height: 8, borderRadius: 4, backgroundColor: 'var(--bg-base)', overflow: 'hidden' }}>
                <div
                  style={{
                    width: `${(pointer?.dwell_progress || 0) * 100}%`,
                    height: '100%',
                    backgroundColor: '#00ffaa',
                    transition: 'width 0.05s linear',
                  }}
                />
              </div>
            </div>

            {/* Coordinates & Target */}
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 10 }} className="mono">
              <div style={{ padding: 10, backgroundColor: 'var(--bg-base)', borderRadius: 6 }}>
                <span style={{ fontSize: 10, color: 'var(--text-tertiary)', display: 'block' }}>CURSOR X</span>
                <span style={{ fontSize: 16, fontWeight: 700, color: '#fff' }}>{pointer?.cursor_x ?? 0} px</span>
              </div>
              <div style={{ padding: 10, backgroundColor: 'var(--bg-base)', borderRadius: 6 }}>
                <span style={{ fontSize: 10, color: 'var(--text-tertiary)', display: 'block' }}>CURSOR Y</span>
                <span style={{ fontSize: 16, fontWeight: 700, color: '#fff' }}>{pointer?.cursor_y ?? 0} px</span>
              </div>
              <div style={{ padding: 10, backgroundColor: 'var(--bg-base)', borderRadius: 6 }}>
                <span style={{ fontSize: 10, color: 'var(--text-tertiary)', display: 'block' }}>TOTAL CLICKS</span>
                <span style={{ fontSize: 16, fontWeight: 700, color: '#00ffaa' }}>{pointer?.stats.clicks ?? 0}</span>
              </div>
            </div>
          </div>
        </div>

        {/* Right Column: Dynamics Configuration & Interaction Event Logs */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
          {/* Settings Card */}
          <div
            style={{
              backgroundColor: 'var(--bg-surface)',
              padding: 24,
              borderRadius: 12,
              border: '1px solid var(--border-subtle)',
              display: 'flex',
              flexDirection: 'column',
              gap: 16,
            }}
          >
            <h3 style={{ fontSize: 16, fontWeight: 700 }}>Interaction Dynamics & Dead-Zones</h3>

            {/* Dwell Duration */}
            <div>
              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, marginBottom: 4 }}>
                <span>Dwell Hold Duration</span>
                <span className="mono" style={{ color: 'var(--accent-cyan)' }}>{dwellSec.toFixed(2)} sec</span>
              </div>
              <input
                type="range"
                min={0.3}
                max={2.0}
                step={0.05}
                value={dwellSec}
                onChange={(e) => setDwellSec(parseFloat(e.target.value))}
                style={{ width: '100%' }}
              />
            </div>

            {/* Smoothing Factor */}
            <div>
              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, marginBottom: 4 }}>
                <span>Pointer Smoothing</span>
                <span className="mono" style={{ color: 'var(--accent-cyan)' }}>{smoothing.toFixed(2)}</span>
              </div>
              <input
                type="range"
                min={0.05}
                max={0.9}
                step={0.05}
                value={smoothing}
                onChange={(e) => setSmoothing(parseFloat(e.target.value))}
                style={{ width: '100%' }}
              />
            </div>

            {/* Edge Dead Zone */}
            <div>
              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, marginBottom: 4 }}>
                <span>Screen Edge Dead-Zone Margin</span>
                <span className="mono" style={{ color: 'var(--accent-cyan)' }}>{deadZone} px</span>
              </div>
              <input
                type="range"
                min={0}
                max={40}
                step={2}
                value={deadZone}
                onChange={(e) => setDeadZone(parseInt(e.target.value))}
                style={{ width: '100%' }}
              />
            </div>

            <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12, cursor: 'pointer' }}>
              <input
                type="checkbox"
                checked={allowEdge}
                onChange={(e) => setAllowEdge(e.target.checked)}
              />
              Allow Clicks in Screen Margins (Caution: may trigger Windows taskbar/edges)
            </label>

            <button
              onClick={handleApplySettings}
              style={{
                marginTop: 8,
                padding: '10px 16px',
                borderRadius: 8,
                fontSize: 13,
                fontWeight: 600,
                backgroundColor: 'var(--bg-surface-active)',
                border: '1px solid var(--border-strong)',
                color: '#fff',
              }}
            >
              Apply Pointer Settings
            </button>
          </div>

          {/* Real-Time Event Log */}
          <div
            style={{
              backgroundColor: 'var(--bg-surface)',
              padding: 24,
              borderRadius: 12,
              border: '1px solid var(--border-subtle)',
              display: 'flex',
              flexDirection: 'column',
              gap: 12,
            }}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <h3 style={{ fontSize: 15, fontWeight: 700 }}>Interaction Event Audit Log</h3>
              <span style={{ fontSize: 10, color: 'var(--text-tertiary)' }}>Timestamped</span>
            </div>

            <div
              style={{
                maxHeight: 220,
                overflowY: 'auto',
                display: 'flex',
                flexDirection: 'column',
                gap: 6,
                fontFamily: 'JetBrains Mono',
                fontSize: 11,
              }}
            >
              {pointer?.recent_logs && pointer.recent_logs.length > 0 ? (
                pointer.recent_logs.slice().reverse().map((log, i) => (
                  <div
                    key={i}
                    style={{
                      padding: '6px 10px',
                      borderRadius: 4,
                      backgroundColor: 'var(--bg-base)',
                      display: 'flex',
                      justifyContent: 'space-between',
                      alignItems: 'center',
                    }}
                  >
                    <div>
                      <span style={{ color: '#00ffaa', marginRight: 8 }}>[{log.event_type}]</span>
                      <span style={{ color: '#fff' }}>({log.screen_x}, {log.screen_y})</span>
                    </div>
                    <span style={{ color: 'var(--text-tertiary)', fontSize: 10 }}>{log.reason}</span>
                  </div>
                ))
              ) : (
                <div style={{ color: 'var(--text-tertiary)', textAlign: 'center', padding: 14 }}>
                  No interaction events logged yet.
                </div>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};

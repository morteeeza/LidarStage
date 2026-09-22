import React, { useState } from 'react';
import { AppConfig, LidarState } from '../types';
import { Send, MousePointer, ShieldAlert, CheckCircle2, AlertTriangle, Radio } from 'lucide-react';

interface OutputManagerProps {
  config: AppConfig | null;
  state: LidarState | null;
  onUpdateConfig: (cfg: AppConfig) => void;
  onSendCommand: (cmd: Record<string, any>) => void;
}

export const OutputManager: React.FC<OutputManagerProps> = ({
  config,
  state,
  onUpdateConfig,
  onSendCommand,
}) => {
  const [feedback, setFeedback] = useState<string | null>(null);

  if (!config) return null;

  const updateOutput = (key: string, val: any) => {
    const updated = {
      ...config,
      outputs: {
        ...config.outputs,
        [key]: val,
      },
    };
    onUpdateConfig(updated);
    onSendCommand({ action: 'update_config', config: updated });
  };

  const handleTestOsc = () => {
    onSendCommand({ action: 'test_osc' });
    setFeedback('OSC test packet dispatched.');
    setTimeout(() => setFeedback(null), 3000);
  };

  const handleTestUdp = () => {
    onSendCommand({ action: 'test_udp' });
    setFeedback('UDP JSON test packet dispatched.');
    setTimeout(() => setFeedback(null), 3000);
  };

  const handleEmergencyStopMouse = () => {
    updateOutput('mouse_enabled', false);
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 24, maxWidth: 900, margin: '0 auto', padding: 20 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div>
          <h2 style={{ fontSize: 20, fontWeight: 700 }}>Output Routing & Digital Protocols</h2>
          <p style={{ fontSize: 13, color: 'var(--text-secondary)' }}>
            Stream interactive events in real-time to TouchDesigner, Unreal Engine, Unity, and custom stage media.
          </p>
        </div>
        {feedback && (
          <div style={{ padding: '6px 14px', backgroundColor: 'rgba(0,255,170,0.1)', border: '1px solid var(--accent-cyan)', color: 'var(--accent-cyan)', borderRadius: 6, fontSize: 12 }}>
            {feedback}
          </div>
        )}
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: 18 }}>
        {/* 1. OSC Protocol Card */}
        <div style={{ backgroundColor: 'var(--bg-surface)', border: '1px solid var(--border-subtle)', borderRadius: 10, padding: 20 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 14 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <Radio size={18} color="#00ffaa" />
              <h3 style={{ fontSize: 15, fontWeight: 600 }}>OSC (Open Sound Control)</h3>
            </div>
            <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, cursor: 'pointer' }}>
              <input
                type="checkbox"
                checked={config.outputs.osc_enabled}
                onChange={(e) => updateOutput('osc_enabled', e.target.checked)}
              />
              Enable OSC
            </label>
          </div>

          <div style={{ display: 'flex', flexDirection: 'column', gap: 12, fontSize: 13 }}>
            <div>
              <label style={{ display: 'block', fontSize: 11, color: 'var(--text-secondary)', marginBottom: 4 }}>Destination Host</label>
              <input
                type="text"
                value={config.outputs.osc_host}
                onChange={(e) => updateOutput('osc_host', e.target.value)}
                style={{ width: '100%', padding: '8px 10px', backgroundColor: 'var(--bg-surface-active)', border: '1px solid var(--border-strong)', borderRadius: 6, color: '#fff' }}
              />
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: '1fr 2fr', gap: 10 }}>
              <div>
                <label style={{ display: 'block', fontSize: 11, color: 'var(--text-secondary)', marginBottom: 4 }}>Port</label>
                <input
                  type="number"
                  value={config.outputs.osc_port}
                  onChange={(e) => updateOutput('osc_port', parseInt(e.target.value))}
                  style={{ width: '100%', padding: '8px 10px', backgroundColor: 'var(--bg-surface-active)', border: '1px solid var(--border-strong)', borderRadius: 6, color: '#fff' }}
                />
              </div>
              <div>
                <label style={{ display: 'block', fontSize: 11, color: 'var(--text-secondary)', marginBottom: 4 }}>Address Prefix</label>
                <input
                  type="text"
                  value={config.outputs.osc_prefix}
                  onChange={(e) => updateOutput('osc_prefix', e.target.value)}
                  style={{ width: '100%', padding: '8px 10px', backgroundColor: 'var(--bg-surface-active)', border: '1px solid var(--border-strong)', borderRadius: 6, color: '#fff' }}
                />
              </div>
            </div>

            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: 6, paddingTop: 10, borderTop: '1px solid var(--border-subtle)', fontSize: 11 }}>
              <span className="mono" style={{ color: 'var(--text-secondary)' }}>MESSAGES SENT: <strong style={{ color: '#fff' }}>{state?.diagnostics.osc_sent ?? 0}</strong></span>
              <button
                onClick={handleTestOsc}
                style={{ padding: '6px 12px', backgroundColor: 'var(--bg-surface-hover)', border: '1px solid var(--border-strong)', borderRadius: 6, color: '#fff', fontSize: 11, fontWeight: 600 }}
              >
                Send Test OSC
              </button>
            </div>
          </div>
        </div>

        {/* 2. UDP JSON Stream Card */}
        <div style={{ backgroundColor: 'var(--bg-surface)', border: '1px solid var(--border-subtle)', borderRadius: 10, padding: 20 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 14 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <Send size={18} color="#38bdf8" />
              <h3 style={{ fontSize: 15, fontWeight: 600 }}>UDP JSON Stream</h3>
            </div>
            <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, cursor: 'pointer' }}>
              <input
                type="checkbox"
                checked={config.outputs.udp_enabled}
                onChange={(e) => updateOutput('udp_enabled', e.target.checked)}
              />
              Enable UDP
            </label>
          </div>

          <div style={{ display: 'flex', flexDirection: 'column', gap: 12, fontSize: 13 }}>
            <div>
              <label style={{ display: 'block', fontSize: 11, color: 'var(--text-secondary)', marginBottom: 4 }}>Destination Host</label>
              <input
                type="text"
                value={config.outputs.udp_host}
                onChange={(e) => updateOutput('udp_host', e.target.value)}
                style={{ width: '100%', padding: '8px 10px', backgroundColor: 'var(--bg-surface-active)', border: '1px solid var(--border-strong)', borderRadius: 6, color: '#fff' }}
              />
            </div>

            <div>
              <label style={{ display: 'block', fontSize: 11, color: 'var(--text-secondary)', marginBottom: 4 }}>Port</label>
              <input
                type="number"
                value={config.outputs.udp_port}
                onChange={(e) => updateOutput('udp_port', parseInt(e.target.value))}
                style={{ width: '100%', padding: '8px 10px', backgroundColor: 'var(--bg-surface-active)', border: '1px solid var(--border-strong)', borderRadius: 6, color: '#fff' }}
              />
            </div>

            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: 6, paddingTop: 10, borderTop: '1px solid var(--border-subtle)', fontSize: 11 }}>
              <span className="mono" style={{ color: 'var(--text-secondary)' }}>PACKETS SENT: <strong style={{ color: '#fff' }}>{state?.diagnostics.udp_sent ?? 0}</strong></span>
              <button
                onClick={handleTestUdp}
                style={{ padding: '6px 12px', backgroundColor: 'var(--bg-surface-hover)', border: '1px solid var(--border-strong)', borderRadius: 6, color: '#fff', fontSize: 11, fontWeight: 600 }}
              >
                Send Test UDP
              </button>
            </div>
          </div>
        </div>
      </div>

      {/* 3. Windows Mouse Emulation Card */}
      <div style={{ backgroundColor: 'var(--bg-surface)', border: '1px solid var(--border-subtle)', borderRadius: 10, padding: 20 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <MousePointer size={18} color="#f59e0b" />
            <h3 style={{ fontSize: 15, fontWeight: 600 }}>Windows Cursor Control (Safety Protected)</h3>
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
            {config.outputs.mouse_enabled && (
              <button
                onClick={handleEmergencyStopMouse}
                style={{
                  padding: '6px 12px',
                  backgroundColor: '#f43f5e',
                  color: '#fff',
                  borderRadius: 6,
                  fontWeight: 700,
                  fontSize: 11,
                  display: 'flex',
                  alignItems: 'center',
                  gap: 6,
                }}
              >
                <ShieldAlert size={14} /> EMERGENCY STOP
              </button>
            )}
            <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, cursor: 'pointer' }}>
              <input
                type="checkbox"
                checked={config.outputs.mouse_enabled}
                onChange={(e) => updateOutput('mouse_enabled', e.target.checked)}
              />
              Enable Mouse Output
            </label>
          </div>
        </div>

        <p style={{ fontSize: 12, color: 'var(--text-tertiary)', marginBottom: 16 }}>
          Maps primary tracked visitor's normalized coordinate [0..1] directly to the Windows primary display cursor. Disabled on startup by default.
        </p>

        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 16, fontSize: 12 }}>
          <div>
            <label style={{ display: 'block', color: 'var(--text-secondary)', marginBottom: 4 }}>Display Width (px)</label>
            <input
              type="number"
              value={config.outputs.mouse_screen_width}
              onChange={(e) => updateOutput('mouse_screen_width', parseInt(e.target.value))}
              style={{ width: '100%', padding: '8px 10px', backgroundColor: 'var(--bg-surface-active)', border: '1px solid var(--border-strong)', borderRadius: 6, color: '#fff' }}
            />
          </div>
          <div>
            <label style={{ display: 'block', color: 'var(--text-secondary)', marginBottom: 4 }}>Display Height (px)</label>
            <input
              type="number"
              value={config.outputs.mouse_screen_height}
              onChange={(e) => updateOutput('mouse_screen_height', parseInt(e.target.value))}
              style={{ width: '100%', padding: '8px 10px', backgroundColor: 'var(--bg-surface-active)', border: '1px solid var(--border-strong)', borderRadius: 6, color: '#fff' }}
            />
          </div>
          <div style={{ display: 'flex', alignItems: 'center', marginTop: 18 }}>
            <label style={{ display: 'flex', alignItems: 'center', gap: 8, cursor: 'pointer' }}>
              <input
                type="checkbox"
                checked={config.outputs.mouse_click_on_dwell}
                onChange={(e) => updateOutput('mouse_click_on_dwell', e.target.checked)}
              />
              Click Cursor on Dwell Trigger
            </label>
          </div>
        </div>
      </div>

      {/* 4. Live Events Feed Log */}
      <div style={{ backgroundColor: 'var(--bg-surface)', border: '1px solid var(--border-subtle)', borderRadius: 10, padding: 16 }}>
        <h3 style={{ fontSize: 14, fontWeight: 600, marginBottom: 12 }}>Recent Event Activity Log</h3>
        <div style={{ maxHeight: 180, overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: 6 }}>
          {state?.events && state.events.length > 0 ? (
            state.events.slice().reverse().map((ev, i) => (
              <div
                key={i}
                className="mono"
                style={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  padding: '6px 10px',
                  backgroundColor: 'var(--bg-base)',
                  borderRadius: 4,
                  fontSize: 11,
                  borderLeft: `3px solid ${
                    ev.type === 'trigger' ? '#f43f5e' : ev.type === 'enter' ? '#00ffaa' : '#38bdf8'
                  }`,
                }}
              >
                <div>
                  <strong style={{ color: '#fff', marginRight: 8 }}>[{ev.type.toUpperCase()}]</strong>
                  <span>TRACK #{ev.track_id}</span>
                  {ev.dwell_time !== undefined && (
                    <span style={{ color: 'var(--text-tertiary)', marginLeft: 8 }}>
                      dwell: {ev.dwell_time.toFixed(1)}s
                    </span>
                  )}
                </div>
                <span style={{ color: 'var(--text-tertiary)' }}>{ev.time.toFixed(2)}s</span>
              </div>
            ))
          ) : (
            <div style={{ fontSize: 12, color: 'var(--text-tertiary)', padding: 12, textAlign: 'center' }}>
              No discrete zone events recorded yet.
            </div>
          )}
        </div>
      </div>
    </div>
  );
};

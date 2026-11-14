import React, { useState } from 'react';
import { MonitorInfo, DisplayConfig } from '../types';
import { Monitor, ExternalLink, RefreshCw, Tv, AlertCircle, CheckCircle } from 'lucide-react';

interface OutputWindowLauncherProps {
  monitors: MonitorInfo[];
  displayConfig: DisplayConfig | undefined;
  onRefreshMonitors: () => void;
  onUpdateDisplayConfig: (cfg: any) => void;
  onLaunchWindow?: (monitorId?: number) => void;
  onSendCommand?: (cmd: any) => void;
}

export const OutputWindowLauncher: React.FC<OutputWindowLauncherProps> = ({
  monitors,
  displayConfig,
  onRefreshMonitors,
  onUpdateDisplayConfig,
  onLaunchWindow,
  onSendCommand,
}) => {
  const [selectedMonitorId, setSelectedMonitorId] = useState<number>(displayConfig?.output_monitor_id || 0);
  const [windowMode, setWindowMode] = useState<string>(displayConfig?.window_mode || 'BORDERLESS');

  const handleLaunchWindow = () => {
    if (onLaunchWindow) {
      onLaunchWindow(selectedMonitorId);
      return;
    }

    if (onSendCommand) {
      onSendCommand({
        action: 'launch_target_window',
        monitor_id: selectedMonitorId,
        url: window.location.origin + '/?mode=output',
      });
      return;
    }

    const targetMonitor = monitors.find((m) => m.id === selectedMonitorId) || monitors[0];
    const left = targetMonitor ? targetMonitor.left : 0;
    const top = targetMonitor ? targetMonitor.top : 0;
    const width = targetMonitor ? targetMonitor.width : 1920;
    const height = targetMonitor ? targetMonitor.height : 1080;

    const windowFeatures =
      windowMode === 'FULLSCREEN'
        ? `left=${left},top=${top},width=${width},height=${height},fullscreen=yes,menubar=no,toolbar=no,location=no,status=no`
        : `left=${left},top=${top},width=${width},height=${height},menubar=no,toolbar=no,location=no,status=no`;

    try {
      window.open('/?mode=output', 'lidarstage_output', windowFeatures);
    } catch {
      // Ignored if blocked
    }
  };

  return (
    <div
      style={{
        backgroundColor: 'var(--bg-surface)',
        padding: 24,
        borderRadius: 12,
        border: '1px solid var(--border-subtle)',
        display: 'flex',
        flexDirection: 'column',
        gap: 18,
      }}
    >
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div>
          <h3 style={{ fontSize: 16, fontWeight: 700, display: 'flex', alignItems: 'center', gap: 8 }}>
            <Tv size={18} color="#38bdf8" /> Display & Multi-Monitor Output Routing
          </h3>
          <p style={{ fontSize: 12, color: 'var(--text-secondary)', marginTop: 2 }}>
            Run the operator control console on your primary monitor while projecting Stage visuals or calibration targets on the LED wall.
          </p>
        </div>

        <button
          onClick={onRefreshMonitors}
          style={{
            padding: '8px 12px',
            backgroundColor: 'var(--bg-surface-active)',
            border: '1px solid var(--border-subtle)',
            borderRadius: 6,
            color: 'var(--text-secondary)',
            fontSize: 12,
            display: 'flex',
            alignItems: 'center',
            gap: 6,
          }}
        >
          <RefreshCw size={13} /> Detect Monitors
        </button>
      </div>

      {/* Discovered Monitors */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))', gap: 12 }}>
        {monitors.length > 0 ? (
          monitors.map((m) => {
            const isSelected = m.id === selectedMonitorId;
            return (
              <div
                key={m.id}
                onClick={() => {
                  setSelectedMonitorId(m.id);
                  onUpdateDisplayConfig({ output_monitor_id: m.id, output_monitor_name: m.name });
                }}
                style={{
                  padding: 14,
                  borderRadius: 8,
                  backgroundColor: isSelected ? 'rgba(56, 189, 248, 0.12)' : 'var(--bg-base)',
                  border: `1px solid ${isSelected ? '#38bdf8' : 'var(--border-subtle)'}`,
                  cursor: 'pointer',
                }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <span style={{ fontWeight: 700, fontSize: 13, color: isSelected ? '#38bdf8' : '#fff' }}>
                    {m.name || `Display ${m.id + 1}`}
                  </span>
                  {m.is_primary && (
                    <span style={{ fontSize: 9, padding: '2px 6px', borderRadius: 4, backgroundColor: 'rgba(0,255,170,0.15)', color: '#00ffaa' }}>
                      Primary
                    </span>
                  )}
                </div>
                <div style={{ fontSize: 11, color: 'var(--text-tertiary)', marginTop: 6 }} className="mono">
                  {m.width} × {m.height} px ({m.aspect_ratio})
                </div>
                <div style={{ fontSize: 10, color: 'var(--text-secondary)', marginTop: 2 }}>
                  Offset: X={m.left}, Y={m.top}
                </div>
              </div>
            );
          })
        ) : (
          <div style={{ padding: 14, color: 'var(--text-tertiary)', fontSize: 12 }}>
            No secondary monitors detected. You can still launch the window or use single-display mode.
          </div>
        )}
      </div>

      {/* Launch Action */}
      <div style={{ display: 'flex', gap: 12, alignItems: 'center', marginTop: 6 }}>
        <button
          onClick={handleLaunchWindow}
          style={{
            padding: '12px 22px',
            borderRadius: 8,
            fontSize: 13,
            fontWeight: 700,
            backgroundColor: '#38bdf8',
            color: '#000',
            display: 'flex',
            alignItems: 'center',
            gap: 8,
          }}
        >
          <ExternalLink size={16} /> Launch Output Display Window
        </button>

        <span style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
          Opens borderless window on the selected display for live stage or calibration.
        </span>
      </div>
    </div>
  );
};

import React, { useState, useEffect } from 'react';
import { useLidarStream } from './hooks/useLidarStream';
import { StageCanvas } from './components/StageCanvas';
import { SetupWorkflow } from './components/SetupWorkflow';
import { CalibrationView } from './components/CalibrationView';
import { PointerControlPanel } from './components/PointerControlPanel';
import { StageOutputView } from './components/StageOutputView';
import { OutputManager } from './components/OutputManager';
import { OutputWindowLauncher } from './components/OutputWindowLauncher';
import { DiagnosticsPanel } from './components/DiagnosticsPanel';
import { ReplayControls } from './components/ReplayControls';
import { PresetSelector } from './components/PresetSelector';
import { ManualGridFineTuning } from './components/ManualGridFineTuning';
import {
  Monitor,
  Wrench,
  Crosshair,
  MousePointer,
  Radio,
  Activity,
  Film,
  Maximize2,
  Minimize2,
  Tv,
  AlertOctagon,
  ChevronDown,
  Layers,
  Grid,
} from 'lucide-react';

export const App: React.FC = () => {
  const { state, config, presets, profiles, isConnected, ports, monitors, recordings, sendCommand } = useLidarStream();

  // Detect standalone output window mode (e.g. /?mode=output or /?mode=stage)
  const [isStandaloneOutput] = useState<boolean>(() => {
    const params = new URLSearchParams(window.location.search);
    const m = params.get('mode');
    return m === 'output' || m === 'stage' || m === 'calibrate';
  });

  const [activeTab, setActiveTab] = useState<
    'setup' | 'calibration' | 'manual_tuning' | 'stage' | 'pointer' | 'outputs' | 'diagnostics' | 'replay'
  >('setup');

  const [isFullscreen, setIsFullscreen] = useState<boolean>(false);
  const [presentationMode, setPresentationMode] = useState<boolean>(false);

  // Toggle fullscreen
  const toggleFullscreen = () => {
    if (!document.fullscreenElement) {
      document.documentElement.requestFullscreen().then(() => setIsFullscreen(true)).catch(() => {});
    } else {
      document.exitFullscreen().then(() => setIsFullscreen(false)).catch(() => {});
    }
  };

  // Fetch monitors on startup
  useEffect(() => {
    sendCommand({ action: 'list_monitors' });
  }, []);

  // Global Keyboard shortcuts: Emergency Stop [ESC / F12], Navigation, Fullscreen
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      // Global Emergency Stop on ESC or F12
      if (e.key === 'Escape' || e.key === 'F12') {
        sendCommand({ action: 'pointer_emergency_stop', reason: `Hotkey [${e.key}] Pressed` });
        return;
      }

      if (e.target instanceof HTMLInputElement || e.target instanceof HTMLSelectElement) return;

      if (e.key === 'p' || e.key === 'P') {
        setPresentationMode((prev) => !prev);
      } else if (e.key === 'f' || e.key === 'F') {
        toggleFullscreen();
      } else if (e.key === '1') {
        setActiveTab('setup');
      } else if (e.key === '2') {
        setActiveTab('calibration');
      } else if (e.key === '3') {
        setActiveTab('manual_tuning');
      } else if (e.key === '4') {
        setActiveTab('stage');
      } else if (e.key === '5') {
        setActiveTab('pointer');
      } else if (e.key === '6') {
        setActiveTab('outputs');
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [sendCommand]);

  const handleSelectPreset = (name: string) => {
    sendCommand({ action: 'set_preset', name });
  };

  const handleUpdateConfig = (newConfig: any) => {
    sendCommand({ action: 'update_config', config: newConfig });
  };

  const handleOpenOutputWindow = (customMonitorId?: number) => {
    const targetMonId = customMonitorId !== undefined ? customMonitorId : (config?.display?.output_monitor_id || 0);

    // Direct single native window launch/snap via Python backend on target monitor coordinates
    sendCommand({
      action: 'launch_target_window',
      monitor_id: targetMonId,
      url: window.location.origin + '/?mode=output',
    });
  };

  // If running as standalone output window on secondary display:
  if (isStandaloneOutput) {
    return (
      <div style={{ width: '100vw', height: '100vh', backgroundColor: '#000', overflow: 'hidden' }}>
        <StageOutputView state={state} standalone={true} />
      </div>
    );
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', width: '100vw', height: '100vh', backgroundColor: 'var(--bg-base)' }}>
      {/* Top Header & Navigation Bar */}
      {!presentationMode && (
        <header
          style={{
            height: 56,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            padding: '0 20px',
            backgroundColor: 'var(--bg-surface)',
            borderBottom: '1px solid var(--border-subtle)',
            zIndex: 10,
          }}
        >
          {/* Product Brand & Hardware Status Badge */}
          <div style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
              <div
                style={{
                  width: 30,
                  height: 30,
                  borderRadius: 8,
                  backgroundColor: 'rgba(0,255,170,0.12)',
                  border: '1px solid var(--accent-cyan)',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                }}
              >
                <div style={{ width: 8, height: 8, borderRadius: '50%', backgroundColor: 'var(--accent-cyan)' }} />
              </div>
              <div>
                <h1 style={{ fontSize: 13, fontWeight: 800, letterSpacing: '0.06em', color: '#fff', lineHeight: 1.2 }}>LIDARSTAGE</h1>
                <span style={{ fontSize: 9, color: 'var(--text-tertiary)', letterSpacing: '0.08em', fontWeight: 600 }}>STUDIO CORE</span>
              </div>
            </div>

            {/* Live Sensor Hardware Status Pill */}
            <div
              onClick={() => setActiveTab('setup')}
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: 8,
                padding: '4px 10px',
                backgroundColor: 'var(--bg-base)',
                borderRadius: 20,
                border: '1px solid var(--border-subtle)',
                cursor: 'pointer',
              }}
              title="Click to configure hardware sensor and ports"
            >
              <div
                style={{
                  width: 7,
                  height: 7,
                  borderRadius: '50%',
                  backgroundColor: (state?.is_serial_connected || (state?.source === 'serial' && state?.connected))
                    ? '#00ffaa'
                    : state?.source === 'mock'
                    ? '#f59e0b'
                    : '#f43f5e',
                  boxShadow: (state?.is_serial_connected || (state?.source === 'serial' && state?.connected))
                    ? '0 0 8px #00ffaa'
                    : 'none',
                }}
              />
              <span style={{ fontSize: 11, fontWeight: 600, color: 'var(--text-secondary)' }}>
                {state?.source === 'serial'
                  ? (state?.is_serial_connected || state?.connected ? `${state?.port || 'COM'} • ${state?.speed_hz || 10}Hz` : 'Connecting Serial...')
                  : state?.source === 'mock'
                  ? 'Virtual Mock'
                  : 'Replay Feed'}
              </span>
            </div>

            {/* Quick Source Switcher */}
            <div style={{ display: 'flex', backgroundColor: 'var(--bg-base)', padding: 2, borderRadius: 6, border: '1px solid var(--border-subtle)' }}>
              <button
                onClick={() => sendCommand({ action: 'set_source', source: 'serial' })}
                style={{
                  padding: '3px 8px',
                  borderRadius: 4,
                  fontSize: 10,
                  fontWeight: 700,
                  backgroundColor: state?.source === 'serial' ? 'var(--accent-cyan)' : 'transparent',
                  color: state?.source === 'serial' ? '#000' : 'var(--text-secondary)',
                }}
                title="Switch to live hardware serial LiDAR"
              >
                SERIAL
              </button>
              <button
                onClick={() => sendCommand({ action: 'set_source', source: 'mock' })}
                style={{
                  padding: '3px 8px',
                  borderRadius: 4,
                  fontSize: 10,
                  fontWeight: 700,
                  backgroundColor: state?.source === 'mock' ? '#f59e0b' : 'transparent',
                  color: state?.source === 'mock' ? '#000' : 'var(--text-secondary)',
                }}
                title="Switch to synthetic simulated test feed"
              >
                MOCK
              </button>
            </div>
          </div>

          {/* Navigation View Tabs */}
          <nav style={{ display: 'flex', gap: 4, backgroundColor: 'var(--bg-base)', padding: 3, borderRadius: 8, border: '1px solid var(--border-subtle)' }}>
            {[
              { id: 'setup', label: '1. Setup & Sensor', icon: Wrench },
              { id: 'calibration', label: '2. Calibration', icon: Crosshair },
              { id: 'manual_tuning', label: '2.1 Fine Tuning (Manual Grid)', icon: Grid },
              { id: 'stage', label: '3. Stage', icon: Monitor },
              { id: 'pointer', label: '4. Pointer Control', icon: MousePointer },
              { id: 'outputs', label: '5. Outputs', icon: Radio },
              { id: 'diagnostics', label: 'Diagnostics', icon: Activity },
              { id: 'replay', label: 'Replay', icon: Film },
            ].map((tab) => {
              const Icon = tab.icon;
              const isActive = activeTab === tab.id;
              return (
                <button
                  key={tab.id}
                  onClick={() => setActiveTab(tab.id as any)}
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: 6,
                    padding: '6px 12px',
                    borderRadius: 6,
                    fontSize: 12,
                    fontWeight: isActive ? 600 : 500,
                    backgroundColor: isActive ? 'var(--bg-surface-active)' : 'transparent',
                    color: isActive ? '#fff' : 'var(--text-secondary)',
                    transition: 'all 0.15s ease',
                  }}
                >
                  <Icon size={14} color={isActive ? 'var(--accent-cyan)' : 'currentColor'} />
                  {tab.label}
                </button>
              );
            })}
          </nav>

          {/* Right Header Actions */}
          <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
            {/* Quick Emergency Stop Button */}
            <button
              onClick={() => sendCommand({ action: 'pointer_emergency_stop', reason: 'Header Quick Stop' })}
              title="Global Emergency Stop (ESC / F12)"
              style={{
                padding: '6px 12px',
                backgroundColor: state?.pointer?.emergency_stop ? '#f43f5e' : 'rgba(244, 63, 94, 0.15)',
                border: '1px solid #f43f5e',
                borderRadius: 6,
                color: '#fff',
                fontSize: 11,
                fontWeight: 700,
                display: 'flex',
                alignItems: 'center',
                gap: 6,
              }}
            >
              <AlertOctagon size={14} /> STOP [ESC]
            </button>

            {/* Presets */}
            {config && (
              <PresetSelector
                currentPreset={config.preset_name}
                presets={presets}
                onSelectPreset={handleSelectPreset}
              />
            )}

            {/* Presentation Mode */}
            <button
              onClick={() => setPresentationMode(true)}
              title="Presentation Mode (P) - Full-bleed display for exhibitions"
              style={{
                padding: '6px 10px',
                backgroundColor: 'var(--bg-surface-hover)',
                border: '1px solid var(--border-subtle)',
                borderRadius: 6,
                color: 'var(--text-secondary)',
                display: 'flex',
                alignItems: 'center',
                gap: 6,
                fontSize: 11,
                fontWeight: 600,
              }}
            >
              <Tv size={14} /> Fullscreen
            </button>

            {/* Fullscreen Toggle */}
            <button
              onClick={toggleFullscreen}
              title="Toggle Fullscreen (F)"
              style={{
                padding: 6,
                backgroundColor: 'transparent',
                color: 'var(--text-secondary)',
              }}
            >
              {isFullscreen ? <Minimize2 size={16} /> : <Maximize2 size={16} />}
            </button>
          </div>
        </header>
      )}

      {/* Main Workspace Area */}
      <main style={{ flex: 1, position: 'relative', overflow: 'hidden' }}>
        {/* Stage View (Always mounted so rendering stays warm) */}
        <div style={{ width: '100%', height: '100%', display: activeTab === 'stage' || presentationMode ? 'block' : 'none' }}>
          <StageCanvas state={state} presentationMode={presentationMode} />
        </div>

        {/* 1. Setup Workflow */}
        {!presentationMode && activeTab === 'setup' && (
          <div style={{ width: '100%', height: '100%', overflowY: 'auto', padding: '24px 0' }}>
            <SetupWorkflow
              config={config}
              state={state}
              ports={ports}
              onUpdateConfig={handleUpdateConfig}
              onSendCommand={sendCommand}
              onProceedToCalibration={() => setActiveTab('calibration')}
            />
          </div>
        )}

        {/* 2. Calibration View */}
        {!presentationMode && activeTab === 'calibration' && (
          <div style={{ width: '100%', height: '100%', overflowY: 'auto', padding: '24px 0' }}>
            <CalibrationView
              state={state}
              config={config}
              profiles={profiles}
              monitors={monitors}
              onSendCommand={sendCommand}
              onUpdateConfig={handleUpdateConfig}
              onOpenOutputWindow={handleOpenOutputWindow}
              onProceedToManualTuning={() => setActiveTab('manual_tuning')}
            />
          </div>
        )}

        {/* 2.1 Manual Grid Fine Tuning */}
        {!presentationMode && activeTab === 'manual_tuning' && (
          <div style={{ width: '100%', height: '100%', overflowY: 'auto', padding: '24px 0' }}>
            <ManualGridFineTuning
              state={state}
              config={config}
              onSendCommand={sendCommand}
              onOpenOutputWindow={handleOpenOutputWindow}
              onProceedToStage={() => setActiveTab('stage')}
            />
          </div>
        )}

        {/* 3. Pointer Control Panel */}
        {!presentationMode && activeTab === 'pointer' && (
          <div style={{ width: '100%', height: '100%', overflowY: 'auto', padding: '24px 0' }}>
            <PointerControlPanel state={state} config={config} onSendCommand={sendCommand} />
          </div>
        )}

        {/* 4. Outputs & Multi-Monitor */}
        {!presentationMode && activeTab === 'outputs' && (
          <div style={{ width: '100%', height: '100%', overflowY: 'auto', padding: '24px 0', display: 'flex', flexDirection: 'column', gap: 24, maxWidth: 1080, margin: '0 auto' }}>
            <OutputWindowLauncher
              monitors={monitors}
              displayConfig={config?.display}
              onRefreshMonitors={() => sendCommand({ action: 'list_monitors' })}
              onUpdateDisplayConfig={(dCfg) => {
                if (config) handleUpdateConfig({ ...config, display: { ...config.display, ...dCfg } });
              }}
              onLaunchWindow={handleOpenOutputWindow}
              onSendCommand={sendCommand}
            />
            <OutputManager
              config={config}
              state={state}
              onUpdateConfig={handleUpdateConfig}
              onSendCommand={sendCommand}
            />
          </div>
        )}

        {/* 5. Diagnostics Panel */}
        {!presentationMode && activeTab === 'diagnostics' && (
          <div style={{ width: '100%', height: '100%', overflowY: 'auto', padding: '24px 0' }}>
            <DiagnosticsPanel state={state} onSendCommand={sendCommand} />
          </div>
        )}

        {/* 6. Replay Controls */}
        {!presentationMode && activeTab === 'replay' && (
          <div style={{ width: '100%', height: '100%', overflowY: 'auto', padding: '24px 0' }}>
            <ReplayControls state={state} recordings={recordings} onSendCommand={sendCommand} />
          </div>
        )}

        {/* Exit Presentation Mode Floating Overlay */}
        {presentationMode && (
          <button
            onClick={() => setPresentationMode(false)}
            style={{
              position: 'absolute',
              top: 16,
              right: 16,
              padding: '8px 14px',
              backgroundColor: 'rgba(18, 21, 28, 0.85)',
              backdropFilter: 'blur(8px)',
              border: '1px solid var(--border-subtle)',
              borderRadius: 6,
              color: '#fff',
              fontSize: 12,
              fontWeight: 600,
              display: 'flex',
              alignItems: 'center',
              gap: 6,
              zIndex: 100,
            }}
          >
            Exit Stage Only (P)
          </button>
        )}
      </main>
    </div>
  );
};

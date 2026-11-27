import React, { useState, useEffect, useCallback } from 'react';
import {
  Wrench,
  Crosshair,
  Sliders,
  Monitor,
  Share2,
  Activity,
  Maximize,
  Minimize,
  EyeOff,
  Eye,
  ShieldAlert,
  Check,
  X,
} from 'lucide-react';
import { useLidarStream } from './hooks/useLidarStream';
import { ActiveTab, AppConfig } from './types';
import { PresetSelector } from './components/PresetSelector';
import { SetupWorkflow } from './components/SetupWorkflow';
import { CalibrationView } from './components/CalibrationView';
import { TrackingPanel } from './components/TrackingPanel';
import { StageWorkspace } from './components/StageWorkspace';
import { StageCanvas } from './components/StageCanvas';
import { StageOutputView } from './components/StageOutputView';
import { OutputManager } from './components/OutputManager';
import { DiagnosticsWorkspace } from './components/DiagnosticsWorkspace';

const WORKSTATION_TABS: { id: ActiveTab; step: string; label: string; icon: any }[] = [
  { id: 'setup', step: '1', label: 'Setup', icon: Wrench },
  { id: 'calibrate', step: '2', label: 'Calibrate', icon: Crosshair },
  { id: 'tracking', step: '3', label: 'Tracking', icon: Sliders },
  { id: 'stage', step: '4', label: 'Stage', icon: Monitor },
  { id: 'outputs', step: '5', label: 'Outputs', icon: Share2 },
  { id: 'diagnostics', step: '6', label: 'Diagnostics', icon: Activity },
];

export function App() {
  const {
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
  } = useLidarStream();

  const urlParams = new URLSearchParams(window.location.search);
  const urlMode = urlParams.get('mode');

  const [activeTab, setActiveTab] = useState<ActiveTab>('setup');
  const [presentationMode, setPresentationMode] = useState(false);
  const [isFullscreen, setIsFullscreen] = useState(false);

  const toggleFullscreen = useCallback(() => {
    if (!document.fullscreenElement) {
      document.documentElement.requestFullscreen().catch(() => {});
    } else {
      document.exitFullscreen().catch(() => {});
    }
  }, []);

  useEffect(() => {
    const onFsChange = () => setIsFullscreen(Boolean(document.fullscreenElement));
    document.addEventListener('fullscreenchange', onFsChange);
    return () => document.removeEventListener('fullscreenchange', onFsChange);
  }, []);

  // Global workstation hotkeys (respecting text input & active calibration captures)
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' || e.key === 'F12') {
        if (state?.pointer?.pointer_enabled && !state?.pointer?.emergency_stop) {
          sendCommand({
            action: 'pointer_emergency_stop',
            reason: `Global hotkey ${e.key} triggered`,
          });
        }
        if (e.key === 'Escape' && presentationMode) {
          setPresentationMode(false);
        }
      }

      const tag = (e.target as HTMLElement)?.tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
      if (state?.calibration_session?.active) return; // Calibration captures use Space/Enter/R

      const key = e.key.toLowerCase();
      if (key === 'f') toggleFullscreen();
      else if (key === 'p') setPresentationMode((v) => !v);
      else if (e.key >= '1' && e.key <= '6') {
        const idx = Number(e.key) - 1;
        if (WORKSTATION_TABS[idx]) setActiveTab(WORKSTATION_TABS[idx].id);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [presentationMode, sendCommand, state?.pointer, state?.calibration_session?.active, toggleFullscreen]);

  const handleUpdateConfig = useCallback(
    (newConfig: AppConfig) => {
      sendCommand({ action: 'update_config', config: newConfig });
    },
    [sendCommand]
  );

  // Standalone Window Modes (?mode=output | stage | calibrate)
  if (urlMode === 'output') {
    return (
      <div className="w-screen h-screen bg-black overflow-hidden">
        <StageOutputView state={state} standalone />
      </div>
    );
  }
  if (urlMode === 'stage') {
    return (
      <div className="w-screen h-screen bg-[#0F1114] overflow-hidden">
        <StageCanvas state={state} config={config} presentationMode />
      </div>
    );
  }
  if (urlMode === 'calibrate') {
    return (
      <div className="w-screen h-screen bg-[#141619] p-3 overflow-hidden">
        {config && (
          <CalibrationView
            config={config}
            state={state}
            monitors={monitors}
            profiles={profiles}
            profileWarnings={profileWarnings}
            onClearProfileWarnings={clearProfileWarnings}
            onUpdateConfig={handleUpdateConfig}
            onSendCommand={sendCommand}
          />
        )}
      </div>
    );
  }

  const pointerArmed = Boolean(state?.pointer?.pointer_enabled && !state?.pointer?.emergency_stop);
  const hasHomography = Boolean(config?.calibration?.homography_matrix);
  const profileStatus = config?.calibration?.profile_status || 'VALID';

  return (
    <div className="h-screen w-screen flex flex-col bg-[#141619] text-[#ECEFF4] overflow-hidden select-none">
      {/* === Autodesk Industrial Top Application Header === */}
      {!presentationMode && (
        <header className="h-11 px-3 bg-[#1C1F24] border-b border-[#2C313A] flex items-center justify-between gap-3 shrink-0">
          {/* Brand + Connection Link */}
          <div className="flex items-center gap-3 min-w-0">
            <div className="flex items-center gap-2 shrink-0">
              <div className="w-5 h-5 rounded-[2px] bg-[#0696D7] flex items-center justify-center font-mono text-[11px] font-bold text-white">
                L
              </div>
              <span className="text-[13px] font-semibold tracking-[0.04em] text-[#ECEFF4]">
                LIDARSTAGE
              </span>
              <span className="text-[10.5px] font-mono text-[#707A88] hidden md:inline">
                WORKSTATION
              </span>
            </div>

            <div className="h-4 w-px bg-[#2C313A]" />

            <div className="flex items-center gap-2 text-[11px] font-mono">
              <span
                className={`w-2 h-2 rounded-full ${
                  !isConnected
                    ? 'bg-[#E5534B]'
                    : state?.is_streaming
                    ? 'bg-[#3FB950]'
                    : 'bg-[#D29922]'
                }`}
              />
              <span className="text-[#A9B1BC] truncate max-w-[140px]">
                {!isConnected ? 'WS OFFLINE' : state?.port || 'CONNECTED'}
              </span>
              {isConnected && state && (
                <span className="text-[#707A88] hidden lg:inline">
                  {state.fps.toFixed(0)} FPS · {state.latency_ms.toFixed(1)} ms · {state.point_count} pts
                </span>
              )}
            </div>
          </div>

          {/* Center / Right Preset & Status Controls */}
          <div className="flex items-center gap-2 shrink-0">
            {config && presets.length > 0 && (
              <PresetSelector
                presets={presets}
                activePreset={config.preset_name}
                onSelect={(name) => sendCommand({ action: 'set_preset', name })}
              />
            )}

            <span
              className={`cad-badge hidden sm:inline-flex ${
                !hasHomography
                  ? ''
                  : profileStatus === 'INVALIDATED'
                  ? 'cad-badge-amber'
                  : 'cad-badge-green'
              }`}
              title={
                hasHomography
                  ? `Profile: ${config?.calibration?.calibration_profile_name ?? 'Active'} (${profileStatus})`
                  : 'No projective calibration applied'
              }
            >
              {!hasHomography
                ? 'UNCALIBRATED'
                : profileStatus === 'INVALIDATED'
                ? 'NEEDS RECAL'
                : 'CALIBRATED'}
            </span>

            {lastSavedAt && (
              <span className="text-[10.5px] font-mono text-[#6AD279] hidden xl:inline-flex items-center gap-1">
                <Check className="w-3 h-3" /> Saved
              </span>
            )}

            {pointerArmed && (
              <button
                type="button"
                onClick={() =>
                  sendCommand({
                    action: 'pointer_emergency_stop',
                    reason: 'Header Emergency Stop',
                  })
                }
                className="cad-btn cad-btn-danger h-7 text-[11px]"
              >
                <ShieldAlert className="w-3.5 h-3.5" />
                <span>E-STOP</span>
              </button>
            )}

            <button
              type="button"
              onClick={() => setPresentationMode(true)}
              className="cad-btn h-7 w-7 p-0"
              title="Clean View (P)"
            >
              <EyeOff className="w-3.5 h-3.5" />
            </button>
            <button
              type="button"
              onClick={toggleFullscreen}
              className="cad-btn h-7 w-7 p-0"
              title="Fullscreen (F)"
            >
              {isFullscreen ? <Minimize className="w-3.5 h-3.5" /> : <Maximize className="w-3.5 h-3.5" />}
            </button>
          </div>
        </header>
      )}

      {/* === 6-Stage Linear Workstation Navigation Bar === */}
      {!presentationMode && (
        <nav className="h-9 px-3 bg-[#181B20] border-b border-[#2C313A] flex items-center gap-1 overflow-x-auto shrink-0">
          {WORKSTATION_TABS.map((t) => {
            const Icon = t.icon;
            const active = activeTab === t.id;
            return (
              <button
                key={t.id}
                type="button"
                onClick={() => setActiveTab(t.id)}
                className={`cad-nav-tab ${active ? 'cad-nav-tab-active' : ''}`}
              >
                <span
                  className={`font-mono text-[10.5px] px-1.5 py-0.2 rounded-[2px] ${
                    active ? 'bg-[#0696D7] text-white' : 'bg-[#252A32] text-[#707A88]'
                  }`}
                >
                  {t.step}
                </span>
                <Icon className={`w-3.5 h-3.5 ${active ? 'text-[#58BBE8]' : 'text-[#707A88]'}`} />
                <span>{t.label}</span>
              </button>
            );
          })}
        </nav>
      )}

      {/* === Main Stage Body === */}
      <main className="flex-1 min-h-0 p-3 relative overflow-y-auto lg:overflow-hidden">
        {presentationMode && (
          <button
            type="button"
            onClick={() => setPresentationMode(false)}
            className="cad-btn fixed top-3 right-3 z-50 opacity-75 hover:opacity-100"
          >
            <Eye className="w-3.5 h-3.5" />
            <span>Exit Clean View (P / ESC)</span>
          </button>
        )}

        {!config ? (
          <div className="h-full flex items-center justify-center text-[#A9B1BC] font-mono text-[12px]">
            Connecting to LidarStage backend on WebSocket /ws...
          </div>
        ) : (
          <>
            {activeTab === 'setup' && (
              <SetupWorkflow
                config={config}
                state={state}
                ports={ports}
                monitors={monitors}
                sensorMaster={sensorMaster}
                onUpdateConfig={handleUpdateConfig}
                onSendCommand={sendCommand}
                onNavigateTab={(tab) => setActiveTab(tab)}
              />
            )}

            {activeTab === 'calibrate' && (
              <CalibrationView
                config={config}
                state={state}
                monitors={monitors}
                profiles={profiles}
                profileWarnings={profileWarnings}
                onClearProfileWarnings={clearProfileWarnings}
                onUpdateConfig={handleUpdateConfig}
                onSendCommand={sendCommand}
              />
            )}

            {activeTab === 'tracking' && (
              <TrackingPanel
                config={config}
                state={state}
                onUpdateConfig={handleUpdateConfig}
                onSendCommand={sendCommand}
              />
            )}

            {activeTab === 'stage' && (
              <StageWorkspace
                state={state}
                config={config}
                presentationMode={presentationMode}
                onTogglePresentation={() => setPresentationMode((v) => !v)}
                onToggleFullscreen={toggleFullscreen}
              />
            )}

            {activeTab === 'outputs' && (
              <OutputManager
                config={config}
                state={state}
                monitors={monitors}
                pointerLogs={pointerLogs}
                onUpdateConfig={handleUpdateConfig}
                onSendCommand={sendCommand}
              />
            )}

            {activeTab === 'diagnostics' && (
              <DiagnosticsWorkspace
                state={state}
                telemetrySnapshot={telemetrySnapshot}
                recordings={recordings}
                onSendCommand={sendCommand}
              />
            )}
          </>
        )}

        {/* Toast Notifications */}
        {notifications.length > 0 && !presentationMode && (
          <div className="fixed bottom-4 left-4 z-50 flex flex-col gap-1.5 max-w-md pointer-events-auto">
            {notifications.slice(0, 3).map((n) => (
              <div
                key={n.id}
                className={`px-3 py-2 rounded-[3px] border text-[11.5px] flex items-center justify-between gap-3 shadow-lg ${
                  n.level === 'error'
                    ? 'bg-[#2A181A] border-[#E5534B] text-[#FFB3AF]'
                    : n.level === 'warning'
                    ? 'bg-[#2A2315] border-[#D29922] text-[#F2D184]'
                    : n.level === 'success'
                    ? 'bg-[#17281E] border-[#3FB950] text-[#9BE9A8]'
                    : 'bg-[#1C1F24] border-[#39404B] text-[#ECEFF4]'
                }`}
              >
                <span className="truncate">{n.message}</span>
                <button
                  type="button"
                  onClick={() => dismissNotification(n.id)}
                  className="text-current opacity-70 hover:opacity-100 cursor-pointer"
                >
                  <X className="w-3.5 h-3.5" />
                </button>
              </div>
            ))}
          </div>
        )}
      </main>
    </div>
  );
}

export default App;

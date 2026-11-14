import React, { useState } from 'react';
import { MonitorInfo, DisplayConfig, AppConfig } from '../types';
import {
  Tv,
  RefreshCw,
  ExternalLink,
  Layers,
  CheckCircle,
  Sliders,
  Sparkles,
  Info,
  Monitor,
  Maximize2,
  ArrowRight,
  ArrowLeft,
  AlignCenter,
  MoveHorizontal,
  Crosshair,
} from 'lucide-react';

interface TargetDisplayRouterProps {
  monitors: MonitorInfo[];
  config: AppConfig | null;
  onRefreshMonitors: () => void;
  onUpdateConfig: (newConfig: any) => void;
  onLaunchWindow: (monitorId?: number) => void;
  onSendCommand?: (cmd: any) => void;
  compact?: boolean;
}

export const TargetDisplayRouter: React.FC<TargetDisplayRouterProps> = ({
  monitors = [],
  config,
  onRefreshMonitors,
  onUpdateConfig,
  onLaunchWindow,
  onSendCommand,
  compact = false,
}) => {
  const display = config?.display;
  const selectedMonitorId = display?.output_monitor_id ?? 0;
  const [showCustomROI, setShowCustomROI] = useState<boolean>(false);
  const [isRefreshing, setIsRefreshing] = useState<boolean>(false);
  const [actionFeedback, setActionFeedback] = useState<string | null>(null);

  // Selected monitor object
  const safeMonitors = Array.isArray(monitors) ? monitors : [];
  const currentMonitor = safeMonitors.find((m) => m.id === selectedMonitorId) || safeMonitors[0];

  const showNotification = (msg: string) => {
    setActionFeedback(msg);
    setTimeout(() => setActionFeedback(null), 3500);
  };

  const handleSelectMonitor = (mon: MonitorInfo) => {
    if (!config) return;
    const isNovaWall = mon.width === 3360 && mon.height === 672;
    const updatedDisplay: DisplayConfig = {
      ...config.display,
      output_monitor_id: mon.id,
      output_monitor_name: mon.name,
      // Default to user's desired Right 2184px touch setup if 3360x672 is selected
      ...(isNovaWall
        ? {
            sub_region_enabled: true,
            canvas_width: 3360,
            canvas_height: 672,
            touch_width: 2184,
            touch_height: 672,
            touch_offset_x: 1176,
            touch_offset_y: 0,
            resolution_width: 2184,
            resolution_height: 672,
            aspect_ratio: '13:4',
          }
        : {}),
    };
    onUpdateConfig({
      ...config,
      display: updatedDisplay,
    });
    showNotification(`Selected ${mon.name} as Target Display`);
  };

  // Preset 1: Touch on Right side (X = 1176 to 3360) - USER DEFAULT SETUP
  const handleApplyNovaStarRight = () => {
    if (!config) return;
    const updatedDisplay: DisplayConfig = {
      ...config.display,
      display_type: 'LED_WALL',
      sub_region_enabled: true,
      canvas_width: 3360,
      canvas_height: 672,
      touch_width: 2184,
      touch_height: 672,
      touch_offset_x: 1176,
      touch_offset_y: 0,
      resolution_width: 2184,
      resolution_height: 672,
      aspect_ratio: '13:4',
      window_mode: 'BORDERLESS',
    };
    onUpdateConfig({
      ...config,
      display: updatedDisplay,
    });
    showNotification('Applied NovaStar 3360×672 preset: Touch on RIGHT (X: 1176)');
  };

  // Preset 2: Touch on Left side (X = 0 to 2184)
  const handleApplyNovaStarLeft = () => {
    if (!config) return;
    const updatedDisplay: DisplayConfig = {
      ...config.display,
      display_type: 'LED_WALL',
      sub_region_enabled: true,
      canvas_width: 3360,
      canvas_height: 672,
      touch_width: 2184,
      touch_height: 672,
      touch_offset_x: 0,
      touch_offset_y: 0,
      resolution_width: 2184,
      resolution_height: 672,
      aspect_ratio: '13:4',
      window_mode: 'BORDERLESS',
    };
    onUpdateConfig({
      ...config,
      display: updatedDisplay,
    });
    showNotification('Applied NovaStar 3360×672 preset: Touch on LEFT (X: 0)');
  };

  // Preset 3: Touch in Center (X = 588 to 2772)
  const handleApplyNovaStarCenter = () => {
    if (!config) return;
    const updatedDisplay: DisplayConfig = {
      ...config.display,
      display_type: 'LED_WALL',
      sub_region_enabled: true,
      canvas_width: 3360,
      canvas_height: 672,
      touch_width: 2184,
      touch_height: 672,
      touch_offset_x: 588,
      touch_offset_y: 0,
      resolution_width: 2184,
      resolution_height: 672,
      aspect_ratio: '13:4',
      window_mode: 'BORDERLESS',
    };
    onUpdateConfig({
      ...config,
      display: updatedDisplay,
    });
    showNotification('Applied NovaStar 3360×672 preset: Touch in CENTER (X: 588)');
  };

  // Preset 4: Full Wall 1:1 (Full 3360x672 active touch)
  const handleApplyStandardFullScreen = () => {
    if (!config) return;
    const mon = currentMonitor || monitors[0];
    const targetW = mon ? mon.width : (display?.canvas_width || 3360);
    const targetH = mon ? mon.height : (display?.canvas_height || 672);
    const updatedDisplay: DisplayConfig = {
      ...config.display,
      sub_region_enabled: false,
      canvas_width: targetW,
      canvas_height: targetH,
      touch_width: targetW,
      touch_height: targetH,
      touch_offset_x: 0,
      touch_offset_y: 0,
      resolution_width: targetW,
      resolution_height: targetH,
    };
    onUpdateConfig({
      ...config,
      display: updatedDisplay,
    });
    showNotification('Applied Full Display (100% surface touch)');
  };

  const handleTriggerRefresh = () => {
    setIsRefreshing(true);
    onRefreshMonitors();
    setTimeout(() => {
      setIsRefreshing(false);
      showNotification('Refreshed display monitors list');
    }, 500);
  };

  // Launch single target window on target monitor
  const handleLaunchTarget = () => {
    if (onLaunchWindow) {
      onLaunchWindow(selectedMonitorId);
    } else if (onSendCommand) {
      onSendCommand({
        action: 'launch_target_window',
        monitor_id: selectedMonitorId,
        url: window.location.origin + '/?mode=output',
      });
    }
    showNotification(`Deployed Target Window to ${currentMonitor?.name || 'Target Monitor'}`);
  };

  const handleOpenBrowserTab = () => {
    window.open('/?mode=output', '_blank');
  };

  // Snap / Teleport existing output window onto target monitor using Win32 SetWindowPos
  const handleSnapExistingWindow = () => {
    if (onSendCommand) {
      onSendCommand({
        action: 'move_target_window',
        monitor_id: selectedMonitorId,
      });
      showNotification(`Snapping Target Window to ${currentMonitor?.name || 'Monitor'}...`);
    }
  };

  // Determine current active mode
  const isNovaStarRightActive = Boolean(
    display?.sub_region_enabled &&
    display?.canvas_width === 3360 &&
    display?.canvas_height === 672 &&
    display?.touch_width === 2184 &&
    display?.touch_offset_x === 1176
  );

  const isNovaStarLeftActive = Boolean(
    display?.sub_region_enabled &&
    display?.canvas_width === 3360 &&
    display?.canvas_height === 672 &&
    display?.touch_width === 2184 &&
    display?.touch_offset_x === 0
  );

  const isNovaStarCenterActive = Boolean(
    display?.sub_region_enabled &&
    display?.canvas_width === 3360 &&
    display?.canvas_height === 672 &&
    display?.touch_width === 2184 &&
    display?.touch_offset_x === 588
  );

  const isFullWallActive = !display?.sub_region_enabled;

  const canvasW = display?.canvas_width || 3360;
  const touchW = display?.touch_width || 2184;
  const touchOffX = display?.touch_offset_x || 0;

  return (
    <div
      style={{
        backgroundColor: 'var(--bg-surface)',
        borderRadius: 12,
        border: '1px solid var(--border-subtle)',
        padding: compact ? 16 : 22,
        display: 'flex',
        flexDirection: 'column',
        gap: 16,
      }}
    >
      {/* 1. Section Header */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10 }}>
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <Tv size={18} color="#38bdf8" />
            <h3 style={{ fontSize: 15, fontWeight: 700, margin: 0, color: '#fff' }}>
              Windows Display Output & LED Wall Routing
            </h3>
            {isNovaStarRightActive && (
              <span
                style={{
                  fontSize: 10,
                  fontWeight: 700,
                  padding: '2px 8px',
                  borderRadius: 12,
                  backgroundColor: 'rgba(56, 189, 248, 0.15)',
                  color: '#38bdf8',
                  border: '1px solid rgba(56, 189, 248, 0.4)',
                }}
              >
                NovaStar 3360×672 (Touch on Right 2184px)
              </span>
            )}
            {isNovaStarLeftActive && (
              <span
                style={{
                  fontSize: 10,
                  fontWeight: 700,
                  padding: '2px 8px',
                  borderRadius: 12,
                  backgroundColor: 'rgba(56, 189, 248, 0.15)',
                  color: '#38bdf8',
                  border: '1px solid rgba(56, 189, 248, 0.4)',
                }}
              >
                NovaStar 3360×672 (Touch on Left 2184px)
              </span>
            )}
          </div>
          <p style={{ fontSize: 12, color: 'var(--text-secondary)', margin: '4px 0 0 0' }}>
            Direct the calibration target window to your NovaStar processor and dynamically set where the touch surface is placed.
          </p>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          {actionFeedback && (
            <span style={{ fontSize: 11, color: '#38bdf8', fontWeight: 600, animation: 'fadeIn 0.2s ease' }}>
              ✓ {actionFeedback}
            </span>
          )}
          <button
            onClick={handleTriggerRefresh}
            disabled={isRefreshing}
            style={{
              padding: '7px 12px',
              backgroundColor: 'var(--bg-surface-active)',
              border: '1px solid var(--border-subtle)',
              borderRadius: 6,
              color: 'var(--text-secondary)',
              fontSize: 11,
              fontWeight: 600,
              display: 'flex',
              alignItems: 'center',
              gap: 6,
              cursor: 'pointer',
            }}
            title="Scan Windows for all connected displays"
          >
            <RefreshCw size={12} className={isRefreshing ? 'spin' : ''} />
            {isRefreshing ? 'Detecting...' : 'Detect Displays'}
          </button>
        </div>
      </div>

      {/* 2. Detected Displays Grid */}
      <div>
        <div style={{ fontSize: 11, fontWeight: 700, color: 'var(--text-secondary)', marginBottom: 8, display: 'flex', alignItems: 'center', gap: 6 }}>
          <Monitor size={13} color="#94a3b8" /> SELECT WINDOWS OUTPUT MONITOR:
        </div>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(230px, 1fr))', gap: 10 }}>
          {safeMonitors.length > 0 ? (
            safeMonitors.map((m) => {
              const isSelected = m.id === selectedMonitorId;
              const isNova = (m.width === 3360 && m.height === 672) || (m.width === 3840 && m.height === 2160);

              return (
                <div
                  key={m.id}
                  onClick={() => handleSelectMonitor(m)}
                  style={{
                    padding: '12px 14px',
                    borderRadius: 8,
                    backgroundColor: isSelected ? 'rgba(56, 189, 248, 0.12)' : 'var(--bg-base)',
                    border: `1.5px solid ${isSelected ? '#38bdf8' : 'var(--border-subtle)'}`,
                    cursor: 'pointer',
                    transition: 'all 0.15s ease',
                    position: 'relative',
                  }}
                >
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                      <Monitor size={14} color={isSelected ? '#38bdf8' : 'var(--text-tertiary)'} />
                      <span style={{ fontWeight: 700, fontSize: 13, color: isSelected ? '#38bdf8' : '#fff' }}>
                        {m.name || `Display ${m.id + 1}`}
                      </span>
                    </div>

                    {isSelected && (
                      <span style={{ fontSize: 9, padding: '2px 6px', borderRadius: 4, backgroundColor: '#38bdf8', color: '#000', fontWeight: 700 }}>
                        TARGET (SELECTED)
                      </span>
                    )}
                    {!isSelected && m.is_primary && (
                      <span style={{ fontSize: 9, padding: '2px 6px', borderRadius: 4, backgroundColor: 'rgba(255,255,255,0.08)', color: 'var(--text-secondary)' }}>
                        Primary
                      </span>
                    )}
                  </div>

                  <div style={{ fontSize: 11, color: isSelected ? '#fff' : 'var(--text-secondary)', marginTop: 6, fontWeight: 600 }} className="mono">
                    {m.width} × {m.height} px
                    <span style={{ fontSize: 10, color: 'var(--text-tertiary)', marginLeft: 6 }}>
                      ({m.aspect_ratio})
                    </span>
                  </div>

                  <div style={{ fontSize: 10, color: 'var(--text-tertiary)', marginTop: 2 }}>
                    Desktop Coordinate: X={m.left}, Y={m.top}
                  </div>

                  {m.width === 3360 && m.height === 672 && (
                    <div style={{ marginTop: 6, fontSize: 10, color: '#00ffaa', fontWeight: 600, display: 'flex', alignItems: 'center', gap: 4 }}>
                      <Sparkles size={11} /> NovaStar LED Wall Matches
                    </div>
                  )}
                </div>
              );
            })
          ) : (
            <div style={{ padding: 12, backgroundColor: 'var(--bg-base)', borderRadius: 8, color: 'var(--text-secondary)', fontSize: 12 }}>
              No secondary monitors detected. Click "Detect Displays" or connect your NovaStar video cable.
            </div>
          )}
        </div>
      </div>

      {/* 3. Sub-Region / Touch Surface Placement Selector (Gives Operator Full Freedom) */}
      <div
        style={{
          backgroundColor: 'var(--bg-base)',
          padding: 14,
          borderRadius: 8,
          border: '1px solid var(--border-subtle)',
          display: 'flex',
          flexDirection: 'column',
          gap: 12,
        }}
      >
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
          <span style={{ fontSize: 12, fontWeight: 700, color: 'var(--text-secondary)', display: 'flex', alignItems: 'center', gap: 6 }}>
            <Layers size={14} color="#00e5ff" /> TOUCH SURFACE POSITION (3360×672 WALL)
          </span>

          <div style={{ display: 'flex', gap: 6, alignItems: 'center', flexWrap: 'wrap' }}>
            {/* Right-Side Preset (Requested Default) */}
            <button
              onClick={handleApplyNovaStarRight}
              style={{
                padding: '6px 12px',
                borderRadius: 6,
                fontSize: 11,
                fontWeight: 700,
                backgroundColor: isNovaStarRightActive ? 'rgba(0, 229, 255, 0.2)' : 'var(--bg-surface)',
                color: isNovaStarRightActive ? '#00e5ff' : 'var(--text-primary)',
                border: `1px solid ${isNovaStarRightActive ? '#00e5ff' : 'var(--border-subtle)'}`,
                cursor: 'pointer',
                display: 'flex',
                alignItems: 'center',
                gap: 5,
              }}
              title="Sets active touch on the Right 2184px (Offset X: 1176px)"
            >
              <ArrowRight size={13} />
              Touch on RIGHT (X: 1176)
            </button>

            {/* Left-Side Preset */}
            <button
              onClick={handleApplyNovaStarLeft}
              style={{
                padding: '6px 12px',
                borderRadius: 6,
                fontSize: 11,
                fontWeight: 600,
                backgroundColor: isNovaStarLeftActive ? 'rgba(0, 229, 255, 0.2)' : 'var(--bg-surface)',
                color: isNovaStarLeftActive ? '#00e5ff' : 'var(--text-secondary)',
                border: `1px solid ${isNovaStarLeftActive ? '#00e5ff' : 'var(--border-subtle)'}`,
                cursor: 'pointer',
                display: 'flex',
                alignItems: 'center',
                gap: 5,
              }}
              title="Sets active touch on the Left 2184px (Offset X: 0px)"
            >
              <ArrowLeft size={13} />
              Touch on LEFT (X: 0)
            </button>

            {/* Center Preset */}
            <button
              onClick={handleApplyNovaStarCenter}
              style={{
                padding: '6px 10px',
                borderRadius: 6,
                fontSize: 11,
                fontWeight: 600,
                backgroundColor: isNovaStarCenterActive ? 'rgba(0, 229, 255, 0.2)' : 'var(--bg-surface)',
                color: isNovaStarCenterActive ? '#00e5ff' : 'var(--text-secondary)',
                border: `1px solid ${isNovaStarCenterActive ? '#00e5ff' : 'var(--border-subtle)'}`,
                cursor: 'pointer',
                display: 'flex',
                alignItems: 'center',
                gap: 5,
              }}
              title="Sets active touch in the Center (Offset X: 588px)"
            >
              <AlignCenter size={13} />
              Center (X: 588)
            </button>

            {/* Full 100% Screen */}
            <button
              onClick={handleApplyStandardFullScreen}
              style={{
                padding: '6px 10px',
                borderRadius: 6,
                fontSize: 11,
                fontWeight: 600,
                backgroundColor: isFullWallActive ? 'rgba(255, 255, 255, 0.12)' : 'var(--bg-surface)',
                color: isFullWallActive ? '#fff' : 'var(--text-secondary)',
                border: '1px solid var(--border-subtle)',
                cursor: 'pointer',
              }}
              title="Entire display is interactive touch surface"
            >
              Full Wall (100%)
            </button>

            {/* Custom Manual Toggle */}
            <button
              onClick={() => setShowCustomROI((prev) => !prev)}
              style={{
                padding: '6px 8px',
                borderRadius: 6,
                fontSize: 11,
                backgroundColor: showCustomROI ? 'var(--bg-surface-active)' : 'transparent',
                color: showCustomROI ? '#fff' : 'var(--text-tertiary)',
                border: '1px solid var(--border-subtle)',
                cursor: 'pointer',
                display: 'flex',
                alignItems: 'center',
                gap: 4,
              }}
              title="Manually configure exact custom width, height, and offsets"
            >
              <Sliders size={12} /> {showCustomROI ? 'Hide Custom' : 'Custom ROI'}
            </button>
          </div>
        </div>

        {/* 4. Visual Blueprint Diagram Preview */}
        {display?.sub_region_enabled ? (
          <div>
            <div
              style={{
                width: '100%',
                height: 58,
                borderRadius: 6,
                border: '1px solid #38bdf8',
                backgroundColor: '#000',
                display: 'flex',
                overflow: 'hidden',
                position: 'relative',
              }}
            >
              {/* If Touch is on RIGHT (touchOffX > 0) -> Draw Left Inactive Section First */}
              {touchOffX > 0 && (
                <div
                  style={{
                    width: `${(touchOffX / canvasW) * 100}%`,
                    height: '100%',
                    backgroundColor: 'rgba(15, 23, 42, 0.95)',
                    backgroundImage:
                      'repeating-linear-gradient(45deg, rgba(255, 255, 255, 0.04) 0px, rgba(255, 255, 255, 0.04) 10px, transparent 10px, transparent 20px)',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    flexDirection: 'column',
                    borderRight: '2px solid #38bdf8',
                  }}
                >
                  <span style={{ fontSize: 10, fontWeight: 600, color: 'rgba(255, 255, 255, 0.4)' }}>
                    NON-TOUCH WALL: {touchOffX} × {display.canvas_height || 672} px
                  </span>
                  <span style={{ fontSize: 9, color: 'rgba(255, 255, 255, 0.25)' }}>
                    (Pitch-Black / Pure Display)
                  </span>
                </div>
              )}

              {/* Active Touch Section */}
              <div
                style={{
                  width: `${(touchW / canvasW) * 100}%`,
                  height: '100%',
                  backgroundColor: 'rgba(0, 229, 255, 0.16)',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  flexDirection: 'column',
                  position: 'relative',
                }}
              >
                <span style={{ fontSize: 11, fontWeight: 700, color: '#00e5ff', letterSpacing: 0.5, display: 'flex', alignItems: 'center', gap: 5 }}>
                  <Crosshair size={12} /> ACTIVE TOUCH ZONE: {touchW} × {display.touch_height || 672} px
                  {touchOffX >= 1000 ? ' (RIGHT)' : touchOffX === 0 ? ' (LEFT)' : ' (CENTER)'}
                </span>
                <span style={{ fontSize: 9, color: 'rgba(255, 255, 255, 0.75)' }}>
                  Targets & 20-Point Grid Render Here (Offset X: {touchOffX}px)
                </span>
              </div>

              {/* If Inactive section exists to the right of touch */}
              {canvasW - (touchOffX + touchW) > 0 && (
                <div
                  style={{
                    flex: 1,
                    height: '100%',
                    backgroundColor: 'rgba(15, 23, 42, 0.95)',
                    backgroundImage:
                      'repeating-linear-gradient(45deg, rgba(255, 255, 255, 0.04) 0px, rgba(255, 255, 255, 0.04) 10px, transparent 10px, transparent 20px)',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    flexDirection: 'column',
                    borderLeft: '2px solid #38bdf8',
                  }}
                >
                  <span style={{ fontSize: 10, fontWeight: 600, color: 'rgba(255, 255, 255, 0.4)' }}>
                    NON-TOUCH WALL: {canvasW - (touchOffX + touchW)} × {display.canvas_height || 672} px
                  </span>
                  <span style={{ fontSize: 9, color: 'rgba(255, 255, 255, 0.25)' }}>
                    (Pitch-Black)
                  </span>
                </div>
              )}
            </div>

            <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: 4, fontSize: 10, color: 'var(--text-tertiary)' }} className="mono">
              <span>0 px (Left Edge)</span>
              {touchOffX > 0 && (
                <span style={{ color: '#00e5ff', fontWeight: 600 }}>Start Touch: {touchOffX} px</span>
              )}
              {touchOffX + touchW < canvasW && (
                <span style={{ color: '#00e5ff', fontWeight: 600 }}>End Touch: {touchOffX + touchW} px</span>
              )}
              <span>{canvasW} px (Right Edge)</span>
            </div>
          </div>
        ) : (
          <div style={{ fontSize: 11, color: 'var(--text-tertiary)', padding: '6px 0' }}>
            Full Wall mapping is active ({display?.resolution_width} × {display?.resolution_height} px). Calibration targets and touch span 100% of the display.
          </div>
        )}

        {/* 5. Custom ROI Inputs (Toggled on demand) */}
        {showCustomROI && config && (
          <div
            style={{
              paddingTop: 10,
              borderTop: '1px solid var(--border-subtle)',
              display: 'grid',
              gridTemplateColumns: 'repeat(auto-fit, minmax(130px, 1fr))',
              gap: 10,
            }}
          >
            <div>
              <label style={{ fontSize: 10, color: 'var(--text-tertiary)', display: 'block', marginBottom: 4 }}>Total Canvas W (px)</label>
              <input
                type="number"
                value={display?.canvas_width || 3360}
                onChange={(e) =>
                  onUpdateConfig({
                    ...config,
                    display: { ...config.display, canvas_width: parseInt(e.target.value) || 0, sub_region_enabled: true },
                  })
                }
                style={{ width: '100%', padding: '6px 8px', borderRadius: 4, backgroundColor: 'var(--bg-surface)', border: '1px solid var(--border-subtle)', color: '#fff', fontSize: 12 }}
              />
            </div>
            <div>
              <label style={{ fontSize: 10, color: 'var(--text-tertiary)', display: 'block', marginBottom: 4 }}>Total Canvas H (px)</label>
              <input
                type="number"
                value={display?.canvas_height || 672}
                onChange={(e) =>
                  onUpdateConfig({
                    ...config,
                    display: { ...config.display, canvas_height: parseInt(e.target.value) || 0, sub_region_enabled: true },
                  })
                }
                style={{ width: '100%', padding: '6px 8px', borderRadius: 4, backgroundColor: 'var(--bg-surface)', border: '1px solid var(--border-subtle)', color: '#fff', fontSize: 12 }}
              />
            </div>
            <div>
              <label style={{ fontSize: 10, color: 'var(--text-tertiary)', display: 'block', marginBottom: 4 }}>Touch Width (px)</label>
              <input
                type="number"
                value={display?.touch_width || 2184}
                onChange={(e) =>
                  onUpdateConfig({
                    ...config,
                    display: { ...config.display, touch_width: parseInt(e.target.value) || 0, resolution_width: parseInt(e.target.value) || 0, sub_region_enabled: true },
                  })
                }
                style={{ width: '100%', padding: '6px 8px', borderRadius: 4, backgroundColor: 'var(--bg-surface)', border: '1px solid var(--border-subtle)', color: '#00e5ff', fontSize: 12, fontWeight: 700 }}
              />
            </div>
            <div>
              <label style={{ fontSize: 10, color: 'var(--text-tertiary)', display: 'block', marginBottom: 4 }}>Touch Height (px)</label>
              <input
                type="number"
                value={display?.touch_height || 672}
                onChange={(e) =>
                  onUpdateConfig({
                    ...config,
                    display: { ...config.display, touch_height: parseInt(e.target.value) || 0, resolution_height: parseInt(e.target.value) || 0, sub_region_enabled: true },
                  })
                }
                style={{ width: '100%', padding: '6px 8px', borderRadius: 4, backgroundColor: 'var(--bg-surface)', border: '1px solid var(--border-subtle)', color: '#00e5ff', fontSize: 12, fontWeight: 700 }}
              />
            </div>
            <div>
              <label style={{ fontSize: 10, color: 'var(--text-tertiary)', display: 'block', marginBottom: 4 }}>Touch Offset X (px)</label>
              <input
                type="number"
                value={display?.touch_offset_x ?? 1176}
                onChange={(e) =>
                  onUpdateConfig({
                    ...config,
                    display: { ...config.display, touch_offset_x: parseInt(e.target.value) || 0, sub_region_enabled: true },
                  })
                }
                style={{ width: '100%', padding: '6px 8px', borderRadius: 4, backgroundColor: 'var(--bg-surface)', border: '1px solid var(--border-subtle)', color: '#fff', fontSize: 12, fontWeight: 700 }}
              />
            </div>
          </div>
        )}
      </div>

      {/* 6. Dual Action Bar: Launch on Target Monitor + Snap / Teleport */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 12, paddingTop: 4 }}>
        <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
          {/* Main Launch Button */}
          <button
            onClick={handleLaunchTarget}
            style={{
              padding: '10px 20px',
              borderRadius: 8,
              fontSize: 13,
              fontWeight: 700,
              backgroundColor: '#38bdf8',
              color: '#000',
              border: 'none',
              display: 'flex',
              alignItems: 'center',
              gap: 8,
              cursor: 'pointer',
              boxShadow: '0 2px 10px rgba(56, 189, 248, 0.25)',
            }}
          >
            <ExternalLink size={15} />
            Launch Target Window on {currentMonitor?.name || `Display ${(selectedMonitorId ?? 0) + 1}`}
          </button>

          {/* Snap / Move Button */}
          <button
            onClick={handleSnapExistingWindow}
            style={{
              padding: '10px 16px',
              borderRadius: 8,
              fontSize: 12,
              fontWeight: 600,
              backgroundColor: 'var(--bg-surface-active)',
              color: '#fff',
              border: '1px solid var(--border-subtle)',
              display: 'flex',
              alignItems: 'center',
              gap: 6,
              cursor: 'pointer',
            }}
            title="If an output window is already open on another screen, teleports it directly to this target monitor"
          >
            <MoveHorizontal size={14} color="#38bdf8" />
            Snap / Move Window to this Display
          </button>
        </div>

        <div style={{ fontSize: 11, color: 'var(--text-secondary)', display: 'flex', alignItems: 'center', gap: 6 }}>
          <Info size={13} color="#38bdf8" />
          <span>
            Target desktop location: <span className="mono" style={{ color: '#fff' }}>X:{currentMonitor?.left ?? 0}, Y:{currentMonitor?.top ?? 0}</span>.
            Press <kbd style={{ padding: '2px 5px', borderRadius: 3, backgroundColor: 'var(--bg-surface-active)', color: '#38bdf8' }}>F</kbd> on the wall for full screen.
          </span>
        </div>
      </div>
    </div>
  );
};
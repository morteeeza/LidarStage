import React from 'react';
import { Monitor, RefreshCw, ExternalLink, Move, LayoutGrid } from 'lucide-react';
import { DisplayConfig, MonitorInfo, AppConfig } from '../types';
import { NumericField, SelectField, ToggleField } from './ui/Controls';
import { ParamTooltip } from './ui/Tooltip';

interface Props {
  config: AppConfig;
  monitors: MonitorInfo[];
  onUpdateDisplay: (partial: Partial<DisplayConfig>) => void;
  onSendCommand: (cmd: Record<string, any>) => void;
  compact?: boolean;
}

export const TargetDisplayRouter: React.FC<Props> = ({
  config,
  monitors,
  onUpdateDisplay,
  onSendCommand,
  compact = false,
}) => {
  const d = config.display;
  const getMonId = (m: MonitorInfo) => m.monitor_id ?? m.id ?? 0;
  const targetMonitor = monitors.find((m) => getMonId(m) === d.output_monitor_id) || monitors[0];

  const effectiveCanvasW = d.sub_region_enabled && d.canvas_width > 0 ? d.canvas_width : d.resolution_width;
  const effectiveCanvasH = d.sub_region_enabled && d.canvas_height > 0 ? d.canvas_height : d.resolution_height;
  const effectiveTouchW = d.sub_region_enabled && d.touch_width > 0 ? d.touch_width : d.resolution_width;
  const effectiveTouchH = d.sub_region_enabled && d.touch_height > 0 ? d.touch_height : d.resolution_height;

  const applyNovaStarPreset = (preset: 'LEFT' | 'CENTER' | 'RIGHT' | 'DISABLE') => {
    if (preset === 'DISABLE') {
      onUpdateDisplay({
        sub_region_enabled: false,
        resolution_width: d.canvas_width > 0 ? d.canvas_width : d.resolution_width,
        resolution_height: d.canvas_height > 0 ? d.canvas_height : d.resolution_height,
      });
      return;
    }
    const cw = 3360;
    const ch = 672;
    const tw = 2184;
    const th = 672;
    const offset = preset === 'LEFT' ? 0 : preset === 'CENTER' ? Math.round((cw - tw) / 2) : cw - tw;
    onUpdateDisplay({
      sub_region_enabled: true,
      canvas_width: cw,
      canvas_height: ch,
      touch_width: tw,
      touch_height: th,
      touch_offset_x: offset,
      touch_offset_y: 0,
      resolution_width: tw,
      resolution_height: th,
      aspect_ratio: '13:4',
    });
  };

  return (
    <div className="space-y-3">
      {/* Monitor Selection + Window Actions */}
      <div className="grid grid-cols-1 gap-2.5">
        <div className="flex items-end gap-2">
          <div className="flex-1 min-w-0">
            <SelectField
              specKey="display.output_monitor_id"
              value={d.output_monitor_id}
              options={
                monitors.length > 0
                  ? monitors.map((m) => {
                      const mid = getMonId(m);
                      return {
                        value: mid,
                        label: `Monitor ${mid + 1}: ${m.name} (${m.width}×${m.height}${m.is_primary ? ', Primary' : ''})`,
                      };
                    })
                  : [{ value: 0, label: 'Monitor 1: Primary Display (Scanning...)' }]
              }
              onChange={(val) => {
                const id = Number(val);
                const mon = monitors.find((m) => getMonId(m) === id);
                onUpdateDisplay({
                  output_monitor_id: id,
                  output_monitor_name: mon?.name ?? '',
                });
              }}
            />
          </div>
          <ParamTooltip
            title="Refresh Connected Monitors"
            description="Re-scans Windows displays via EnumDisplayMonitors for newly plugged LED processors or projectors."
          >
            <button
              type="button"
              onClick={() => onSendCommand({ action: 'list_monitors' })}
              className="cad-btn shrink-0"
              title="Refresh Displays"
            >
              <RefreshCw className="w-3.5 h-3.5" />
            </button>
          </ParamTooltip>
        </div>

        {/* Multi-Monitor Layout Map */}
        {!compact && monitors.length > 0 && (
          <div className="cad-inset p-2 flex flex-wrap gap-1.5">
            {monitors.map((m) => {
              const mid = getMonId(m);
              const active = mid === d.output_monitor_id;
              return (
                <button
                  key={mid}
                  type="button"
                  onClick={() =>
                    onUpdateDisplay({
                      output_monitor_id: mid,
                      output_monitor_name: m.name,
                    })
                  }
                  className={`flex items-center gap-2 px-2.5 py-1.5 rounded-[3px] border text-left transition-colors ${
                    active
                      ? 'bg-[#1B2B36] border-[#0696D7] text-[#ECEFF4]'
                      : 'bg-[#1D2026] border-[#2C313A] text-[#A9B1BC] hover:border-[#464F5E]'
                  }`}
                >
                  <Monitor className={`w-3.5 h-3.5 ${active ? 'text-[#0696D7]' : 'text-[#707A88]'}`} />
                  <div>
                    <div className="text-[11px] font-semibold">
                      #{mid + 1} {m.is_primary ? 'MAIN' : 'EXT'}
                    </div>
                    <div className="text-[10px] font-mono text-[#707A88]">
                      {m.width}×{m.height} @ ({m.left},{m.top})
                    </div>
                  </div>
                </button>
              );
            })}
          </div>
        )}

        {/* Window Controls */}
        <div className="grid grid-cols-2 gap-2">
          <ParamTooltip
            title="Launch Dedicated Stage Window"
            description="Opens the full-surface interactive output window positioned cleanly on the selected monitor."
          >
            <button
              type="button"
              onClick={() =>
                onSendCommand({
                  action: 'launch_target_window',
                  monitor_id: d.output_monitor_id,
                  url: `${window.location.origin}/?mode=output`,
                })
              }
              className="cad-btn cad-btn-primary w-full"
            >
              <ExternalLink className="w-3.5 h-3.5" />
              <span>Launch Output Window</span>
            </button>
          </ParamTooltip>

          <ParamTooltip
            title="Snap Window to Target Monitor"
            description="Moves and sizes the currently open Stage Output window to match the chosen Windows monitor bounds."
          >
            <button
              type="button"
              onClick={() =>
                onSendCommand({
                  action: 'move_target_window',
                  monitor_id: d.output_monitor_id,
                })
              }
              className="cad-btn w-full"
            >
              <Move className="w-3.5 h-3.5" />
              <span>Snap to Monitor {(targetMonitor ? getMonId(targetMonitor) : 0) + 1}</span>
            </button>
          </ParamTooltip>
        </div>
      </div>

      {/* Sub-Region / LED Processor Crop */}
      <div className="border-t border-[#2C313A] pt-2.5 space-y-2.5">
        <ToggleField
          specKey="display.sub_region_enabled"
          checked={d.sub_region_enabled}
          subtitle="Restrict interactive touch to a subsection of an ultrawide LED processor"
          onChange={(enabled) => {
            if (enabled && (!d.canvas_width || !d.touch_width)) {
              onUpdateDisplay({
                sub_region_enabled: true,
                canvas_width: d.canvas_width || d.resolution_width,
                canvas_height: d.canvas_height || d.resolution_height,
                touch_width: d.touch_width || d.resolution_width,
                touch_height: d.touch_height || d.resolution_height,
              });
            } else {
              onUpdateDisplay({ sub_region_enabled: enabled });
            }
          }}
        />

        {d.sub_region_enabled && (
          <div className="cad-inset p-2.5 space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <span className="text-[10.5px] font-semibold uppercase tracking-wider text-[#A9B1BC] flex items-center gap-1.5">
                <LayoutGrid className="w-3 h-3 text-[#0696D7]" />
                Quick LED Wall ROI Presets
              </span>
              <button
                type="button"
                onClick={() => applyNovaStarPreset('DISABLE')}
                className="text-[10.5px] text-[#707A88] hover:text-[#ECEFF4] cursor-pointer"
              >
                Full Screen Reset
              </button>
            </div>
            <div className="grid grid-cols-3 gap-1.5">
              <button
                type="button"
                onClick={() => applyNovaStarPreset('LEFT')}
                className="cad-btn text-[11px]"
              >
                Left 2184×672
              </button>
              <button
                type="button"
                onClick={() => applyNovaStarPreset('CENTER')}
                className="cad-btn text-[11px]"
              >
                Center 2184×672
              </button>
              <button
                type="button"
                onClick={() => applyNovaStarPreset('RIGHT')}
                className="cad-btn text-[11px]"
              >
                Right 2184×672
              </button>
            </div>

            <div className="grid grid-cols-2 gap-2">
              <NumericField
                specKey="display.canvas_width"
                value={d.canvas_width}
                decimals={0}
                onCommit={(v) => onUpdateDisplay({ canvas_width: Math.round(v) })}
              />
              <NumericField
                specKey="display.canvas_height"
                value={d.canvas_height}
                decimals={0}
                onCommit={(v) => onUpdateDisplay({ canvas_height: Math.round(v) })}
              />
              <NumericField
                specKey="display.touch_width"
                value={d.touch_width}
                decimals={0}
                max={effectiveCanvasW}
                onCommit={(v) => {
                  const tw = Math.round(v);
                  onUpdateDisplay({ touch_width: tw, resolution_width: tw });
                }}
              />
              <NumericField
                specKey="display.touch_height"
                value={d.touch_height}
                decimals={0}
                max={effectiveCanvasH}
                onCommit={(v) => {
                  const th = Math.round(v);
                  onUpdateDisplay({ touch_height: th, resolution_height: th });
                }}
              />
              <NumericField
                specKey="display.touch_offset_x"
                value={d.touch_offset_x}
                decimals={0}
                max={Math.max(0, effectiveCanvasW - effectiveTouchW)}
                onCommit={(v) => onUpdateDisplay({ touch_offset_x: Math.round(v) })}
              />
              <NumericField
                specKey="display.touch_offset_y"
                value={d.touch_offset_y}
                decimals={0}
                max={Math.max(0, effectiveCanvasH - effectiveTouchH)}
                onCommit={(v) => onUpdateDisplay({ touch_offset_y: Math.round(v) })}
              />
            </div>

            {/* Proportional Canvas + Touch Sub-Region Diagram */}
            <div className="pt-1">
              <div className="flex justify-between text-[10px] font-mono text-[#707A88] mb-1">
                <span>CANVAS {effectiveCanvasW}×{effectiveCanvasH}</span>
                <span className="text-[#58BBE8]">
                  ROI {effectiveTouchW}×{effectiveTouchH} @ ({d.touch_offset_x},{d.touch_offset_y})
                </span>
              </div>
              <div
                className="relative w-full bg-[#111316] border border-[#323842] rounded-[2px] overflow-hidden"
                style={{
                  aspectRatio: `${Math.max(1, effectiveCanvasW)} / ${Math.max(1, effectiveCanvasH)}`,
                  maxHeight: 96,
                }}
              >
                <div
                  className="absolute border border-[#0696D7] bg-[#0696D7]/20 flex items-center justify-center text-[10px] font-mono text-[#ECEFF4]"
                  style={{
                    left: `${(d.touch_offset_x / Math.max(1, effectiveCanvasW)) * 100}%`,
                    top: `${(d.touch_offset_y / Math.max(1, effectiveCanvasH)) * 100}%`,
                    width: `${(effectiveTouchW / Math.max(1, effectiveCanvasW)) * 100}%`,
                    height: `${(effectiveTouchH / Math.max(1, effectiveCanvasH)) * 100}%`,
                  }}
                >
                  ACTIVE TOUCH
                </div>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
};

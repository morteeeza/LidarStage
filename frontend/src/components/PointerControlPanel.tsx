import React, { useEffect } from 'react';
import {
  MousePointer,
  ShieldAlert,
  RotateCcw,
  RefreshCw,
  AlertTriangle,
  Crosshair,
} from 'lucide-react';
import { AppConfig, LidarState } from '../types';
import { SliderField, NumericField, ToggleField, SectionPanel } from './ui/Controls';
import { ParamTooltip } from './ui/Tooltip';

interface Props {
  config: AppConfig;
  state: LidarState | null;
  pointerLogs: any[];
  onSendCommand: (cmd: Record<string, any>) => void;
}

export const PointerControlPanel: React.FC<Props> = ({
  config,
  state,
  pointerLogs,
  onSendCommand,
}) => {
  const ptr = state?.pointer;

  useEffect(() => {
    onSendCommand({ action: 'pointer_get_logs' });
  }, [onSendCommand]);

  const sendMode = (partial: Record<string, any>) => {
    onSendCommand({ action: 'pointer_set_mode', ...partial });
  };

  const isEmergency = Boolean(ptr?.emergency_stop);
  const pointerEnabled = ptr?.pointer_enabled ?? config.outputs.mouse_enabled;
  const clickEnabled = ptr?.click_enabled ?? config.outputs.mouse_click_on_dwell;
  const dryRun = ptr?.safe_test_mode ?? ptr?.dry_run ?? config.outputs.mouse_dry_run;
  const allowEdge = ptr?.allow_edge_clicks ?? config.outputs.allow_edge_clicks;

  const targetResW =
    config.display.sub_region_enabled && config.display.touch_width > 0
      ? config.display.touch_width
      : config.display.resolution_width;
  const targetResH =
    config.display.sub_region_enabled && config.display.touch_height > 0
      ? config.display.touch_height
      : config.display.resolution_height;

  return (
    <div className="space-y-3">
      {/* Emergency Stop Banner */}
      <div
        className={`cad-panel p-3 flex flex-wrap items-center justify-between gap-2 ${
          isEmergency ? 'border-[#E5534B] bg-[#E5534B]/12' : 'border-[#2C313A]'
        }`}
      >
        <div className="flex items-center gap-2.5">
          <ShieldAlert
            className={`w-5 h-5 shrink-0 ${isEmergency ? 'text-[#F47067]' : 'text-[#707A88]'}`}
          />
          <div>
            <div className="text-[12px] font-semibold text-[#ECEFF4]">
              {isEmergency ? 'EMERGENCY STOP ENGAGED' : 'Windows OS Pointer Safety Interlock'}
            </div>
            <div className="text-[11px] text-[#A9B1BC]">
              {isEmergency
                ? ptr?.emergency_reason || 'Operator triggered emergency halt'
                : 'Press ESC or F12 anywhere to immediately halt OS cursor injection'}
            </div>
          </div>
        </div>

        <div className="flex items-center gap-2">
          {!isEmergency ? (
            <button
              type="button"
              onClick={() =>
                onSendCommand({
                  action: 'pointer_emergency_stop',
                  reason: 'Manual Emergency Stop button clicked',
                })
              }
              className="cad-btn cad-btn-danger"
            >
              <ShieldAlert className="w-3.5 h-3.5" />
              <span>EMERGENCY STOP</span>
            </button>
          ) : (
            <button
              type="button"
              onClick={() => onSendCommand({ action: 'pointer_reset_emergency' })}
              className="cad-btn cad-btn-success"
            >
              <RotateCcw className="w-3.5 h-3.5" />
              <span>Clear Interlock</span>
            </button>
          )}
        </div>
      </div>

      {!config.calibration.homography_matrix && (
        <div className="cad-panel border-[#D29922]/50 bg-[#D29922]/10 px-3 py-2 flex items-center gap-2 text-[11.5px] text-[#E3B341]">
          <AlertTriangle className="w-4 h-4 shrink-0" />
          <span>
            No active homography calibration found — pointer injection falls back or pauses until calibrated.
          </span>
        </div>
      )}

      <div className="grid grid-cols-1 xl:grid-cols-2 gap-3">
        {/* Control Mode & Safety Switches */}
        <SectionPanel
          title="Windows OS Cursor Control"
          subtitle={`Mapped region: ${targetResW}×${targetResH} px @ desktop (${ptr?.desktop_offset_x ?? 0}, ${ptr?.desktop_offset_y ?? 0})`}
          rightSlot={
            <span
              className={`cad-badge ${
                isEmergency
                  ? 'cad-badge-red'
                  : pointerEnabled
                  ? dryRun
                    ? 'cad-badge-amber'
                    : 'cad-badge-green'
                  : ''
              }`}
            >
              {isEmergency
                ? 'HALTED'
                : pointerEnabled
                ? dryRun
                  ? 'DRY-RUN'
                  : 'LIVE OS'
                : 'DISABLED'}
            </span>
          }
        >
          <div className="space-y-1.5">
            <ToggleField
              specKey="outputs.mouse_enabled"
              checked={pointerEnabled}
              disabled={isEmergency}
              subtitle="Drive Windows virtual desktop mouse position from primary track"
              onChange={(v) => sendMode({ pointer_enabled: v })}
            />
            <ToggleField
              specKey="outputs.mouse_click_on_dwell"
              checked={clickEnabled}
              disabled={isEmergency}
              subtitle="Send Windows left-click after stationary dwell hold"
              onChange={(v) => sendMode({ click_enabled: v })}
            />
            <ToggleField
              specKey="outputs.mouse_dry_run"
              checked={dryRun}
              subtitle="Trace OS pointer coordinates cleanly without moving cursor"
              onChange={(v) => sendMode({ mouse_dry_run: v, safe_test_mode: v })}
            />
            <ToggleField
              specKey="outputs.allow_edge_clicks"
              checked={allowEdge}
              subtitle="Bypass protective screen-border dwell-click margin"
              onChange={(v) => sendMode({ allow_edge_clicks: v })}
            />
          </div>

          {/* Live Cursor Telemetry Readout */}
          <div className="cad-inset p-2.5 grid grid-cols-3 gap-2 text-[10.5px] font-mono">
            <div>
              <div className="text-[#707A88]">CURSOR XY</div>
              <div className="text-[#ECEFF4]">
                {Math.round(ptr?.cursor_x ?? 0)}, {Math.round(ptr?.cursor_y ?? 0)}
              </div>
            </div>
            <div>
              <div className="text-[#707A88]">DISPATCHED</div>
              <div className="text-[#6AD279]">
                {ptr?.moves_dispatched ?? 0} mv / {ptr?.clicks_dispatched ?? 0} clk
              </div>
            </div>
            <div>
              <div className="text-[#707A88]">SUPPRESSED</div>
              <div className="text-[#D29922]">
                {ptr?.total_suppressed ?? 0} (dry: {ptr?.dry_run_moves ?? 0})
              </div>
            </div>
          </div>

          {/* Dwell Progress Meter */}
          <div className="cad-inset p-2 space-y-1">
            <div className="flex justify-between text-[10.5px] font-mono">
              <span className="text-[#A9B1BC] flex items-center gap-1">
                <Crosshair className="w-3 h-3 text-[#0696D7]" /> DWELL TRIGGER PROGRESS
              </span>
              <span className="text-[#58BBE8]">{Math.round((ptr?.dwell_progress ?? 0) * 100)}%</span>
            </div>
            <div className="h-1.5 bg-[#23272E] rounded-sm overflow-hidden">
              <div
                className="h-full bg-[#0696D7] transition-all duration-75"
                style={{ width: `${Math.min(100, (ptr?.dwell_progress ?? 0) * 100)}%` }}
              />
            </div>
          </div>
        </SectionPanel>

        {/* Pointer Dynamics & Safety Guardrails */}
        <SectionPanel title="Dynamics & Safety Thresholds">
          <SliderField
            specKey="outputs.mouse_pointer_speed"
            value={ptr?.pointer_speed ?? config.outputs.mouse_pointer_speed}
            onChange={(v) => sendMode({ pointer_speed: v })}
          />
          <SliderField
            specKey="outputs.mouse_smoothing_factor"
            value={ptr?.smoothing_factor ?? config.outputs.mouse_smoothing_factor}
            onChange={(v) => sendMode({ smoothing_factor: v })}
          />
          <SliderField
            specKey="outputs.mouse_dwell_duration_sec"
            value={ptr?.dwell_duration_sec ?? config.outputs.mouse_dwell_duration_sec}
            onChange={(v) => sendMode({ dwell_duration_sec: v })}
          />
          <div className="grid grid-cols-2 gap-2.5">
            <NumericField
              specKey="outputs.mouse_edge_dead_zone_px"
              value={ptr?.edge_dead_zone_px ?? config.outputs.mouse_edge_dead_zone_px}
              decimals={0}
              onCommit={(v) => sendMode({ edge_dead_zone_px: Math.round(v) })}
            />
            <NumericField
              specKey="outputs.mouse_max_jump_px"
              value={ptr?.max_jump_px ?? config.outputs.mouse_max_jump_px}
              decimals={0}
              onCommit={(v) => sendMode({ max_jump_px: v })}
            />
            <NumericField
              specKey="outputs.mouse_min_confidence"
              value={ptr?.min_confidence ?? config.outputs.mouse_min_confidence}
              decimals={2}
              onCommit={(v) => sendMode({ min_confidence: v })}
            />
            <NumericField
              specKey="outputs.stale_timeout_sec"
              value={ptr?.stale_timeout_sec ?? config.outputs.stale_timeout_sec}
              decimals={2}
              onCommit={(v) => sendMode({ stale_timeout_sec: v })}
            />
          </div>
        </SectionPanel>
      </div>

      {/* Pointer Event Audit Log */}
      <SectionPanel
        title="Pointer Event Audit Trail"
        rightSlot={
          <ParamTooltip title="Refresh Logs" description="Fetches recent OS pointer injections, dwell clicks, and safety suppressions.">
            <button
              type="button"
              onClick={() => onSendCommand({ action: 'pointer_get_logs' })}
              className="cad-btn h-6 text-[11px]"
            >
              <RefreshCw className="w-3 h-3" />
              <span>Refresh</span>
            </button>
          </ParamTooltip>
        }
      >
        <div className="cad-inset p-2 max-h-40 overflow-y-auto font-mono text-[10.5px] space-y-1">
          {pointerLogs.length === 0 ? (
            <div className="text-[#707A88] py-3 text-center flex items-center justify-center gap-1.5">
              <MousePointer className="w-3.5 h-3.5" />
              <span>No pointer injection events recorded yet.</span>
            </div>
          ) : (
            pointerLogs
              .slice(-40)
              .reverse()
              .map((log, i) => (
                <div key={i} className="flex items-center justify-between gap-2 border-b border-[#23272E] pb-0.5">
                  <span className="text-[#58BBE8] shrink-0">[{log.event_type || log.action || 'EVENT'}]</span>
                  <span className="text-[#A9B1BC] truncate flex-1">{log.detail || log.message || JSON.stringify(log)}</span>
                  <span className="text-[#707A88] shrink-0">
                    {log.timestamp ? new Date(log.timestamp * 1000).toLocaleTimeString() : ''}
                  </span>
                </div>
              ))
          )}
        </div>
      </SectionPanel>
    </div>
  );
};

import React from 'react';
import { Radio, Zap, Cpu } from 'lucide-react';
import { AppConfig, LidarState, MonitorInfo, OutputConfig } from '../types';
import { NumericField, SelectField, ToggleField, SectionPanel } from './ui/Controls';
import { ParamTooltip } from './ui/Tooltip';
import { TargetDisplayRouter } from './TargetDisplayRouter';
import { PointerControlPanel } from './PointerControlPanel';

interface Props {
  config: AppConfig;
  state: LidarState | null;
  monitors: MonitorInfo[];
  pointerLogs: any[];
  onUpdateConfig: (newConfig: AppConfig) => void;
  onSendCommand: (cmd: Record<string, any>) => void;
}

export const OutputManager: React.FC<Props> = ({
  config,
  state,
  monitors,
  pointerLogs,
  onUpdateConfig,
  onSendCommand,
}) => {
  const updateOutputs = (partial: Partial<OutputConfig>) => {
    onUpdateConfig({ ...config, outputs: { ...config.outputs, ...partial } });
  };

  const udpFmt = (config.outputs.udp_format || 'JSON').toUpperCase();
  const udpRate = config.outputs.udp_rate_hz ?? 120;
  const isNative = Boolean(state?.diagnostics?.native_engine);
  const measuredHz = state?.telemetry?.measured_udp_hz ?? state?.fps ?? 0;
  const serialToUdpMs = state?.telemetry?.serial_to_udp_ms_last ?? 0;

  return (
    <div className="h-full overflow-y-auto space-y-3 pr-1">
      {/* Row 1: Display Window Routing + Dedicated Single-Port High-FPS UDP Engine */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
        <SectionPanel title="Target Display Window & Sub-Region">
          <TargetDisplayRouter
            config={config}
            monitors={monitors}
            onUpdateDisplay={(partial) =>
              onUpdateConfig({ ...config, display: { ...config.display, ...partial } })
            }
            onSendCommand={onSendCommand}
          />
        </SectionPanel>

        <SectionPanel
          title="High-Speed UDP Touch Engine"
          subtitle={`TX: ${measuredHz.toFixed(1)} Hz · Packets: ${state?.diagnostics?.udp_sent ?? 0}`}
          rightSlot={
            <div className="flex items-center gap-1.5">
              {isNative && (
                <span className="cad-badge cad-badge-blue flex items-center gap-1">
                  <Cpu className="w-3 h-3" />
                  <span>C++20 HYPERCORE</span>
                </span>
              )}
              <span className={`cad-badge ${config.outputs.udp_enabled ? 'cad-badge-green' : ''}`}>
                {config.outputs.udp_enabled ? `${udpRate} Hz ACTIVE` : 'OFF'}
              </span>
            </div>
          }
        >
          <ToggleField
            specKey="outputs.udp_enabled"
            checked={config.outputs.udp_enabled}
            onChange={(v) => updateOutputs({ udp_enabled: v })}
          />

          <div className="grid grid-cols-2 gap-2.5">
            <ParamTooltip specKey="outputs.udp_host">
              <div>
                <div className="text-[11px] text-[#A9B1BC] mb-1">Destination IP</div>
                <input
                  type="text"
                  value={config.outputs.udp_host}
                  onChange={(e) => updateOutputs({ udp_host: e.target.value })}
                  className="cad-input"
                />
              </div>
            </ParamTooltip>
            <NumericField
              specKey="outputs.udp_port"
              value={config.outputs.udp_port}
              decimals={0}
              onCommit={(v) => updateOutputs({ udp_port: Math.round(v) })}
            />
          </div>

          <div className="grid grid-cols-2 gap-2.5">
            <SelectField
              specKey="outputs.udp_format"
              value={udpFmt}
              options={[
                { value: 'JSON', label: 'JSON (TD / Unity / Unreal)' },
                { value: 'BINARY', label: 'LSTP Binary v1 (Zero-GC 80B)' },
              ]}
              onChange={(v) => updateOutputs({ udp_format: v })}
            />
            <SelectField
              specKey="outputs.udp_rate_hz"
              value={String(udpRate)}
              options={[
                { value: '60', label: '60 Hz (Standard)' },
                { value: '120', label: '120 Hz (High-Speed)' },
                { value: '240', label: '240 Hz (Ultra Low-Jitter)' },
              ]}
              onChange={(v) => updateOutputs({ udp_rate_hz: Number(v) || 120 })}
            />
          </div>

          {/* Live UDP Performance Strip */}
          <div className="grid grid-cols-3 gap-2 text-[11px] font-mono">
            <div className="cad-inset px-2.5 py-1.5">
              <div className="text-[9.5px] text-[#707A88]">WIRE PROTOCOL</div>
              <div className="text-[#58BBE8] font-semibold">
                {udpFmt === 'BINARY' ? 'LSTP Binary (32B+80B/pt)' : 'Compact JSON touches[]'}
              </div>
            </div>
            <div className="cad-inset px-2.5 py-1.5">
              <div className="text-[9.5px] text-[#707A88]">HOST PIPELINE LAG</div>
              <div className="text-[#6AD279] font-semibold">
                {(state?.latency_ms ?? 0).toFixed(2)} ms
              </div>
            </div>
            <div className="cad-inset px-2.5 py-1.5">
              <div className="text-[9.5px] text-[#707A88]">SERIAL → UDP</div>
              <div className="text-[#ECEFF4] font-semibold">
                {serialToUdpMs > 0 ? `${serialToUdpMs.toFixed(2)} ms` : 'Kernel Timer'}
              </div>
            </div>
          </div>

          <div className="cad-inset p-2 text-[10.5px] font-mono text-[#707A88] flex items-center gap-1.5">
            <Zap className="w-3.5 h-3.5 text-[#0696D7] shrink-0" />
            <span>
              Dedicated single UDP port ({config.outputs.udp_host}:{config.outputs.udp_port}) for TouchDesigner, Unity & Unreal Engine.
            </span>
          </div>

          <button
            type="button"
            onClick={() => onSendCommand({ action: 'test_udp' })}
            className="cad-btn cad-btn-primary w-full"
          >
            <Radio className="w-3.5 h-3.5" />
            <span>Send Test UDP Datagram ({udpFmt})</span>
          </button>

          {state?.diagnostics?.udp_error && (
            <div className="text-[11px] font-mono text-[#F47067]">
              {state.diagnostics.udp_error}
            </div>
          )}
        </SectionPanel>
      </div>

      {/* Row 2: Unified Windows Pointer Control Console */}
      <PointerControlPanel
        config={config}
        state={state}
        pointerLogs={pointerLogs}
        onSendCommand={onSendCommand}
      />
    </div>
  );
};

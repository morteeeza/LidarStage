import React, { useEffect, useRef } from 'react';
import { RefreshCw, Download, Trash2 } from 'lucide-react';
import { LidarState, TelemetrySummary } from '../types';
import { SectionPanel } from './ui/Controls';
import { ParamTooltip } from './ui/Tooltip';

interface Props {
  state: LidarState | null;
  telemetrySnapshot: TelemetrySummary | null;
  onSendCommand: (cmd: Record<string, any>) => void;
}

export const DiagnosticsPanel: React.FC<Props> = ({
  state,
  telemetrySnapshot,
  onSendCommand,
}) => {
  const sparkRef = useRef<HTMLCanvasElement>(null);
  const diag = state?.diagnostics;
  const tel: any = telemetrySnapshot ?? state?.telemetry;

  useEffect(() => {
    const canvas = sparkRef.current;
    if (!canvas || !tel?.latency_history) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const dpr = window.devicePixelRatio || 1;
    const rect = canvas.getBoundingClientRect();
    const w = Math.max(200, rect.width);
    const h = Math.max(60, rect.height);
    if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
    }

    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.fillStyle = '#111316';
    ctx.fillRect(0, 0, w, h);

    const hist = tel.latency_history.slice(-120);
    if (hist.length < 2) return;
    const maxVal = Math.max(20, ...hist);

    ctx.strokeStyle = 'rgba(255,255,255,0.06)';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(0, h / 2);
    ctx.lineTo(w, h / 2);
    ctx.stroke();

    ctx.strokeStyle = '#0696D7';
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    hist.forEach((v: number, i: number) => {
      const x = (i / (hist.length - 1)) * w;
      const y = h - 4 - (v / maxVal) * (h - 8);
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.stroke();
  }, [tel?.latency_history]);

  // Support both Python and Native C++ HyperCore diagnostic field schemas
  const totalPkts = diag?.packets_received ?? diag?.total_packets ?? 0;
  const validPkts = diag?.packets_decoded ?? diag?.valid_packets ?? 0;
  const crcErrs = diag?.crc_failures ?? diag?.crc_errors ?? 0;
  const resyncs = diag?.sector_flushes ?? diag?.header_resyncs ?? 0;
  const validRate = totalPkts > 0 ? ((validPkts / totalPkts) * 100).toFixed(2) : '100.0';

  const latMean = tel?.latency_mean_ms ?? tel?.host_processing_total_ms?.p50 ?? state?.latency_ms ?? 0;
  const latP95 = tel?.latency_p95_ms ?? tel?.host_processing_total_ms?.p95 ?? 0;
  const totalFrames = tel?.total_frames ?? tel?.total_frames_recorded ?? 0;

  return (
    <div className="space-y-3">
      <SectionPanel
        title="Protocol Framing & Telemetry Health"
        subtitle={`Frames analyzed: ${totalFrames} · Uptime: ${Math.round(tel?.uptime_sec ?? 0)}s`}
        rightSlot={
          <div className="flex items-center gap-1.5">
            <ParamTooltip title="Refresh Telemetry Snapshot" description="Fetches latest statistical summary from server.">
              <button
                type="button"
                onClick={() => onSendCommand({ action: 'get_telemetry' })}
                className="cad-btn h-6 text-[11px]"
              >
                <RefreshCw className="w-3 h-3" />
                <span>Poll</span>
              </button>
            </ParamTooltip>
            <ParamTooltip title="Export Telemetry JSON" description="Writes diagnostics telemetry bundle into recordings/.">
              <button
                type="button"
                onClick={() => onSendCommand({ action: 'export_telemetry' })}
                className="cad-btn h-6 text-[11px]"
              >
                <Download className="w-3 h-3" />
                <span>Export</span>
              </button>
            </ParamTooltip>
            <button
              type="button"
              onClick={() => onSendCommand({ action: 'reset_telemetry' })}
              className="cad-btn cad-btn-danger h-6 text-[11px]"
            >
              <Trash2 className="w-3 h-3" />
              <span>Reset</span>
            </button>
          </div>
        }
      >
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-[11px] font-mono">
          <div className="cad-inset p-2.5">
            <div className="text-[9.5px] text-[#707A88]">PACKET VALIDITY</div>
            <div className="text-[14px] font-semibold text-[#6AD279]">{validRate}%</div>
            <div className="text-[10px] text-[#707A88]">
              {validPkts} / {totalPkts}
            </div>
          </div>
          <div className="cad-inset p-2.5">
            <div className="text-[9.5px] text-[#707A88]">CRC / RESYNCS</div>
            <div
              className={`text-[14px] font-semibold ${
                crcErrs > 0 ? 'text-[#E3B341]' : 'text-[#ECEFF4]'
              }`}
            >
              {crcErrs} / {resyncs}
            </div>
            <div className="text-[10px] text-[#707A88]">
              Reconnects: {diag?.reconnects ?? 0}
            </div>
          </div>
          <div className="cad-inset p-2.5">
            <div className="text-[9.5px] text-[#707A88]">LATENCY (MEAN / P95)</div>
            <div className="text-[14px] font-semibold text-[#58BBE8]">
              {Number(latMean).toFixed(2)} / {Number(latP95).toFixed(2)} ms
            </div>
            <div className="text-[10px] text-[#707A88]">
              Max: {Number(tel?.latency_max_ms ?? 0).toFixed(2)} ms
            </div>
          </div>
          <div className="cad-inset p-2.5">
            <div className="text-[9.5px] text-[#707A88]">ANOMALIES (DROP / JUMP)</div>
            <div className="text-[14px] font-semibold text-[#ECEFF4]">
              {tel?.point_drops ?? 0} / {tel?.jump_anomalies ?? 0}
            </div>
            <div className="text-[10px] text-[#707A88]">
              Avg Pts: {Number(tel?.avg_points ?? state?.point_count ?? 0).toFixed(0)} · Trk: {Number(tel?.avg_tracks ?? state?.tracks?.length ?? 0).toFixed(1)}
            </div>
          </div>
        </div>

        <div>
          <div className="flex justify-between text-[10.5px] font-mono text-[#707A88] mb-1">
            <span>PIPELINE FRAME PROCESSING LATENCY HISTORY</span>
            <span>P99: {Number(tel?.latency_p99_ms ?? 0).toFixed(2)} ms</span>
          </div>
          <div className="h-24 border border-[#2C313A] rounded-[2px] overflow-hidden">
            <canvas ref={sparkRef} className="w-full h-full block" />
          </div>
        </div>
      </SectionPanel>

      <SectionPanel title="Telemetry Anomaly & System Event Log">
        <div className="cad-inset p-2 max-h-48 overflow-y-auto font-mono text-[10.5px] space-y-1">
          {(tel?.recent_events ?? []).length === 0 ? (
            <div className="text-[#707A88] py-4 text-center">No anomalies or system warnings logged.</div>
          ) : (
            (tel?.recent_events ?? [])
              .slice()
              .reverse()
              .map((ev: any, i: number) => (
                <div key={i} className="flex items-center justify-between gap-2 border-b border-[#23272E] pb-0.5">
                  <span className="text-[#D29922] shrink-0">[{ev.category}]</span>
                  <span className="text-[#ECEFF4] flex-1 truncate">{ev.message}</span>
                  <span className="text-[#707A88] shrink-0">#{ev.frame}</span>
                </div>
              ))
          )}
        </div>
      </SectionPanel>
    </div>
  );
};

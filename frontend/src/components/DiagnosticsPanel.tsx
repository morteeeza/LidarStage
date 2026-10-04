import React, { useState } from 'react';
import { LidarState } from '../types';
import { ShieldCheck, AlertCircle, CircleDot, HardDrive, Download, Copy, Play, RotateCcw, DownloadCloud, Gauge } from 'lucide-react';

interface DiagnosticsPanelProps {
  state: LidarState | null;
  onSendCommand: (cmd: Record<string, any>) => void;
}

export const DiagnosticsPanel: React.FC<DiagnosticsPanelProps> = ({ state, onSendCommand }) => {
  const [copied, setCopied] = useState(false);

  if (!state) return null;

  const d = state.diagnostics;

  const handleCopyDiagnostics = () => {
    const report = JSON.stringify(state, null, 2);
    navigator.clipboard.writeText(report);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  const handleToggleRecording = () => {
    if (state.recording.is_recording) {
      onSendCommand({ action: 'stop_recording' });
    } else {
      onSendCommand({ action: 'start_recording', prefix: 'exhibition' });
    }
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 24, maxWidth: 900, margin: '0 auto', padding: 20 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div>
          <h2 style={{ fontSize: 20, fontWeight: 700 }}>System Health & Protocol Diagnostics</h2>
          <p style={{ fontSize: 13, color: 'var(--text-secondary)' }}>
            Real-time telemetry, framing health, CRC integrity, and low-level packet capture.
          </p>
        </div>

        <button
          onClick={handleCopyDiagnostics}
          style={{
            padding: '8px 14px',
            backgroundColor: 'var(--bg-surface-hover)',
            border: '1px solid var(--border-strong)',
            borderRadius: 6,
            color: '#fff',
            display: 'flex',
            alignItems: 'center',
            gap: 6,
            fontSize: 12,
            fontWeight: 600,
          }}
        >
          <Copy size={14} /> {copied ? 'Copied to Clipboard!' : 'Export Diagnostics'}
        </button>
      </div>

      {/* Metric Cards Grid */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: 14 }}>
        <div style={{ padding: 16, backgroundColor: 'var(--bg-surface)', borderRadius: 8, border: '1px solid var(--border-subtle)' }}>
          <span style={{ fontSize: 11, color: 'var(--text-tertiary)' }}>PIPELINE LATENCY</span>
          <p className="mono" style={{ fontSize: 22, fontWeight: 700, color: state.latency_ms < 15 ? '#00ffaa' : '#f59e0b', marginTop: 4 }}>
            {state.latency_ms.toFixed(1)} ms
          </p>
          <span style={{ fontSize: 11, color: 'var(--text-secondary)' }}>Target: &lt; 20 ms</span>
        </div>

        <div style={{ padding: 16, backgroundColor: 'var(--bg-surface)', borderRadius: 8, border: '1px solid var(--border-subtle)' }}>
          <span style={{ fontSize: 11, color: 'var(--text-tertiary)' }}>FRAME RATE</span>
          <p className="mono" style={{ fontSize: 22, fontWeight: 700, color: state.fps > 50 ? '#00ffaa' : '#38bdf8', marginTop: 4 }}>
            {state.fps.toFixed(1)} FPS
          </p>
          <span style={{ fontSize: 11, color: 'var(--text-secondary)' }}>Engine Broadcast</span>
        </div>

        <div style={{ padding: 16, backgroundColor: 'var(--bg-surface)', borderRadius: 8, border: '1px solid var(--border-subtle)' }}>
          <span style={{ fontSize: 11, color: 'var(--text-tertiary)' }}>PACKETS DECODED</span>
          <p className="mono" style={{ fontSize: 22, fontWeight: 700, color: '#fff', marginTop: 4 }}>
            {d.packets_decoded.toLocaleString()}
          </p>
          <span style={{ fontSize: 11, color: 'var(--text-secondary)' }}>{d.bytes_received.toLocaleString()} bytes</span>
        </div>

        <div style={{ padding: 16, backgroundColor: 'var(--bg-surface)', borderRadius: 8, border: '1px solid var(--border-subtle)' }}>
          <span style={{ fontSize: 11, color: 'var(--text-tertiary)' }}>CRC8 CHECKSUM ERRORS</span>
          <p className="mono" style={{ fontSize: 22, fontWeight: 700, color: d.crc_failures === 0 ? '#10b981' : '#f43f5e', marginTop: 4 }}>
            {d.crc_failures}
          </p>
          <span style={{ fontSize: 11, color: d.crc_failures === 0 ? '#10b981' : '#f43f5e' }}>
            {d.crc_failures === 0 ? '100% Integrity' : 'Packet corruption detected'}
          </span>
        </div>
      </div>

      {/* High-Precision Hardware Telemetry & Latency Profiler */}
      {state.telemetry && state.telemetry.buffer_frames_analyzed > 0 && (
        <div style={{ backgroundColor: 'var(--bg-surface)', borderRadius: 10, border: '1px solid var(--border-subtle)', padding: 18 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 14 }}>
            <div>
              <h3 style={{ fontSize: 14, fontWeight: 700, color: '#fff', margin: 0, display: 'flex', alignItems: 'center', gap: 6 }}>
                <Gauge size={16} color="var(--accent-cyan)" />
                Hardware Telemetry & Latency Profiler
              </h3>
              <p style={{ fontSize: 11, color: 'var(--text-secondary)', margin: '4px 0 0 0' }}>
                Zero-allocation circular ring buffer latency benchmarks across {state.telemetry.buffer_frames_analyzed} frames ({state.telemetry.total_frames_recorded} lifetime).
              </p>
            </div>
            <div style={{ display: 'flex', gap: 8 }}>
              <button
                onClick={() => onSendCommand({ action: 'reset_telemetry' })}
                style={{
                  padding: '6px 12px',
                  backgroundColor: 'rgba(255, 255, 255, 0.06)',
                  border: '1px solid var(--border-subtle)',
                  borderRadius: 6,
                  color: 'var(--text-secondary)',
                  fontSize: 11,
                  display: 'flex',
                  alignItems: 'center',
                  gap: 4,
                  cursor: 'pointer',
                }}
                title="Reset zero-allocation telemetry buffer"
              >
                <RotateCcw size={12} /> Reset Buffer
              </button>
              <button
                onClick={() => onSendCommand({ action: 'export_telemetry' })}
                style={{
                  padding: '6px 12px',
                  backgroundColor: 'rgba(0, 229, 255, 0.1)',
                  border: '1px solid var(--accent-cyan)',
                  borderRadius: 6,
                  color: 'var(--accent-cyan)',
                  fontSize: 11,
                  fontWeight: 600,
                  display: 'flex',
                  alignItems: 'center',
                  gap: 4,
                  cursor: 'pointer',
                }}
                title="Export detailed telemetry metrics to JSON"
              >
                <DownloadCloud size={12} /> Export JSON
              </button>
            </div>
          </div>

          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }} className="mono">
            <thead>
              <tr style={{ borderBottom: '1px solid var(--border-strong)', color: 'var(--text-tertiary)', textAlign: 'right' }}>
                <th style={{ textAlign: 'left', padding: '6px 0', fontWeight: 600 }}>Metric Stage</th>
                <th style={{ padding: '6px 8px', fontWeight: 600 }}>p50 (Median)</th>
                <th style={{ padding: '6px 8px', fontWeight: 600 }}>p95</th>
                <th style={{ padding: '6px 8px', fontWeight: 600 }}>p99</th>
                <th style={{ padding: '6px 8px', fontWeight: 600 }}>Mean</th>
                <th style={{ padding: '6px 0', fontWeight: 600 }}>Std (Jitter)</th>
              </tr>
            </thead>
            <tbody>
              {state.telemetry.host_total_ms && (
                <tr style={{ borderBottom: '1px solid var(--border-subtle)', color: '#00ffaa' }}>
                  <td style={{ padding: '8px 0', textAlign: 'left', fontWeight: 700 }}>Host Total Latency</td>
                  <td style={{ textAlign: 'right', padding: '8px 8px' }}>{state.telemetry.host_total_ms.p50.toFixed(2)} ms</td>
                  <td style={{ textAlign: 'right', padding: '8px 8px' }}>{state.telemetry.host_total_ms.p95.toFixed(2)} ms</td>
                  <td style={{ textAlign: 'right', padding: '8px 8px' }}>{state.telemetry.host_total_ms.p99.toFixed(2)} ms</td>
                  <td style={{ textAlign: 'right', padding: '8px 8px' }}>{state.telemetry.host_total_ms.mean.toFixed(2)} ms</td>
                  <td style={{ textAlign: 'right', padding: '8px 0' }}>{state.telemetry.host_total_ms.std.toFixed(2)} ms</td>
                </tr>
              )}
              {state.telemetry.pipeline_latency_ms && (
                <tr style={{ borderBottom: '1px solid var(--border-subtle)' }}>
                  <td style={{ padding: '8px 0', textAlign: 'left', color: 'var(--text-secondary)' }}>Pipeline Stage (Parsing, Calibration, Warping)</td>
                  <td style={{ textAlign: 'right', padding: '8px 8px', color: '#fff' }}>{state.telemetry.pipeline_latency_ms.p50.toFixed(2)} ms</td>
                  <td style={{ textAlign: 'right', padding: '8px 8px', color: '#fff' }}>{state.telemetry.pipeline_latency_ms.p95.toFixed(2)} ms</td>
                  <td style={{ textAlign: 'right', padding: '8px 8px', color: '#fff' }}>{state.telemetry.pipeline_latency_ms.p99.toFixed(2)} ms</td>
                  <td style={{ textAlign: 'right', padding: '8px 8px', color: '#fff' }}>{state.telemetry.pipeline_latency_ms.mean.toFixed(2)} ms</td>
                  <td style={{ textAlign: 'right', padding: '8px 0', color: '#fff' }}>{state.telemetry.pipeline_latency_ms.std.toFixed(2)} ms</td>
                </tr>
              )}
              {state.telemetry.tracker_latency_ms && (
                <tr style={{ borderBottom: '1px solid var(--border-subtle)' }}>
                  <td style={{ padding: '8px 0', textAlign: 'left', color: 'var(--text-secondary)' }}>Tracker Stage (Clustering, DEMA, Prediction)</td>
                  <td style={{ textAlign: 'right', padding: '8px 8px', color: '#fff' }}>{state.telemetry.tracker_latency_ms.p50.toFixed(2)} ms</td>
                  <td style={{ textAlign: 'right', padding: '8px 8px', color: '#fff' }}>{state.telemetry.tracker_latency_ms.p95.toFixed(2)} ms</td>
                  <td style={{ textAlign: 'right', padding: '8px 8px', color: '#fff' }}>{state.telemetry.tracker_latency_ms.p99.toFixed(2)} ms</td>
                  <td style={{ textAlign: 'right', padding: '8px 8px', color: '#fff' }}>{state.telemetry.tracker_latency_ms.mean.toFixed(2)} ms</td>
                  <td style={{ textAlign: 'right', padding: '8px 0', color: '#fff' }}>{state.telemetry.tracker_latency_ms.std.toFixed(2)} ms</td>
                </tr>
              )}
              {state.telemetry.frame_interval_ms && (
                <tr style={{ borderBottom: '1px solid var(--border-subtle)' }}>
                  <td style={{ padding: '8px 0', textAlign: 'left', color: 'var(--text-secondary)' }}>Scan Interval & Interval Jitter</td>
                  <td style={{ textAlign: 'right', padding: '8px 8px', color: '#38bdf8' }}>{state.telemetry.frame_interval_ms.p50.toFixed(1)} ms</td>
                  <td style={{ textAlign: 'right', padding: '8px 8px', color: '#38bdf8' }}>{state.telemetry.frame_interval_ms.p95.toFixed(1)} ms</td>
                  <td style={{ textAlign: 'right', padding: '8px 8px', color: '#38bdf8' }}>{state.telemetry.frame_interval_ms.p99.toFixed(1)} ms</td>
                  <td style={{ textAlign: 'right', padding: '8px 8px', color: '#38bdf8' }}>{state.telemetry.frame_interval_ms.mean.toFixed(1)} ms</td>
                  <td style={{ textAlign: 'right', padding: '8px 0', color: '#f59e0b' }}>±{state.telemetry.frame_interval_ms.std.toFixed(2)} ms</td>
                </tr>
              )}
              {state.telemetry.sensor_speed_hz && (
                <tr>
                  <td style={{ padding: '8px 0', textAlign: 'left', color: 'var(--text-secondary)' }}>Sensor Rotation Frequency</td>
                  <td style={{ textAlign: 'right', padding: '8px 8px', color: '#fff' }}>{state.telemetry.sensor_speed_hz.p50.toFixed(2)} Hz</td>
                  <td style={{ textAlign: 'right', padding: '8px 8px', color: '#fff' }}>{state.telemetry.sensor_speed_hz.p95.toFixed(2)} Hz</td>
                  <td style={{ textAlign: 'right', padding: '8px 8px', color: '#fff' }}>{state.telemetry.sensor_speed_hz.p99.toFixed(2)} Hz</td>
                  <td style={{ textAlign: 'right', padding: '8px 8px', color: '#fff' }}>{state.telemetry.sensor_speed_hz.mean.toFixed(2)} Hz</td>
                  <td style={{ textAlign: 'right', padding: '8px 0', color: '#fff' }}>±{state.telemetry.sensor_speed_hz.std.toFixed(2)} Hz</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}

      {/* Detailed Diagnostics Table */}
      <div style={{ backgroundColor: 'var(--bg-surface)', borderRadius: 10, border: '1px solid var(--border-subtle)', padding: 18 }}>
        <h3 style={{ fontSize: 14, fontWeight: 600, marginBottom: 14 }}>Framing & Transport Counters</h3>
        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }} className="mono">
          <tbody>
            <tr style={{ borderBottom: '1px solid var(--border-subtle)' }}>
              <td style={{ padding: '8px 0', color: 'var(--text-secondary)' }}>Serial Port Connection</td>
              <td style={{ textAlign: 'right', color: '#fff' }}>{state.port}</td>
            </tr>
            <tr style={{ borderBottom: '1px solid var(--border-subtle)' }}>
              <td style={{ padding: '8px 0', color: 'var(--text-secondary)' }}>Rotational Frequency (Hz)</td>
              <td style={{ textAlign: 'right', color: '#00ffaa' }}>{state.speed_hz.toFixed(2)} Hz</td>
            </tr>
            <tr style={{ borderBottom: '1px solid var(--border-subtle)' }}>
              <td style={{ padding: '8px 0', color: 'var(--text-secondary)' }}>Discarded Bytes (Stream Realignment)</td>
              <td style={{ textAlign: 'right', color: d.discarded_bytes === 0 ? '#10b981' : '#f59e0b' }}>{d.discarded_bytes}</td>
            </tr>
            <tr style={{ borderBottom: '1px solid var(--border-subtle)' }}>
              <td style={{ padding: '8px 0', color: 'var(--text-secondary)' }}>Invalid / Zero-Distance Samples</td>
              <td style={{ textAlign: 'right', color: '#fff' }}>{d.invalid_samples.toLocaleString()}</td>
            </tr>
            <tr style={{ borderBottom: '1px solid var(--border-subtle)' }}>
              <td style={{ padding: '8px 0', color: 'var(--text-secondary)' }}>Reconnection Watchdog Triggers</td>
              <td style={{ textAlign: 'right', color: '#fff' }}>{state.reconnect_count}</td>
            </tr>
            <tr>
              <td style={{ padding: '8px 0', color: 'var(--text-secondary)' }}>Last Packet Timestamp</td>
              <td style={{ textAlign: 'right', color: '#fff' }}>{d.last_packet_time.toFixed(3)}s</td>
            </tr>
          </tbody>
        </table>
      </div>

      {/* Real-time Filter Statistics */}
      {state.filter_stats && (
        <div style={{ backgroundColor: 'var(--bg-surface)', borderRadius: 10, border: '1px solid var(--border-subtle)', padding: 18 }}>
          <h3 style={{ fontSize: 14, fontWeight: 600, marginBottom: 14 }}>Real-Time Point Filter & Rejection Statistics</h3>
          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }} className="mono">
            <tbody>
              <tr style={{ borderBottom: '1px solid var(--border-subtle)' }}>
                <td style={{ padding: '8px 0', color: 'var(--text-secondary)' }}>Raw Points Received</td>
                <td style={{ textAlign: 'right', color: '#fff' }}>{state.filter_stats.raw_count}</td>
              </tr>
              <tr style={{ borderBottom: '1px solid var(--border-subtle)' }}>
                <td style={{ padding: '8px 0', color: 'var(--text-secondary)' }}>Points Passing All Filters (Valid)</td>
                <td style={{ textAlign: 'right', color: '#00ffaa' }}>{state.filter_stats.valid_count}</td>
              </tr>
              <tr style={{ borderBottom: '1px solid var(--border-subtle)' }}>
                <td style={{ padding: '8px 0', color: 'var(--text-secondary)' }}>Static Background Rejected</td>
                <td style={{ textAlign: 'right', color: '#38bdf8' }}>{state.filter_stats.rejected_background}</td>
              </tr>
              <tr style={{ borderBottom: '1px solid var(--border-subtle)' }}>
                <td style={{ padding: '8px 0', color: 'var(--text-secondary)' }}>Outside Interaction Zone Rejected</td>
                <td style={{ textAlign: 'right', color: '#f59e0b' }}>{state.filter_stats.rejected_outside_zone}</td>
              </tr>
              <tr style={{ borderBottom: '1px solid var(--border-subtle)' }}>
                <td style={{ padding: '8px 0', color: 'var(--text-secondary)' }}>Near-Sensor Noise Rejected</td>
                <td style={{ textAlign: 'right', color: '#f43f5e' }}>{state.filter_stats.rejected_near_noise}</td>
              </tr>
              <tr style={{ borderBottom: '1px solid var(--border-subtle)' }}>
                <td style={{ padding: '8px 0', color: 'var(--text-secondary)' }}>Distance Min/Max Out of Range</td>
                <td style={{ textAlign: 'right', color: '#94a3b8' }}>{state.filter_stats.rejected_distance}</td>
              </tr>
              <tr>
                <td style={{ padding: '8px 0', color: 'var(--text-secondary)' }}>Low Return Intensity Rejected</td>
                <td style={{ textAlign: 'right', color: '#94a3b8' }}>{state.filter_stats.rejected_intensity}</td>
              </tr>
            </tbody>
          </table>
        </div>
      )}

      {/* Raw Capture / Session Recorder */}
      <div style={{ backgroundColor: 'var(--bg-surface)', borderRadius: 10, border: '1px solid var(--border-subtle)', padding: 18 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <div>
            <h3 style={{ fontSize: 14, fontWeight: 600 }}>Raw Packet Capture & Session Recording</h3>
            <p style={{ fontSize: 12, color: 'var(--text-secondary)', marginTop: 2 }}>
              Records full point cloud streams to `.ldf` files for deterministic replay and offline calibration.
            </p>
          </div>

          <button
            onClick={handleToggleRecording}
            style={{
              padding: '10px 18px',
              borderRadius: 6,
              fontSize: 13,
              fontWeight: 700,
              backgroundColor: state.recording.is_recording ? '#f43f5e' : 'var(--accent-cyan)',
              color: state.recording.is_recording ? '#fff' : '#000',
              display: 'flex',
              alignItems: 'center',
              gap: 8,
            }}
          >
            <CircleDot size={16} />
            {state.recording.is_recording ? 'Stop Recording' : 'Start Recording'}
          </button>
        </div>

        {state.recording.is_recording && (
          <div style={{ marginTop: 14, padding: 12, backgroundColor: 'rgba(244, 63, 94, 0.1)', border: '1px solid #f43f5e', borderRadius: 6, display: 'flex', justifyContent: 'space-between', fontSize: 12 }} className="mono">
            <span>RECORDING: <strong>{state.recording.filename}</strong></span>
            <span>FRAMES CAPTURED: <strong>{state.recording.frames}</strong></span>
          </div>
        )}
      </div>
    </div>
  );
};

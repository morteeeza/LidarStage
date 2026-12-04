import React, { useState } from 'react';
import { Circle, Square, Play, Pause, RefreshCw, FolderOpen } from 'lucide-react';
import { LidarState } from '../types';
import { SectionPanel } from './ui/Controls';
import { ParamTooltip } from './ui/Tooltip';

interface Props {
  state: LidarState | null;
  recordings: { filename: string; size: number; path: string }[];
  onSendCommand: (cmd: Record<string, any>) => void;
}

export const ReplayControls: React.FC<Props> = ({
  state,
  recordings,
  onSendCommand,
}) => {
  const [prefix, setPrefix] = useState('exhibition');
  const rec = state?.recording;
  const rep = state?.replay;

  return (
    <div className="space-y-3">
      {/* .ldf Raw Frame Recording */}
      <SectionPanel
        title="Raw LiDAR Frame Recorder (.ldf)"
        rightSlot={
          <span className={`cad-badge ${rec?.is_recording ? 'cad-badge-red' : ''}`}>
            {rec?.is_recording ? `REC · ${rec.frames} FR` : 'IDLE'}
          </span>
        }
      >
        <div className="flex gap-2">
          <input
            type="text"
            value={prefix}
            onChange={(e) => setPrefix(e.target.value)}
            disabled={Boolean(rec?.is_recording)}
            placeholder="Session filename prefix..."
            className="cad-input flex-1"
          />
          {!rec?.is_recording ? (
            <button
              type="button"
              onClick={() =>
                onSendCommand({ action: 'start_recording', prefix: prefix.trim() || 'session' })
              }
              className="cad-btn cad-btn-danger shrink-0"
            >
              <Circle className="w-3 h-3 fill-current" />
              <span>Record</span>
            </button>
          ) : (
            <button
              type="button"
              onClick={() => onSendCommand({ action: 'stop_recording' })}
              className="cad-btn shrink-0"
            >
              <Square className="w-3 h-3 fill-current" />
              <span>Stop</span>
            </button>
          )}
        </div>
        {rec?.filename && (
          <div className="text-[11px] font-mono text-[#707A88]">
            File: {rec.filename} ({rec.frames} frames)
          </div>
        )}
      </SectionPanel>

      {/* Deterministic Replay Deck */}
      <SectionPanel
        title="Deterministic Session Replay"
        subtitle={rep?.is_loaded ? rep.filename : 'Select a recorded .ldf stream below'}
        rightSlot={
          <button
            type="button"
            onClick={() => onSendCommand({ action: 'list_recordings' })}
            className="cad-btn h-6 text-[11px]"
          >
            <RefreshCw className="w-3 h-3" />
            <span>Scan</span>
          </button>
        }
      >
        {rep?.is_loaded && (
          <div className="cad-inset p-2.5 space-y-2.5">
            <div className="flex items-center justify-between text-[11px] font-mono">
              <span className="text-[#ECEFF4]">
                Frame {rep.current_frame} / {rep.total_frames}
              </span>
              <span className="text-[#58BBE8]">{rep.speed}x</span>
            </div>

            <input
              type="range"
              min={0}
              max={100}
              step={0.5}
              value={Math.round(((rep.progress ?? (rep.total_frames ? rep.current_frame / rep.total_frames : 0)) * 100))}
              onChange={(e) =>
                onSendCommand({ action: 'replay_seek', percent: parseFloat(e.target.value) / 100 })
              }
              className="cad-slider"
            />

            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-1.5">
                {!rep.is_playing || rep.is_paused ? (
                  <button
                    type="button"
                    onClick={() =>
                      onSendCommand({ action: rep.is_paused ? 'replay_resume' : 'replay_play' })
                    }
                    className="cad-btn cad-btn-primary h-7"
                  >
                    <Play className="w-3.5 h-3.5" />
                    <span>{rep.is_paused ? 'Resume' : 'Play'}</span>
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={() => onSendCommand({ action: 'replay_pause' })}
                    className="cad-btn cad-btn-warning h-7"
                  >
                    <Pause className="w-3.5 h-3.5" />
                    <span>Pause</span>
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => onSendCommand({ action: 'replay_stop' })}
                  className="cad-btn h-7"
                >
                  <Square className="w-3.5 h-3.5" />
                  <span>Stop</span>
                </button>
              </div>

              <ParamTooltip title="Replay Speed" description="Adjusts playback time multiplier.">
                <div className="flex items-center gap-1">
                  {[0.5, 1.0, 2.0, 4.0].map((sp) => (
                    <button
                      key={sp}
                      type="button"
                      onClick={() => onSendCommand({ action: 'replay_speed', speed: sp })}
                      className={`cad-btn h-6 px-2 text-[10.5px] font-mono ${
                        rep.speed === sp ? 'cad-btn-primary' : ''
                      }`}
                    >
                      {sp}x
                    </button>
                  ))}
                </div>
              </ParamTooltip>
            </div>
          </div>
        )}

        <div className="cad-inset p-2 max-h-52 overflow-y-auto space-y-1">
          {recordings.length === 0 ? (
            <div className="text-[#707A88] text-[11px] py-4 text-center">
              No .ldf recordings found in recordings/.
            </div>
          ) : (
            recordings.map((r) => (
              <div
                key={r.filename}
                className="flex items-center justify-between gap-2 px-2 py-1.5 rounded-[2px] bg-[#1C1F24] border border-[#2C313A]"
              >
                <div className="min-w-0">
                  <div className="text-[11.5px] font-mono text-[#ECEFF4] truncate">{r.filename}</div>
                  <div className="text-[10px] font-mono text-[#707A88]">
                    {(r.size / 1024).toFixed(1)} KB
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => {
                    onSendCommand({ action: 'replay_load', filename: r.filename });
                    onSendCommand({ action: 'replay_play' });
                  }}
                  className="cad-btn cad-btn-primary h-6 text-[10.5px] shrink-0"
                >
                  <FolderOpen className="w-3 h-3" />
                  <span>Load & Play</span>
                </button>
              </div>
            ))
          )}
        </div>
      </SectionPanel>
    </div>
  );
};

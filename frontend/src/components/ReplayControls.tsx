import React from 'react';
import { LidarState } from '../types';
import { Play, Pause, Square, Repeat, FastForward, FolderOpen, Film } from 'lucide-react';

interface ReplayControlsProps {
  state: LidarState | null;
  recordings: { filename: string; size: number; path: string }[];
  onSendCommand: (cmd: Record<string, any>) => void;
}

export const ReplayControls: React.FC<ReplayControlsProps> = ({ state, recordings, onSendCommand }) => {
  if (!state) return null;

  const replay = state.replay;

  const handlePlayPause = () => {
    if (replay.is_playing) {
      if (replay.is_paused) {
        onSendCommand({ action: 'replay_resume' });
      } else {
        onSendCommand({ action: 'replay_pause' });
      }
    } else {
      onSendCommand({ action: 'replay_play' });
    }
  };

  const handleStop = () => {
    onSendCommand({ action: 'replay_stop' });
  };

  const handleSeek = (e: React.ChangeEvent<HTMLInputElement>) => {
    const pct = parseFloat(e.target.value) / 100.0;
    onSendCommand({ action: 'replay_seek', percent: pct });
  };

  const handleSetSpeed = (speed: number) => {
    onSendCommand({ action: 'replay_speed', speed });
  };

  const handleLoadFile = (filename: string) => {
    onSendCommand({ action: 'replay_load', filename });
    onSendCommand({ action: 'replay_play' });
  };

  const handleSwitchToLive = () => {
    onSendCommand({ action: 'set_source', source: 'serial' });
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 24, maxWidth: 900, margin: '0 auto', padding: 20 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div>
          <h2 style={{ fontSize: 20, fontWeight: 700 }}>Recording & Deterministic Replay Engine</h2>
          <p style={{ fontSize: 13, color: 'var(--text-secondary)' }}>
            Replay captured exhibition sessions for offline interactive tuning and QA testing.
          </p>
        </div>

        {state.source === 'replay' ? (
          <button
            onClick={handleSwitchToLive}
            style={{
              padding: '8px 16px',
              backgroundColor: 'var(--bg-surface-hover)',
              border: '1px solid var(--accent-cyan)',
              color: 'var(--accent-cyan)',
              borderRadius: 6,
              fontSize: 12,
              fontWeight: 600,
            }}
          >
            Switch to Live Sensor
          </button>
        ) : (
          <span style={{ fontSize: 12, color: 'var(--text-tertiary)' }} className="mono">
            CURRENT: LIVE STREAMING
          </span>
        )}
      </div>

      {/* Main Playback Bar Card */}
      <div style={{ backgroundColor: 'var(--bg-surface)', border: '1px solid var(--border-subtle)', borderRadius: 10, padding: 20 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <Film size={18} color="#00ffaa" />
            <span style={{ fontWeight: 600, fontSize: 14 }}>
              {replay.loaded_file ? replay.loaded_file : 'No recording loaded'}
            </span>
          </div>

          <span className="mono" style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
            FRAME {replay.current_frame} / {replay.total_frames} ({replay.progress_percent}%)
          </span>
        </div>

        {/* Timeline Scrubber */}
        <input
          type="range"
          min={0}
          max={100}
          step={0.1}
          value={replay.progress_percent || 0}
          onChange={handleSeek}
          disabled={replay.total_frames === 0}
          style={{ width: '100%', cursor: 'pointer', accentColor: 'var(--accent-cyan)' }}
        />

        {/* Playback Transport Buttons */}
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: 16 }}>
          <div style={{ display: 'flex', gap: 10 }}>
            <button
              onClick={handlePlayPause}
              disabled={replay.total_frames === 0}
              style={{
                padding: '8px 16px',
                backgroundColor: 'var(--accent-cyan)',
                borderRadius: 6,
                color: '#000',
                fontWeight: 700,
                display: 'flex',
                alignItems: 'center',
                gap: 6,
                fontSize: 13,
              }}
            >
              {replay.is_playing && !replay.is_paused ? <Pause size={16} /> : <Play size={16} />}
              {replay.is_playing && !replay.is_paused ? 'Pause' : 'Play'}
            </button>

            <button
              onClick={handleStop}
              disabled={replay.total_frames === 0}
              style={{
                padding: '8px 14px',
                backgroundColor: 'var(--bg-surface-hover)',
                border: '1px solid var(--border-strong)',
                borderRadius: 6,
                color: '#fff',
                display: 'flex',
                alignItems: 'center',
                gap: 6,
                fontSize: 13,
              }}
            >
              <Square size={16} /> Stop
            </button>
          </div>

          {/* Speed Selectors */}
          <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
            <span style={{ fontSize: 12, color: 'var(--text-tertiary)', marginRight: 4 }}>Speed:</span>
            {[0.25, 0.5, 1.0, 2.0, 4.0].map((s) => (
              <button
                key={s}
                onClick={() => handleSetSpeed(s)}
                style={{
                  padding: '4px 8px',
                  borderRadius: 4,
                  fontSize: 11,
                  fontWeight: 600,
                  backgroundColor: replay.speed === s ? 'var(--accent-cyan)' : 'var(--bg-surface-active)',
                  color: replay.speed === s ? '#000' : '#fff',
                }}
              >
                {s}x
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* Available Recordings List */}
      <div style={{ backgroundColor: 'var(--bg-surface)', border: '1px solid var(--border-subtle)', borderRadius: 10, padding: 18 }}>
        <h3 style={{ fontSize: 14, fontWeight: 600, marginBottom: 12 }}>Saved Session Captures</h3>
        {recordings.length > 0 ? (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            {recordings.map((rec) => (
              <div
                key={rec.filename}
                style={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  padding: '10px 14px',
                  backgroundColor: 'var(--bg-base)',
                  borderRadius: 6,
                  border: '1px solid var(--border-subtle)',
                }}
              >
                <div>
                  <strong style={{ fontSize: 13, color: '#fff' }}>{rec.filename}</strong>
                  <span className="mono" style={{ fontSize: 11, color: 'var(--text-tertiary)', marginLeft: 12 }}>
                    {(rec.size / 1024).toFixed(1)} KB
                  </span>
                </div>
                <button
                  onClick={() => handleLoadFile(rec.filename)}
                  style={{
                    padding: '6px 12px',
                    backgroundColor: 'var(--bg-surface-hover)',
                    border: '1px solid var(--border-strong)',
                    borderRadius: 4,
                    color: 'var(--accent-cyan)',
                    fontSize: 12,
                    fontWeight: 600,
                  }}
                >
                  Load &amp; Replay
                </button>
              </div>
            ))}
          </div>
        ) : (
          <p style={{ fontSize: 12, color: 'var(--text-tertiary)', textAlign: 'center', padding: 20 }}>
            No recording sessions found in recordings directory. You can record live sessions from the Diagnostics tab.
          </p>
        )}
      </div>
    </div>
  );
};

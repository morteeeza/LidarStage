import React, { useRef, useEffect, useState, useCallback } from 'react';
import { LidarState, TrackData, ZoneData } from '../types';
import { ZoomIn, ZoomOut, RotateCcw, Eye, Crosshair } from 'lucide-react';

interface StageCanvasProps {
  state: LidarState | null;
  presentationMode?: boolean;
}

export const StageCanvas: React.FC<StageCanvasProps> = ({ state, presentationMode = false }) => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  // Viewport navigation state (meters to pixels)
  const [scale, setScale] = useState(110); // pixels per meter
  const [offset, setOffset] = useState({ x: 0, y: 0 }); // pixel pan offset
  const [isDragging, setIsDragging] = useState(false);
  const [dragStart, setDragStart] = useState({ x: 0, y: 0 });

  // Display toggles
  const [showPoints, setShowPoints] = useState(true);
  const [showTrails, setShowTrails] = useState(true);
  const [showVectors, setShowVectors] = useState(true);
  const [showGrid, setShowGrid] = useState(true);

  // Reset view to center
  const resetView = useCallback(() => {
    setScale(110);
    setOffset({ x: 0, y: 0 });
  }, []);

  // Handle canvas drag/pan
  const handleMouseDown = (e: React.MouseEvent) => {
    setIsDragging(true);
    setDragStart({ x: e.clientX - offset.x, y: e.clientY - offset.y });
  };

  const handleMouseMove = (e: React.MouseEvent) => {
    if (isDragging) {
      setOffset({
        x: e.clientX - dragStart.x,
        y: e.clientY - dragStart.y,
      });
    }
  };

  const handleMouseUp = () => setIsDragging(false);

  const handleWheel = (e: React.WheelEvent) => {
    e.preventDefault();
    const zoomFactor = e.deltaY < 0 ? 1.12 : 0.88;
    setScale((prev) => Math.max(30, Math.min(400, prev * zoomFactor)));
  };

  // Render loop
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    // Handle HiDPI screens
    const dpr = window.devicePixelRatio || 1;
    const rect = canvas.getBoundingClientRect();
    canvas.width = rect.width * dpr;
    canvas.height = rect.height * dpr;
    ctx.scale(dpr, dpr);

    const w = rect.width;
    const h = rect.height;
    const cx = w / 2 + offset.x;
    const cy = h / 2 + offset.y;

    // Coordinate conversion: Stage meters (x right, y up) to Canvas screen pixels
    const toScreenX = (mX: number) => cx + mX * scale;
    const toScreenY = (mY: number) => cy - mY * scale; // Invert Y so up is positive

    // 1. Clear Background
    ctx.fillStyle = '#0a0c10';
    ctx.fillRect(0, 0, w, h);

    // 2. Draw Polar Range Grid & Distance Rings
    if (showGrid) {
      ctx.lineWidth = 1;
      // Concentric circles at 1m, 2m, 3m, 4m, 5m, 6m
      for (let r = 1; r <= 6; r++) {
        const pxRadius = r * scale;
        ctx.beginPath();
        ctx.arc(cx, cy, pxRadius, 0, Math.PI * 2);
        ctx.strokeStyle = r % 2 === 0 ? 'rgba(255, 255, 255, 0.08)' : 'rgba(255, 255, 255, 0.04)';
        ctx.stroke();

        // Distance label
        ctx.fillStyle = 'rgba(255, 255, 255, 0.25)';
        ctx.font = '10px "JetBrains Mono", monospace';
        ctx.fillText(`${r}m`, cx + pxRadius + 4, cy - 4);
      }

      // Crosshairs axes
      ctx.beginPath();
      ctx.moveTo(0, cy);
      ctx.lineTo(w, cy);
      ctx.moveTo(cx, 0);
      ctx.lineTo(cx, h);
      ctx.strokeStyle = 'rgba(255, 255, 255, 0.06)';
      ctx.stroke();
    }

    if (!state) {
      // Waiting for connection notice
      ctx.fillStyle = 'rgba(255, 255, 255, 0.4)';
      ctx.font = '14px "Plus Jakarta Sans", sans-serif';
      ctx.textAlign = 'center';
      ctx.fillText('CONNECTING TO LIDARSTAGE ENGINE...', cx, cy + 50);
      return;
    }

    // 3. Draw Active Interaction Zone
    const zone: ZoneData = state.zone;
    if (zone.shape === 'RECTANGLE') {
      const [minX, maxX, minY, maxY] = zone.rect;
      const zx = toScreenX(minX);
      const zy = toScreenY(maxY);
      const zw = (maxX - minX) * scale;
      const zh = (maxY - minY) * scale;

      // Glow fill
      ctx.fillStyle = 'rgba(56, 189, 248, 0.05)';
      ctx.fillRect(zx, zy, zw, zh);

      // Boundary line
      ctx.lineWidth = 1.5;
      ctx.strokeStyle = 'rgba(56, 189, 248, 0.7)';
      ctx.setLineDash([6, 4]);
      ctx.strokeRect(zx, zy, zw, zh);
      ctx.setLineDash([]);

      // Corner accent markers
      const markerLen = 12;
      ctx.strokeStyle = '#38bdf8';
      ctx.lineWidth = 2.5;
      // Top-left
      ctx.beginPath();
      ctx.moveTo(zx, zy + markerLen); ctx.lineTo(zx, zy); ctx.lineTo(zx + markerLen, zy);
      ctx.stroke();
      // Top-right
      ctx.beginPath();
      ctx.moveTo(zx + zw - markerLen, zy); ctx.lineTo(zx + zw, zy); ctx.lineTo(zx + zw, zy + markerLen);
      ctx.stroke();
      // Bottom-left
      ctx.beginPath();
      ctx.moveTo(zx, zy + zh - markerLen); ctx.lineTo(zx, zy + zh); ctx.lineTo(zx + markerLen, zy + zh);
      ctx.stroke();
      // Bottom-right
      ctx.beginPath();
      ctx.moveTo(zx + zw - markerLen, zy + zh); ctx.lineTo(zx + zw, zy + zh); ctx.lineTo(zx + zw, zy + zh - markerLen);
      ctx.stroke();

      // Zone dimensions tag
      ctx.fillStyle = 'rgba(56, 189, 248, 0.8)';
      ctx.font = '11px "JetBrains Mono", monospace';
      ctx.textAlign = 'left';
      ctx.fillText(`ZONE: ${(maxX - minX).toFixed(1)}m × ${(maxY - minY).toFixed(1)}m`, zx + 8, zy - 8);
    } else {
      // Circular zone
      const [ccx, ccy, radius] = zone.circle;
      const scx = toScreenX(ccx);
      const scy = toScreenY(ccy);
      const sRadius = radius * scale;

      ctx.beginPath();
      ctx.arc(scx, scy, sRadius, 0, Math.PI * 2);
      ctx.fillStyle = 'rgba(168, 85, 247, 0.05)';
      ctx.fill();

      ctx.lineWidth = 1.5;
      ctx.strokeStyle = 'rgba(168, 85, 247, 0.7)';
      ctx.setLineDash([6, 4]);
      ctx.stroke();
      ctx.setLineDash([]);

      // Center cross
      ctx.strokeStyle = '#a855f7';
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.moveTo(scx - 8, scy); ctx.lineTo(scx + 8, scy);
      ctx.moveTo(scx, scy - 8); ctx.lineTo(scx, scy + 8);
      ctx.stroke();

      ctx.fillStyle = 'rgba(168, 85, 247, 0.8)';
      ctx.font = '11px "JetBrains Mono", monospace';
      ctx.textAlign = 'left';
      ctx.fillText(`ZONE: R=${radius.toFixed(1)}m`, scx + 8, scy - sRadius - 8);
    }

    // 4. Draw Point Cloud
    if (showPoints && state.points) {
      for (const pt of state.points) {
        const [px, py, intensity, inside] = pt;
        const sx = toScreenX(px);
        const sy = toScreenY(py);

        if (inside === 1) {
          // Inside interaction zone: crisp emerald cyan with subtle white core
          ctx.beginPath();
          ctx.arc(sx, sy, 3.0, 0, Math.PI * 2);
          ctx.fillStyle = '#00ffaa';
          ctx.fill();
          ctx.lineWidth = 1;
          ctx.strokeStyle = '#ffffff';
          ctx.stroke();
        } else {
          // Outside zone: bright visible cyan dots
          ctx.beginPath();
          ctx.arc(sx, sy, 2.0, 0, Math.PI * 2);
          ctx.fillStyle = 'rgba(56, 189, 248, 0.65)';
          ctx.fill();
        }
      }
    }

    // 5. Draw Tracked Participants, Movement Trails, and IDs
    if (state.tracks) {
      for (const track of state.tracks) {
        const tx = toScreenX(track.x);
        const ty = toScreenY(track.y);
        const tRadius = Math.max(16, track.radius * scale);

        // A. Movement Trail
        if (showTrails && track.trail && track.trail.length > 1) {
          ctx.beginPath();
          for (let i = 0; i < track.trail.length; i++) {
            const trX = toScreenX(track.trail[i][0]);
            const trY = toScreenY(track.trail[i][1]);
            if (i === 0) ctx.moveTo(trX, trY);
            else ctx.lineTo(trX, trY);
          }
          ctx.strokeStyle = track.triggered ? 'rgba(255, 51, 102, 0.4)' : 'rgba(0, 255, 170, 0.35)';
          ctx.lineWidth = 2.5;
          ctx.stroke();
        }

        // B. Pulsing Entity Aura
        const auraColor = track.triggered ? 'rgba(255, 51, 102, 0.2)' : 'rgba(0, 255, 170, 0.15)';
        const borderColor = track.triggered ? '#ff3366' : '#00ffaa';

        ctx.beginPath();
        ctx.arc(tx, ty, tRadius * 1.3, 0, Math.PI * 2);
        ctx.fillStyle = auraColor;
        ctx.fill();

        // Bounding circle
        ctx.beginPath();
        ctx.arc(tx, ty, tRadius, 0, Math.PI * 2);
        ctx.lineWidth = 2;
        ctx.strokeStyle = borderColor;
        ctx.stroke();

        // Entity Centroid
        ctx.beginPath();
        ctx.arc(tx, ty, 4, 0, Math.PI * 2);
        ctx.fillStyle = borderColor;
        ctx.fill();

        // C. Velocity Vector
        if (showVectors && (Math.abs(track.vx) > 0.05 || Math.abs(track.vy) > 0.05)) {
          const vxLen = track.vx * scale * 0.5;
          const vyLen = -track.vy * scale * 0.5;
          ctx.beginPath();
          ctx.moveTo(tx, ty);
          ctx.lineTo(tx + vxLen, ty + vyLen);
          ctx.strokeStyle = '#f59e0b';
          ctx.lineWidth = 2;
          ctx.stroke();
        }

        // D. Track Label Badge
        ctx.fillStyle = 'rgba(10, 12, 16, 0.85)';
        ctx.strokeStyle = borderColor;
        ctx.lineWidth = 1;
        const badgeW = 90;
        const badgeH = 34;
        const bx = tx - badgeW / 2;
        const by = ty - tRadius - badgeH - 6;

        ctx.fillRect(bx, by, badgeW, badgeH);
        ctx.strokeRect(bx, by, badgeW, badgeH);

        ctx.fillStyle = '#ffffff';
        ctx.font = 'bold 11px "JetBrains Mono", monospace';
        ctx.textAlign = 'center';
        ctx.fillText(`ID #${track.id}`, tx, by + 14);

        ctx.fillStyle = '#94a3b8';
        ctx.font = '9px "JetBrains Mono", monospace';
        ctx.fillText(`v:${track.speed.toFixed(1)}m/s • ${track.dwell_time_sec.toFixed(1)}s`, tx, by + 27);
      }
    }

    // 6. Draw Center Sensor Mount Marker
    ctx.beginPath();
    ctx.arc(cx, cy, 6, 0, Math.PI * 2);
    ctx.fillStyle = '#38bdf8';
    ctx.fill();
    ctx.strokeStyle = '#ffffff';
    ctx.lineWidth = 1.5;
    ctx.stroke();

    ctx.fillStyle = 'rgba(56, 189, 248, 0.7)';
    ctx.font = '10px "JetBrains Mono", monospace';
    ctx.textAlign = 'center';
    ctx.fillText('SENSOR (0,0)', cx, cy + 18);
  }, [state, scale, offset, showPoints, showTrails, showVectors, showGrid]);

  return (
    <div style={{ position: 'relative', width: '100%', height: '100%', overflow: 'hidden' }}>
      <canvas
        ref={canvasRef}
        onMouseDown={handleMouseDown}
        onMouseMove={handleMouseMove}
        onMouseUp={handleMouseUp}
        onMouseLeave={handleMouseUp}
        onWheel={handleWheel}
        style={{
          width: '100%',
          height: '100%',
          display: 'block',
          cursor: isDragging ? 'grabbing' : 'crosshair',
        }}
      />

      {/* Floating Viewport Overlays */}
      {!presentationMode && (
        <div
          style={{
            position: 'absolute',
            bottom: 20,
            left: 20,
            display: 'flex',
            gap: 8,
            backgroundColor: 'rgba(18, 21, 28, 0.85)',
            backdropFilter: 'blur(8px)',
            border: '1px solid var(--border-subtle)',
            borderRadius: 8,
            padding: '6px 10px',
          }}
        >
          <button
            onClick={() => setScale((s) => Math.min(400, s * 1.2))}
            title="Zoom In"
            style={{ background: 'transparent', color: 'var(--text-secondary)', padding: 4 }}
          >
            <ZoomIn size={16} />
          </button>
          <button
            onClick={() => setScale((s) => Math.max(30, s * 0.8))}
            title="Zoom Out"
            style={{ background: 'transparent', color: 'var(--text-secondary)', padding: 4 }}
          >
            <ZoomOut size={16} />
          </button>
          <button
            onClick={resetView}
            title="Reset Center"
            style={{ background: 'transparent', color: 'var(--text-secondary)', padding: 4 }}
          >
            <RotateCcw size={16} />
          </button>
          <div style={{ width: 1, backgroundColor: 'var(--border-subtle)', margin: '0 4px' }} />
          <button
            onClick={() => setShowPoints(!showPoints)}
            style={{
              background: 'transparent',
              color: showPoints ? 'var(--accent-cyan)' : 'var(--text-tertiary)',
              padding: 4,
            }}
            title="Toggle Points"
          >
            <Eye size={16} />
          </button>
          <button
            onClick={() => setShowTrails(!showTrails)}
            style={{
              background: 'transparent',
              color: showTrails ? 'var(--accent-cyan)' : 'var(--text-tertiary)',
              padding: 4,
            }}
            title="Toggle Motion Trails"
          >
            <Crosshair size={16} />
          </button>
        </div>
      )}

      {/* Quick Status Legend in Top-Left */}
      <div
        style={{
          position: 'absolute',
          top: 20,
          left: 20,
          display: 'flex',
          flexDirection: 'column',
          gap: 6,
          backgroundColor: 'rgba(18, 21, 28, 0.85)',
          backdropFilter: 'blur(8px)',
          border: '1px solid var(--border-subtle)',
          borderRadius: 8,
          padding: '10px 14px',
          pointerEvents: 'none',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <div
            style={{
              width: 8,
              height: 8,
              borderRadius: '50%',
              backgroundColor: state?.connected ? '#00ffaa' : '#f43f5e',
              boxShadow: state?.connected ? '0 0 8px rgba(0,255,170,0.6)' : 'none',
            }}
          />
          <span style={{ fontSize: 13, fontWeight: 600, letterSpacing: '0.04em' }}>
            {state?.source.toUpperCase()} FEED
          </span>
          <span className="mono" style={{ fontSize: 11, color: 'var(--text-tertiary)', marginLeft: 6 }}>
            {state?.port}
          </span>
        </div>
        <div style={{ display: 'flex', gap: 14, fontSize: 11, color: 'var(--text-secondary)' }} className="mono">
          <span>FPS: <strong style={{ color: '#fff' }}>{state?.fps ?? 0}</strong></span>
          <span>LATENCY: <strong style={{ color: '#00ffaa' }}>{state?.latency_ms ?? 0} ms</strong></span>
          <span>TRACKS: <strong style={{ color: '#38bdf8' }}>{state?.tracks?.length ?? 0}</strong></span>
        </div>
      </div>
    </div>
  );
};

import React, { useRef, useEffect, useState, useCallback } from 'react';
import { ZoomIn, ZoomOut, RotateCcw } from 'lucide-react';
import { LidarState, AppConfig } from '../types';

interface StageCanvasProps {
  state: LidarState | null;
  config?: AppConfig | null;
  presentationMode?: boolean;
}

function displayMeters(cfg?: { physical_width?: number; physical_height?: number; unit?: string }) {
  const factor = cfg?.unit === 'mm' ? 0.001 : cfg?.unit === 'cm' ? 0.01 : 1;
  return {
    wM: Math.max(0.1, (cfg?.physical_width ?? 2.0) * factor),
    hM: Math.max(0.1, (cfg?.physical_height ?? 1.125) * factor),
  };
}

export const StageCanvas: React.FC<StageCanvasProps> = ({
  state,
  config,
  presentationMode = false,
}) => {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const [size, setSize] = useState({ width: 720, height: 480 });

  const [scale, setScale] = useState(115); // px / meter
  const [offset, setOffset] = useState({ x: 0, y: 0 });
  const [isDragging, setIsDragging] = useState(false);
  const [dragStart, setDragStart] = useState({ x: 0, y: 0 });

  const [showPoints, setShowPoints] = useState(true);
  const [showTrails, setShowTrails] = useState(true);
  const [showVectors, setShowVectors] = useState(true);
  const [showGrid, setShowGrid] = useState(true);

  const resetView = useCallback(() => {
    setScale(115);
    setOffset({ x: 0, y: 0 });
  }, []);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const ro = new ResizeObserver((entries) => {
      for (const entry of entries) {
        setSize({
          width: Math.max(200, Math.floor(entry.contentRect.width)),
          height: Math.max(200, Math.floor(entry.contentRect.height)),
        });
      }
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const dpr = window.devicePixelRatio || 1;
    const w = size.width;
    const h = size.height;
    if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
    }

    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.fillStyle = '#0F1114';
    ctx.fillRect(0, 0, w, h);

    const cx = w / 2 + offset.x;
    const cy = h / 2 + offset.y;
    const toScreen = (mx: number, my: number): [number, number] => [cx + mx * scale, cy - my * scale];

    // 1. Metric CAD Grid
    if (showGrid) {
      const minorStep = 0.25;
      const maxMeters = Math.ceil(Math.max(w, h) / scale) + 2;
      for (let gx = -maxMeters; gx <= maxMeters; gx += minorStep) {
        const sx = cx + gx * scale;
        const isMajor = Math.abs(gx - Math.round(gx)) < 1e-6;
        ctx.strokeStyle = isMajor ? 'rgba(255,255,255,0.08)' : 'rgba(255,255,255,0.03)';
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(sx, 0);
        ctx.lineTo(sx, h);
        ctx.stroke();
      }
      for (let gy = -maxMeters; gy <= maxMeters; gy += minorStep) {
        const sy = cy - gy * scale;
        const isMajor = Math.abs(gy - Math.round(gy)) < 1e-6;
        ctx.strokeStyle = isMajor ? 'rgba(255,255,255,0.08)' : 'rgba(255,255,255,0.03)';
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(0, sy);
        ctx.lineTo(w, sy);
        ctx.stroke();
      }

      // Crossed zero axes
      ctx.strokeStyle = 'rgba(255,255,255,0.14)';
      ctx.setLineDash([4, 4]);
      ctx.beginPath();
      ctx.moveTo(0, cy);
      ctx.lineTo(w, cy);
      ctx.moveTo(cx, 0);
      ctx.lineTo(cx, h);
      ctx.stroke();
      ctx.setLineDash([]);
    }

    // 2. Display Surface Frame (Physical Meters around 0,0 Center)
    const dispCfg = state?.display ?? config?.display;
    const { wM, hM } = displayMeters(dispCfg);
    const [dx1, dy1] = toScreen(-wM / 2, hM / 2);
    const dw = wM * scale;
    const dh = hM * scale;
    ctx.fillStyle = 'rgba(6, 150, 215, 0.04)';
    ctx.fillRect(dx1, dy1, dw, dh);
    ctx.strokeStyle = '#0696D7';
    ctx.lineWidth = 1.5;
    ctx.strokeRect(dx1, dy1, dw, dh);

    if (dispCfg?.sub_region_enabled && dispCfg.canvas_width > 0 && dispCfg.touch_width > 0) {
      const sxRatio = dispCfg.touch_offset_x / dispCfg.canvas_width;
      const syRatio = dispCfg.touch_offset_y / Math.max(1, dispCfg.canvas_height);
      const swRatio = dispCfg.touch_width / dispCfg.canvas_width;
      const shRatio = dispCfg.touch_height / Math.max(1, dispCfg.canvas_height);
      ctx.strokeStyle = '#58BBE8';
      ctx.setLineDash([3, 3]);
      ctx.strokeRect(dx1 + sxRatio * dw, dy1 + syRatio * dh, swRatio * dw, shRatio * dh);
      ctx.setLineDash([]);
    }

    // 3. Interaction Zone Boundary
    const zone = state?.zone;
    if (zone) {
      ctx.strokeStyle = '#3FB950';
      ctx.fillStyle = 'rgba(63, 185, 80, 0.05)';
      ctx.lineWidth = 1.5;
      ctx.setLineDash([6, 4]);
      if (zone.shape === 'RECTANGLE') {
        const [rx1, rx2, ry1, ry2] = zone.rect;
        const [p1x, p1y] = toScreen(Math.min(rx1, rx2), Math.max(ry1, ry2));
        const [p2x, p2y] = toScreen(Math.max(rx1, rx2), Math.min(ry1, ry2));
        ctx.fillRect(p1x, p1y, p2x - p1x, p2y - p1y);
        ctx.strokeRect(p1x, p1y, p2x - p1x, p2y - p1y);
      } else {
        const [zx, zy, zr] = zone.circle;
        const [px, py] = toScreen(zx, zy);
        ctx.beginPath();
        ctx.arc(px, py, zr * scale, 0, Math.PI * 2);
        ctx.fill();
        ctx.stroke();
      }
      ctx.setLineDash([]);
    }

    // 4. Filtered Point Cloud
    if (showPoints && state?.points) {
      for (const p of state.points) {
        const pX = Array.isArray(p) ? p[0] : p.x;
        const pY = Array.isArray(p) ? p[1] : p.y;
        const inZone = Array.isArray(p) ? Boolean(p[3]) : Boolean(p.in_zone);
        const [px, py] = toScreen(pX, pY);
        if (px < -10 || px > w + 10 || py < -10 || py > h + 10) continue;
        ctx.fillStyle = inZone ? '#6AD279' : 'rgba(169, 177, 188, 0.25)';
        ctx.fillRect(px - 1.5, py - 1.5, 3, 3);
      }
    }

    // 5. Display Center (0,0) Reference Marker
    ctx.strokeStyle = '#707A88';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(cx - 8, cy);
    ctx.lineTo(cx + 8, cy);
    ctx.moveTo(cx, cy - 8);
    ctx.lineTo(cx, cy + 8);
    ctx.stroke();
    ctx.fillStyle = '#A9B1BC';
    ctx.font = '600 9.5px "JetBrains Mono", monospace';
    ctx.fillText('DISPLAY CENTER (0,0)', cx + 10, cy + 12);

    // 6. Physical Sensor Mount Marker
    const sensor = state?.sensor ?? config?.sensor;
    if (sensor) {
      const [smx, smy] = toScreen(sensor.sensor_x_m ?? 0, sensor.sensor_y_m ?? 0);
      const yawRad = ((sensor.sensor_yaw_deg ?? 0) * Math.PI) / 180;
      const fwdCanvasAngle = Math.atan2(-Math.cos(yawRad), -Math.sin(yawRad));

      ctx.save();
      ctx.translate(smx, smy);
      ctx.rotate(fwdCanvasAngle);
      ctx.strokeStyle = '#E5534B';
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.moveTo(0, 0);
      ctx.lineTo(24, 0);
      ctx.stroke();
      ctx.fillStyle = '#1C1F24';
      ctx.strokeStyle = '#ECEFF4';
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.arc(0, 0, 5.5, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
      ctx.restore();

      ctx.fillStyle = '#ECEFF4';
      ctx.font = '600 10px "JetBrains Mono", monospace';
      ctx.fillText(`LIDAR (${(sensor.sensor_x_m ?? 0).toFixed(2)}, ${(sensor.sensor_y_m ?? 0).toFixed(2)}m)`, smx + 8, smy - 8);
    }

    // 7. Tracked Objects, Trails & Velocity Vectors
    if (state?.tracks) {
      for (const t of state.tracks) {
        if (t.state === 'LOST') continue;
        const [tx, ty] = toScreen(t.x, t.y);

        if (showTrails && t.trail && t.trail.length > 1) {
          ctx.beginPath();
          t.trail.forEach((pt, idx) => {
            const [ptx, pty] = toScreen(pt[0], pt[1]);
            if (idx === 0) ctx.moveTo(ptx, pty);
            else ctx.lineTo(ptx, pty);
          });
          ctx.strokeStyle = t.triggered ? 'rgba(229, 83, 75, 0.5)' : 'rgba(6, 150, 215, 0.45)';
          ctx.lineWidth = 1.75;
          ctx.stroke();
        }

        if (showVectors && t.speed > 0.02) {
          const [vxEnd, vyEnd] = toScreen(t.x + t.vx * 0.25, t.y + t.vy * 0.25);
          ctx.strokeStyle = '#E3B341';
          ctx.lineWidth = 1.5;
          ctx.beginPath();
          ctx.moveTo(tx, ty);
          ctx.lineTo(vxEnd, vyEnd);
          ctx.stroke();
        }

        const ringColor = t.triggered ? '#E5534B' : t.state === 'ACTIVE' ? '#0696D7' : '#D29922';
        ctx.strokeStyle = ringColor;
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.arc(tx, ty, 10, 0, Math.PI * 2);
        ctx.stroke();

        ctx.fillStyle = '#ECEFF4';
        ctx.beginPath();
        ctx.arc(tx, ty, 3, 0, Math.PI * 2);
        ctx.fill();

        if (!presentationMode) {
          ctx.fillStyle = '#ECEFF4';
          ctx.font = '600 10.5px "JetBrains Mono", monospace';
          ctx.fillText(
            `T${t.id} ${t.triggered ? '[TRIG]' : ''} (${t.x.toFixed(2)}, ${t.y.toFixed(2)}m)`,
            tx + 14,
            ty + 4
          );
        }
      }
    }
  }, [state, config, size, scale, offset, showPoints, showTrails, showVectors, showGrid, presentationMode]);

  return (
    <div
      ref={containerRef}
      className="relative w-full h-full overflow-hidden bg-[#0F1114] select-none cursor-grab active:cursor-grabbing"
      onMouseDown={(e) => {
        setIsDragging(true);
        setDragStart({ x: e.clientX - offset.x, y: e.clientY - offset.y });
      }}
      onMouseMove={(e) => {
        if (isDragging) {
          setOffset({ x: e.clientX - dragStart.x, y: e.clientY - dragStart.y });
        }
      }}
      onMouseUp={() => setIsDragging(false)}
      onMouseLeave={() => setIsDragging(false)}
      onWheel={(e) => {
        e.preventDefault();
        const factor = e.deltaY < 0 ? 1.12 : 0.89;
        setScale((prev) => Math.max(30, Math.min(450, prev * factor)));
      }}
    >
      <canvas ref={canvasRef} className="block w-full h-full" />

      {!presentationMode && (
        <div
          className="absolute bottom-3 right-3 flex items-center gap-1.5 bg-[#171A1F]/95 border border-[#2C313A] rounded-[3px] px-2 py-1"
          onMouseDown={(e) => e.stopPropagation()}
        >
          {[
            { label: 'Grid', active: showGrid, toggle: () => setShowGrid(!showGrid) },
            { label: 'Points', active: showPoints, toggle: () => setShowPoints(!showPoints) },
            { label: 'Trails', active: showTrails, toggle: () => setShowTrails(!showTrails) },
            { label: 'Vectors', active: showVectors, toggle: () => setShowVectors(!showVectors) },
          ].map((b) => (
            <button
              key={b.label}
              type="button"
              onClick={b.toggle}
              className={`cad-btn h-6 px-2 text-[11px] ${b.active ? 'cad-btn-primary' : ''}`}
            >
              {b.label}
            </button>
          ))}
          <span className="h-4 w-px bg-[#2C313A] mx-0.5" />
          <button
            type="button"
            onClick={() => setScale((s) => Math.min(450, s * 1.2))}
            className="cad-btn h-6 w-6 p-0"
            title="Zoom In"
          >
            <ZoomIn className="w-3.5 h-3.5" />
          </button>
          <button
            type="button"
            onClick={() => setScale((s) => Math.max(30, s * 0.8))}
            className="cad-btn h-6 w-6 p-0"
            title="Zoom Out"
          >
            <ZoomOut className="w-3.5 h-3.5" />
          </button>
          <button type="button" onClick={resetView} className="cad-btn h-6 w-6 p-0" title="Reset View">
            <RotateCcw className="w-3.5 h-3.5" />
          </button>
        </div>
      )}
    </div>
  );
};

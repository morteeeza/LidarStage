import React, { useRef, useEffect, useState } from 'react';
import { LidarState } from '../types';

interface StageOutputViewProps {
  state: LidarState | null;
  standalone?: boolean;
  presentationMode?: boolean;
}

export const StageOutputView: React.FC<StageOutputViewProps> = ({
  state,
  standalone = false,
  presentationMode = false,
}) => {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const [size, setSize] = useState({ width: 960, height: 540 });

  const [showGrid, setShowGrid] = useState<boolean>(false);
  const [showZone, setShowZone] = useState<boolean>(false);
  const [showTrails, setShowTrails] = useState<boolean>(true);
  const [showDebug, setShowDebug] = useState<boolean>(true);
  const [precisionCrosshair, setPrecisionCrosshair] = useState<boolean>(true);
  const [backgroundColor, setBackgroundColor] = useState<string>('#000000');
  const normTrailsRef = useRef<Map<number, [number, number][]>>(new Map());

  useEffect(() => {
    if (standalone) {
      document.title = 'LidarStage Target Output Window';
    }
  }, [standalone]);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const ro = new ResizeObserver((entries) => {
      for (const entry of entries) {
        setSize({
          width: Math.max(160, Math.floor(entry.contentRect.width)),
          height: Math.max(120, Math.floor(entry.contentRect.height)),
        });
      }
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  useEffect(() => {
    let rafId: number;

    const render = () => {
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
      ctx.fillStyle = backgroundColor;
      ctx.fillRect(0, 0, w, h);

      // Sub-region ROI geometry
      const dCfg = state?.display;
      const isSubRegion = Boolean(
        dCfg?.sub_region_enabled &&
        dCfg.canvas_width > 0 &&
        dCfg.canvas_height > 0 &&
        dCfg.touch_width > 0 &&
        dCfg.touch_height > 0
      );

      let activeLeft = 0;
      let activeTop = 0;
      let activeW = w;
      let activeH = h;

      if (isSubRegion && dCfg) {
        const sx = w / dCfg.canvas_width;
        const sy = h / dCfg.canvas_height;
        activeLeft = dCfg.touch_offset_x * sx;
        activeTop = dCfg.touch_offset_y * sy;
        activeW = dCfg.touch_width * sx;
        activeH = dCfg.touch_height * sy;

        // Subtle mask outside active touch crop
        ctx.fillStyle = 'rgba(255, 255, 255, 0.03)';
        ctx.fillRect(0, 0, w, h);
        ctx.fillStyle = backgroundColor;
        ctx.fillRect(activeLeft, activeTop, activeW, activeH);
        ctx.strokeStyle = '#0696D7';
        ctx.lineWidth = 1.5;
        ctx.setLineDash([6, 4]);
        ctx.strokeRect(activeLeft, activeTop, activeW, activeH);
        ctx.setLineDash([]);
      }

      // 1. Optional Alignment Grid
      const calSession = state?.calibration_session;
      const isCalibrating = Boolean(calSession?.active);

      if (showGrid || isCalibrating) {
        ctx.strokeStyle = 'rgba(255, 255, 255, 0.08)';
        ctx.lineWidth = 1;
        for (let i = 1; i < 8; i++) {
          const gx = activeLeft + (activeW * i) / 8;
          ctx.beginPath();
          ctx.moveTo(gx, activeTop);
          ctx.lineTo(gx, activeTop + activeH);
          ctx.stroke();
        }
        for (let j = 1; j < 6; j++) {
          const gy = activeTop + (activeH * j) / 6;
          ctx.beginPath();
          ctx.moveTo(activeLeft, gy);
          ctx.lineTo(activeLeft + activeW, gy);
          ctx.stroke();
        }
      }

      // 2. Optional Zone Outline
      if (showZone) {
        ctx.strokeStyle = 'rgba(63, 185, 80, 0.55)';
        ctx.lineWidth = 1.5;
        ctx.setLineDash([6, 4]);
        ctx.strokeRect(activeLeft + 2, activeTop + 2, activeW - 4, activeH - 4);
        ctx.setLineDash([]);
      }

      // 3. Live Tracked Entities in Calibrated Output Surface
      const mg = state?.manual_grid;
      const tracks = state?.tracks || [];
      const activeIds = new Set<number>();
      for (const t of tracks) {
        if (t.state === 'LOST') continue;
        activeIds.add(t.id);
        const tx = activeLeft + t.norm_x * activeW;
        const ty = activeTop + t.norm_y * activeH;

        // During 20-Point Fine-Tuning live overlay, visualize Pre-Correction Raw Touch -> Post-Correction Output
        if (
          !isCalibrating &&
          mg?.live_test &&
          typeof t.pre_manual_norm_x === 'number' &&
          typeof t.pre_manual_norm_y === 'number'
        ) {
          const rtx = activeLeft + t.pre_manual_norm_x * activeW;
          const rty = activeTop + t.pre_manual_norm_y * activeH;
          if (Math.hypot(tx - rtx, ty - rty) > 2.0) {
            ctx.save();
            ctx.setLineDash([4, 3]);
            ctx.strokeStyle = '#D29922';
            ctx.lineWidth = 1.5;
            ctx.beginPath();
            ctx.moveTo(rtx, rty);
            ctx.lineTo(tx, ty);
            ctx.stroke();
            ctx.setLineDash([]);

            ctx.beginPath();
            ctx.arc(rtx, rty, 7, 0, Math.PI * 2);
            ctx.strokeStyle = '#D29922';
            ctx.lineWidth = 1.5;
            ctx.stroke();

            ctx.fillStyle = '#D29922';
            ctx.beginPath();
            ctx.arc(rtx, rty, 2.5, 0, Math.PI * 2);
            ctx.fill();
            ctx.restore();
          }
        }

        const hist = normTrailsRef.current.get(t.id) || [];
        const last = hist[hist.length - 1];
        if (!last || Math.hypot(t.norm_x - last[0], t.norm_y - last[1]) > 0.002) {
          hist.push([t.norm_x, t.norm_y]);
          if (hist.length > 24) hist.shift();
          normTrailsRef.current.set(t.id, hist);
        }

        if (showTrails && hist.length > 1) {
          ctx.beginPath();
          hist.forEach((pt, idx) => {
            const ppx = activeLeft + pt[0] * activeW;
            const ppy = activeTop + pt[1] * activeH;
            if (idx === 0) ctx.moveTo(ppx, ppy);
            else ctx.lineTo(ppx, ppy);
          });
          ctx.strokeStyle = t.triggered ? 'rgba(229, 83, 75, 0.5)' : 'rgba(6, 150, 215, 0.48)';
          ctx.lineWidth = 2;
          ctx.stroke();
        }

        const coreColor = t.triggered ? '#E5534B' : '#0696D7';

        ctx.beginPath();
        ctx.arc(tx, ty, 20, 0, Math.PI * 2);
        ctx.strokeStyle = coreColor;
        ctx.lineWidth = 2;
        ctx.stroke();

        // Precision Crosshair (Fixed vertical axis bug!)
        if (precisionCrosshair) {
          ctx.strokeStyle = '#3FB950';
          ctx.lineWidth = 1.5;
          ctx.beginPath();
          ctx.moveTo(tx - 16, ty);
          ctx.lineTo(tx + 16, ty);
          ctx.moveTo(tx, ty - 16);
          ctx.lineTo(tx, ty + 16);
          ctx.stroke();

          ctx.beginPath();
          ctx.arc(tx, ty, 7, 0, Math.PI * 2);
          ctx.strokeStyle = 'rgba(63, 185, 80, 0.75)';
          ctx.lineWidth = 1;
          ctx.stroke();
        }

        // Predicted dot
        if (Number.isFinite(t.pred_norm_x) && Number.isFinite(t.pred_norm_y)) {
          const px = activeLeft + t.pred_norm_x * activeW;
          const py = activeTop + t.pred_norm_y * activeH;
          if (Math.hypot(px - tx, py - ty) > 2) {
            ctx.setLineDash([3, 3]);
            ctx.strokeStyle = '#58BBE8';
            ctx.beginPath();
            ctx.moveTo(tx, ty);
            ctx.lineTo(px, py);
            ctx.stroke();
            ctx.setLineDash([]);

            ctx.beginPath();
            ctx.arc(px, py, 4, 0, Math.PI * 2);
            ctx.strokeStyle = '#58BBE8';
            ctx.stroke();
          }
        }

        ctx.beginPath();
        ctx.arc(tx, ty, 3, 0, Math.PI * 2);
        ctx.fillStyle = '#FFFFFF';
        ctx.fill();

        if (showDebug && !presentationMode) {
          ctx.fillStyle = '#ECEFF4';
          ctx.font = '600 11px "JetBrains Mono", monospace';
          ctx.fillText(
            `T${t.id} ${Math.round(t.mm_x)},${Math.round(t.mm_y)}mm`,
            tx + 24,
            ty - 4
          );
        }
      }

      // Prune trails belonging to disappeared tracks
      for (const id of normTrailsRef.current.keys()) {
        if (!activeIds.has(id)) {
          normTrailsRef.current.delete(id);
        }
      }

      // 4. Calibration Targets Projected on Stage Output
      if (isCalibrating && calSession) {
        const curPt = calSession.points[calSession.current_index];
        // Draw already captured points subtly
        for (const p of calSession.points) {
          const px = activeLeft + p.norm_x * activeW;
          const py = activeTop + p.norm_y * activeH;
          if (p.captured) {
            ctx.strokeStyle = '#3FB950';
            ctx.lineWidth = 1.5;
            ctx.beginPath();
            ctx.arc(px, py, 10, 0, Math.PI * 2);
            ctx.stroke();
          }
        }

        if (curPt) {
          const targetX = activeLeft + curPt.norm_x * activeW;
          const targetY = activeTop + curPt.norm_y * activeH;
          const progress = calSession.progress || 0;
          const pulse = 36 + Math.sin(Date.now() / 160) * 5;

          ctx.strokeStyle = 'rgba(6, 150, 215, 0.75)';
          ctx.lineWidth = 2;
          ctx.beginPath();
          ctx.arc(targetX, targetY, pulse, 0, Math.PI * 2);
          ctx.stroke();

          ctx.strokeStyle = '#ECEFF4';
          ctx.lineWidth = 2.5;
          ctx.beginPath();
          ctx.moveTo(targetX - 26, targetY);
          ctx.lineTo(targetX + 26, targetY);
          ctx.moveTo(targetX, targetY - 26);
          ctx.lineTo(targetX, targetY + 26);
          ctx.stroke();

          ctx.fillStyle = '#0696D7';
          ctx.beginPath();
          ctx.arc(targetX, targetY, 7, 0, Math.PI * 2);
          ctx.fill();

          if (progress > 0) {
            ctx.beginPath();
            ctx.arc(targetX, targetY, 46, -Math.PI / 2, -Math.PI / 2 + progress * Math.PI * 2);
            ctx.strokeStyle = '#3FB950';
            ctx.lineWidth = 4.5;
            ctx.stroke();
          }

          const badgeW = 240;
          const badgeH = 44;
          const bx = Math.max(activeLeft + 10, Math.min(activeLeft + activeW - badgeW - 10, targetX - badgeW / 2));
          const by = targetY > activeTop + activeH / 2 ? targetY - 100 : targetY + 56;
          ctx.fillStyle = '#171A1F';
          ctx.strokeStyle = '#0696D7';
          ctx.lineWidth = 1.5;
          ctx.fillRect(bx, by, badgeW, badgeH);
          ctx.strokeRect(bx, by, badgeW, badgeH);

          ctx.fillStyle = '#58BBE8';
          ctx.font = '700 11px "JetBrains Mono", monospace';
          ctx.textAlign = 'center';
          ctx.fillText(`TARGET ${curPt.id} / ${calSession.total_points}`, bx + badgeW / 2, by + 18);
          ctx.fillStyle = '#ECEFF4';
          ctx.font = '500 11px "Segoe UI", sans-serif';
          ctx.fillText(curPt.name, bx + badgeW / 2, by + 35);
          ctx.textAlign = 'left';
        }
      }

      // 5. Manual Precision Grid 20-Point Overlay
      // Strictly never show during initial projective calibration, and ONLY show when Fine-Tuning Stage Projection (`live_test`) is active!
      if (!isCalibrating && mg && mg.points && mg.points.length === 20 && mg.live_test) {
        const activeId = mg.active_point_id;
        const stabProgress = mg.stability?.progress || 0;
        const dispWmm = Math.max(10, mg.display?.width_mm || 720);
        const dispHmm = Math.max(10, mg.display?.height_mm || 400);

        for (const pt of mg.points) {
          const isAct = pt.id === activeId;
          const px = activeLeft + pt.target_norm_x * activeW;
          const py = activeTop + pt.target_norm_y * activeH;
          const hasOffset = Math.abs(pt.dx_mm) > 0.05 || Math.abs(pt.dy_mm) > 0.05;

          ctx.strokeStyle = isAct ? '#0696D7' : pt.captured ? '#3FB950' : 'rgba(255,255,255,0.28)';
          ctx.lineWidth = isAct ? 2.5 : pt.captured ? 1.75 : 1;
          ctx.beginPath();
          ctx.arc(px, py, isAct ? 20 : 12, 0, Math.PI * 2);
          ctx.stroke();

          const arm = isAct ? 14 : 8;
          ctx.beginPath();
          ctx.moveTo(px - arm, py);
          ctx.lineTo(px + arm, py);
          ctx.moveTo(px, py - arm);
          ctx.lineTo(px, py + arm);
          ctx.stroke();

          // Render Raw Sample (amber) -> Compensated Corrected Point (emerald) for captured or manually offset nodes
          if (pt.captured || hasOffset) {
            const sx = pt.captured ? pt.sample_norm_x : pt.target_norm_x;
            const sy = pt.captured ? pt.sample_norm_y : pt.target_norm_y;
            const rsx = activeLeft + sx * activeW;
            const rsy = activeTop + sy * activeH;
            const cnx = Math.max(0, Math.min(1, sx + pt.dx_mm / dispWmm));
            const cny = Math.max(0, Math.min(1, sy - pt.dy_mm / dispHmm));
            const cx = activeLeft + cnx * activeW;
            const cy = activeTop + cny * activeH;

            if (pt.captured && Math.hypot(rsx - px, rsy - py) > 2) {
              ctx.fillStyle = '#D29922';
              ctx.beginPath();
              ctx.arc(rsx, rsy, isAct ? 4.5 : 3, 0, Math.PI * 2);
              ctx.fill();

              ctx.save();
              ctx.setLineDash([3, 3]);
              ctx.strokeStyle = 'rgba(210, 153, 34, 0.75)';
              ctx.lineWidth = 1.2;
              ctx.beginPath();
              ctx.moveTo(rsx, rsy);
              ctx.lineTo(cx, cy);
              ctx.stroke();
              ctx.restore();
            }

            if (isAct || hasOffset) {
              ctx.strokeStyle = '#3FB950';
              ctx.lineWidth = isAct ? 2 : 1.3;
              ctx.beginPath();
              ctx.arc(cx, cy, isAct ? 8 : 5, 0, Math.PI * 2);
              ctx.moveTo(cx - (isAct ? 13 : 8), cy);
              ctx.lineTo(cx + (isAct ? 13 : 8), cy);
              ctx.moveTo(cx, cy - (isAct ? 13 : 8));
              ctx.lineTo(cx, cy + (isAct ? 13 : 8));
              ctx.stroke();
            }
          }

          // Live touch indicator on active target even before capture/lock
          if (
            isAct &&
            typeof mg.stability?.live_touch_norm_x === 'number' &&
            typeof mg.stability?.live_touch_norm_y === 'number'
          ) {
            const lx = activeLeft + mg.stability.live_touch_norm_x * activeW;
            const ly = activeTop + mg.stability.live_touch_norm_y * activeH;
            ctx.fillStyle = '#D29922';
            ctx.beginPath();
            ctx.arc(lx, ly, 4.5, 0, Math.PI * 2);
            ctx.fill();

            const predCorrU = Math.max(0, Math.min(1, mg.stability.live_touch_norm_x + pt.dx_mm / dispWmm));
            const predCorrV = Math.max(0, Math.min(1, mg.stability.live_touch_norm_y - pt.dy_mm / dispHmm));
            const lcx = activeLeft + predCorrU * activeW;
            const lcy = activeTop + predCorrV * activeH;
            if (Math.hypot(lcx - lx, lcy - ly) > 1.5) {
              ctx.strokeStyle = '#3FB950';
              ctx.lineWidth = 1.8;
              ctx.beginPath();
              ctx.moveTo(lx, ly);
              ctx.lineTo(lcx, lcy);
              ctx.stroke();
              ctx.beginPath();
              ctx.arc(lcx, lcy, 6, 0, Math.PI * 2);
              ctx.stroke();
            }
          }

          if (isAct && stabProgress > 0) {
            ctx.beginPath();
            ctx.arc(px, py, 26, -Math.PI / 2, -Math.PI / 2 + stabProgress * Math.PI * 2);
            ctx.strokeStyle = '#3FB950';
            ctx.lineWidth = 3;
            ctx.stroke();
          }

          ctx.fillStyle = isAct ? '#ECEFF4' : '#707A88';
          ctx.font = '600 10px "JetBrains Mono", monospace';
          ctx.fillText(`${pt.id}`, px + 14, py - 8);
        }

        const actPt = mg.points.find((p) => p.id === activeId);
        if (actPt) {
          const apx = activeLeft + actPt.target_norm_x * activeW;
          const apy = activeTop + actPt.target_norm_y * activeH;
          const badgeW = 248;
          const badgeH = 42;
          const bx = Math.max(activeLeft + 8, Math.min(activeLeft + activeW - badgeW - 8, apx - badgeW / 2));
          const by = apy > activeTop + activeH / 2 ? apy - 84 : apy + 38;
          ctx.fillStyle = 'rgba(23, 26, 31, 0.94)';
          ctx.strokeStyle = '#0696D7';
          ctx.lineWidth = 1.25;
          ctx.fillRect(bx, by, badgeW, badgeH);
          ctx.strokeRect(bx, by, badgeW, badgeH);

          ctx.fillStyle = '#58BBE8';
          ctx.font = '700 11px "JetBrains Mono", monospace';
          ctx.textAlign = 'center';
          ctx.fillText(
            `FINE-TUNE #${actPt.id} · H:${actPt.dx_mm >= 0 ? '+' : ''}${actPt.dx_mm} V:${actPt.dy_mm >= 0 ? '+' : ''}${actPt.dy_mm}mm`,
            bx + badgeW / 2,
            by + 16
          );
          ctx.fillStyle = actPt.captured ? '#6AD279' : '#ECEFF4';
          ctx.font = '500 10.5px "Segoe UI", sans-serif';
          ctx.fillText(
            actPt.captured ? `Captured (ERR ${actPt.residual_error_mm.toFixed(1)}mm) · Tab/Arrows` : 'Hold touch on crosshair & press Space',
            bx + badgeW / 2,
            by + 33
          );
          ctx.textAlign = 'left';
        }
      }

      if (isCalibrating || mg?.live_test) {
        rafId = requestAnimationFrame(render);
      }
    };

    render();
    return () => {
      if (rafId) cancelAnimationFrame(rafId);
    };
  }, [
    state,
    size,
    showGrid,
    showZone,
    showTrails,
    showDebug,
    precisionCrosshair,
    backgroundColor,
    standalone,
    presentationMode,
  ]);

  return (
    <div ref={containerRef} className="relative w-full h-full overflow-hidden bg-black">
      <canvas ref={canvasRef} className="block w-full h-full" />

      {!presentationMode && (
        <div className="absolute bottom-3 right-3 flex items-center gap-1.5 bg-[#171A1F]/95 border border-[#2C313A] rounded-[3px] px-2 py-1">
          {state?.manual_grid?.is_active_for_pipeline && (
            <span className="cad-badge cad-badge-green mr-1">FINE-TUNING ACTIVE</span>
          )}
          <button
            type="button"
            onClick={() => setBackgroundColor((c) => (c === '#000000' ? '#141619' : '#000000'))}
            className="cad-btn h-6 px-2 text-[11px]"
          >
            {backgroundColor === '#000000' ? 'Pure Black' : 'CAD Slate'}
          </button>
          <button
            type="button"
            onClick={() => setShowGrid((v) => !v)}
            className={`cad-btn h-6 px-2 text-[11px] ${showGrid ? 'cad-btn-primary' : ''}`}
          >
            Grid
          </button>
          <button
            type="button"
            onClick={() => setShowZone((v) => !v)}
            className={`cad-btn h-6 px-2 text-[11px] ${showZone ? 'cad-btn-primary' : ''}`}
          >
            Zone
          </button>
          <button
            type="button"
            onClick={() => setShowTrails((v) => !v)}
            className={`cad-btn h-6 px-2 text-[11px] ${showTrails ? 'cad-btn-primary' : ''}`}
          >
            Trails
          </button>
          <button
            type="button"
            onClick={() => setPrecisionCrosshair((v) => !v)}
            className={`cad-btn h-6 px-2 text-[11px] ${precisionCrosshair ? 'cad-btn-primary' : ''}`}
          >
            Crosshair
          </button>
          <button
            type="button"
            onClick={() => setShowDebug((v) => !v)}
            className={`cad-btn h-6 px-2 text-[11px] ${showDebug ? 'cad-btn-primary' : ''}`}
          >
            Coords
          </button>
        </div>
      )}
    </div>
  );
};

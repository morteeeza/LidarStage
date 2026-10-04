import React, { useRef, useEffect, useState } from 'react';
import { LidarState, TrackData } from '../types';
import { Maximize2, Minimize2, Eye, EyeOff, Layers } from 'lucide-react';

interface StageOutputViewProps {
  state: LidarState | null;
  standalone?: boolean;
}

export const StageOutputView: React.FC<StageOutputViewProps> = ({ state, standalone = false }) => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  // Operator toggles
  const [showGrid, setShowGrid] = useState<boolean>(false);
  const [showZone, setShowZone] = useState<boolean>(false);
  const [showTrails, setShowTrails] = useState<boolean>(true);
  const [showDebug, setShowDebug] = useState<boolean>(true);
  const [precisionCrosshair, setPrecisionCrosshair] = useState<boolean>(true);
  const [backgroundColor, setBackgroundColor] = useState<string>('#000000');

  const isCalibrating = state?.calibration_session?.active || false;
  const calSession = state?.calibration_session;

  useEffect(() => {
    let animationFrameId: number;

    const render = () => {
      const canvas = canvasRef.current;
      if (!canvas) return;
      const ctx = canvas.getContext('2d');
      if (!ctx) return;

      const dpr = window.devicePixelRatio || 1;
      const rect = canvas.getBoundingClientRect();
      if (canvas.width !== rect.width * dpr || canvas.height !== rect.height * dpr) {
        canvas.width = rect.width * dpr;
        canvas.height = rect.height * dpr;
      }

      ctx.save();
      ctx.scale(dpr, dpr);

      const w = rect.width;
      const h = rect.height;

      // 1. Fill Background
      ctx.fillStyle = backgroundColor;
      ctx.fillRect(0, 0, w, h);

      // 2. Subtle Calibration Grid (if enabled)
      if (showGrid) {
        ctx.lineWidth = 1;
        ctx.strokeStyle = 'rgba(255, 255, 255, 0.05)';
        const step = 60;
        for (let x = 0; x < w; x += step) {
          ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, h); ctx.stroke();
        }
        for (let y = 0; y < h; y += step) {
          ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(w, y); ctx.stroke();
        }
      }

      // 3. Interaction Zone Outline (if enabled)
      if (showZone) {
        ctx.lineWidth = 2;
        ctx.strokeStyle = 'rgba(0, 255, 170, 0.3)';
        ctx.setLineDash([8, 6]);
        ctx.strokeRect(20, 20, w - 40, h - 40);
        ctx.setLineDash([]);
      }

      // 4. Tracked Hand / Person Entities
      if (state?.tracks && state.tracks.length > 0) {
        for (const track of state.tracks) {
          // Transform normalized [0..1] to screen pixel coordinates
          const tx = track.norm_x * w;
          const ty = track.norm_y * h;
          const tRadius = Math.max(22, track.radius * 60);

          // A. Glowing Motion Trail
          if (showTrails && track.trail && track.trail.length > 1) {
            ctx.beginPath();
            for (let i = 0; i < track.trail.length; i++) {
              const [trNormX, trNormY] = track.trail[i];
              const trX = trNormX * w;
              const trY = trNormY * h;
              if (i === 0) ctx.moveTo(trX, trY);
              else ctx.lineTo(trX, trY);
            }
            ctx.strokeStyle = track.triggered ? 'rgba(255, 51, 102, 0.5)' : 'rgba(0, 255, 170, 0.4)';
            ctx.lineWidth = 3;
            ctx.stroke();
          }

          // B. Multi-Layered Glowing Aura
          const auraColor = track.triggered ? 'rgba(255, 51, 102, 0.25)' : 'rgba(0, 255, 170, 0.2)';
          const coreColor = track.triggered ? '#ff3366' : '#00ffaa';

          const grad = ctx.createRadialGradient(tx, ty, 5, tx, ty, tRadius * 1.5);
          grad.addColorStop(0, auraColor);
          grad.addColorStop(1, 'rgba(0,0,0,0)');
          ctx.fillStyle = grad;
          ctx.beginPath();
          ctx.arc(tx, ty, tRadius * 1.5, 0, Math.PI * 2);
          ctx.fill();

          // Entity boundary ring
          ctx.beginPath();
          ctx.arc(tx, ty, tRadius, 0, Math.PI * 2);
          ctx.strokeStyle = coreColor;
          ctx.lineWidth = 2.5;
          ctx.stroke();

          // Centroid spot
          ctx.beginPath();
          ctx.arc(tx, ty, 6, 0, Math.PI * 2);
          ctx.fillStyle = '#ffffff';
          ctx.fill();

          // Optional Target Ripples
          const now = Date.now() / 1000;
          const pulse = (Math.sin(now * 4) + 1) * 0.5;
          ctx.beginPath();
          ctx.arc(tx, ty, tRadius + pulse * 14, 0, Math.PI * 2);
          ctx.strokeStyle = `${coreColor}44`;
          ctx.lineWidth = 1.5;
          ctx.stroke();

          // Precision Contact Crosshairs
          if (precisionCrosshair) {
            ctx.strokeStyle = '#00ffaa';
            ctx.lineWidth = 1.5;
            ctx.beginPath();
            ctx.moveTo(tx - 16, ty); ctx.lineTo(tx + 16, ty);
            ctx.moveTo(tx, ty - 16); ctx.lineTo(tx + 16, ty);
            ctx.stroke();

            ctx.beginPath();
            ctx.arc(tx, ty, 8, 0, Math.PI * 2);
            ctx.strokeStyle = 'rgba(0, 255, 170, 0.7)';
            ctx.lineWidth = 1.2;
            ctx.stroke();

            ctx.beginPath();
            ctx.arc(tx, ty, 2.5, 0, Math.PI * 2);
            ctx.fillStyle = '#ffffff';
            ctx.fill();
          }

          // Forward Motion Predictor Vector & Reticle
          if (track.pred_norm_x !== undefined && track.pred_norm_y !== undefined) {
            const px = track.pred_norm_x * w;
            const py = track.pred_norm_y * h;
            const distPx = Math.hypot(px - tx, py - ty);

            if (distPx > 1.5) {
              ctx.setLineDash([4, 3]);
              ctx.strokeStyle = 'rgba(0, 229, 255, 0.7)';
              ctx.lineWidth = 1.8;
              ctx.beginPath();
              ctx.moveTo(tx, ty);
              ctx.lineTo(px, py);
              ctx.stroke();
              ctx.setLineDash([]);

              // Forward predicted reticle
              ctx.beginPath();
              ctx.arc(px, py, 5, 0, Math.PI * 2);
              ctx.strokeStyle = '#00e5ff';
              ctx.lineWidth = 1.5;
              ctx.stroke();

              ctx.beginPath();
              ctx.arc(px, py, 2, 0, Math.PI * 2);
              ctx.fillStyle = '#00e5ff';
              ctx.fill();
            }
          }

          // Debug Tag if enabled
          if (showDebug) {
            ctx.fillStyle = 'rgba(10, 15, 25, 0.85)';
            ctx.strokeStyle = 'rgba(0, 255, 170, 0.5)';
            ctx.lineWidth = 1;
            const pxW = 140;
            const pxH = 24;
            ctx.fillRect(tx + 12, ty - 30, pxW, pxH);
            ctx.strokeRect(tx + 12, ty - 30, pxW, pxH);

            ctx.fillStyle = '#00ffaa';
            ctx.font = 'bold 11px "JetBrains Mono", monospace';
            ctx.fillText(`${Math.round(tx)}px, ${Math.round(ty)}px`, tx + 20, ty - 14);
          }
        }
      }

      // 5. High-Visibility Calibration Target Overlay (When Calibration is Active)
      if (isCalibrating && calSession && calSession.points) {
        const curIdx = calSession.current_index;
        const curPt = curIdx < calSession.points.length ? calSession.points[curIdx] : null;

        if (curPt) {
          const targetX = curPt.norm_x * w;
          const targetY = curPt.norm_y * h;
          const progress = calSession.progress || 0.0;

          const timeSec = Date.now() / 1000;
          const pulseRadius = 38 + Math.sin(timeSec * 6) * 6;

          // Target outer glowing beacon
          const beaconGrad = ctx.createRadialGradient(targetX, targetY, 10, targetX, targetY, 90);
          beaconGrad.addColorStop(0, 'rgba(0, 255, 170, 0.45)');
          beaconGrad.addColorStop(1, 'rgba(0, 255, 170, 0.0)');
          ctx.fillStyle = beaconGrad;
          ctx.beginPath();
          ctx.arc(targetX, targetY, 90, 0, Math.PI * 2);
          ctx.fill();

          // Target Outer Pulse Ring
          ctx.beginPath();
          ctx.arc(targetX, targetY, pulseRadius, 0, Math.PI * 2);
          ctx.strokeStyle = 'rgba(0, 255, 170, 0.7)';
          ctx.lineWidth = 2;
          ctx.stroke();

          // Target Crosshairs
          ctx.strokeStyle = '#00ffaa';
          ctx.lineWidth = 2.5;
          ctx.beginPath();
          ctx.moveTo(targetX - 28, targetY); ctx.lineTo(targetX + 28, targetY);
          ctx.moveTo(targetX, targetY - 28); ctx.lineTo(targetX, targetY + 28);
          ctx.stroke();

          // Center target pip
          ctx.beginPath();
          ctx.arc(targetX, targetY, 8, 0, Math.PI * 2);
          ctx.fillStyle = '#ffffff';
          ctx.fill();

          // Progress Countdown Ring
          if (progress > 0) {
            ctx.beginPath();
            ctx.arc(targetX, targetY, 48, -Math.PI / 2, -Math.PI / 2 + progress * Math.PI * 2);
            ctx.strokeStyle = '#38bdf8';
            ctx.lineWidth = 5;
            ctx.stroke();
          }

          // Target Label Card
          ctx.fillStyle = 'rgba(8, 10, 15, 0.85)';
          ctx.strokeStyle = '#00ffaa';
          ctx.lineWidth = 1;
          const badgeW = 240;
          const badgeH = 50;
          const bx = Math.max(10, Math.min(w - badgeW - 10, targetX - badgeW / 2));
          const by = targetY > h / 2 ? targetY - 110 : targetY + 60;

          ctx.fillRect(bx, by, badgeW, badgeH);
          ctx.strokeRect(bx, by, badgeW, badgeH);

          ctx.fillStyle = '#00ffaa';
          ctx.font = 'bold 12px "JetBrains Mono", monospace';
          ctx.textAlign = 'center';
          ctx.fillText(`TARGET ${curPt.id} OF ${calSession.total_points}`, bx + badgeW / 2, by + 20);

          ctx.fillStyle = '#ffffff';
          ctx.font = '11px "Plus Jakarta Sans", sans-serif';
          ctx.fillText(curPt.name.toUpperCase(), bx + badgeW / 2, by + 38);
        }
      }

      // 6. Manual Precision Grid 20-Target Overlay
      const manualGrid = state?.manual_grid;
      if (manualGrid && manualGrid.points && manualGrid.points.length === 20 && (manualGrid.live_test || showGrid)) {
        const activePt = manualGrid.active_point;
        const stabProgress = manualGrid.stability?.progress || 0;
        manualGrid.points.forEach((pt) => {
          const isAct = activePt?.id === pt.id;
          const isCaptured = pt.captured;
          const px = pt.target_norm_x * w;
          const py = pt.target_norm_y * h;

          // Target circle color: Active=Cyan, Captured=Emerald, Default=Dim Slate
          ctx.strokeStyle = isAct ? '#00e5ff' : isCaptured ? '#10b981' : 'rgba(255, 255, 255, 0.25)';
          ctx.lineWidth = isAct ? 2.5 : isCaptured ? 2 : 1;
          ctx.beginPath();
          ctx.arc(px, py, isAct ? 22 : 14, 0, Math.PI * 2);
          ctx.stroke();

          // Crosshair lines
          ctx.beginPath();
          ctx.moveTo(px - (isAct ? 16 : 10), py); ctx.lineTo(px + (isAct ? 16 : 10), py);
          ctx.moveTo(px, py - (isAct ? 16 : 10)); ctx.lineTo(px, py + (isAct ? 16 : 10));
          ctx.stroke();

          // Stability progress ring around active target
          if (isAct && stabProgress > 0) {
            ctx.beginPath();
            ctx.arc(px, py, 28, -Math.PI / 2, -Math.PI / 2 + stabProgress * Math.PI * 2);
            ctx.strokeStyle = '#10b981';
            ctx.lineWidth = 3.5;
            ctx.stroke();
          }

          // Active target inner glowing dot
          if (isAct) {
            ctx.beginPath();
            ctx.arc(px, py, 4, 0, Math.PI * 2);
            ctx.fillStyle = '#00e5ff';
            ctx.fill();
          }

          // Number & captured badge
          ctx.font = isAct ? 'bold 12px sans-serif' : '10px sans-serif';
          ctx.fillStyle = isAct ? '#00e5ff' : isCaptured ? '#10b981' : 'rgba(255, 255, 255, 0.5)';
          ctx.textAlign = 'center';
          ctx.fillText(isCaptured ? `${pt.id} ✓` : `${pt.id}`, px, py - (isAct ? 30 : 18));
        });
      }

      ctx.restore();
      animationFrameId = requestAnimationFrame(render);
    };

    animationFrameId = requestAnimationFrame(render);
    return () => cancelAnimationFrame(animationFrameId);
  }, [state, showGrid, showZone, showTrails, showDebug, backgroundColor, isCalibrating, calSession]);

  // Fullscreen toggle on 'f' or double click in standalone display mode
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'f' || e.key === 'F') {
        if (!document.fullscreenElement) {
          document.documentElement.requestFullscreen().catch(() => {});
        } else {
          document.exitFullscreen().catch(() => {});
        }
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, []);

  return (
    <div
      onDoubleClick={() => {
        if (!document.fullscreenElement) {
          document.documentElement.requestFullscreen().catch(() => {});
        } else {
          document.exitFullscreen().catch(() => {});
        }
      }}
      style={{
        position: 'relative',
        width: '100%',
        height: '100%',
        overflow: 'hidden',
        backgroundColor,
        cursor: isCalibrating ? 'none' : 'default',
      }}
    >
      <canvas
        ref={canvasRef}
        style={{
          width: '100%',
          height: '100%',
          display: 'block',
        }}
      />

      {/* Floating Minimal Controls (Hidden during clean fullscreen installations) */}
      {!standalone && (
        <div
          style={{
            position: 'absolute',
            bottom: 20,
            right: 20,
            display: 'flex',
            gap: 8,
            backgroundColor: 'rgba(10, 12, 16, 0.85)',
            backdropFilter: 'blur(8px)',
            border: '1px solid var(--border-subtle)',
            borderRadius: 8,
            padding: '6px 12px',
          }}
        >
          {state?.manual_grid?.enabled && (state?.manual_grid?.has_active_offsets || state?.manual_grid?.is_active_for_pipeline) && (
            <div
              title="Manual precision grid correction is active and applied to touch positions"
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: 5,
                padding: '2px 8px',
                borderRadius: 4,
                backgroundColor: 'rgba(16, 185, 129, 0.15)',
                border: '1px solid rgba(16, 185, 129, 0.4)',
                color: '#10b981',
                fontSize: 10,
                fontWeight: 700,
                letterSpacing: '0.04em',
              }}
            >
              <div style={{ width: 6, height: 6, borderRadius: '50%', backgroundColor: '#10b981' }} />
              FINE-TUNING ACTIVE
            </div>
          )}
          <button
            onClick={() => setShowGrid(!showGrid)}
            title="Toggle Alignment Grid"
            style={{
              background: 'transparent',
              color: showGrid ? '#38bdf8' : 'var(--text-tertiary)',
              padding: 4,
              fontSize: 11,
              display: 'flex',
              alignItems: 'center',
              gap: 4,
            }}
          >
            Grid
          </button>
          <button
            onClick={() => setShowZone(!showZone)}
            title="Toggle Zone Boundary"
            style={{
              background: 'transparent',
              color: showZone ? '#00ffaa' : 'var(--text-tertiary)',
              padding: 4,
              fontSize: 11,
              display: 'flex',
              alignItems: 'center',
              gap: 4,
            }}
          >
            Zone
          </button>
          <button
            onClick={() => setShowTrails(!showTrails)}
            title="Toggle Entity Trails"
            style={{
              background: 'transparent',
              color: showTrails ? '#00ffaa' : 'var(--text-tertiary)',
              padding: 4,
              fontSize: 11,
              display: 'flex',
              alignItems: 'center',
              gap: 4,
            }}
          >
            Trails
          </button>
          <button
            onClick={() => setPrecisionCrosshair(!precisionCrosshair)}
            title="Toggle Precision Touch Crosshair"
            style={{
              background: 'transparent',
              color: precisionCrosshair ? '#00ffaa' : 'var(--text-tertiary)',
              padding: 4,
              fontSize: 11,
              display: 'flex',
              alignItems: 'center',
              gap: 4,
              fontWeight: precisionCrosshair ? 700 : 400,
            }}
          >
            Crosshair
          </button>
          <button
            onClick={() => setShowDebug(!showDebug)}
            title="Toggle Coordinate Debug Tags"
            style={{
              background: 'transparent',
              color: showDebug ? '#f59e0b' : 'var(--text-tertiary)',
              padding: 4,
              fontSize: 11,
              display: 'flex',
              alignItems: 'center',
              gap: 4,
            }}
          >
            Debug
          </button>
        </div>
      )}
    </div>
  );
};

import React, { useState, useEffect, useRef } from 'react';
import { LidarState, CalibrationSessionState, ProfileSummary, AppConfig, MonitorInfo } from '../types';
import { TargetDisplayRouter } from './TargetDisplayRouter';
import {
  Crosshair,
  CheckCircle2,
  AlertTriangle,
  XCircle,
  RotateCcw,
  Save,
  FolderOpen,
  Sliders,
  Check,
  Play,
  X,
  Target,
  FileText,
  HelpCircle,
  Award,
  Sparkles,
  MousePointer,
  Grid,
} from 'lucide-react';

interface CalibrationViewProps {
  state: LidarState | null;
  config: AppConfig | null;
  profiles: ProfileSummary[];
  monitors?: MonitorInfo[];
  onSendCommand: (cmd: Record<string, any>) => void;
  onUpdateConfig?: (cfg: any) => void;
  onOpenOutputWindow?: (monitorId?: number) => void;
  onProceedToManualTuning?: () => void;
}

export const CalibrationView: React.FC<CalibrationViewProps> = ({
  state,
  config,
  profiles,
  monitors = [],
  onSendCommand,
  onUpdateConfig,
  onOpenOutputWindow,
  onProceedToManualTuning,
}) => {
  const session = state?.calibration_session;
  const [selectedMode, setSelectedMode] = useState<string>('9_POINT');
  const [profileNameInput, setProfileNameInput] = useState<string>('Main LED Wall');
  const [showSaveModal, setShowSaveModal] = useState<boolean>(false);
  const [selectedProfileToLoad, setSelectedProfileToLoad] = useState<string>('');
  const [setupWarnings, setSetupWarnings] = useState<string[]>([]);
  const [rightTab, setRightTab] = useState<'test' | 'profiles'>('test');
  const calCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const testCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const lastSessionIdRef = useRef<string | null>(null);

  const dispWidthM = config ? (
    config.display.unit === 'mm' ? config.display.physical_width / 1000 :
    config.display.unit === 'cm' ? config.display.physical_width / 100 :
    config.display.physical_width
  ) : 0.72;

  const dispHeightM = config ? (
    config.display.unit === 'mm' ? config.display.physical_height / 1000 :
    config.display.unit === 'cm' ? config.display.physical_height / 100 :
    config.display.physical_height
  ) : 0.40;

  // Keyboard shortcut listener during active calibration
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.target instanceof HTMLInputElement || e.target instanceof HTMLSelectElement) return;

      if (session?.active) {
        if (e.code === 'Space' || e.key === 'Enter') {
          e.preventDefault();
          onSendCommand({ action: 'cal_feed_point' });
        } else if (e.key === 'Backspace' || e.key === 'r' || e.key === 'R') {
          e.preventDefault();
          onSendCommand({ action: 'cal_retry_point' });
        } else if (e.key === 'Escape') {
          e.preventDefault();
          onSendCommand({ action: 'cal_cancel' });
        }
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [session?.active, onSendCommand]);

  // Real-time Canvas Rendering for Target Calibration & Hand Reticle
  useEffect(() => {
    if (!session?.active) {
      const canvas = calCanvasRef.current;
      if (canvas) {
        const ctx = canvas.getContext('2d');
        if (ctx) {
          ctx.clearRect(0, 0, canvas.width, canvas.height);
        }
      }
      return;
    }

    if (session?.session_id && session.session_id !== lastSessionIdRef.current) {
      lastSessionIdRef.current = session.session_id;
      const canvas = calCanvasRef.current;
      if (canvas) {
        const ctx = canvas.getContext('2d');
        if (ctx) {
          ctx.clearRect(0, 0, canvas.width, canvas.height);
        }
      }
    }
    let animId: number;

    const render = () => {
      const canvas = calCanvasRef.current;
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

      // 1. Fill canvas background
      ctx.fillStyle = '#06080d';
      ctx.fillRect(0, 0, w, h);

      // Display area layout with top margin for LiDAR sensor representation
      const padX = 30;
      const padTop = 38;
      const padBottom = 26;
      const screenW = w - padX * 2;
      const screenH = h - padTop - padBottom;

      // Subtle grid
      ctx.lineWidth = 1;
      ctx.strokeStyle = 'rgba(255, 255, 255, 0.04)';
      const step = 40;
      for (let x = padX; x <= padX + screenW; x += step) {
        ctx.beginPath(); ctx.moveTo(x, padTop); ctx.lineTo(x, padTop + screenH); ctx.stroke();
      }
      for (let y = padTop; y <= padTop + screenH; y += step) {
        ctx.beginPath(); ctx.moveTo(padX, y); ctx.lineTo(padX + screenW, y); ctx.stroke();
      }

      // Draw physical screen boundary
      ctx.fillStyle = 'rgba(56, 189, 248, 0.05)';
      ctx.fillRect(padX, padTop, screenW, screenH);
      ctx.strokeStyle = '#38bdf8';
      ctx.lineWidth = 2;
      ctx.strokeRect(padX, padTop, screenW, screenH);

      // Draw screen dimension text
      ctx.fillStyle = 'rgba(255, 255, 255, 0.5)';
      ctx.font = '10px "JetBrains Mono", monospace';
      ctx.textAlign = 'center';
      ctx.fillText(
        `MONITOR: ${(dispWidthM * 100).toFixed(0)} × ${(dispHeightM * 100).toFixed(0)} cm (${config?.display.resolution_width || 1920}×${config?.display.resolution_height || 1080})`,
        padX + screenW / 2,
        padTop - 14
      );

      // Draw LiDAR Mount Puck Indicator dynamically according to sensor mount position
      const mountPos = config?.sensor?.mount_position || 'TOP';
      let puckX = padX + screenW / 2;
      let puckY = padTop - 18;
      let puckLabel = `LiDAR Mount (${mountPos})`;
      let labelAlign: CanvasTextAlign = 'left';
      let labelX = puckX + 10;
      let labelY = puckY + 3;

      if (mountPos === 'BOTTOM') {
        puckX = padX + screenW / 2;
        puckY = padTop + screenH + 18;
        labelX = puckX + 10;
        labelY = puckY + 3;
      } else if (mountPos === 'LEFT') {
        puckX = padX - 18;
        puckY = padTop + screenH / 2;
        labelAlign = 'center';
        labelX = puckX;
        labelY = puckY - 10;
      } else if (mountPos === 'RIGHT') {
        puckX = padX + screenW + 18;
        puckY = padTop + screenH / 2;
        labelAlign = 'center';
        labelX = puckX;
        labelY = puckY - 10;
      }

      ctx.beginPath();
      ctx.arc(puckX, puckY, 6, 0, Math.PI * 2);
      ctx.fillStyle = '#00ffaa';
      ctx.shadowColor = '#00ffaa';
      ctx.shadowBlur = 8;
      ctx.fill();
      ctx.shadowBlur = 0;

      ctx.font = 'bold 9px "JetBrains Mono", monospace';
      ctx.fillStyle = '#00ffaa';
      ctx.textAlign = labelAlign;
      ctx.fillText(puckLabel, labelX, labelY);

      // Draw raw / stage point cloud overlay
      if (state?.points && state.points.length > 0) {
        for (let i = 0; i < state.points.length; i++) {
          const pt = state.points[i];
          const u = (pt[0] + dispWidthM / 2) / dispWidthM;
          const v = (dispHeightM / 2 - pt[1]) / dispHeightM;
          const px = padX + u * screenW;
          const py = padTop + v * screenH;
          if (px >= padX - 10 && px <= padX + screenW + 10 && py >= padTop - 10 && py <= padTop + screenH + 10) {
            ctx.beginPath();
            ctx.arc(px, py, 1.8, 0, Math.PI * 2);
            ctx.fillStyle = 'rgba(0, 255, 170, 0.45)';
            ctx.fill();
          }
        }
      }

      // Draw Targets
      const now = Date.now() / 1000;
      let activeTargetPx: [number, number] | null = null;

      if (session.points && session.points.length > 0) {
        session.points.forEach((pt, idx) => {
          const tx = padX + pt.norm_x * screenW;
          const ty = padTop + pt.norm_y * screenH;
          const isActive = idx === session.current_index;

          if (isActive) {
            activeTargetPx = [tx, ty];
            // Pulsing target ring
            const pulse = (Math.sin(now * 5) + 1) * 0.5;
            const r = 18 + pulse * 8;

            ctx.beginPath();
            ctx.arc(tx, ty, r, 0, Math.PI * 2);
            ctx.strokeStyle = 'rgba(0, 255, 170, 0.85)';
            ctx.lineWidth = 2;
            ctx.stroke();

            // Target Crosshairs
            ctx.beginPath();
            ctx.moveTo(tx - 14, ty); ctx.lineTo(tx + 14, ty);
            ctx.moveTo(tx, ty - 14); ctx.lineTo(tx, ty + 14);
            ctx.strokeStyle = '#00ffaa';
            ctx.lineWidth = 2;
            ctx.stroke();

            // Center target dot
            ctx.beginPath();
            ctx.arc(tx, ty, 4, 0, Math.PI * 2);
            ctx.fillStyle = '#ffffff';
            ctx.fill();

            // Active Target Label Card
            ctx.fillStyle = '#00ffaa';
            ctx.font = 'bold 11px "JetBrains Mono", monospace';
            ctx.textAlign = 'center';
            const labelY = ty > padTop + screenH / 2 ? ty - 22 : ty + 28;
            ctx.fillText(`Target #${idx + 1}: ${pt.name}`, tx, labelY);
          } else if (pt.captured) {
            // Captured target: green check
            ctx.beginPath();
            ctx.arc(tx, ty, 9, 0, Math.PI * 2);
            ctx.fillStyle = '#10b981';
            ctx.fill();

            ctx.beginPath();
            ctx.arc(tx, ty, 11, 0, Math.PI * 2);
            ctx.strokeStyle = '#10b981';
            ctx.lineWidth = 1.5;
            ctx.stroke();

            ctx.fillStyle = '#ffffff';
            ctx.font = 'bold 9px "JetBrains Mono", monospace';
            ctx.textAlign = 'center';
            ctx.fillText('✓', tx, ty + 3);
          } else {
            // Pending target
            ctx.beginPath();
            ctx.arc(tx, ty, 7, 0, Math.PI * 2);
            ctx.strokeStyle = 'rgba(255, 255, 255, 0.3)';
            ctx.lineWidth = 1;
            ctx.setLineDash([3, 3]);
            ctx.stroke();
            ctx.setLineDash([]);

            ctx.fillStyle = 'rgba(255, 255, 255, 0.4)';
            ctx.font = '9px "JetBrains Mono", monospace';
            ctx.textAlign = 'center';
            ctx.fillText(`${idx + 1}`, tx, ty + 3);
          }
        });
      }

      // Draw Aggregated Hand Cluster Points (Multi-finger aggregation)
      const handPoints = session.hand_cluster_points || state?.hand_observation?.projected_points || (state?.hand_observation?.merged_points?.map(p => [p[0], p[1]]));
      if (handPoints && handPoints.length > 0) {
        ctx.fillStyle = 'rgba(236, 72, 153, 0.75)'; // vibrant fuchsia for hand cluster points
        for (const hp of handPoints) {
          const hu = Math.max(0, Math.min(1, (hp[0] + dispWidthM / 2) / dispWidthM));
          const hv = Math.max(0, Math.min(1, (dispHeightM / 2 - hp[1]) / dispHeightM));
          const hpx = padX + hu * screenW;
          const hpy = padTop + hv * screenH;
          ctx.beginPath();
          ctx.arc(hpx, hpy, 3.2, 0, Math.PI * 2);
          ctx.fill();
        }
      }

      // Draw Multi-Frame Sample Cloud around active target / hand
      if (session.recent_samples && session.recent_samples.length > 0) {
        ctx.fillStyle = session.phase === 'STABLE_LOCKED' ? 'rgba(0, 255, 170, 0.65)' : 'rgba(56, 189, 248, 0.55)';
        for (const s of session.recent_samples) {
          const su = Math.max(0, Math.min(1, (s[0] + dispWidthM / 2) / dispWidthM));
          const sv = Math.max(0, Math.min(1, (dispHeightM / 2 - s[1]) / dispHeightM));
          const sx = padX + su * screenW;
          const sy = padTop + sv * screenH;
          ctx.beginPath();
          ctx.arc(sx, sy, 2.5, 0, Math.PI * 2);
          ctx.fill();
        }
      }

      // Draw Hand Centroid if available and separate from touch point
      if (state?.hand_observation?.centroid) {
        const [cx, cy] = state.hand_observation.centroid;
        const cu = Math.max(0, Math.min(1, (cx + dispWidthM / 2) / dispWidthM));
        const cv = Math.max(0, Math.min(1, (dispHeightM / 2 - cy) / dispHeightM));
        const cpx = padX + cu * screenW;
        const cpy = padTop + cv * screenH;

        ctx.beginPath();
        ctx.arc(cpx, cpy, 5, 0, Math.PI * 2);
        ctx.fillStyle = 'rgba(236, 72, 153, 0.5)';
        ctx.fill();
        ctx.strokeStyle = '#ec4899';
        ctx.lineWidth = 1.5;
        ctx.stroke();

        ctx.fillStyle = '#ec4899';
        ctx.font = '8px "JetBrains Mono", monospace';
        ctx.textAlign = 'center';
        ctx.fillText('Palm', cpx, cpy + 12);
      }

      // Draw Live Candidate Hand Reticle (Fingertip / Touch Point)
      if (session.live_candidate) {
        const [candX, candY] = session.live_candidate;
        // Transform stage coordinates (meters, center origin) directly into monitor display normalized [0..1]
        const u = Math.max(0, Math.min(1, (candX + dispWidthM / 2) / dispWidthM));
        const v = Math.max(0, Math.min(1, (dispHeightM / 2 - candY) / dispHeightM));
        const hx = padX + u * screenW;
        const hy = padTop + v * screenH;

        const isLocked = session.phase === 'STABLE_LOCKED';
        const isReady = session.can_capture !== false;
        const handColor = isLocked ? '#00ffaa' : isReady ? '#38bdf8' : '#f59e0b';

        // Connecting dashed line to active target
        if (activeTargetPx) {
          ctx.beginPath();
          ctx.setLineDash([4, 4]);
          ctx.moveTo(hx, hy);
          ctx.lineTo(activeTargetPx[0], activeTargetPx[1]);
          ctx.strokeStyle = isLocked ? 'rgba(0, 255, 170, 0.85)' : isReady ? 'rgba(56, 189, 248, 0.7)' : 'rgba(245, 158, 11, 0.7)';
          ctx.lineWidth = isLocked ? 2 : 1.5;
          ctx.stroke();
          ctx.setLineDash([]);
        }

        // Outer glow circle
        ctx.beginPath();
        ctx.arc(hx, hy, isLocked ? 16 : 14, 0, Math.PI * 2);
        ctx.strokeStyle = handColor;
        ctx.lineWidth = isLocked ? 3 : 2.5;
        ctx.shadowColor = handColor;
        ctx.shadowBlur = isLocked ? 14 : 8;
        ctx.stroke();
        ctx.shadowBlur = 0;

        // Inner pip
        ctx.beginPath();
        ctx.arc(hx, hy, 4, 0, Math.PI * 2);
        ctx.fillStyle = handColor;
        ctx.fill();

        // Label above touch point
        ctx.fillStyle = handColor;
        ctx.font = 'bold 10px "JetBrains Mono", monospace';
        ctx.textAlign = 'center';
        const labelText = isLocked
          ? `LOCKED (±${session.dispersion_mm ?? 0}mm)`
          : isReady
          ? `SAMPLING (${session.sample_count ?? 0}/${session.target_samples ?? 15})`
          : 'MOVE TO TARGET';
        ctx.fillText(labelText, hx, hy - 18);
      }

      // Draw Live Status & Rejection Reason HUD Banner on Canvas
      const reasonCode = session.rejection_reason || 'WAITING_FOR_HAND';
      let hudColor = '#94a3b8';
      let hudBg = 'rgba(15, 23, 42, 0.88)';
      let hudText = reasonCode;

      if (reasonCode === 'STABLE_LOCKED') {
        hudColor = '#00ffaa';
        hudBg = 'rgba(0, 40, 20, 0.9)';
        hudText = `TARGET LOCKED (±${session.dispersion_mm ?? 0}mm) - READY`;
      } else if (reasonCode === 'ACCUMULATING') {
        hudColor = '#38bdf8';
        hudBg = 'rgba(12, 38, 60, 0.9)';
        hudText = `ACCUMULATING (${session.sample_count ?? 0}/${session.target_samples ?? 15}) - HOLD STEADY`;
      } else if (reasonCode === 'DUPLICATE_POINT') {
        hudColor = '#f59e0b';
        hudBg = 'rgba(50, 30, 10, 0.9)';
        hudText = `TARGET TOO CLOSE TO PREVIOUS POINT (< ${(session.min_separation_m ?? 0.06) * 100}cm)`;
      } else if (reasonCode === 'SPREAD_TOO_LARGE') {
        hudColor = '#f43f5e';
        hudBg = 'rgba(60, 15, 25, 0.9)';
        hudText = `HAND JITTER TOO HIGH (±${session.dispersion_mm ?? 0}mm > 20mm)`;
      } else if (reasonCode === 'NO_HAND_CLUSTER') {
        hudColor = '#eab308';
        hudBg = 'rgba(40, 35, 10, 0.9)';
        hudText = 'NO HAND DETECTED NEAR TARGET';
      } else if (reasonCode === 'NO_POINTS') {
        hudColor = '#64748b';
        hudBg = 'rgba(20, 25, 35, 0.9)';
        hudText = 'NO LIDAR RETURNS IN INTERACTION ZONE';
      } else if (reasonCode === 'TOO_MANY_CLUSTERS') {
        hudColor = '#fb923c';
        hudBg = 'rgba(55, 25, 10, 0.9)';
        hudText = 'MULTIPLE OBJECTS DETECTED - USE ONE HAND';
      } else if (reasonCode === 'LOW_CONFIDENCE') {
        hudColor = '#f59e0b';
        hudBg = 'rgba(50, 30, 10, 0.9)';
        hudText = 'RAPID HAND MOVEMENT DETECTED - HOLD STEADY';
      }

      ctx.save();
      const badgeWidth = Math.min(420, screenW);
      const badgeX = padX + (screenW - badgeWidth) / 2;
      const badgeY = padTop + screenH + 4;
      ctx.fillStyle = hudBg;
      ctx.strokeStyle = hudColor;
      ctx.lineWidth = 1.2;
      ctx.beginPath();
      ctx.rect(badgeX, badgeY, badgeWidth, 18);
      ctx.fill();
      ctx.stroke();

      ctx.fillStyle = hudColor;
      ctx.font = 'bold 9.5px "JetBrains Mono", monospace';
      ctx.textAlign = 'center';
      ctx.fillText(`STATUS: ${hudText}`, badgeX + badgeWidth / 2, badgeY + 13);
      ctx.restore();

      ctx.restore();
      animId = requestAnimationFrame(render);
    };

    animId = requestAnimationFrame(render);
    return () => cancelAnimationFrame(animId);
  }, [
    session?.session_id,
    session?.active,
    session?.current_index,
    session?.points,
    session?.live_candidate,
    session?.can_capture,
    session?.rejection_reason,
    session?.hand_cluster_points,
    session?.sample_count,
    session?.target_samples,
    session?.dispersion_mm,
    session?.phase,
    session?.recent_samples,
    state?.points,
    state?.hand_observation,
    dispWidthM,
    dispHeightM,
  ]);

  // Real-time canvas rendering for Live Touch Alignment Verification
  useEffect(() => {
    if (session?.active || rightTab !== 'test') return;
    let animId: number;

    const renderTest = () => {
      const canvas = testCanvasRef.current;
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

      // Clear background
      ctx.fillStyle = '#06080d';
      ctx.fillRect(0, 0, w, h);

      const padX = 24;
      const padTop = 32;
      const padBottom = 24;
      const screenW = w - padX * 2;
      const screenH = h - padTop - padBottom;

      // Draw screen boundary
      ctx.fillStyle = 'rgba(56, 189, 248, 0.04)';
      ctx.fillRect(padX, padTop, screenW, screenH);
      ctx.strokeStyle = 'rgba(56, 189, 248, 0.5)';
      ctx.lineWidth = 1.5;
      ctx.strokeRect(padX, padTop, screenW, screenH);

      // Grid lines
      ctx.lineWidth = 1;
      ctx.strokeStyle = 'rgba(255, 255, 255, 0.04)';
      const step = 40;
      for (let x = padX; x <= padX + screenW; x += step) {
        ctx.beginPath(); ctx.moveTo(x, padTop); ctx.lineTo(x, padTop + screenH); ctx.stroke();
      }
      for (let y = padTop; y <= padTop + screenH; y += step) {
        ctx.beginPath(); ctx.moveTo(padX, y); ctx.lineTo(padX + screenW, y); ctx.stroke();
      }

      // Verification Target Crosshairs: TL, TR, Center, BL, BR
      const targets = [
        { name: 'Top-Left', nx: 0.06, ny: 0.06 },
        { name: 'Top-Right', nx: 0.94, ny: 0.06 },
        { name: 'Center', nx: 0.50, ny: 0.50 },
        { name: 'Bottom-Left', nx: 0.06, ny: 0.94 },
        { name: 'Bottom-Right', nx: 0.94, ny: 0.94 },
      ];

      const activeTrack = state?.tracks && state.tracks.length > 0 ? state.tracks[0] : null;

      // Draw targets
      for (const tgt of targets) {
        const tx = padX + tgt.nx * screenW;
        const ty = padTop + tgt.ny * screenH;

        let isTouched = false;
        let distMm = 999;
        if (activeTrack) {
          const dX_mm = (activeTrack.norm_x - tgt.nx) * dispWidthM * 1000;
          const dY_mm = (activeTrack.norm_y - tgt.ny) * dispHeightM * 1000;
          distMm = Math.hypot(dX_mm, dY_mm);
          if (distMm < 30) isTouched = true;
        }

        const col = isTouched ? '#00ffaa' : 'rgba(255, 255, 255, 0.35)';
        ctx.strokeStyle = col;
        ctx.lineWidth = isTouched ? 2 : 1;
        ctx.beginPath();
        ctx.arc(tx, ty, isTouched ? 16 : 10, 0, Math.PI * 2);
        ctx.stroke();

        ctx.beginPath();
        ctx.moveTo(tx - 6, ty); ctx.lineTo(tx + 6, ty);
        ctx.moveTo(tx, ty - 6); ctx.lineTo(tx, ty + 6);
        ctx.stroke();

        ctx.fillStyle = col;
        ctx.font = 'bold 9px "JetBrains Mono", monospace';
        ctx.textAlign = 'center';
        ctx.fillText(isTouched ? `${tgt.name}: ${distMm.toFixed(1)}mm ✓` : tgt.name, tx, ty - 12);
      }

      // Draw active tracked touch point
      if (activeTrack) {
        const hx = padX + activeTrack.norm_x * screenW;
        const hy = padTop + activeTrack.norm_y * screenH;

        // Precision crosshairs
        ctx.strokeStyle = '#00ffaa';
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.moveTo(hx - 22, hy); ctx.lineTo(hx + 22, hy);
        ctx.moveTo(hx, hy - 22); ctx.lineTo(hx, hy + 22);
        ctx.stroke();

        ctx.beginPath();
        ctx.arc(hx, hy, 12, 0, Math.PI * 2);
        ctx.strokeStyle = '#00ffaa';
        ctx.lineWidth = 1.5;
        ctx.stroke();

        ctx.beginPath();
        ctx.arc(hx, hy, 3.5, 0, Math.PI * 2);
        ctx.fillStyle = '#ffffff';
        ctx.fill();

        // Label tag
        const pxX = Math.round(activeTrack.norm_x * (config?.display.resolution_width || 1920));
        const pxY = Math.round(activeTrack.norm_y * (config?.display.resolution_height || 1080));
        const mmX = Math.round(activeTrack.norm_x * dispWidthM * 1000);
        const mmY = Math.round(activeTrack.norm_y * dispHeightM * 1000);

        ctx.fillStyle = 'rgba(10, 15, 25, 0.92)';
        ctx.strokeStyle = '#00ffaa';
        ctx.lineWidth = 1;
        const tagW = 200;
        const tagH = 34;
        const tagX = Math.max(padX, Math.min(padX + screenW - tagW, hx - tagW / 2));
        const tagY = hy > padTop + screenH / 2 ? hy - 46 : hy + 18;

        ctx.fillRect(tagX, tagY, tagW, tagH);
        ctx.strokeRect(tagX, tagY, tagW, tagH);

        ctx.fillStyle = '#00ffaa';
        ctx.font = 'bold 10px "JetBrains Mono", monospace';
        ctx.textAlign = 'center';
        ctx.fillText(`TOUCH: ${pxX}px, ${pxY}px`, tagX + tagW / 2, tagY + 14);

        ctx.fillStyle = '#94a3b8';
        ctx.font = '9px "JetBrains Mono", monospace';
        ctx.fillText(`Wall: ${mmX}mm, ${mmY}mm [1:1 Precision]`, tagX + tagW / 2, tagY + 27);
      } else {
        ctx.fillStyle = 'rgba(255, 255, 255, 0.35)';
        ctx.font = '12px "Plus Jakarta Sans", sans-serif';
        ctx.textAlign = 'center';
        ctx.fillText('Touch your monitor with your finger to test 1:1 touch alignment', padX + screenW / 2, padTop + screenH / 2);
      }

      ctx.restore();
      animId = requestAnimationFrame(renderTest);
    };

    animId = requestAnimationFrame(renderTest);
    return () => cancelAnimationFrame(animId);
  }, [rightTab, session?.active, state?.tracks, dispWidthM, dispHeightM, config?.display]);

  const handleToggleTouchAnchorMode = () => {
    if (!config) return;
    const currentMode = config.tracker.touch_anchor_mode || 'FINGERTIP';
    const nextMode = currentMode === 'FINGERTIP' ? 'WRIST_CENTROID' : 'FINGERTIP';
    onSendCommand({
      action: 'update_config',
      config: {
        ...config,
        tracker: {
          ...config.tracker,
          touch_anchor_mode: nextMode,
        },
      },
    });
  };

  const handleApplyMonitorPreset = () => {
    if (!config) return;
    onSendCommand({
      action: 'update_config',
      config: {
        ...config,
        preset_name: 'Monitor 72x40cm (Top Mount)',
        display: {
          ...config.display,
          display_type: 'MONITOR',
          physical_width: 72.0,
          physical_height: 40.0,
          unit: 'cm',
          resolution_width: 1920,
          resolution_height: 1080,
          aspect_ratio: '16:9',
        },
        sensor: {
          ...config.sensor,
          mount_position: 'TOP',
          sensor_x_m: 0.0,
          sensor_y_m: 0.25,
          offset_x_m: 0.0,
          offset_y_m: 0.25,
          distance_from_plane_m: 0.05,
          sensor_yaw_deg: -90.0,
          rotation_deg: -90.0,
          scan_direction: 'COUNTER_CLOCKWISE',
          flip_x: false,
          flip_y: false,
        },
        calibration: {
          ...config.calibration,
          zone_shape: 'RECTANGLE',
          rect_min_x: -0.36,
          rect_max_x: 0.36,
          rect_min_y: -0.20,
          rect_max_y: 0.20,
          rotation_deg: 0.0,
          homography_matrix: null,
        },
      },
    });
  };

  const handleStartCalibration = () => {
    if (!config) return;
    lastSessionIdRef.current = null;
    const canvas = calCanvasRef.current;
    if (canvas) {
      const ctx = canvas.getContext('2d');
      if (ctx) {
        ctx.clearRect(0, 0, canvas.width, canvas.height);
      }
    }
    onSendCommand({
      action: 'cal_start',
      mode: selectedMode,
      res_width: config.display.resolution_width,
      res_height: config.display.resolution_height,
      display_width_mm: config.display.physical_width * (config.display.unit === 'm' ? 1000 : config.display.unit === 'cm' ? 10 : 1),
      display_height_mm: config.display.physical_height * (config.display.unit === 'm' ? 1000 : config.display.unit === 'cm' ? 10 : 1),
    });
  };

  const handleManualCapture = () => {
    onSendCommand({ action: 'cal_feed_point' });
  };

  const handleCanvasClick = (e: React.MouseEvent<HTMLCanvasElement>) => {
    if (!session?.active) return;
    const canvas = calCanvasRef.current;
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    const clickX = e.clientX - rect.left;
    const clickY = e.clientY - rect.top;

    const padX = 30;
    const padTop = 38;
    const padBottom = 26;
    const screenW = rect.width - padX * 2;
    const screenH = rect.height - padTop - padBottom;

    if (screenW <= 0 || screenH <= 0) return;

    const u = Math.max(0, Math.min(1, (clickX - padX) / screenW));
    const v = Math.max(0, Math.min(1, (clickY - padTop) / screenH));

    // Convert normalized click to stage coordinate (meters) relative to screen center
    const sensorX = (u - 0.5) * dispWidthM;
    const sensorY = (0.5 - v) * dispHeightM;

    onSendCommand({
      action: 'cal_feed_point',
      sensor_x: parseFloat(sensorX.toFixed(4)),
      sensor_y: parseFloat(sensorY.toFixed(4)),
    });
  };

  const handleRetryPoint = (index?: number) => {
    onSendCommand({ action: 'cal_retry_point', index });
  };

  const handleCancelCalibration = () => {
    lastSessionIdRef.current = null;
    const canvas = calCanvasRef.current;
    if (canvas) {
      const ctx = canvas.getContext('2d');
      if (ctx) {
        ctx.clearRect(0, 0, canvas.width, canvas.height);
      }
    }
    onSendCommand({ action: 'cal_cancel' });
  };

  const handleAcceptCalibration = () => {
    onSendCommand({
      action: 'cal_accept',
      profile_name: profileNameInput.trim() || 'Active Calibration',
    });
  };

  const handleSaveProfile = () => {
    if (!profileNameInput.trim()) return;
    onSendCommand({ action: 'profile_save', name: profileNameInput.trim() });
    setShowSaveModal(false);
  };

  const handleLoadProfile = (name: string) => {
    setSelectedProfileToLoad(name);
    onSendCommand({ action: 'profile_load', name });
  };

  const handleDeleteProfile = (name: string) => {
    if (confirm(`Delete calibration profile "${name}"?`)) {
      onSendCommand({ action: 'profile_delete', name });
    }
  };

  const currentPoint = session?.points && session.current_index < session.points.length
    ? session.points[session.current_index]
    : null;

  const qualityColor = (q?: string) => {
    switch (q) {
      case 'EXCELLENT': return '#00ffaa';
      case 'GOOD': return '#10b981';
      case 'NEEDS_REVIEW': return '#f59e0b';
      case 'FAILED': return '#f43f5e';
      default: return 'var(--text-tertiary)';
    }
  };

  return (
    <div style={{ maxWidth: 1080, margin: '0 auto', padding: '0 24px' }}>
      {/* Top Header Card */}
      <div
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          backgroundColor: 'var(--bg-surface)',
          padding: '18px 24px',
          borderRadius: 12,
          border: '1px solid var(--border-subtle)',
          marginBottom: 24,
        }}
      >
        <div>
          <h2 style={{ fontSize: 18, fontWeight: 700, display: 'flex', alignItems: 'center', gap: 10 }}>
            <Crosshair size={20} color="var(--accent-cyan)" />
            Multi-Point Visual Touch Calibration
          </h2>
          <p style={{ fontSize: 12, color: 'var(--text-secondary)', marginTop: 4 }}>
            Projective Homography mapping between LiDAR spatial coordinates and exhibition display pixels.
          </p>
        </div>

        <div style={{ display: 'flex', gap: 12, alignItems: 'center' }}>
          {onOpenOutputWindow && (
            <button
              onClick={onOpenOutputWindow}
              style={{
                padding: '8px 14px',
                borderRadius: 8,
                fontSize: 12,
                fontWeight: 600,
                backgroundColor: 'var(--bg-surface-active)',
                color: '#38bdf8',
                border: '1px solid var(--border-subtle)',
                display: 'flex',
                alignItems: 'center',
                gap: 6,
              }}
            >
              <Target size={14} /> Open Target Window (F11)
            </button>
          )}

          {!session?.active && (
            <button
              onClick={handleApplyMonitorPreset}
              style={{
                padding: '8px 14px',
                borderRadius: 8,
                fontSize: 12,
                fontWeight: 700,
                backgroundColor: 'rgba(0, 255, 170, 0.12)',
                color: '#00ffaa',
                border: '1px solid #00ffaa',
                display: 'flex',
                alignItems: 'center',
                gap: 6,
                cursor: 'pointer',
              }}
              title="Apply 72×40 cm Monitor with 5cm Top Mount Sensor"
            >
              <Sparkles size={14} /> 72×40 cm Preset
            </button>
          )}

          {!session?.active ? (
            <button
              onClick={handleStartCalibration}
              style={{
                padding: '10px 22px',
                borderRadius: 8,
                fontSize: 13,
                fontWeight: 700,
                backgroundColor: 'var(--accent-cyan)',
                color: '#000',
                display: 'flex',
                alignItems: 'center',
                gap: 8,
              }}
            >
              <Play size={16} /> Start Calibration
            </button>
          ) : (
            <button
              onClick={handleCancelCalibration}
              style={{
                padding: '10px 20px',
                borderRadius: 8,
                fontSize: 13,
                fontWeight: 600,
                backgroundColor: 'rgba(244, 63, 94, 0.15)',
                color: '#f43f5e',
                border: '1px solid #f43f5e',
                display: 'flex',
                alignItems: 'center',
                gap: 6,
              }}
            >
              <X size={16} /> Cancel Session
            </button>
          )}
        </div>
      </div>

      {/* Target Display Router & Sub-Region Routing Section */}
      <div style={{ marginBottom: 24 }}>
        <TargetDisplayRouter
          monitors={monitors}
          config={config}
          onRefreshMonitors={() => onSendCommand({ action: 'list_monitors' })}
          onUpdateConfig={onUpdateConfig || ((cfg) => onSendCommand({ action: 'update_config', config: cfg }))}
          onLaunchWindow={onOpenOutputWindow || (() => {})}
          onSendCommand={onSendCommand}
        />
      </div>

      {/* Main Grid: Active Calibration Flow or Profile Inspector */}
      <div style={{ display: 'grid', gridTemplateColumns: '1.2fr 1fr', gap: 24 }}>
        {/* Left Column: Live Target Guidance / Active Session */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
          {session?.active ? (
            /* Active Live Calibration View */
            <div
              style={{
                backgroundColor: 'var(--bg-surface)',
                padding: 24,
                borderRadius: 12,
                border: '1px solid var(--border-subtle)',
                display: 'flex',
                flexDirection: 'column',
                gap: 20,
              }}
            >
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <div>
                  <span style={{ fontSize: 11, color: 'var(--text-tertiary)', textTransform: 'uppercase', letterSpacing: '0.05em' }}>
                    ACTIVE TARGET ({session.current_index + 1} OF {session.total_points})
                  </span>
                  <h3 style={{ fontSize: 22, fontWeight: 800, color: 'var(--accent-cyan)', marginTop: 2 }}>
                    {currentPoint?.name || 'Processing...'}
                  </h3>
                </div>

                {/* Circular Stability Progress Indicator */}
                <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
                  <div style={{ textAlign: 'right' }}>
                    <span style={{ fontSize: 11, color: 'var(--text-tertiary)', display: 'block' }}>STABILITY</span>
                    <span className="mono" style={{ fontSize: 14, fontWeight: 700, color: session.progress >= 1.0 ? '#00ffaa' : '#38bdf8' }}>
                      {Math.round(session.progress * 100)}%
                    </span>
                  </div>
                  <div
                    style={{
                      width: 42,
                      height: 42,
                      borderRadius: '50%',
                      background: `conic-gradient(#00ffaa ${session.progress * 360}deg, var(--bg-surface-active) 0deg)`,
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                    }}
                  >
                    <div style={{ width: 34, height: 34, borderRadius: '50%', backgroundColor: 'var(--bg-surface)' }} />
                  </div>
                </div>
              </div>

              {/* Operator Guidance & Sampling Telemetry Box */}
              <div
                style={{
                  padding: 16,
                  backgroundColor: 'var(--bg-base)',
                  borderRadius: 8,
                  border: `1px solid ${session.phase === 'STABLE_LOCKED' ? '#00ffaa' : 'var(--border-subtle)'}`,
                  fontSize: 13,
                  lineHeight: 1.6,
                  color: 'var(--text-secondary)',
                }}
              >
                {session.phase === 'STABLE_LOCKED' ? (
                  <div style={{ color: '#00ffaa', fontWeight: 700, display: 'flex', alignItems: 'center', gap: 8 }}>
                    <CheckCircle2 size={18} color="#00ffaa" />
                    <span>TARGET LOCKED! Hand is steady (Dispersion ±{session.dispersion_mm ?? 0}mm). Press [SPACE] or Capture below.</span>
                  </div>
                ) : session.phase === 'ACCUMULATING' ? (
                  <div style={{ color: '#38bdf8', fontWeight: 600, display: 'flex', alignItems: 'center', gap: 8 }}>
                    <Sparkles size={18} color="#38bdf8" />
                    <span>Accumulating multi-frame burst ({session.sample_count ?? 0} / {session.target_samples ?? 15} frames). Hold steady...</span>
                  </div>
                ) : (
                  <div>
                    <div style={{ color: '#fff', fontWeight: 600, marginBottom: 4 }}>
                      1. Physically touch or point your fingertip directly at glowing Target #{session.current_index + 1}: {currentPoint?.name}.
                    </div>
                    <div>
                      2. Hold still for multi-frame lock (10-15 frames, ±20mm threshold), then press <strong>[SPACE]</strong> or Capture.
                    </div>
                  </div>
                )}

                {/* Live Rejection / Diagnostic Status Notice */}
                {session.rejection_reason && session.rejection_reason !== 'STABLE_LOCKED' && session.rejection_reason !== 'ACCUMULATING' && (
                  <div style={{ marginTop: 8, padding: '6px 10px', borderRadius: 4, backgroundColor: 'rgba(244,63,94,0.12)', border: '1px solid rgba(244,63,94,0.4)', color: '#f43f5e', fontSize: 11, display: 'flex', alignItems: 'center', gap: 6 }}>
                    <AlertTriangle size={14} color="#f43f5e" />
                    <span>Status: <strong>{session.rejection_reason}</strong> — {
                      session.rejection_reason === 'DUPLICATE_POINT' ? 'Hand position is too close to an already captured target. Move to the new target.' :
                      session.rejection_reason === 'SPREAD_TOO_LARGE' ? 'Hand movement or dispersion exceeds threshold. Hold hand still.' :
                      session.rejection_reason === 'NO_HAND_CLUSTER' ? 'No clear hand cluster detected. Extend your hand towards the screen.' :
                      session.rejection_reason === 'TOO_MANY_CLUSTERS' ? 'Multiple objects detected. Ensure only one hand is in the interaction zone.' :
                      'Awaiting steady hand touch near the target.'
                    }</span>
                  </div>
                )}

                {/* Live Sample Progress Bar & Hand Dispersion */}
                <div style={{ marginTop: 12, paddingTop: 12, borderTop: '1px solid rgba(255,255,255,0.07)', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <div style={{ flex: 1, marginRight: 16 }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11, marginBottom: 4 }} className="mono">
                      <span>BURST SAMPLES: {session.sample_count ?? 0} / {session.target_samples ?? 15}</span>
                      <span style={{ color: session.sample_count && session.sample_count >= (session.target_samples ?? 15) ? '#00ffaa' : '#38bdf8' }}>
                        {Math.round(((session.sample_count ?? 0) / (session.target_samples ?? 15)) * 100)}%
                      </span>
                    </div>
                    <div style={{ height: 6, borderRadius: 3, backgroundColor: 'rgba(255,255,255,0.1)', overflow: 'hidden' }}>
                      <div
                        style={{
                          height: '100%',
                          width: `${Math.min(100, Math.round(((session.sample_count ?? 0) / (session.target_samples ?? 15)) * 100))}%`,
                          backgroundColor: session.phase === 'STABLE_LOCKED' ? '#00ffaa' : '#38bdf8',
                          transition: 'width 0.1s ease',
                        }}
                      />
                    </div>
                  </div>

                  <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    <span style={{ fontSize: 11, color: 'var(--text-tertiary)' }}>DISPERSION:</span>
                    <span
                      className="mono"
                      style={{
                        fontSize: 11,
                        fontWeight: 700,
                        padding: '2px 8px',
                        borderRadius: 4,
                        backgroundColor: session.dispersion_quality === 'EXCELLENT' ? 'rgba(0,255,170,0.15)' : session.dispersion_quality === 'GOOD' ? 'rgba(16,185,129,0.15)' : 'rgba(245,158,11,0.15)',
                        color: session.dispersion_quality === 'EXCELLENT' ? '#00ffaa' : session.dispersion_quality === 'GOOD' ? '#10b981' : '#f59e0b',
                        border: `1px solid ${session.dispersion_quality === 'EXCELLENT' ? '#00ffaa' : session.dispersion_quality === 'GOOD' ? '#10b981' : '#f59e0b'}`,
                      }}
                    >
                      ±{session.dispersion_mm ?? 0} mm ({session.dispersion_quality || 'UNSTABLE'})
                    </span>
                  </div>
                </div>
              </div>

              {/* Target Location Data */}
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }} className="mono">
                <div style={{ padding: 12, backgroundColor: 'var(--bg-base)', borderRadius: 6 }}>
                  <span style={{ fontSize: 10, color: 'var(--text-tertiary)', display: 'block' }}>EXPECTED SCREEN PIXELS</span>
                  <span style={{ fontSize: 14, color: '#fff', fontWeight: 600 }}>
                    X: {currentPoint?.screen_x} px, Y: {currentPoint?.screen_y} px
                  </span>
                </div>
                <div style={{ padding: 12, backgroundColor: 'var(--bg-base)', borderRadius: 6 }}>
                  <span style={{ fontSize: 10, color: 'var(--text-tertiary)', display: 'block' }}>DETECTED SENSOR POSITION</span>
                  <span style={{ fontSize: 14, color: session?.can_capture === false ? '#f59e0b' : '#00ffaa', fontWeight: 600 }}>
                    {session?.live_candidate
                      ? `X: ${session.live_candidate[0].toFixed(2)}m, Y: ${session.live_candidate[1].toFixed(2)}m`
                      : state?.tracks && state.tracks.length > 0
                      ? `X: ${state.tracks[0].x.toFixed(2)}m, Y: ${state.tracks[0].y.toFixed(2)}m`
                      : 'Awaiting Hand Touch...'}
                  </span>
                </div>
              </div>

              {/* Separation Guard Warning Alert */}
              {session?.live_candidate && session?.can_capture === false && (
                <div
                  style={{
                    padding: '10px 14px',
                    borderRadius: 8,
                    backgroundColor: 'rgba(245, 158, 11, 0.15)',
                    border: '1px solid #f59e0b',
                    color: '#f59e0b',
                    fontSize: 12,
                    display: 'flex',
                    alignItems: 'center',
                    gap: 8,
                  }}
                >
                  <AlertTriangle size={18} />
                  <span>
                    <strong>Move Hand to Next Target:</strong> Hand position is too close to the previous point (&lt; 10cm). Please touch <strong>Target #{session.current_index + 1}: {currentPoint?.name}</strong>.
                  </span>
                </div>
              )}

              {/* Action Buttons */}
              <div style={{ display: 'flex', gap: 12 }}>
                <button
                  onClick={handleManualCapture}
                  disabled={session?.can_capture === false && session?.rejection_reason === 'DUPLICATE_POINT'}
                  style={{
                    flex: 2,
                    padding: '12px 18px',
                    borderRadius: 8,
                    fontSize: 14,
                    fontWeight: 700,
                    backgroundColor: (session?.can_capture === false && session?.rejection_reason === 'DUPLICATE_POINT') ? 'var(--bg-surface-active)' : '#00ffaa',
                    color: (session?.can_capture === false && session?.rejection_reason === 'DUPLICATE_POINT') ? 'var(--text-tertiary)' : '#000',
                    border: (session?.can_capture === false && session?.rejection_reason === 'DUPLICATE_POINT') ? '1px solid var(--border-subtle)' : 'none',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    gap: 8,
                    cursor: (session?.can_capture === false && session?.rejection_reason === 'DUPLICATE_POINT') ? 'not-allowed' : 'pointer',
                  }}
                >
                  <Check size={18} /> Capture Target Point [SPACE]
                </button>
                <button
                  onClick={() => handleRetryPoint()}
                  style={{
                    flex: 1,
                    padding: '12px 14px',
                    borderRadius: 8,
                    fontSize: 13,
                    fontWeight: 600,
                    backgroundColor: 'var(--bg-surface-hover)',
                    color: '#fff',
                    border: '1px solid var(--border-strong)',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    gap: 6,
                  }}
                >
                  <RotateCcw size={15} /> Retry Previous
                </button>
              </div>

              {/* Step Progress Checklist */}
              <div style={{ marginTop: 8 }}>
                <span style={{ fontSize: 11, color: 'var(--text-tertiary)', display: 'block', marginBottom: 8 }}>
                  CALIBRATION POINTS CHECKLIST
                </span>
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: 8 }}>
                  {session.points.map((pt, idx) => (
                    <div
                      key={pt.id}
                      onClick={() => handleRetryPoint(idx)}
                      style={{
                        padding: '8px 12px',
                        borderRadius: 6,
                        backgroundColor: idx === session.current_index ? 'rgba(0, 255, 170, 0.1)' : 'var(--bg-base)',
                        border: `1px solid ${idx === session.current_index ? '#00ffaa' : 'var(--border-subtle)'}`,
                        display: 'flex',
                        justifyContent: 'space-between',
                        alignItems: 'center',
                        fontSize: 12,
                        cursor: 'pointer',
                      }}
                    >
                      <span style={{ color: pt.captured ? '#fff' : 'var(--text-secondary)' }}>
                        {pt.id}. {pt.name}
                      </span>
                      {pt.captured ? (
                        <CheckCircle2 size={15} color="#10b981" />
                      ) : idx === session.current_index ? (
                        <div style={{ width: 8, height: 8, borderRadius: '50%', backgroundColor: '#00ffaa' }} />
                      ) : (
                        <span style={{ fontSize: 10, color: 'var(--text-tertiary)' }}>Pending</span>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            </div>
          ) : (
            /* Setup & Grid Selection View */
            <div
              style={{
                backgroundColor: 'var(--bg-surface)',
                padding: 24,
                borderRadius: 12,
                border: '1px solid var(--border-subtle)',
                display: 'flex',
                flexDirection: 'column',
                gap: 20,
              }}
            >
              <div>
                <h3 style={{ fontSize: 16, fontWeight: 700, marginBottom: 4 }}>Select Calibration Density</h3>
                <p style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                  Choose number of calibration points. Higher point counts provide high accuracy and perspective compensation.
                </p>
              </div>

              {/* Grid Mode Selection Cards */}
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
                {[
                  { id: '9_POINT', name: '9-Point High Accuracy', desc: '3x3 Grid (TL, TC, TR, ML, MC, MR, BL, BC, BR) - Recommended for LED walls & screens', recommended: true },
                  { id: '9_POINT_VAL', name: '9-Point + 4 Validation', desc: '3x3 Fitting Grid + 4 Independent Holdout Validation points for certified real-world accuracy' },
                  { id: '4_POINT', name: '4-Corner Standard', desc: 'Fastest 4-corner alignment (TL, TR, BR, BL)' },
                  { id: '5_POINT', name: '5-Point (with Center)', desc: '4 corners + Center validation point' },
                  { id: '16_POINT', name: '16-Point Studio Grade', desc: '4x4 grid for complex curved projection surfaces' },
                ].map((mode) => (
                  <div
                    key={mode.id}
                    onClick={() => setSelectedMode(mode.id)}
                    style={{
                      padding: 16,
                      borderRadius: 8,
                      backgroundColor: selectedMode === mode.id ? 'rgba(56, 189, 248, 0.12)' : 'var(--bg-base)',
                      border: `1px solid ${selectedMode === mode.id ? '#38bdf8' : 'var(--border-subtle)'}`,
                      cursor: 'pointer',
                      transition: 'all 0.15s ease',
                    }}
                  >
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                      <span style={{ fontWeight: 600, fontSize: 13, color: selectedMode === mode.id ? '#38bdf8' : '#fff' }}>
                        {mode.name}
                      </span>
                      {mode.recommended && (
                        <span style={{ fontSize: 9, padding: '2px 6px', borderRadius: 4, backgroundColor: 'rgba(0,255,170,0.2)', color: '#00ffaa' }}>
                          Recommended
                        </span>
                      )}
                    </div>
                    <p style={{ fontSize: 11, color: 'var(--text-tertiary)', marginTop: 4 }}>{mode.desc}</p>
                  </div>
                ))}
              </div>

              {/* Active Profile Status Badge */}
              <div
                style={{
                  padding: 14,
                  backgroundColor: 'var(--bg-base)',
                  borderRadius: 8,
                  border: '1px solid var(--border-subtle)',
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                }}
              >
                <div>
                  <span style={{ fontSize: 10, color: 'var(--text-tertiary)', textTransform: 'uppercase' }}>ACTIVE CALIBRATION PROFILE</span>
                  <p style={{ fontSize: 15, fontWeight: 700, color: '#fff', marginTop: 2 }}>
                    {config?.calibration.calibration_profile_name || 'Exhibition Default'}
                  </p>
                </div>
                <div
                  style={{
                    padding: '4px 10px',
                    borderRadius: 6,
                    fontSize: 11,
                    fontWeight: 700,
                    backgroundColor: 'rgba(0, 255, 170, 0.15)',
                    color: qualityColor(config?.calibration.calibration_quality),
                    border: `1px solid ${qualityColor(config?.calibration.calibration_quality)}`,
                  }}
                >
                  {config?.calibration.calibration_quality || 'CALIBRATED'}
                </div>
              </div>
            </div>
          )}

          {/* Calibration Completed / Results Card */}
          {session?.completed && (
            <div
              style={{
                backgroundColor: 'var(--bg-surface)',
                padding: 24,
                borderRadius: 12,
                border: '1px solid var(--accent-cyan)',
                display: 'flex',
                flexDirection: 'column',
                gap: 18,
              }}
            >
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <div>
                  <h3 style={{ fontSize: 18, fontWeight: 800, color: '#fff' }}>Calibration Results</h3>
                  <p style={{ fontSize: 12, color: 'var(--text-secondary)' }}>Review fit residuals and accept into live pipeline.</p>
                </div>

                <div
                  style={{
                    padding: '6px 14px',
                    borderRadius: 6,
                    fontSize: 13,
                    fontWeight: 800,
                    backgroundColor: 'rgba(0,0,0,0.4)',
                    color: qualityColor(session.metrics.quality),
                    border: `1px solid ${qualityColor(session.metrics.quality)}`,
                  }}
                >
                  QUALITY: {session.metrics.quality}
                </div>
              </div>

              {/* Metric Values Grid */}
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(5, 1fr)', gap: 10 }} className="mono">
                <div style={{ padding: 10, backgroundColor: 'var(--bg-base)', borderRadius: 6, border: '1px solid rgba(0,255,170,0.2)' }}>
                  <span style={{ fontSize: 10, color: 'var(--accent-cyan)', display: 'block', fontWeight: 700 }}>RMS ERROR</span>
                  <span style={{ fontSize: 16, fontWeight: 700, color: (session.metrics.rms_pixel_error ?? session.metrics.mean_pixel_error) > 8 ? '#f59e0b' : '#00ffaa' }}>
                    {session.metrics.rms_pixel_error ?? session.metrics.mean_pixel_error} px
                  </span>
                  <span style={{ fontSize: 10, color: 'var(--text-secondary)', display: 'block' }}>
                    {session.metrics.rms_physical_error_mm ?? session.metrics.mean_physical_error_mm} mm
                  </span>
                </div>
                <div style={{ padding: 10, backgroundColor: 'var(--bg-base)', borderRadius: 6 }}>
                  <span style={{ fontSize: 10, color: 'var(--text-tertiary)', display: 'block' }}>MEAN ERROR</span>
                  <span style={{ fontSize: 16, fontWeight: 700, color: '#38bdf8' }}>{session.metrics.mean_pixel_error} px</span>
                  <span style={{ fontSize: 10, color: 'var(--text-secondary)', display: 'block' }}>{session.metrics.mean_physical_error_mm} mm</span>
                </div>
                <div style={{ padding: 10, backgroundColor: 'var(--bg-base)', borderRadius: 6 }}>
                  <span style={{ fontSize: 10, color: 'var(--text-tertiary)', display: 'block' }}>MAX ERROR</span>
                  <span style={{ fontSize: 16, fontWeight: 700, color: session.metrics.max_pixel_error > 25 ? '#f43f5e' : '#fff' }}>
                    {session.metrics.max_pixel_error} px
                  </span>
                  <span style={{ fontSize: 10, color: 'var(--text-secondary)', display: 'block' }}>{session.metrics.max_physical_error_mm} mm</span>
                </div>
                <div style={{ padding: 10, backgroundColor: 'var(--bg-base)', borderRadius: 6 }}>
                  <span style={{ fontSize: 10, color: 'var(--text-tertiary)', display: 'block' }}>VALIDATION</span>
                  <span style={{ fontSize: 16, fontWeight: 700, color: '#00ffaa' }}>{session.metrics.validation_pixel_error} px</span>
                  <span style={{ fontSize: 10, color: 'var(--text-secondary)', display: 'block' }}>Test Points</span>
                </div>
                <div style={{ padding: 10, backgroundColor: 'var(--bg-base)', borderRadius: 6 }}>
                  <span style={{ fontSize: 10, color: 'var(--text-tertiary)', display: 'block' }}>TOLERANCE</span>
                  <span style={{ fontSize: 16, fontWeight: 700, color: session.metrics.passed ? '#10b981' : '#f43f5e' }}>
                    {session.metrics.passed ? 'PASSED' : 'FAILED'}
                  </span>
                  <span style={{ fontSize: 10, color: 'var(--text-secondary)', display: 'block' }}>&lt; 30px limit</span>
                </div>
              </div>

              {session.metrics.loocv_mean_mm !== undefined && session.metrics.loocv_mean_mm > 0 && (
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '8px 12px', backgroundColor: 'rgba(0, 229, 255, 0.08)', border: '1px solid rgba(0, 229, 255, 0.3)', borderRadius: 6, fontSize: 11 }} className="mono">
                  <span style={{ color: 'var(--accent-cyan)', fontWeight: 600 }}>Leave-One-Out Cross-Validation (LOOCV Holdout):</span>
                  <span style={{ color: '#fff' }}>
                    Mean: <strong>{session.metrics.loocv_mean_mm.toFixed(1)} mm</strong> | P95: <strong>{(session.metrics.loocv_p95_mm ?? 0).toFixed(1)} mm</strong> | Max: <strong>{(session.metrics.loocv_max_mm ?? 0).toFixed(1)} mm</strong>
                  </span>
                </div>
              )}

              {/* Advisory warning (e.g. RMS error > 8px) */}
              {session.metrics.warning && (
                <div style={{ padding: '10px 14px', backgroundColor: 'rgba(245,158,11,0.12)', border: '1px solid #f59e0b', borderRadius: 6, fontSize: 12, color: '#f59e0b', display: 'flex', alignItems: 'center', gap: 8 }}>
                  <AlertTriangle size={18} />
                  <span><strong>Advisory:</strong> {session.metrics.warning}</span>
                </div>
              )}

              {session.metrics.failure_reason && (
                <div style={{ padding: 10, backgroundColor: 'rgba(244,63,94,0.1)', border: '1px solid #f43f5e', borderRadius: 6, fontSize: 12, color: '#f43f5e' }}>
                  {session.metrics.failure_reason}
                </div>
              )}

              {/* Accept & Save Profile Controls */}
              <div style={{ display: 'flex', gap: 12 }}>
                <input
                  type="text"
                  placeholder="Profile Name (e.g. Main LED Wall)"
                  value={profileNameInput}
                  onChange={(e) => setProfileNameInput(e.target.value)}
                  style={{
                    flex: 1,
                    padding: '10px 14px',
                    backgroundColor: 'var(--bg-base)',
                    border: '1px solid var(--border-strong)',
                    borderRadius: 6,
                    color: '#fff',
                    fontSize: 13,
                  }}
                />
                <button
                  onClick={handleAcceptCalibration}
                  disabled={!session.metrics.passed}
                  style={{
                    padding: '10px 22px',
                    backgroundColor: session.metrics.passed ? '#10b981' : 'var(--bg-surface-active)',
                    borderRadius: 6,
                    color: '#fff',
                    fontWeight: 700,
                    fontSize: 13,
                    display: 'flex',
                    alignItems: 'center',
                    gap: 6,
                    cursor: session.metrics.passed ? 'pointer' : 'not-allowed',
                  }}
                >
                  <Save size={16} /> Accept & Activate
                </button>
                {onProceedToManualTuning && (
                  <button
                    onClick={() => {
                      handleAcceptCalibration();
                      onProceedToManualTuning();
                    }}
                    disabled={!session.metrics.passed}
                    style={{
                      padding: '10px 18px',
                      backgroundColor: 'rgba(0, 229, 255, 0.15)',
                      border: '1px solid var(--accent-cyan)',
                      borderRadius: 6,
                      color: 'var(--accent-cyan)',
                      fontWeight: 700,
                      fontSize: 13,
                      display: 'flex',
                      alignItems: 'center',
                      gap: 6,
                      cursor: session.metrics.passed ? 'pointer' : 'not-allowed',
                    }}
                    title="Apply calibration and proceed to Manual Grid Fine-Tuning"
                  >
                    <Grid size={16} /> Proceed to Manual Fine Tuning →
                  </button>
                )}
              </div>
            </div>
          )}
        </div>

        {/* Right Column: Live Screen Alignment Canvas during Active Calibration, or Saved Profiles */}
        {session?.active ? (
          <div
            style={{
              backgroundColor: 'var(--bg-surface)',
              padding: 20,
              borderRadius: 12,
              border: '1px solid var(--border-subtle)',
              display: 'flex',
              flexDirection: 'column',
              gap: 16,
            }}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <div>
                <h3 style={{ fontSize: 16, fontWeight: 700, display: 'flex', alignItems: 'center', gap: 8, color: '#fff' }}>
                  <Target size={18} color="var(--accent-cyan)" /> Live Screen & Hand Alignment
                </h3>
                <span style={{ fontSize: 11, color: 'var(--text-secondary)' }}>
                  Real-time visual touch feedback for target calibration
                </span>
              </div>

              {/* Auto-capture toggle */}
              <button
                onClick={() => onSendCommand({ action: 'cal_toggle_auto_capture' })}
                style={{
                  padding: '5px 12px',
                  borderRadius: 6,
                  fontSize: 11,
                  fontWeight: 700,
                  backgroundColor: session.auto_capture_enabled ? 'rgba(0, 255, 170, 0.15)' : 'var(--bg-base)',
                  color: session.auto_capture_enabled ? '#00ffaa' : 'var(--text-tertiary)',
                  border: `1px solid ${session.auto_capture_enabled ? '#00ffaa' : 'var(--border-subtle)'}`,
                  cursor: 'pointer',
                  display: 'flex',
                  alignItems: 'center',
                  gap: 6,
                }}
              >
                <span>Auto-Capture:</span>
                <span style={{ color: session.auto_capture_enabled ? '#00ffaa' : 'var(--text-secondary)' }}>
                  {session.auto_capture_enabled ? 'ON' : 'OFF'}
                </span>
              </button>
            </div>

            {/* Canvas Monitor Representation */}
            <div
              style={{
                position: 'relative',
                width: '100%',
                height: 320,
                backgroundColor: '#06080d',
                borderRadius: 8,
                overflow: 'hidden',
                border: '1px solid var(--border-strong)',
              }}
            >
              <canvas
                ref={calCanvasRef}
                onClick={handleCanvasClick}
                title="Click on canvas near target corner to manually capture point"
                style={{ width: '100%', height: '100%', display: 'block', cursor: 'crosshair' }}
              />
            </div>

            {/* Target Status Cards */}
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }} className="mono">
              <div style={{ padding: 10, backgroundColor: 'var(--bg-base)', borderRadius: 6 }}>
                <span style={{ fontSize: 10, color: 'var(--text-tertiary)', display: 'block' }}>ACTIVE CORNER</span>
                <span style={{ fontSize: 13, color: '#00ffaa', fontWeight: 700 }}>
                  #{session.current_index + 1}: {currentPoint?.name}
                </span>
              </div>
              <div style={{ padding: 10, backgroundColor: 'var(--bg-base)', borderRadius: 6 }}>
                <span style={{ fontSize: 10, color: 'var(--text-tertiary)', display: 'block' }}>TARGET SEPARATION</span>
                <span style={{ fontSize: 13, color: session.can_capture === false ? '#f59e0b' : '#00ffaa', fontWeight: 700 }}>
                  {session.can_capture === false ? 'BLOCKED (< 10cm)' : 'READY TO CAPTURE'}
                </span>
              </div>
            </div>

            {/* Quick Helper Tips */}
            <div style={{ padding: 12, backgroundColor: 'var(--bg-base)', borderRadius: 8, border: '1px solid var(--border-subtle)', fontSize: 11, color: 'var(--text-secondary)', lineHeight: 1.5 }}>
              💡 <strong>Operator Tip:</strong> Touch each screen corner with your finger or flat hand. The orange/green glowing reticle shows where LiDAR sees you. Press <strong>[SPACE]</strong> once aligned!
            </div>
          </div>
        ) : (
          <div
            style={{
              backgroundColor: 'var(--bg-surface)',
              padding: 20,
              borderRadius: 12,
              border: '1px solid var(--border-subtle)',
              display: 'flex',
              flexDirection: 'column',
              gap: 16,
            }}
          >
            {/* Tab Header: Live Touch Test vs Saved Profiles */}
            <div style={{ display: 'flex', gap: 8, borderBottom: '1px solid var(--border-subtle)', paddingBottom: 10 }}>
              <button
                onClick={() => setRightTab('test')}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: 6,
                  padding: '8px 14px',
                  borderRadius: 6,
                  fontSize: 12,
                  fontWeight: 700,
                  backgroundColor: rightTab === 'test' ? 'var(--accent-cyan)' : 'transparent',
                  color: rightTab === 'test' ? '#000' : 'var(--text-secondary)',
                  border: 'none',
                  cursor: 'pointer',
                  transition: 'all 0.15s ease',
                }}
              >
                <Crosshair size={14} /> 1:1 Touch Verification
              </button>
              <button
                onClick={() => setRightTab('profiles')}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: 6,
                  padding: '8px 14px',
                  borderRadius: 6,
                  fontSize: 12,
                  fontWeight: 700,
                  backgroundColor: rightTab === 'profiles' ? 'var(--accent-cyan)' : 'transparent',
                  color: rightTab === 'profiles' ? '#000' : 'var(--text-secondary)',
                  border: 'none',
                  cursor: 'pointer',
                  transition: 'all 0.15s ease',
                }}
              >
                <FolderOpen size={14} /> Saved Profiles ({profiles.length})
              </button>
            </div>

            {rightTab === 'test' ? (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <div style={{ fontSize: 13, fontWeight: 700, color: '#fff', display: 'flex', alignItems: 'center', gap: 6 }}>
                    <MousePointer size={14} color="#00ffaa" />
                    <span>Real-time Monitor Touch Alignment</span>
                  </div>
                  <button
                    onClick={handleToggleTouchAnchorMode}
                    title="Toggle between Fingertip mode (tip of hand cluster) and Wrist/Palm Centroid"
                    style={{
                      padding: '4px 10px',
                      borderRadius: 6,
                      fontSize: 11,
                      fontWeight: 600,
                      backgroundColor: (config?.tracker.touch_anchor_mode || 'FINGERTIP') === 'FINGERTIP' ? 'rgba(0, 255, 170, 0.15)' : 'rgba(56, 189, 248, 0.15)',
                      color: (config?.tracker.touch_anchor_mode || 'FINGERTIP') === 'FINGERTIP' ? '#00ffaa' : '#38bdf8',
                      border: `1px solid ${(config?.tracker.touch_anchor_mode || 'FINGERTIP') === 'FINGERTIP' ? '#00ffaa' : '#38bdf8'}`,
                      cursor: 'pointer',
                    }}
                  >
                    Anchor: {config?.tracker.touch_anchor_mode || 'FINGERTIP'}
                  </button>
                </div>

                {/* Canvas representation */}
                <div
                  style={{
                    position: 'relative',
                    width: '100%',
                    height: 320,
                    backgroundColor: '#06080d',
                    borderRadius: 8,
                    overflow: 'hidden',
                    border: '1px solid var(--border-strong)',
                  }}
                >
                  <canvas
                    ref={testCanvasRef}
                    style={{ width: '100%', height: '100%', display: 'block' }}
                  />
                </div>

                <div style={{ padding: 12, backgroundColor: 'var(--bg-base)', borderRadius: 8, border: '1px solid var(--border-subtle)', fontSize: 11, color: 'var(--text-secondary)', lineHeight: 1.5 }}>
                  🎯 <strong>1:1 Precision Check:</strong> Touch each target (corners and center) directly on your physical screen. The target will turn <strong style={{ color: '#00ffaa' }}>green</strong> with distance error in millimeters when your finger matches the screen coordinates.
                </div>
              </div>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 10, maxHeight: 500, overflowY: 'auto' }}>
                {profiles.length === 0 ? (
                  <div style={{ padding: 24, textAlign: 'center', color: 'var(--text-tertiary)', fontSize: 12 }}>
                    No saved profiles yet. Complete calibration and click Accept to save.
                  </div>
                ) : (
                  profiles.map((p) => (
                    <div
                      key={p.name}
                      style={{
                        padding: 14,
                        borderRadius: 8,
                        backgroundColor: 'var(--bg-base)',
                        border: '1px solid var(--border-subtle)',
                        display: 'flex',
                        flexDirection: 'column',
                        gap: 8,
                      }}
                    >
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                        <span style={{ fontWeight: 700, fontSize: 14, color: '#fff' }}>{p.name}</span>
                        <span
                          style={{
                            fontSize: 10,
                            fontWeight: 700,
                            padding: '2px 8px',
                            borderRadius: 4,
                            color: qualityColor(p.quality),
                            border: `1px solid ${qualityColor(p.quality)}`,
                          }}
                        >
                          {p.quality}
                        </span>
                      </div>

                      <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11, color: 'var(--text-secondary)' }} className="mono">
                        <span>{p.res_width}×{p.res_height} px</span>
                        <span>{(p.width_mm / 1000).toFixed(2)}m × {(p.height_mm / 1000).toFixed(2)}m</span>
                        <span>Err: {p.mean_pixel_error}px</span>
                      </div>

                      <div style={{ display: 'flex', gap: 8, marginTop: 4 }}>
                        <button
                          onClick={() => handleLoadProfile(p.name)}
                          style={{
                            flex: 1,
                            padding: '6px 10px',
                            borderRadius: 6,
                            backgroundColor: 'var(--bg-surface-active)',
                            border: '1px solid var(--border-subtle)',
                            fontSize: 11,
                            fontWeight: 600,
                            color: 'var(--accent-cyan)',
                          }}
                        >
                          Load Profile
                        </button>
                        <button
                          onClick={() => handleDeleteProfile(p.name)}
                          style={{
                            padding: '6px 10px',
                            borderRadius: 6,
                            backgroundColor: 'transparent',
                            border: '1px solid var(--border-subtle)',
                            fontSize: 11,
                            color: 'var(--text-tertiary)',
                          }}
                        >
                          Delete
                        </button>
                      </div>
                    </div>
                  ))
                )}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
};

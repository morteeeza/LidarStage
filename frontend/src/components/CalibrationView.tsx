import React, { useState, useEffect, useRef } from 'react';
import {
  Crosshair,
  Play,
  Square,
  CheckCircle2,
  AlertTriangle,
  Save,
  Trash2,
  FolderOpen,
  RotateCcw,
  Monitor,
  SlidersHorizontal,
  Target,
  ChevronDown,
  ChevronUp,
} from 'lucide-react';
import {
  AppConfig,
  LidarState,
  MonitorInfo,
  ProfileSummary,
  CalibrationMode,
} from '../types';
import { SelectField, ToggleField, SectionPanel } from './ui/Controls';
import { ParamTooltip } from './ui/Tooltip';
import { TargetDisplayRouter } from './TargetDisplayRouter';
import { ManualGridFineTuning } from './ManualGridFineTuning';

interface Props {
  config: AppConfig;
  state: LidarState | null;
  monitors: MonitorInfo[];
  profiles: ProfileSummary[];
  profileWarnings: string[];
  onClearProfileWarnings: () => void;
  onUpdateConfig: (newConfig: AppConfig) => void;
  onSendCommand: (cmd: Record<string, any>) => void;
}

type CalibrateSubView = 'projective' | 'finetune' | 'verify' | 'profiles';

function playTone(freq: number, durationMs = 95, type: OscillatorType = 'sine') {
  try {
    const Ctx = window.AudioContext || (window as any).webkitAudioContext;
    if (!Ctx) return;
    const ctx = new Ctx();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = type;
    osc.frequency.value = freq;
    gain.gain.setValueAtTime(0.08, ctx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + durationMs / 1000);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start();
    osc.stop(ctx.currentTime + durationMs / 1000);
  } catch {
    // Ignore autoplay blocks
  }
}

export const CalibrationView: React.FC<Props> = ({
  config,
  state,
  monitors,
  profiles,
  profileWarnings,
  onClearProfileWarnings,
  onUpdateConfig,
  onSendCommand,
}) => {
  const [subView, setSubView] = useState<CalibrateSubView>('projective');
  const [calMode, setCalMode] = useState<CalibrationMode>(
    (config.calibration.calibration_mode as CalibrationMode) || '4_POINT'
  );
  const [profileNameInput, setProfileNameInput] = useState(
    config.calibration.calibration_profile_name || 'Default Setup'
  );
  const [showRouterBar, setShowRouterBar] = useState(false);

  const [verifyTarget, setVerifyTarget] = useState<{ nx: number; ny: number }>({
    nx: 0.5,
    ny: 0.5,
  });

  const calCanvasRef = useRef<HTMLCanvasElement>(null);
  const verifyCanvasRef = useRef<HTMLCanvasElement>(null);

  const session = state?.calibration_session;
  const capturedCount = session?.points?.filter((p) => p.captured).length ?? 0;
  const prevCapturedRef = useRef(0);
  const prevCompletedRef = useRef(false);

  // Guarantee Fine-Tuning Stage Projection turns off whenever switching outside 'finetune'
  const handleSelectSubView = (nextView: CalibrateSubView) => {
    if (subView === 'finetune' && nextView !== 'finetune' && state?.manual_grid?.live_test) {
      onSendCommand({ action: 'manual_grid_toggle_live_test', enabled: false });
    }
    setSubView(nextView);
  };

  // Acoustic confirmation beep on point capture & matrix completion
  useEffect(() => {
    if (session?.active && capturedCount > prevCapturedRef.current) {
      playTone(880, 90, 'triangle');
    }
    prevCapturedRef.current = capturedCount;
  }, [capturedCount, session?.active]);

  useEffect(() => {
    if (session?.completed && !prevCompletedRef.current && session.metrics?.passed) {
      playTone(1046.5, 160, 'sine');
    }
    prevCompletedRef.current = Boolean(session?.completed);
  }, [session?.completed, session?.metrics?.passed]);

  // Keyboard shortcuts during projective calibration: Space = Capture, Enter = Capture or Compute if all points captured, R/Backspace = Retry, Esc = Cancel
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (subView !== 'projective' || !session?.active) return;
      const tag = (e.target as HTMLElement)?.tagName;
      if (tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA') return;

      if (e.code === 'Space') {
        e.preventDefault();
        onSendCommand({ action: 'cal_feed_point' });
      } else if (e.key === 'Enter') {
        e.preventDefault();
        if (session.points && capturedCount >= session.points.length && capturedCount >= 4) {
          onSendCommand({ action: 'cal_compute' });
        } else {
          onSendCommand({ action: 'cal_feed_point' });
        }
      } else if (e.key.toLowerCase() === 'r' || e.key === 'Backspace') {
        e.preventDefault();
        onSendCommand({ action: 'cal_retry_point', index: session.current_index });
      } else if (e.key === 'Escape') {
        e.preventDefault();
        onSendCommand({ action: 'cal_cancel' });
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [subView, session, capturedCount, onSendCommand]);

  const dispW_mm =
    config.display.unit === 'mm'
      ? config.display.physical_width
      : config.display.unit === 'cm'
      ? config.display.physical_width * 10
      : config.display.physical_width * 1000;
  const dispH_mm =
    config.display.unit === 'mm'
      ? config.display.physical_height
      : config.display.unit === 'cm'
      ? config.display.physical_height * 10
      : config.display.physical_height * 1000;
  const dispWidthM = Math.max(0.1, dispW_mm / 1000);
  const dispHeightM = Math.max(0.1, dispH_mm / 1000);

  // Rich animated Projective Calibration Canvas (Mount Puck + Point Cloud + Hand Cluster + Recent Samples + Palm + Candidate Tether + Error Vectors)
  useEffect(() => {
    if (subView !== 'projective') return;
    const canvas = calCanvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    let animId = 0;
    const render = () => {
      const dpr = window.devicePixelRatio || 1;
      const rect = canvas.getBoundingClientRect();
      const w = Math.max(220, rect.width);
      const h = Math.max(140, rect.height);
      if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
        canvas.width = Math.round(w * dpr);
        canvas.height = Math.round(h * dpr);
      }

      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.fillStyle = '#0F1114';
      ctx.fillRect(0, 0, w, h);

      const padX = 24;
      const padTop = 26;
      const padBottom = 18;
      const screenW = Math.max(60, w - padX * 2);
      const screenH = Math.max(40, h - padTop - padBottom);

      // Display frame inside outer workspace margin
      ctx.fillStyle = 'rgba(6, 150, 215, 0.04)';
      ctx.fillRect(padX, padTop, screenW, screenH);
      ctx.strokeStyle = '#0696D7';
      ctx.lineWidth = 1.25;
      ctx.strokeRect(padX, padTop, screenW, screenH);

      // Subtle quadrant/6x4 reference grid
      ctx.strokeStyle = 'rgba(255,255,255,0.045)';
      ctx.lineWidth = 1;
      for (let i = 1; i < 6; i++) {
        ctx.beginPath();
        ctx.moveTo(padX + (screenW * i) / 6, padTop);
        ctx.lineTo(padX + (screenW * i) / 6, padTop + screenH);
        ctx.stroke();
      }
      for (let j = 1; j < 4; j++) {
        ctx.beginPath();
        ctx.moveTo(padX, padTop + (screenH * j) / 4);
        ctx.lineTo(padX + screenW, padTop + (screenH * j) / 4);
        ctx.stroke();
      }

      // 1. Sensor Mount Edge Indicator
      const mountPos = config.sensor.mount_position || 'TOP';
      let puckX = padX + screenW / 2;
      let puckY = padTop - 12;
      if (mountPos === 'BOTTOM') {
        puckX = padX + screenW / 2;
        puckY = padTop + screenH + 10;
      } else if (mountPos === 'LEFT') {
        puckX = padX - 12;
        puckY = padTop + screenH / 2;
      } else if (mountPos === 'RIGHT') {
        puckX = padX + screenW + 12;
        puckY = padTop + screenH / 2;
      } else if (mountPos === 'CENTER') {
        puckX = padX + screenW / 2;
        puckY = padTop + screenH / 2;
      }
      ctx.fillStyle = '#0696D7';
      ctx.beginPath();
      ctx.arc(puckX, puckY, 4.5, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = '#A9B1BC';
      ctx.font = '600 9px "JetBrains Mono", monospace';
      ctx.textAlign = 'left';
      ctx.fillText(`LIDAR (${mountPos})`, padX, padTop - 7);

      // 2. Live Stage Point Cloud Projected onto Display Box
      if (state?.points && state.points.length > 0) {
        for (const pt of state.points) {
          const sx = Array.isArray(pt) ? pt[0] : pt.x;
          const sy = Array.isArray(pt) ? pt[1] : pt.y;
          const u = (sx + dispWidthM / 2) / dispWidthM;
          const v = (dispHeightM / 2 - sy) / dispHeightM;
          const px = padX + u * screenW;
          const py = padTop + v * screenH;
          if (px >= padX - 8 && px <= padX + screenW + 8 && py >= padTop - 8 && py <= padTop + screenH + 8) {
            ctx.fillStyle = 'rgba(106, 210, 121, 0.45)';
            ctx.fillRect(px - 1.5, py - 1.5, 3, 3);
          }
        }
      }

      // 3. Calibration Targets
      const now = Date.now() / 1000;
      const pts = session?.points || [];
      const activeIdx = session?.current_index ?? 0;
      let activeTargetPx: [number, number] | null = null;

      for (let i = 0; i < pts.length; i++) {
        const p = pts[i];
        const px = padX + p.norm_x * screenW;
        const py = padTop + p.norm_y * screenH;
        const isAct = Boolean(session?.active && i === activeIdx);

        if (isAct) {
          activeTargetPx = [px, py];
          const pulseR = 16 + ((Math.sin(now * 5) + 1) * 0.5) * 6;
          ctx.strokeStyle = 'rgba(6, 150, 215, 0.8)';
          ctx.lineWidth = 1.75;
          ctx.beginPath();
          ctx.arc(px, py, pulseR, 0, Math.PI * 2);
          ctx.stroke();

          ctx.strokeStyle = '#58BBE8';
          ctx.lineWidth = 2;
          ctx.beginPath();
          ctx.moveTo(px - 13, py);
          ctx.lineTo(px + 13, py);
          ctx.moveTo(px, py - 13);
          ctx.lineTo(px, py + 13);
          ctx.stroke();

          ctx.fillStyle = '#ECEFF4';
          ctx.beginPath();
          ctx.arc(px, py, 3.5, 0, Math.PI * 2);
          ctx.fill();

          if (session && session.progress > 0) {
            ctx.beginPath();
            ctx.arc(px, py, 22, -Math.PI / 2, -Math.PI / 2 + session.progress * Math.PI * 2);
            ctx.strokeStyle = '#3FB950';
            ctx.lineWidth = 3;
            ctx.stroke();
          }

          ctx.fillStyle = '#58BBE8';
          ctx.font = '700 10.5px "JetBrains Mono", monospace';
          ctx.textAlign = 'center';
          const lblY = py > padTop + screenH / 2 ? py - 24 : py + 28;
          ctx.fillText(`Target #${p.id}: ${p.name}`, px, lblY);
        } else if (p.captured) {
          ctx.fillStyle = p.is_validation ? '#D29922' : '#3FB950';
          ctx.beginPath();
          ctx.arc(px, py, 8, 0, Math.PI * 2);
          ctx.fill();

          ctx.fillStyle = '#111316';
          ctx.font = '700 9.5px "JetBrains Mono", monospace';
          ctx.textAlign = 'center';
          ctx.textBaseline = 'middle';
          ctx.fillText('✓', px, py);

          if (p.physical_error_mm > 0.1) {
            ctx.fillStyle = '#A9B1BC';
            ctx.font = '500 8.5px "JetBrains Mono", monospace';
            ctx.textBaseline = 'top';
            ctx.fillText(`${p.physical_error_mm.toFixed(1)}mm`, px, py + 11);
          }
        } else {
          ctx.strokeStyle = p.is_validation ? 'rgba(210,153,34,0.5)' : 'rgba(255,255,255,0.28)';
          ctx.lineWidth = 1;
          ctx.setLineDash([3, 3]);
          ctx.beginPath();
          ctx.arc(px, py, 7, 0, Math.PI * 2);
          ctx.stroke();
          ctx.setLineDash([]);

          ctx.fillStyle = '#8F99A8';
          ctx.font = '600 9px "JetBrains Mono", monospace';
          ctx.textAlign = 'center';
          ctx.textBaseline = 'middle';
          ctx.fillText(p.is_validation ? `V${p.id}` : String(p.id), px, py);
        }
      }

      // 4. Aggregated Hand Cluster Points & Recent Stability Samples
      const handPts =
        session?.hand_cluster_points?.length
          ? session.hand_cluster_points
          : state?.hand_observation?.projected_points ||
            state?.hand_observation?.merged_points?.map((mp) => [mp[0], mp[1]]) ||
            [];
      if (handPts.length > 0) {
        ctx.fillStyle = 'rgba(229, 83, 75, 0.7)';
        for (const hp of handPts) {
          const hu = Math.max(0, Math.min(1, (hp[0] + dispWidthM / 2) / dispWidthM));
          const hv = Math.max(0, Math.min(1, (dispHeightM / 2 - hp[1]) / dispHeightM));
          ctx.beginPath();
          ctx.arc(padX + hu * screenW, padTop + hv * screenH, 2.8, 0, Math.PI * 2);
          ctx.fill();
        }
      }

      if (session?.recent_samples && session.recent_samples.length > 0) {
        ctx.fillStyle =
          session.phase === 'STABLE_LOCKED' ? 'rgba(63, 185, 80, 0.8)' : 'rgba(88, 187, 232, 0.6)';
        for (const s of session.recent_samples) {
          const su = Math.max(0, Math.min(1, (s[0] + dispWidthM / 2) / dispWidthM));
          const sv = Math.max(0, Math.min(1, (dispHeightM / 2 - s[1]) / dispHeightM));
          ctx.beginPath();
          ctx.arc(padX + su * screenW, padTop + sv * screenH, 2.2, 0, Math.PI * 2);
          ctx.fill();
        }
      }

      // 5. Palm Centroid Marker
      if (state?.hand_observation?.centroid) {
        const [cxM, cyM] = state.hand_observation.centroid;
        const cu = Math.max(0, Math.min(1, (cxM + dispWidthM / 2) / dispWidthM));
        const cv = Math.max(0, Math.min(1, (dispHeightM / 2 - cyM) / dispHeightM));
        const cpx = padX + cu * screenW;
        const cpy = padTop + cv * screenH;
        ctx.strokeStyle = '#E3B341';
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        ctx.arc(cpx, cpy, 4.5, 0, Math.PI * 2);
        ctx.stroke();
        ctx.fillStyle = '#E3B341';
        ctx.font = '600 8.5px "JetBrains Mono", monospace';
        ctx.textAlign = 'center';
        ctx.textBaseline = 'top';
        ctx.fillText('Palm', cpx, cpy + 7);
      }

      // 6. Live Candidate Hand Reticle & Tether to Target
      if (session?.live_candidate) {
        const [candX, candY] = session.live_candidate;
        const u = Math.max(0, Math.min(1, (candX + dispWidthM / 2) / dispWidthM));
        const v = Math.max(0, Math.min(1, (dispHeightM / 2 - candY) / dispHeightM));
        const hx = padX + u * screenW;
        const hy = padTop + v * screenH;
        const isLocked = session.phase === 'STABLE_LOCKED';
        const isReady = session.can_capture !== false;
        const handCol = isLocked ? '#3FB950' : isReady ? '#58BBE8' : '#D29922';

        if (activeTargetPx) {
          ctx.setLineDash([4, 4]);
          ctx.strokeStyle = handCol;
          ctx.lineWidth = 1.5;
          ctx.beginPath();
          ctx.moveTo(hx, hy);
          ctx.lineTo(activeTargetPx[0], activeTargetPx[1]);
          ctx.stroke();
          ctx.setLineDash([]);
        }

        ctx.strokeStyle = handCol;
        ctx.lineWidth = 2.25;
        ctx.beginPath();
        ctx.arc(hx, hy, isLocked ? 14 : 11, 0, Math.PI * 2);
        ctx.stroke();
        ctx.fillStyle = '#ECEFF4';
        ctx.beginPath();
        ctx.arc(hx, hy, 3, 0, Math.PI * 2);
        ctx.fill();
      }

      // 7. Live Track Fallback when Session Idle
      if (!session?.active && state?.tracks) {
        for (const t of state.tracks) {
          if (t.state === 'LOST') continue;
          const tx = padX + t.norm_x * screenW;
          const ty = padTop + t.norm_y * screenH;
          ctx.strokeStyle = '#58BBE8';
          ctx.lineWidth = 1.5;
          ctx.beginPath();
          ctx.arc(tx, ty, 8, 0, Math.PI * 2);
          ctx.stroke();
        }
      }

      animId = requestAnimationFrame(render);
    };

    animId = requestAnimationFrame(render);
    return () => cancelAnimationFrame(animId);
  }, [subView, session, state?.points, state?.hand_observation, state?.tracks, config.sensor.mount_position, dispWidthM, dispHeightM]);

  // Manual click-to-capture inside Projective Calibration canvas
  const handleCalCanvasClick = (e: React.MouseEvent<HTMLCanvasElement>) => {
    if (!session?.active) return;
    const canvas = calCanvasRef.current;
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    const padX = 24;
    const padTop = 26;
    const padBottom = 18;
    const screenW = Math.max(60, rect.width - padX * 2);
    const screenH = Math.max(40, rect.height - padTop - padBottom);
    const u = Math.max(0, Math.min(1, (e.clientX - rect.left - padX) / screenW));
    const v = Math.max(0, Math.min(1, (e.clientY - rect.top - padTop) / screenH));
    const sensorX = Number(((u - 0.5) * dispWidthM).toFixed(4));
    const sensorY = Number(((0.5 - v) * dispHeightM).toFixed(4));
    onSendCommand({ action: 'cal_feed_point', sensor_x: sensorX, sensor_y: sensorY });
  };

  // Draw 1:1 Accuracy Verification Canvas (5 Standard Reference Targets + Clickable Custom Probe + Coordinate Tag)
  const activeTrack = state?.tracks?.find((t) => t.state === 'ACTIVE') || state?.tracks?.[0] || null;
  const errX_mm = activeTrack ? (activeTrack.norm_x - verifyTarget.nx) * dispW_mm : 0;
  const errY_mm = activeTrack ? (activeTrack.norm_y - verifyTarget.ny) * dispH_mm : 0;
  const errDist_mm = activeTrack ? Math.hypot(errX_mm, errY_mm) : null;
  const errGrade =
    errDist_mm === null
      ? 'WAITING'
      : errDist_mm <= 5
      ? 'EXCELLENT'
      : errDist_mm <= 15
      ? 'GOOD'
      : errDist_mm <= 30
      ? 'FAIR'
      : 'DRIFT';

  useEffect(() => {
    if (subView !== 'verify') return;
    const canvas = verifyCanvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const dpr = window.devicePixelRatio || 1;
    const rect = canvas.getBoundingClientRect();
    const w = Math.max(200, rect.width);
    const h = Math.max(120, rect.height);
    if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
    }

    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.fillStyle = '#0F1114';
    ctx.fillRect(0, 0, w, h);

    ctx.strokeStyle = 'rgba(255,255,255,0.055)';
    ctx.lineWidth = 1;
    for (let i = 1; i < 4; i++) {
      ctx.beginPath();
      ctx.moveTo((w * i) / 4, 0);
      ctx.lineTo((w * i) / 4, h);
      ctx.moveTo(0, (h * i) / 4);
      ctx.lineTo(w, (h * i) / 4);
      ctx.stroke();
    }

    // Standard 5 Check Benchmarks
    const stdTargets = [
      { name: 'TL', nx: 0.06, ny: 0.06 },
      { name: 'TR', nx: 0.94, ny: 0.06 },
      { name: 'Center', nx: 0.5, ny: 0.5 },
      { name: 'BL', nx: 0.06, ny: 0.94 },
      { name: 'BR', nx: 0.94, ny: 0.94 },
    ];
    for (const st of stdTargets) {
      const sx = st.nx * w;
      const sy = st.ny * h;
      const dMm = activeTrack
        ? Math.hypot((activeTrack.norm_x - st.nx) * dispW_mm, (activeTrack.norm_y - st.ny) * dispH_mm)
        : 999;
      const hit = dMm < 30;
      ctx.strokeStyle = hit ? '#3FB950' : 'rgba(255,255,255,0.22)';
      ctx.lineWidth = hit ? 2 : 1;
      ctx.beginPath();
      ctx.arc(sx, sy, hit ? 14 : 9, 0, Math.PI * 2);
      ctx.stroke();
      ctx.fillStyle = hit ? '#6AD279' : '#707A88';
      ctx.font = '600 9.5px "JetBrains Mono", monospace';
      ctx.textAlign = 'center';
      ctx.fillText(hit ? `${st.name} ${dMm.toFixed(1)}mm ✓` : st.name, sx, sy - 14);
    }

    // Selected Probe Crosshair
    const tx = verifyTarget.nx * w;
    const ty = verifyTarget.ny * h;
    ctx.strokeStyle = '#0696D7';
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(tx - 16, ty);
    ctx.lineTo(tx + 16, ty);
    ctx.moveTo(tx, ty - 16);
    ctx.lineTo(tx, ty + 16);
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(tx, ty, 11, 0, Math.PI * 2);
    ctx.stroke();

    // Live Track Crosshair + Tag
    if (activeTrack) {
      const ax = activeTrack.norm_x * w;
      const ay = activeTrack.norm_y * h;
      const col =
        errDist_mm !== null && errDist_mm <= 5
          ? '#3FB950'
          : errDist_mm !== null && errDist_mm <= 15
          ? '#58BBE8'
          : errDist_mm !== null && errDist_mm <= 30
          ? '#D29922'
          : '#E5534B';

      ctx.strokeStyle = col;
      ctx.setLineDash([4, 3]);
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.moveTo(tx, ty);
      ctx.lineTo(ax, ay);
      ctx.stroke();
      ctx.setLineDash([]);

      ctx.strokeStyle = col;
      ctx.lineWidth = 2.25;
      ctx.beginPath();
      ctx.arc(ax, ay, 9, 0, Math.PI * 2);
      ctx.stroke();
      ctx.fillStyle = '#ECEFF4';
      ctx.beginPath();
      ctx.arc(ax, ay, 3, 0, Math.PI * 2);
      ctx.fill();

      const pxX = Math.round(activeTrack.norm_x * config.display.resolution_width);
      const pxY = Math.round(activeTrack.norm_y * config.display.resolution_height);
      ctx.fillStyle = '#171A1F';
      ctx.strokeStyle = col;
      ctx.lineWidth = 1;
      const bw = 180;
      const bx = Math.max(6, Math.min(w - bw - 6, ax - bw / 2));
      const by = ay > h / 2 ? ay - 44 : ay + 16;
      ctx.fillRect(bx, by, bw, 28);
      ctx.strokeRect(bx, by, bw, 28);
      ctx.fillStyle = '#ECEFF4';
      ctx.font = '600 9.5px "JetBrains Mono", monospace';
      ctx.textAlign = 'center';
      ctx.fillText(`${pxX},${pxY}px | ${Math.round(activeTrack.mm_x)},${Math.round(activeTrack.mm_y)}mm`, bx + bw / 2, by + 17);
    }
  }, [subView, verifyTarget, activeTrack, errDist_mm, dispW_mm, dispH_mm, config.display.resolution_width, config.display.resolution_height]);

  const startSession = () => {
    onSendCommand({
      action: 'cal_start',
      mode: calMode,
      res_width: config.display.resolution_width,
      res_height: config.display.resolution_height,
      display_width_mm: dispW_mm,
      display_height_mm: dispH_mm,
      monitor_id: config.display.output_monitor_id,
      monitor_name: config.display.output_monitor_name,
    });
  };

  const getMonId = (m: MonitorInfo) => m.monitor_id ?? m.id ?? 0;
  const targetMon = monitors.find((m) => getMonId(m) === config.display.output_monitor_id) || monitors[0];

  return (
    <div className="h-full flex flex-col gap-2.5 min-h-0">
      {/* Workspace Navigation + Target Display Strip */}
      <div className="cad-panel px-3 py-2 flex flex-wrap items-center justify-between gap-2 shrink-0">
        <div className="flex items-center gap-1.5 flex-wrap">
          {[
            { id: 'projective' as const, label: '1. Projective Calibration', icon: Crosshair },
            { id: 'finetune' as const, label: '2. 20-Point Fine Tuning', icon: SlidersHorizontal },
            { id: 'verify' as const, label: '3. 1:1 Accuracy Test', icon: Target },
            { id: 'profiles' as const, label: `4. Saved Profiles (${profiles.length})`, icon: FolderOpen },
          ].map((tab) => {
            const Icon = tab.icon;
            const active = subView === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => handleSelectSubView(tab.id)}
                className={`cad-btn h-7 text-[11.5px] ${active ? 'cad-btn-primary' : ''}`}
              >
                <Icon className="w-3.5 h-3.5" />
                <span>{tab.label}</span>
              </button>
            );
          })}
        </div>

        <div className="flex items-center gap-2">
          <span className="text-[11px] font-mono text-[#A9B1BC]">
            Target: Monitor {(targetMon ? getMonId(targetMon) : config.display.output_monitor_id ?? 0) + 1} ({config.display.resolution_width}×{config.display.resolution_height})
          </span>
          <button
            type="button"
            onClick={() =>
              onSendCommand({
                action: 'launch_target_window',
                monitor_id: config.display.output_monitor_id,
                url: `${window.location.origin}/?mode=output`,
              })
            }
            className="cad-btn h-7 text-[11px]"
          >
            <Monitor className="w-3.5 h-3.5 text-[#0696D7]" />
            <span>Launch Output</span>
          </button>
          <button
            type="button"
            onClick={() => setShowRouterBar((v) => !v)}
            className="cad-btn h-7 px-2 text-[11px]"
            title="Monitor Routing Options"
          >
            {showRouterBar ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
          </button>
        </div>
      </div>

      {showRouterBar && (
        <div className="cad-panel p-3 shrink-0">
          <TargetDisplayRouter
            config={config}
            monitors={monitors}
            onUpdateDisplay={(partial) =>
              onUpdateConfig({ ...config, display: { ...config.display, ...partial } })
            }
            onSendCommand={onSendCommand}
          />
        </div>
      )}

      {profileWarnings.length > 0 && (
        <div className="cad-panel border-[#D29922]/60 bg-[#D29922]/10 px-3 py-2 flex items-start justify-between gap-3 text-[11.5px] text-[#E3B341] shrink-0">
          <div className="space-y-0.5">
            {profileWarnings.map((w, idx) => (
              <div key={idx} className="flex items-center gap-1.5">
                <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
                <span>{w}</span>
              </div>
            ))}
          </div>
          <button type="button" onClick={onClearProfileWarnings} className="cad-btn h-6 text-[10.5px]">
            Dismiss
          </button>
        </div>
      )}

      {/* === SUB-VIEW 1: PROJECTIVE CALIBRATION === */}
      {subView === 'projective' && (
        <div className="flex-1 grid grid-cols-12 gap-3 min-h-0">
          <div className="col-span-12 lg:col-span-5 xl:col-span-4 flex flex-col gap-2.5 min-h-0 overflow-y-auto pr-1">
            <SectionPanel
              title="Calibration Session Control"
              rightSlot={
                <span
                  className={`cad-badge ${
                    session?.active
                      ? 'cad-badge-blue'
                      : config.calibration.homography_matrix
                      ? 'cad-badge-green'
                      : ''
                  }`}
                >
                  {session?.active
                    ? 'CAPTURING'
                    : config.calibration.calibration_quality || 'PENDING'}
                </span>
              }
            >
              <SelectField
                specKey="calibration.mode"
                disabled={Boolean(session?.active)}
                value={calMode}
                options={[
                  { value: '4_POINT', label: '4-Point Corners (Fast Projective)' },
                  { value: '5_POINT', label: '5-Point (4 Corners + Center Validation)' },
                  { value: '9_POINT', label: '9-Point 3×3 Grid + TPS Local Warp' },
                  { value: '9_POINT_VAL', label: '9-Point + 4 Holdout Validation Targets' },
                  { value: '12_POINT', label: '12-Point 4×3 Wide Wall Grid' },
                  { value: '16_POINT', label: '16-Point 4×4 Precision Grid' },
                  { value: '25_POINT', label: '25-Point 5×5 Ultra-Dense Grid' },
                  { value: 'AUTO_GRID', label: 'Auto-Grid (Adaptive to Wall Dimensions)' },
                ]}
                onChange={(v) => setCalMode(v as CalibrationMode)}
              />

              {!session?.active ? (
                <button
                  type="button"
                  onClick={startSession}
                  className="cad-btn cad-btn-primary w-full h-8"
                >
                  <Play className="w-3.5 h-3.5" />
                  <span>Start {calMode} Calibration</span>
                </button>
              ) : (
                <div className="space-y-2">
                  <div className="grid grid-cols-2 gap-2">
                    <button
                      type="button"
                      onClick={() => onSendCommand({ action: 'cal_feed_point' })}
                      className="cad-btn cad-btn-primary"
                    >
                      <Crosshair className="w-3.5 h-3.5" />
                      <span>Capture (Space)</span>
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        onSendCommand({
                          action: 'cal_retry_point',
                          index: session.current_index,
                        })
                      }
                      className="cad-btn"
                    >
                      <RotateCcw className="w-3.5 h-3.5" />
                      <span>Retry (R / Backsp)</span>
                    </button>
                  </div>

                  <div className="grid grid-cols-2 gap-2">
                    <button
                      type="button"
                      disabled={capturedCount < 4}
                      onClick={() => onSendCommand({ action: 'cal_compute' })}
                      className="cad-btn cad-btn-success"
                    >
                      <CheckCircle2 className="w-3.5 h-3.5" />
                      <span>Solve Matrix (Enter)</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => onSendCommand({ action: 'cal_cancel' })}
                      className="cad-btn cad-btn-danger"
                    >
                      <Square className="w-3.5 h-3.5" />
                      <span>Cancel (Esc)</span>
                    </button>
                  </div>
                </div>
              )}

              <ToggleField
                specKey="calibration.auto_capture"
                checked={session?.auto_capture_enabled ?? true}
                onChange={(enabled) =>
                  onSendCommand({ action: 'cal_toggle_auto_capture', enabled })
                }
              />

              {session?.active && (
                <div className="cad-inset p-2.5 space-y-1.5">
                  <div className="flex justify-between text-[11px] font-mono">
                    <span className="text-[#A9B1BC]">PHASE: {session.phase}</span>
                    <span className="text-[#58BBE8]">
                      {session.sample_count}/{session.target_samples} samples
                    </span>
                  </div>
                  <div className="h-1.5 bg-[#23272E] rounded-sm overflow-hidden">
                    <div
                      className="h-full bg-[#0696D7] transition-all duration-100"
                      style={{ width: `${Math.min(100, (session.progress || 0) * 100)}%` }}
                    />
                  </div>
                  <div className="flex justify-between text-[10.5px] font-mono text-[#707A88]">
                    <span>
                      Spread: {session.dispersion_mm.toFixed(1)}/{session.dispersion_threshold_mm.toFixed(0)}mm ({session.dispersion_quality})
                    </span>
                    <span>Vel: {session.velocity_mps.toFixed(2)} m/s</span>
                  </div>
                  {!session.can_capture && session.rejection_reason && (
                    <div className="text-[11px] text-[#E3B341] font-mono">
                      Gate: {session.rejection_reason}
                    </div>
                  )}
                </div>
              )}
            </SectionPanel>

            {session?.metrics && (session.completed || session.has_matrix || config.calibration.homography_matrix) && (
              <SectionPanel
                title="Accuracy Diagnostics & Accept"
                rightSlot={
                  <span
                    className={`cad-badge ${
                      session.metrics.quality === 'EXCELLENT' || session.metrics.quality === 'GOOD'
                        ? 'cad-badge-green'
                        : session.metrics.quality === 'PENDING'
                        ? ''
                        : 'cad-badge-amber'
                    }`}
                  >
                    {session.metrics.quality}
                  </span>
                }
              >
                <div className="grid grid-cols-3 gap-1.5 text-[11px] font-mono">
                  <div className="cad-inset p-2">
                    <div className="text-[9.5px] text-[#707A88]">RMS ERROR</div>
                    <div className="text-[#ECEFF4] font-semibold">
                      {session.metrics.rms_physical_error_mm.toFixed(1)} mm
                    </div>
                  </div>
                  <div className="cad-inset p-2">
                    <div className="text-[9.5px] text-[#707A88]">MAX / P95</div>
                    <div className="text-[#ECEFF4] font-semibold">
                      {session.metrics.max_physical_error_mm.toFixed(1)} mm
                    </div>
                  </div>
                  <div className="cad-inset p-2">
                    <div className="text-[9.5px] text-[#707A88]">LOOCV MEAN</div>
                    <div className="text-[#58BBE8] font-semibold">
                      {session.metrics.loocv_mean_mm > 0
                        ? `${session.metrics.loocv_mean_mm.toFixed(1)} mm`
                        : '—'}
                    </div>
                  </div>
                </div>

                {session.metrics.raw_dlt_rms_mm > 0 && (
                  <div className="text-[10.5px] font-mono text-[#A9B1BC] flex justify-between px-1">
                    <span>Raw DLT: {session.metrics.raw_dlt_rms_mm.toFixed(1)}mm</span>
                    <span>
                      Tilt ({session.metrics.parallelism_status}): P {session.metrics.estimated_pitch_deg.toFixed(1)}° / R {session.metrics.estimated_roll_deg.toFixed(1)}°
                    </span>
                  </div>
                )}

                {session.metrics.warning && (
                  <div className="text-[11px] text-[#E3B341] bg-[#D29922]/10 border border-[#D29922]/40 rounded-[3px] p-2">
                    {session.metrics.warning}
                  </div>
                )}

                {session.metrics.failure_reason && !session.metrics.passed && (
                  <div className="text-[11px] text-[#F47067] bg-[#E5534B]/10 border border-[#E5534B]/40 rounded-[3px] p-2">
                    {session.metrics.failure_reason}
                  </div>
                )}

                {session.has_matrix && (
                  <div className="space-y-2 pt-1 border-t border-[#2C313A]">
                    <div>
                      <div className="text-[11px] text-[#A9B1BC] mb-1">Save Profile Name</div>
                      <input
                        type="text"
                        value={profileNameInput}
                        onChange={(e) => setProfileNameInput(e.target.value)}
                        className="cad-input"
                        placeholder="Profile name..."
                      />
                    </div>
                    <div className="grid grid-cols-2 gap-2">
                      <button
                        type="button"
                        onClick={() =>
                          onSendCommand({
                            action: 'cal_accept',
                            profile_name: profileNameInput.trim() || 'Default Setup',
                          })
                        }
                        className="cad-btn cad-btn-success h-8"
                      >
                        <Save className="w-3.5 h-3.5" />
                        <span>Accept & Apply</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          onSendCommand({
                            action: 'cal_accept',
                            profile_name: profileNameInput.trim() || 'Default Setup',
                          });
                          handleSelectSubView('finetune');
                        }}
                        className="cad-btn cad-btn-primary h-8"
                      >
                        <SlidersHorizontal className="w-3.5 h-3.5" />
                        <span>Apply & Fine-Tune →</span>
                      </button>
                    </div>
                  </div>
                )}
              </SectionPanel>
            )}
          </div>

          <div className="col-span-12 lg:col-span-7 xl:col-span-8 flex flex-col gap-2.5 min-h-0">
            <div className="flex-1 min-h-[260px] cad-panel flex items-center justify-center p-4 bg-[#141619]">
              <div
                className="border border-[#39404B] overflow-hidden rounded-[3px] w-full"
                style={{
                  aspectRatio: `${dispW_mm} / ${dispH_mm}`,
                  maxHeight: '100%',
                  maxWidth: '100%',
                }}
              >
                <canvas
                  ref={calCanvasRef}
                  onClick={handleCalCanvasClick}
                  className="w-full h-full block cursor-crosshair"
                  title={session?.active ? 'Click anywhere to manually feed calibration coordinate (fallback)' : undefined}
                />
              </div>
            </div>

            <div className="cad-panel p-2.5 max-h-40 overflow-y-auto shrink-0">
              <div className="text-[10.5px] font-semibold uppercase tracking-wider text-[#A9B1BC] mb-1.5">
                Calibration Points ({capturedCount} / {session?.points?.length ?? 0})
              </div>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-1.5 text-[10.5px] font-mono">
                {(session?.points || []).map((pt, idx) => {
                  const isAct = session?.active && idx === session.current_index;
                  return (
                    <div
                      key={pt.id}
                      onClick={() =>
                        session?.active && onSendCommand({ action: 'cal_retry_point', index: idx })
                      }
                      className={`px-2 py-1 rounded-[2px] border flex items-center justify-between gap-1 cursor-pointer ${
                        isAct
                          ? 'bg-[#1D2D38] border-[#0696D7] text-[#ECEFF4]'
                          : pt.captured
                          ? 'bg-[#1B2620] border-[#2C553A] text-[#A9B1BC]'
                          : 'bg-[#171A1E] border-[#2C313A] text-[#707A88]'
                      }`}
                    >
                      <span className="truncate">
                        {pt.id}. {pt.name}
                      </span>
                      <span className={pt.captured ? 'text-[#6AD279]' : ''}>
                        {pt.captured
                          ? pt.physical_error_mm > 0
                            ? `${pt.physical_error_mm.toFixed(1)}mm`
                            : 'OK'
                          : '—'}
                      </span>
                    </div>
                  );
                })}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* === SUB-VIEW 2: 20-POINT FINE TUNING === */}
      {subView === 'finetune' && (
        <div className="flex-1 min-h-0">
          <ManualGridFineTuning state={state} config={config} onSendCommand={onSendCommand} />
        </div>
      )}

      {/* === SUB-VIEW 3: 1:1 ACCURACY TEST === */}
      {subView === 'verify' && (
        <div className="flex-1 grid grid-cols-12 gap-3 min-h-0">
          <div className="col-span-12 lg:col-span-4 flex flex-col gap-2.5">
            <SectionPanel
              title="1:1 Touch Verification Probe"
              subtitle="Click anywhere or touch any benchmark target (TL/TR/C/BL/BR)"
              rightSlot={
                <span
                  className={`cad-badge ${
                    errGrade === 'EXCELLENT' || errGrade === 'GOOD'
                      ? 'cad-badge-green'
                      : errGrade === 'WAITING'
                      ? ''
                      : 'cad-badge-amber'
                  }`}
                >
                  {errGrade}
                </span>
              }
            >
              <div className="grid grid-cols-5 gap-1">
                {[
                  { label: 'TL', nx: 0.06, ny: 0.06 },
                  { label: 'TR', nx: 0.94, ny: 0.06 },
                  { label: 'CTR', nx: 0.5, ny: 0.5 },
                  { label: 'BL', nx: 0.06, ny: 0.94 },
                  { label: 'BR', nx: 0.94, ny: 0.94 },
                ].map((q) => (
                  <button
                    key={q.label}
                    type="button"
                    onClick={() => setVerifyTarget({ nx: q.nx, ny: q.ny })}
                    className="cad-btn text-[11px] px-1"
                  >
                    {q.label}
                  </button>
                ))}
              </div>

              <div className="grid grid-cols-2 gap-2 text-[11px] font-mono">
                <div className="cad-inset p-2">
                  <div className="text-[9.5px] text-[#707A88]">EXPECTED TARGET</div>
                  <div className="text-[#ECEFF4]">
                    {(verifyTarget.nx * dispW_mm).toFixed(0)} × {(verifyTarget.ny * dispH_mm).toFixed(0)} mm
                  </div>
                </div>
                <div className="cad-inset p-2">
                  <div className="text-[9.5px] text-[#707A88]">MEASURED TOUCH</div>
                  <div className="text-[#58BBE8]">
                    {activeTrack
                      ? `${activeTrack.mm_x.toFixed(0)} × ${activeTrack.mm_y.toFixed(0)} mm`
                      : 'Touch wall...'}
                  </div>
                </div>
                <div className="cad-inset p-2">
                  <div className="text-[9.5px] text-[#707A88]">ERROR ΔX / ΔY</div>
                  <div className="text-[#ECEFF4]">
                    {activeTrack
                      ? `${errX_mm >= 0 ? '+' : ''}${errX_mm.toFixed(1)} / ${errY_mm >= 0 ? '+' : ''}${errY_mm.toFixed(1)} mm`
                      : '—'}
                  </div>
                </div>
                <div className="cad-inset p-2">
                  <div className="text-[9.5px] text-[#707A88]">RADIAL ERROR</div>
                  <div className="font-semibold text-[#6AD279]">
                    {errDist_mm !== null ? `${errDist_mm.toFixed(1)} mm` : '—'}
                  </div>
                </div>
              </div>

              <div className="cad-inset p-2.5 text-[11px] text-[#A9B1BC] space-y-1">
                <div className="font-semibold text-[#ECEFF4]">Grading Thresholds</div>
                <div className="font-mono text-[10.5px]">
                  ≤ 5mm EXCELLENT · ≤ 15mm GOOD · ≤ 30mm FAIR · &gt; 30mm DRIFT
                </div>
                <div className="text-[10.5px] text-[#707A88]">
                  Tip: Open 20-Point Fine Tuning to correct structural LED seam warp anywhere perimeter error exceeds 10 mm.
                </div>
              </div>
            </SectionPanel>
          </div>

          <div className="col-span-12 lg:col-span-8 cad-panel flex items-center justify-center p-4 bg-[#141619]">
            <div
              className="border border-[#39404B] overflow-hidden rounded-[3px] w-full"
              style={{
                aspectRatio: `${dispW_mm} / ${dispH_mm}`,
                maxHeight: '100%',
                maxWidth: '100%',
              }}
            >
              <canvas
                ref={verifyCanvasRef}
                onClick={(e) => {
                  const r = e.currentTarget.getBoundingClientRect();
                  setVerifyTarget({
                    nx: Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)),
                    ny: Math.max(0, Math.min(1, (e.clientY - r.top) / r.height)),
                  });
                }}
                className="w-full h-full block cursor-crosshair"
              />
            </div>
          </div>
        </div>
      )}

      {/* === SUB-VIEW 4: SAVED PROFILES === */}
      {subView === 'profiles' && (
        <div className="flex-1 grid grid-cols-12 gap-3 min-h-0">
          <div className="col-span-12 lg:col-span-4">
            <SectionPanel title="Save Current Calibration Profile">
              <ParamTooltip
                title="Profile Name"
                description="Saves homography matrix, setup fingerprint, local warp points, monitor metadata, and static background baseline."
              >
                <div>
                  <div className="text-[11px] text-[#A9B1BC] mb-1">Profile Identifier</div>
                  <input
                    type="text"
                    value={profileNameInput}
                    onChange={(e) => setProfileNameInput(e.target.value)}
                    className="cad-input"
                  />
                </div>
              </ParamTooltip>
              <button
                type="button"
                onClick={() =>
                  onSendCommand({
                    action: 'profile_save',
                    name: profileNameInput.trim() || 'Default Setup',
                  })
                }
                className="cad-btn cad-btn-primary w-full"
              >
                <Save className="w-3.5 h-3.5" />
                <span>Save Active Calibration Snapshot</span>
              </button>
              <div className="text-[11px] text-[#707A88]">
                Active profile status:{' '}
                <strong className="text-[#ECEFF4]">
                  {config.calibration.profile_status || 'VALID'}
                </strong>
              </div>
            </SectionPanel>
          </div>

          <div className="col-span-12 lg:col-span-8 cad-panel flex flex-col min-h-0">
            <div className="px-3.5 py-2 border-b border-[#2C313A] bg-[#20242B] text-[11.5px] font-semibold uppercase tracking-[0.06em]">
              Stored Calibration Profiles ({profiles.length})
            </div>
            <div className="flex-1 overflow-y-auto p-3 space-y-2">
              {profiles.length === 0 ? (
                <div className="text-center py-8 text-[#707A88]">
                  No profiles stored yet. Run Projective Calibration or click Save Snapshot.
                </div>
              ) : (
                profiles.map((prof) => {
                  const isCurrent = prof.name === config.calibration.calibration_profile_name;
                  return (
                    <div
                      key={prof.filename || prof.name}
                      className={`cad-inset p-3 flex flex-wrap items-center justify-between gap-3 ${
                        isCurrent ? 'border-[#0696D7]' : ''
                      }`}
                    >
                      <div className="space-y-0.5 min-w-0">
                        <div className="flex items-center gap-2">
                          <span className="text-[12.5px] font-semibold text-[#ECEFF4] truncate">
                            {prof.name}
                          </span>
                          {isCurrent && <span className="cad-badge cad-badge-blue">ACTIVE</span>}
                          <span className="cad-badge cad-badge-green">{prof.quality}</span>
                          {prof.has_local_warp && <span className="cad-badge">TPS WARP</span>}
                          {prof.has_background && <span className="cad-badge">BG BASELINE</span>}
                        </div>
                        <div className="text-[11px] font-mono text-[#707A88]">
                          {[
                            prof.mode,
                            prof.display_res,
                            prof.monitor_name,
                            prof.timestamp ? new Date(prof.timestamp).toLocaleString() : '',
                          ]
                            .filter(Boolean)
                            .join(' · ')}
                        </div>
                      </div>
                      <div className="flex items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() =>
                            onSendCommand({ action: 'profile_load', name: prof.name })
                          }
                          className="cad-btn cad-btn-primary h-7 text-[11px]"
                        >
                          <FolderOpen className="w-3.5 h-3.5" />
                          <span>Load</span>
                        </button>
                        <button
                          type="button"
                          onClick={() =>
                            onSendCommand({ action: 'profile_delete', name: prof.name })
                          }
                          className="cad-btn cad-btn-danger h-7 w-7 p-0"
                          title="Delete Profile"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    </div>
                  );
                })
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

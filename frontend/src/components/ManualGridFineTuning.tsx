import React, { useEffect, useState, useRef, useCallback } from 'react';
import {
  Crosshair,
  Save,
  RotateCcw,
  ArrowUp,
  ArrowDown,
  ArrowLeft,
  ArrowRight,
  Zap,
  Eye,
  EyeOff,
  CheckCircle2,
  AlertTriangle,
  ExternalLink,
  Power,
  ChevronLeft,
  ChevronRight,
} from 'lucide-react';
import { AppConfig, LidarState, ManualGridPointData } from '../types';
import { NumericField, ToggleField, SectionPanel } from './ui/Controls';
import { ParamTooltip } from './ui/Tooltip';

interface Props {
  state: LidarState | null;
  config: AppConfig;
  onSendCommand: (cmd: Record<string, any>) => void;
}

function playSuccessChime() {
  try {
    const AudioCtx = window.AudioContext || (window as any).webkitAudioContext;
    if (!AudioCtx) return;
    const ctx = new AudioCtx();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = 'sine';
    osc.frequency.setValueAtTime(680, ctx.currentTime);
    osc.frequency.exponentialRampToValueAtTime(1020, ctx.currentTime + 0.08);
    gain.gain.setValueAtTime(0.08, ctx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.14);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start();
    osc.stop(ctx.currentTime + 0.14);
  } catch {
    // Ignore autoplay errors
  }
}

export const ManualGridFineTuning: React.FC<Props> = ({ state, config, onSendCommand }) => {
  const mg = state?.manual_grid;
  const points = mg?.points || [];
  const activePoint: ManualGridPointData | null =
    mg?.active_point || points.find((p) => p.id === mg?.active_point_id) || points[0] || null;

  const [useCoarseStep, setUseCoarseStep] = useState(false);
  const prevAutoRecIdRef = useRef<number | null>(mg?.last_auto_recorded_id ?? null);
  const prevCapturedAtRef = useRef<number>(0);
  const prevActiveIdRef = useRef<number>(mg?.active_point_id ?? 1);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const liveStateRef = useRef<{
    state: LidarState | null;
    activePoint: ManualGridPointData | null;
    mg: LidarState['manual_grid'];
    points: ManualGridPointData[];
  }>({ state, activePoint, mg, points });
  liveStateRef.current = { state, activePoint, mg, points };

  useEffect(() => {
    onSendCommand({ action: 'manual_grid_get_state' });
    // Ensure fine-tuning output overlay turns off automatically if user exits this view
    return () => {
      onSendCommand({ action: 'manual_grid_toggle_live_test', enabled: false });
    };
  }, [onSendCommand]);

  // Chime whenever backend confirms auto-record or manual smart-record capture / advance
  useEffect(() => {
    const curId = mg?.last_auto_recorded_id ?? null;
    const capTs = Math.max(0, ...points.map((p) => Number((p as any).captured_at || 0)));
    const curActiveId = mg?.active_point_id ?? 1;
    if (
      (curId !== null && curId !== prevAutoRecIdRef.current) ||
      (prevCapturedAtRef.current > 0 && capTs > prevCapturedAtRef.current)
    ) {
      playSuccessChime();
    }
    prevAutoRecIdRef.current = curId;
    prevCapturedAtRef.current = capTs;
    prevActiveIdRef.current = curActiveId;
  }, [mg?.last_auto_recorded_id, mg?.active_point_id, points]);

  const stepMm = useCoarseStep ? mg?.step_coarse_mm ?? 10.0 : mg?.step_fine_mm ?? 1.0;

  const nudge = useCallback(
    (dxMm: number, dyMm: number) => {
      const actPt = liveStateRef.current.activePoint;
      if (!actPt) return;
      onSendCommand({
        action: 'manual_grid_adjust_offset',
        point_id: actPt.id,
        delta_x_mm: dxMm,
        delta_y_mm: dyMm,
      });
    },
    [onSendCommand]
  );

  const handleSmartRecord = useCallback(
    (pointId?: number, advance?: boolean) => {
      const curMg = liveStateRef.current.mg;
      const actPt = liveStateRef.current.activePoint;
      const targetId = pointId ?? actPt?.id;
      if (!targetId) return;
      const shouldAdvance = advance !== undefined ? advance : Boolean(curMg?.auto_advance ?? true);
      onSendCommand({
        action: 'manual_grid_smart_record',
        point_id: targetId,
        advance: shouldAdvance,
      });
    },
    [onSendCommand]
  );

  const stepSelectPoint = useCallback(
    (delta: number) => {
      const { mg: curMg, activePoint: actPt, points: curPts } = liveStateRef.current;
      const total = curMg?.total_points || curPts.length || 20;
      const cur = actPt?.id || 1;
      const next = ((cur - 1 + delta + total) % total) + 1;
      onSendCommand({ action: 'manual_grid_select_point', point_id: next });
    },
    [onSendCommand]
  );

  // Full ergonomic keyboard control (registered once cleanly in capture phase; blurs focused buttons so Space never double-clicks UI toggles)
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const targetEl = e.target as HTMLElement | null;
      const tag = targetEl?.tagName;
      if (tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA') return;

      const { activePoint: actPt, mg: curMg } = liveStateRef.current;
      if (!actPt) return;

      if (e.code === 'Space' || e.key === 'Enter' || e.key === 'Tab') {
        const focused = document.activeElement as HTMLElement | null;
        if (focused && focused.tagName === 'BUTTON') focused.blur();
      }

      const s = e.shiftKey ? curMg?.step_coarse_mm ?? 10.0 : curMg?.step_fine_mm ?? 1.0;
      if (e.key === 'ArrowLeft') {
        e.preventDefault();
        nudge(-s, 0);
      } else if (e.key === 'ArrowRight') {
        e.preventDefault();
        nudge(s, 0);
      } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        nudge(0, s);
      } else if (e.key === 'ArrowDown') {
        e.preventDefault();
        nudge(0, -s);
      } else if (e.code === 'Space') {
        e.preventDefault();
        e.stopPropagation();
        handleSmartRecord(actPt.id, Boolean(curMg?.auto_advance ?? true));
      } else if (e.key === 'Enter') {
        e.preventDefault();
        e.stopPropagation();
        handleSmartRecord(actPt.id, true);
      } else if (e.key === 'Tab') {
        e.preventDefault();
        stepSelectPoint(e.shiftKey ? -1 : 1);
      } else if (e.key.toLowerCase() === 'r') {
        e.preventDefault();
        onSendCommand({ action: 'manual_grid_reset_point', point_id: actPt.id });
      } else if (e.key.toLowerCase() === 'e') {
        e.preventDefault();
        onSendCommand({ action: 'manual_grid_toggle_enable', enabled: !curMg?.enabled });
      } else if (e.key.toLowerCase() === 'b') {
        e.preventDefault();
        onSendCommand({ action: 'manual_grid_toggle_bypass' });
      } else if (e.key.toLowerCase() === 'l') {
        e.preventDefault();
        onSendCommand({ action: 'manual_grid_toggle_live_test', enabled: !curMg?.live_test });
      }
    };
    window.addEventListener('keydown', onKeyDown, true);
    return () => window.removeEventListener('keydown', onKeyDown, true);
  }, [nudge, handleSmartRecord, stepSelectPoint, onSendCommand]);

  const dispW_mm = mg?.display?.width_mm || config.display.physical_width * (config.display.unit === 'm' ? 1000 : config.display.unit === 'cm' ? 10 : 1) || 2000;
  const dispH_mm = mg?.display?.height_mm || config.display.physical_height * (config.display.unit === 'm' ? 1000 : config.display.unit === 'cm' ? 10 : 1) || 1125;
  const dispRef = useRef<{ w: number; h: number }>({ w: dispW_mm, h: dispH_mm });
  dispRef.current = { w: dispW_mm, h: dispH_mm };

  // Smart animated CAD fine-tuning canvas (stable 60fps ref-driven loop: shows Raw Touch vs Corrected Output + Offset Vectors)
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    let animId = 0;
    const render = () => {
      const { state: curState, activePoint: actPt, mg: curMg, points: curPts } = liveStateRef.current;
      const { w: curDispW, h: curDispH } = dispRef.current;

      const dpr = window.devicePixelRatio || 1;
      const rect = canvas.getBoundingClientRect();
      const w = Math.max(240, rect.width);
      const h = Math.max(120, rect.height);
      if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
        canvas.width = Math.round(w * dpr);
        canvas.height = Math.round(h * dpr);
      }

      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.fillStyle = '#0F1114';
      ctx.fillRect(0, 0, w, h);

      // Clean 5x4 structural grid guides
      ctx.strokeStyle = 'rgba(255,255,255,0.045)';
      ctx.lineWidth = 1;
      for (let c = 1; c < 5; c++) {
        const x = (w * c) / 5;
        ctx.beginPath();
        ctx.moveTo(x, 0);
        ctx.lineTo(x, h);
        ctx.stroke();
      }
      for (let r = 1; r < 4; r++) {
        const y = (h * r) / 4;
        ctx.beginPath();
        ctx.moveTo(0, y);
        ctx.lineTo(w, y);
        ctx.stroke();
      }

      const now = Date.now() / 1000;
      const stab = curMg?.stability;

      // Render all 20 calibration targets
      for (const pt of curPts) {
        const tx = pt.target_norm_x * w;
        const ty = pt.target_norm_y * h;
        const isCurrent = pt.id === actPt?.id;
        const hasOffset = Math.abs(pt.dx_mm) > 0.05 || Math.abs(pt.dy_mm) > 0.05;
        const isAligned = pt.captured && (pt.residual_error_mm ?? 0) <= 1.0;

        // Subtle pulse ring on current active target
        if (isCurrent) {
          const pulseR = 19 + Math.sin(now * 5) * 3;
          ctx.strokeStyle = 'rgba(6, 150, 215, 0.45)';
          ctx.lineWidth = 1.5;
          ctx.beginPath();
          ctx.arc(tx, ty, pulseR, 0, Math.PI * 2);
          ctx.stroke();
        }

        // Fixed Target Ring & Crosshair
        ctx.strokeStyle = isCurrent
          ? '#0696D7'
          : isAligned
          ? '#3FB950'
          : hasOffset
          ? '#58BBE8'
          : 'rgba(255,255,255,0.22)';
        ctx.lineWidth = isCurrent ? 2.25 : isAligned ? 1.75 : 1;

        const arm = isCurrent ? 14 : 9;
        ctx.beginPath();
        ctx.moveTo(tx - arm, ty);
        ctx.lineTo(tx + arm, ty);
        ctx.moveTo(tx, ty - arm);
        ctx.lineTo(tx, ty + arm);
        ctx.stroke();

        ctx.fillStyle = isCurrent ? 'rgba(6, 150, 215, 0.14)' : 'rgba(20, 22, 25, 0.85)';
        ctx.beginPath();
        ctx.arc(tx, ty, isCurrent ? 14 : 10, 0, Math.PI * 2);
        ctx.fill();
        ctx.stroke();

        // Stability Countdown Ring on active target
        if (isCurrent && (stab?.progress || 0) > 0) {
          ctx.beginPath();
          ctx.arc(tx, ty, 24, -Math.PI / 2, -Math.PI / 2 + (stab?.progress || 0) * Math.PI * 2);
          ctx.strokeStyle = '#3FB950';
          ctx.lineWidth = 3;
          ctx.stroke();
        }

        // Point Number Label above ring
        ctx.font = isCurrent ? '700 10.5px "JetBrains Mono", monospace' : '600 9.5px "JetBrains Mono", monospace';
        ctx.fillStyle = isCurrent ? '#ECEFF4' : isAligned ? '#6AD279' : '#8F99A8';
        ctx.textAlign = 'center';
        ctx.textBaseline = 'bottom';
        ctx.fillText(isAligned ? `${pt.id} ✓` : String(pt.id), tx, ty - (isCurrent ? 18 : 13));

        // Applied Offset Tag below ring
        if (hasOffset) {
          ctx.font = '500 9px "JetBrains Mono", monospace';
          ctx.fillStyle = isAligned ? '#6AD279' : '#58BBE8';
          ctx.textBaseline = 'top';
          ctx.fillText(
            `${pt.dx_mm >= 0 ? '+' : ''}${pt.dx_mm.toFixed(0)},${pt.dy_mm >= 0 ? '+' : ''}${pt.dy_mm.toFixed(0)}`,
            tx,
            ty + (isCurrent ? 18 : 13)
          );
        }

        // Node compensation preview: show Raw Sample (Amber) -> Corrected Aim (Green) whenever captured OR offset exists
        if (pt.captured || hasOffset) {
          const baseNx = pt.captured ? pt.sample_norm_x : pt.target_norm_x;
          const baseNy = pt.captured ? pt.sample_norm_y : pt.target_norm_y;
          const sx = baseNx * w;
          const sy = baseNy * h;
          const cx = sx + (pt.dx_mm / Math.max(1, curDispW)) * w;
          const cy = sy - (pt.dy_mm / Math.max(1, curDispH)) * h;

          if (pt.captured && Math.hypot(sx - tx, sy - ty) > 1.5) {
            ctx.beginPath();
            ctx.arc(sx, sy, isCurrent ? 4.5 : 3, 0, Math.PI * 2);
            ctx.fillStyle = '#D29922';
            ctx.fill();
            ctx.strokeStyle = '#ECEFF4';
            ctx.lineWidth = 1;
            ctx.stroke();

            if (isCurrent) {
              ctx.font = '600 9px "JetBrains Mono", monospace';
              ctx.fillStyle = '#E3B341';
              ctx.textAlign = 'center';
              ctx.textBaseline = 'top';
              ctx.fillText('Raw Sample', sx, sy + 7);
            }
          }

          if (Math.hypot(cx - sx, cy - sy) > 1.0 || isCurrent) {
            ctx.setLineDash([3, 3]);
            ctx.strokeStyle = isCurrent ? 'rgba(63, 185, 80, 0.8)' : 'rgba(63, 185, 80, 0.45)';
            ctx.lineWidth = isCurrent ? 1.5 : 1;
            ctx.beginPath();
            ctx.moveTo(sx, sy);
            ctx.lineTo(cx, cy);
            ctx.stroke();
            ctx.setLineDash([]);
          }

          if (isCurrent || hasOffset) {
            ctx.strokeStyle = '#3FB950';
            ctx.lineWidth = isCurrent ? 2 : 1.3;
            ctx.beginPath();
            ctx.arc(cx, cy, isCurrent ? 10 : 6, 0, Math.PI * 2);
            ctx.stroke();
            const cArm = isCurrent ? 14 : 8;
            ctx.beginPath();
            ctx.moveTo(cx - cArm, cy);
            ctx.lineTo(cx + cArm, cy);
            ctx.moveTo(cx, cy - cArm);
            ctx.lineTo(cx, cy + cArm);
            ctx.stroke();

            if (isCurrent) {
              ctx.font = '700 9.5px "JetBrains Mono", monospace';
              ctx.fillStyle = '#6AD279';
              ctx.textAlign = 'center';
              ctx.textBaseline = 'bottom';
              ctx.fillText(isAligned ? 'Corrected (0mm)' : 'Corrected', cx, cy - 13);
            }
          }
        }

        // Pre-capture live aim vector: while finger is touching near active target BEFORE locking, preview Raw -> Corrected/Target vector!
        if (
          isCurrent &&
          !pt.captured &&
          typeof stab?.live_touch_norm_x === 'number' &&
          typeof stab?.live_touch_norm_y === 'number'
        ) {
          const rx = stab.live_touch_norm_x * w;
          const ry = stab.live_touch_norm_y * h;
          ctx.beginPath();
          ctx.arc(rx, ry, 5, 0, Math.PI * 2);
          ctx.fillStyle = '#D29922';
          ctx.fill();

          ctx.setLineDash([4, 3]);
          ctx.strokeStyle = '#3FB950';
          ctx.lineWidth = 1.5;
          ctx.beginPath();
          ctx.moveTo(rx, ry);
          ctx.lineTo(tx, ty);
          ctx.stroke();
          ctx.setLineDash([]);
        }
      }

      // Live Finger / Touch Track Reticles (state.touches merged with non-LOST tracks so touch always shows even in NEW state)
      const touches = curState?.touches || [];
      const seenIds = new Set<number>();
      const liveCursors: Array<{
        id: number;
        norm_x: number;
        norm_y: number;
        pre_x?: number;
        pre_y?: number;
        mm_x: number;
        mm_y: number;
      }> = [];

      for (const t of touches) {
        seenIds.add(t.id);
        liveCursors.push({
          id: t.id,
          norm_x: t.norm_x,
          norm_y: t.norm_y,
          pre_x: t.pre_manual_norm_x,
          pre_y: t.pre_manual_norm_y,
          mm_x: t.mm_x,
          mm_y: t.mm_y,
        });
      }
      for (const tr of curState?.tracks || []) {
        if (tr.state === 'LOST' || seenIds.has(tr.id)) continue;
        liveCursors.push({
          id: tr.id,
          norm_x: tr.norm_x,
          norm_y: tr.norm_y,
          pre_x: tr.pre_manual_norm_x,
          pre_y: tr.pre_manual_norm_y,
          mm_x: tr.mm_x,
          mm_y: tr.mm_y,
        });
      }

      for (const c of liveCursors) {
        const lx = c.norm_x * w;
        const ly = c.norm_y * h;
        const hasPre =
          typeof c.pre_x === 'number' &&
          typeof c.pre_y === 'number' &&
          Math.hypot((c.pre_x - c.norm_x) * w, (c.pre_y - c.norm_y) * h) > 1.5;

        if (hasPre && typeof c.pre_x === 'number' && typeof c.pre_y === 'number') {
          const rx = c.pre_x * w;
          const ry = c.pre_y * h;
          ctx.setLineDash([4, 3]);
          ctx.strokeStyle = '#D29922';
          ctx.lineWidth = 1.5;
          ctx.beginPath();
          ctx.moveTo(rx, ry);
          ctx.lineTo(lx, ly);
          ctx.stroke();
          ctx.setLineDash([]);

          ctx.strokeStyle = '#D29922';
          ctx.lineWidth = 1.5;
          ctx.beginPath();
          ctx.arc(rx, ry, 7, 0, Math.PI * 2);
          ctx.stroke();

          ctx.fillStyle = '#E3B341';
          ctx.font = '600 9px "JetBrains Mono", monospace';
          ctx.textAlign = 'center';
          ctx.textBaseline = 'top';
          ctx.fillText('Raw', rx, ry + 9);
        }

        // Corrected Live Touch Reticle
        ctx.strokeStyle = hasPre ? '#3FB950' : '#E3B341';
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.arc(lx, ly, 12, 0, Math.PI * 2);
        ctx.stroke();
        ctx.beginPath();
        ctx.moveTo(lx - 8, ly);
        ctx.lineTo(lx + 8, ly);
        ctx.moveTo(lx, ly - 8);
        ctx.lineTo(lx, ly + 8);
        ctx.stroke();

        ctx.fillStyle = hasPre ? '#6AD279' : '#ECEFF4';
        ctx.font = '600 9.5px "JetBrains Mono", monospace';
        ctx.textAlign = 'left';
        ctx.textBaseline = 'middle';
        ctx.fillText(
          `${hasPre ? 'CORRECTED' : 'TOUCH'} ${Math.round(c.mm_x)},${Math.round(c.mm_y)}mm`,
          lx + 15,
          ly
        );
      }

      animId = requestAnimationFrame(render);
    };

    animId = requestAnimationFrame(render);
    return () => cancelAnimationFrame(animId);
  }, []);

  const handleCanvasClick = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current;
    if (!canvas || points.length === 0) return;
    const rect = canvas.getBoundingClientRect();
    const nx = (e.clientX - rect.left) / Math.max(1, rect.width);
    const ny = (e.clientY - rect.top) / Math.max(1, rect.height);
    let nearest = points[0];
    let bestDist = Infinity;
    for (const pt of points) {
      const d = Math.hypot(pt.target_norm_x - nx, pt.target_norm_y - ny);
      if (d < bestDist) {
        bestDist = d;
        nearest = pt;
      }
    }
    onSendCommand({ action: 'manual_grid_select_point', point_id: nearest.id });
  };

  if (!mg) {
    return (
      <div className="cad-panel p-6 text-center text-[#A9B1BC]">
        Loading 20-Point Precision Grid state...
      </div>
    );
  }

  const stab = mg.stability;
  const hasLiveTouch =
    (typeof stab?.live_touch_norm_x === 'number' && typeof stab?.live_touch_norm_y === 'number') ||
    (state?.tracks?.some((t) => t.state !== 'LOST') ?? false);
  const canRecordNow = Boolean(
    stab?.is_stable || (stab?.sample_count ?? 0) > 0 || hasLiveTouch || activePoint?.captured
  );
  const capturedTotal = points.filter((p) => p.captured).length;

  return (
    <div className="grid grid-cols-12 gap-3 h-full min-h-0">
      {/* Left Interactive 20-Point Canvas & Toolbar */}
      <div className="col-span-12 lg:col-span-7 xl:col-span-8 flex flex-col gap-2.5 min-h-0">
        {/* Status & Top Command Bar */}
        <div className="cad-panel px-3 py-2 flex flex-wrap items-center justify-between gap-2 shrink-0">
          <div className="flex items-center gap-2 flex-wrap">
            <span className="text-[12px] font-semibold text-[#ECEFF4]">
              20-Point Fine Tuning ({capturedTotal}/20 Captured)
            </span>
            <span className={`cad-badge ${mg.is_active_for_pipeline ? 'cad-badge-green' : 'cad-badge-amber'}`}>
              {mg.is_active_for_pipeline ? 'PIPELINE ACTIVE' : mg.is_bypassed ? 'BYPASSED' : 'DISABLED'}
            </span>
            {mg.has_unsaved_changes ? (
              <span className="cad-badge cad-badge-amber">UNSAVED</span>
            ) : (
              <span className="cad-badge">SAVED</span>
            )}
          </div>

          <div className="flex items-center gap-1.5 flex-wrap">
            <ParamTooltip
              title="Enable Grid in Output Pipeline (Key: E)"
              description="Activates saved 20-point warp offsets on live Pointer & UDP outputs."
            >
              <button
                type="button"
                onClick={() => onSendCommand({ action: 'manual_grid_toggle_enable', enabled: !mg.enabled })}
                className={`cad-btn h-7 text-[11px] ${mg.enabled ? 'cad-btn-success' : ''}`}
              >
                <Power className="w-3.5 h-3.5" />
                <span>{mg.enabled ? 'Enabled' : 'Disabled'}</span>
              </button>
            </ParamTooltip>

            <ParamTooltip
              title="Bypass A/B Comparison (Key: B)"
              description="Temporarily bypasses local warp offsets so you can verify base vs fine-tuned alignment."
            >
              <button
                type="button"
                onClick={() => onSendCommand({ action: 'manual_grid_toggle_bypass' })}
                className={`cad-btn h-7 text-[11px] ${mg.is_bypassed ? 'cad-btn-warning' : ''}`}
              >
                {mg.is_bypassed ? <EyeOff className="w-3.5 h-3.5" /> : <Eye className="w-3.5 h-3.5" />}
                <span>{mg.is_bypassed ? 'Bypassing' : 'Bypass Compare'}</span>
              </button>
            </ParamTooltip>

            <ParamTooltip
              title="Project 20-Point Targets on Output Display (Key: L)"
              description="Projects all 20 target crosshairs live on your Target Output Window while tuning. Automatically hides when leaving Fine Tuning."
            >
              <button
                type="button"
                onClick={() =>
                  onSendCommand({ action: 'manual_grid_toggle_live_test', enabled: !mg.live_test })
                }
                className={`cad-btn h-7 text-[11px] ${mg.live_test ? 'cad-btn-primary' : ''}`}
              >
                <Crosshair className="w-3.5 h-3.5" />
                <span>{mg.live_test ? 'Stage Grid: ON' : 'Show on Stage (L)'}</span>
              </button>
            </ParamTooltip>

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
              title="Launch Target Output Window"
            >
              <ExternalLink className="w-3.5 h-3.5 text-[#0696D7]" />
            </button>

            <button
              type="button"
              disabled={!mg.has_unsaved_changes}
              onClick={() => onSendCommand({ action: 'manual_grid_cancel' })}
              className="cad-btn h-7 text-[11px]"
            >
              Cancel
            </button>

            <button
              type="button"
              onClick={() => onSendCommand({ action: 'manual_grid_save' })}
              className={`cad-btn h-7 text-[11px] ${mg.has_unsaved_changes ? 'cad-btn-primary' : ''}`}
            >
              <Save className="w-3.5 h-3.5" />
              <span>Save Grid</span>
            </button>
          </div>
        </div>

        {!mg.is_valid && (
          <div className="cad-panel border-[#D29922]/50 bg-[#D29922]/10 px-3 py-2 flex items-center gap-2 text-[11.5px] text-[#E3B341] shrink-0">
            <AlertTriangle className="w-4 h-4 shrink-0" />
            <span>{mg.invalidation_reason || 'Base homography changed — verify or capture fine-tuning nodes.'}</span>
          </div>
        )}

        {/* Aspect-Locked Interactive Stage Surface */}
        <div className="flex-1 min-h-[260px] cad-panel flex flex-col items-center justify-center p-3 bg-[#141619]">
          <div
            className="border border-[#39404B] overflow-hidden rounded-[3px] w-full"
            style={{
              aspectRatio: `${dispW_mm} / ${dispH_mm}`,
              maxHeight: '100%',
              maxWidth: '100%',
            }}
          >
            <canvas
              ref={canvasRef}
              onClick={handleCanvasClick}
              className="w-full h-full block cursor-crosshair"
            />
          </div>
        </div>

        {/* Bottom Legend & Keyboard Bar */}
        <div className="cad-panel px-3 py-1.5 flex flex-wrap items-center justify-between gap-2 text-[10.5px] font-mono text-[#A9B1BC] shrink-0">
          <div className="flex items-center gap-3">
            <span className="flex items-center gap-1">
              <span className="w-2 h-2 rounded-full bg-[#D29922] inline-block" /> Raw Touch
            </span>
            <span className="flex items-center gap-1">
              <span className="w-2 h-2 rounded-full bg-[#3FB950] inline-block" /> Corrected Aim
            </span>
            <span className="flex items-center gap-1">
              <span className="w-2 h-2 rounded-full bg-[#0696D7] inline-block" /> Active Target
            </span>
          </div>
          <span>Space/Enter = Capture & Next · Tab = Step Target · Arrows/Shift+Arrows = Nudge · R = Zero · L = Stage Overlay</span>
        </div>
      </div>

      {/* Right Control Deck: 5x4 Target Matrix + Selected Point Inspector */}
      <div className="col-span-12 lg:col-span-5 xl:col-span-4 flex flex-col gap-2.5 min-h-0 overflow-y-auto pr-1">
        {/* 5x4 Quick Matrix Selector */}
        <SectionPanel
          title="Target Grid Matrix (1–20)"
          rightSlot={
            <div className="flex items-center gap-1">
              <button
                type="button"
                onClick={() => stepSelectPoint(-1)}
                className="cad-btn h-6 w-6 p-0"
                title="Previous Point (Shift+Tab)"
              >
                <ChevronLeft className="w-3.5 h-3.5" />
              </button>
              <button
                type="button"
                onClick={() => stepSelectPoint(1)}
                className="cad-btn h-6 w-6 p-0"
                title="Next Point (Tab)"
              >
                <ChevronRight className="w-3.5 h-3.5" />
              </button>
            </div>
          }
        >
          <div className="grid grid-cols-5 gap-1">
            {points.map((pt) => {
              const isAct = pt.id === activePoint?.id;
              const isAligned = pt.captured && (pt.residual_error_mm ?? 0) <= 1.0;
              return (
                <button
                  key={pt.id}
                  type="button"
                  onClick={() =>
                    onSendCommand({ action: 'manual_grid_select_point', point_id: pt.id })
                  }
                  className={`h-8 rounded-[2px] border text-[11px] font-mono flex flex-col items-center justify-center leading-none cursor-pointer transition-colors ${
                    isAct
                      ? 'bg-[#0696D7] border-[#18A8E8] text-white font-bold'
                      : isAligned
                      ? 'bg-[#17281E] border-[#3FB950]/55 text-[#6AD279]'
                      : pt.captured
                      ? 'bg-[#1B2832] border-[#265D7A] text-[#58BBE8]'
                      : 'bg-[#171A1E] border-[#2C313A] text-[#8F99A8] hover:border-[#464F5E]'
                  }`}
                >
                  <span>{pt.id}</span>
                  {pt.captured && (
                    <span className="text-[8.5px] opacity-85">{pt.residual_error_mm.toFixed(0)}mm</span>
                  )}
                </button>
              );
            })}
          </div>
        </SectionPanel>

        {/* Active Target Acquisition & Offset Nudge */}
        {activePoint && (
          <SectionPanel
            title={`Node #${activePoint.id}: ${activePoint.name}`}
            subtitle={`Nominal (${activePoint.target_mm_x.toFixed(0)}, ${activePoint.target_mm_y.toFixed(0)} mm) · H: ${activePoint.dx_mm >= 0 ? '+' : ''}${activePoint.dx_mm}mm  V: ${activePoint.dy_mm >= 0 ? '+' : ''}${activePoint.dy_mm}mm`}
            rightSlot={
              <span className={`cad-badge ${activePoint.captured ? 'cad-badge-green' : ''}`}>
                {activePoint.captured ? `ERR ${activePoint.residual_error_mm}mm` : 'PENDING'}
              </span>
            }
          >
            {/* Stability + Live Detected Delta */}
            <div className="cad-inset p-2 space-y-1.5">
              <div className="flex justify-between text-[11px] font-mono">
                <span className="text-[#A9B1BC]">HOLD STABILITY: {stab.phase}</span>
                <span className="text-[#58BBE8]">
                  {stab.sample_count} samples ({stab.dispersion_mm.toFixed(1)} mm)
                </span>
              </div>
              <div className="h-1.5 bg-[#23272E] rounded-sm overflow-hidden">
                <div
                  className="h-full bg-[#3FB950] transition-all duration-100"
                  style={{ width: `${Math.min(100, (stab.progress || 0) * 100)}%` }}
                />
              </div>
              {(stab.sample_count ?? 0) > 0 || typeof stab.live_touch_norm_x === 'number' ? (
                <div className="flex justify-between text-[10.5px] font-mono text-[#A9B1BC] pt-1 border-t border-[#23272E]">
                  <span>Detected Error Vector:</span>
                  <span className="text-[#E3B341]">
                    ΔX {(stab.live_offset_dx_mm ?? 0) >= 0 ? '+' : ''}{(stab.live_offset_dx_mm ?? 0).toFixed(1)}mm, ΔY {(stab.live_offset_dy_mm ?? 0) >= 0 ? '+' : ''}{(stab.live_offset_dy_mm ?? 0).toFixed(1)}mm
                  </span>
                </div>
              ) : null}
            </div>

            {/* Big Smart Record Action */}
            <div className="grid grid-cols-2 gap-2">
              <button
                type="button"
                disabled={!canRecordNow}
                onClick={() => handleSmartRecord(activePoint.id, Boolean(mg.auto_advance))}
                className={`cad-btn ${canRecordNow ? 'cad-btn-success' : ''}`}
                title="Measure touched spot and compute exact compensating offset (Space / Enter)"
              >
                <CheckCircle2 className="w-3.5 h-3.5" />
                <span>Smart Record (Space)</span>
              </button>
              <button
                type="button"
                disabled={!activePoint.captured}
                onClick={() => {
                  onSendCommand({ action: 'manual_grid_auto_align', point_id: activePoint.id });
                  playSuccessChime();
                }}
                className="cad-btn"
              >
                <Zap className="w-3.5 h-3.5" />
                <span>Re-Center Sample</span>
              </button>
            </div>

            {/* Manual Millimeter Entry */}
            <div className="grid grid-cols-2 gap-2">
              <NumericField
                label="Offset X (Horiz)"
                unit="mm"
                value={activePoint.dx_mm}
                min={-300}
                max={300}
                step={0.5}
                decimals={1}
                onCommit={(v) =>
                  onSendCommand({
                    action: 'manual_grid_set_offset',
                    point_id: activePoint.id,
                    dx_mm: v,
                    dy_mm: activePoint.dy_mm,
                  })
                }
              />
              <NumericField
                label="Offset Y (Vert)"
                unit="mm"
                value={activePoint.dy_mm}
                min={-300}
                max={300}
                step={0.5}
                decimals={1}
                onCommit={(v) =>
                  onSendCommand({
                    action: 'manual_grid_set_offset',
                    point_id: activePoint.id,
                    dx_mm: activePoint.dx_mm,
                    dy_mm: v,
                  })
                }
              />
            </div>

            {/* Directional Nudge D-Pad */}
            <div className="cad-inset p-2 flex items-center justify-between gap-2.5">
              <div className="grid grid-cols-3 gap-1 w-28 shrink-0">
                <div />
                <button type="button" onClick={() => nudge(0, stepMm)} className="cad-btn p-0" title="+Y Up">
                  <ArrowUp className="w-3.5 h-3.5" />
                </button>
                <div />
                <button type="button" onClick={() => nudge(-stepMm, 0)} className="cad-btn p-0" title="-X Left">
                  <ArrowLeft className="w-3.5 h-3.5" />
                </button>
                <button
                  type="button"
                  onClick={() =>
                    onSendCommand({ action: 'manual_grid_reset_point', point_id: activePoint.id })
                  }
                  className="cad-btn p-0 text-[10px] font-mono"
                  title="Zero Node Offset (R)"
                >
                  0
                </button>
                <button type="button" onClick={() => nudge(stepMm, 0)} className="cad-btn p-0" title="+X Right">
                  <ArrowRight className="w-3.5 h-3.5" />
                </button>
                <div />
                <button type="button" onClick={() => nudge(0, -stepMm)} className="cad-btn p-0" title="-Y Down">
                  <ArrowDown className="w-3.5 h-3.5" />
                </button>
                <div />
              </div>

              <div className="flex-1 space-y-1.5">
                <button
                  type="button"
                  onClick={() => setUseCoarseStep((v) => !v)}
                  className={`cad-btn h-6 w-full text-[10.5px] font-mono ${
                    useCoarseStep ? 'cad-btn-warning' : 'cad-btn-primary'
                  }`}
                >
                  Step: {useCoarseStep ? `Coarse (${mg.step_coarse_mm}mm)` : `Fine (${mg.step_fine_mm}mm)`}
                </button>
                <div className="grid grid-cols-2 gap-1.5">
                  <NumericField
                    specKey="manual_grid.step_mm"
                    label="Fine"
                    unit="mm"
                    value={mg.step_fine_mm}
                    min={0.5}
                    max={25}
                    step={0.5}
                    decimals={1}
                    onCommit={(v) =>
                      onSendCommand({ action: 'manual_grid_set_steps', step_fine_mm: v })
                    }
                  />
                  <NumericField
                    specKey="manual_grid.step_mm"
                    label="Coarse"
                    unit="mm"
                    value={mg.step_coarse_mm}
                    min={1}
                    max={100}
                    step={1}
                    decimals={0}
                    onCommit={(v) =>
                      onSendCommand({ action: 'manual_grid_set_steps', step_coarse_mm: v })
                    }
                  />
                </div>
              </div>
            </div>
          </SectionPanel>
        )}

        <SectionPanel title="Smart Automation & Batch Operations">
          <div className="space-y-1.5">
            <ToggleField
              specKey="manual_grid.auto_record"
              checked={mg.auto_record_on_stable}
              onChange={(v) =>
                onSendCommand({ action: 'manual_grid_configure_smart', auto_record_on_stable: v })
              }
            />
            <ToggleField
              specKey="manual_grid.auto_advance"
              checked={mg.auto_advance}
              onChange={(v) =>
                onSendCommand({ action: 'manual_grid_configure_smart', auto_advance: v })
              }
            />
            <ToggleField
              specKey="manual_grid.auto_select_nearest"
              checked={mg.auto_select_nearest}
              onChange={(v) =>
                onSendCommand({ action: 'manual_grid_configure_smart', auto_select_nearest: v })
              }
            />
          </div>

          <div className="grid grid-cols-2 gap-2 pt-1 border-t border-[#2C313A]">
            <button
              type="button"
              onClick={() => {
                onSendCommand({ action: 'manual_grid_auto_align_all' });
                playSuccessChime();
              }}
              className="cad-btn"
            >
              <Zap className="w-3.5 h-3.5" />
              <span>Auto-Align All</span>
            </button>
            <button
              type="button"
              onClick={() => onSendCommand({ action: 'manual_grid_reset_all' })}
              className="cad-btn cad-btn-danger"
            >
              <RotateCcw className="w-3.5 h-3.5" />
              <span>Reset All 20</span>
            </button>
          </div>
        </SectionPanel>
      </div>
    </div>
  );
};

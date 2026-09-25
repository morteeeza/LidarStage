import React, { useState, useEffect, useRef } from 'react';
import { LidarState, AppConfig, ManualGridPointData } from '../types';
import {
  Grid,
  CheckCircle2,
  AlertTriangle,
  RotateCcw,
  Save,
  X,
  Play,
  Pause,
  ArrowRight,
  ArrowLeft,
  ArrowUp,
  ArrowDown,
  Sparkles,
  Eye,
  EyeOff,
  Crosshair,
  Sliders,
  Check,
  Power,
  Layers,
  HelpCircle,
} from 'lucide-react';

interface ManualGridFineTuningProps {
  state: LidarState | null;
  config: AppConfig | null;
  onSendCommand: (cmd: Record<string, any>) => void;
  onProceedToStage?: () => void;
}

export const ManualGridFineTuning: React.FC<ManualGridFineTuningProps> = ({
  state,
  config,
  onSendCommand,
  onProceedToStage,
}) => {
  const manualGrid = state?.manual_grid;
  const activePt = manualGrid?.active_point;
  const points = manualGrid?.points || [];
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  const [fineStep, setFineStep] = useState<number>(manualGrid?.step_fine_mm || 1.0);
  const [coarseStep, setCoarseStep] = useState<number>(manualGrid?.step_coarse_mm || 10.0);
  const [showHelp, setShowHelp] = useState<boolean>(false);

  // Sync step values if received from server
  useEffect(() => {
    if (manualGrid) {
      if (manualGrid.step_fine_mm) setFineStep(manualGrid.step_fine_mm);
      if (manualGrid.step_coarse_mm) setCoarseStep(manualGrid.step_coarse_mm);
    }
  }, [manualGrid?.step_fine_mm, manualGrid?.step_coarse_mm]);

  const handleStepChange = (fine: number, coarse: number) => {
    const f = Math.max(0.1, fine);
    const c = Math.max(0.5, coarse);
    setFineStep(f);
    setCoarseStep(c);
    onSendCommand({ action: 'manual_grid_set_steps', step_fine_mm: f, step_coarse_mm: c });
  };

  // Keyboard navigation and offset steering
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.target instanceof HTMLInputElement || e.target instanceof HTMLSelectElement) return;

      const isShift = e.shiftKey;
      const step = isShift ? coarseStep : fineStep;

      if (e.key === 'ArrowRight') {
        e.preventDefault();
        onSendCommand({ action: 'manual_grid_adjust_offset', point_id: activePt?.id, delta_x_mm: step, delta_y_mm: 0.0 });
      } else if (e.key === 'ArrowLeft') {
        e.preventDefault();
        onSendCommand({ action: 'manual_grid_adjust_offset', point_id: activePt?.id, delta_x_mm: -step, delta_y_mm: 0.0 });
      } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        onSendCommand({ action: 'manual_grid_adjust_offset', point_id: activePt?.id, delta_x_mm: 0.0, delta_y_mm: step });
      } else if (e.key === 'ArrowDown') {
        e.preventDefault();
        onSendCommand({ action: 'manual_grid_adjust_offset', point_id: activePt?.id, delta_x_mm: 0.0, delta_y_mm: -step });
      } else if (e.key === 'Enter') {
        e.preventDefault();
        // If not captured, capture first; if already captured, advance to next point
        if (activePt && !activePt.captured && manualGrid?.stability.is_stable) {
          onSendCommand({ action: 'manual_grid_capture_sample', point_id: activePt.id });
        } else {
          // Advance to next point
          const curId = activePt?.id || 1;
          const nextId = curId >= (manualGrid?.total_points || 20) ? 1 : curId + 1;
          onSendCommand({ action: 'manual_grid_select_point', point_id: nextId });
        }
      } else if (e.key === 'Tab') {
        e.preventDefault();
        const curId = activePt?.id || 1;
        const total = manualGrid?.total_points || 20;
        const nextId = isShift ? (curId <= 1 ? total : curId - 1) : (curId >= total ? 1 : curId + 1);
        onSendCommand({ action: 'manual_grid_select_point', point_id: nextId });
      } else if (e.code === 'Space') {
        e.preventDefault();
        if (activePt) {
          onSendCommand({ action: 'manual_grid_capture_sample', point_id: activePt.id });
        }
      } else if (e.key === 'e' || e.key === 'E') {
        onSendCommand({ action: 'manual_grid_toggle_enable' });
      } else if (e.key === 'b' || e.key === 'B') {
        onSendCommand({ action: 'manual_grid_toggle_bypass' });
      } else if (e.key === 'l' || e.key === 'L') {
        onSendCommand({ action: 'manual_grid_toggle_live_test' });
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [activePt, fineStep, coarseStep, manualGrid, onSendCommand]);

  // Real-time canvas rendering for the 20-target grid, fixed targets, samples, and corrected reticles
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    let animId: number;

    const render = () => {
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

      // Dark background
      ctx.fillStyle = '#080a10';
      ctx.fillRect(0, 0, w, h);

      // Display wall surface margins
      const padX = 40;
      const padY = 40;
      const wallW = w - padX * 2;
      const wallH = h - padY * 2;

      // Draw subtle LED wall border & grid
      ctx.strokeStyle = '#1e2433';
      ctx.lineWidth = 1;
      ctx.strokeRect(padX, padY, wallW, wallH);

      // Wall division grid (5 cols, 4 rows cells)
      ctx.strokeStyle = 'rgba(255, 255, 255, 0.03)';
      for (let c = 1; c < 5; c++) {
        const gx = padX + (c / 5) * wallW;
        ctx.beginPath(); ctx.moveTo(gx, padY); ctx.lineTo(gx, padY + wallH); ctx.stroke();
      }
      for (let r = 1; r < 4; r++) {
        const gy = padY + (r / 4) * wallH;
        ctx.beginPath(); ctx.moveTo(padX, gy); ctx.lineTo(padX + wallW, gy); ctx.stroke();
      }

      // Draw all 20 target points
      points.forEach((pt) => {
        const isCurrent = activePt?.id === pt.id;
        const tx = padX + pt.target_norm_x * wallW;
        const ty = padY + pt.target_norm_y * wallH;

        const hasOffset = Math.abs(pt.dx_mm) > 0.05 || Math.abs(pt.dy_mm) > 0.05;

        // 1. Fixed Target circle and crosshair on the wall (Cyan / Dim Slate)
        ctx.strokeStyle = isCurrent ? '#00e5ff' : hasOffset ? '#2dd4bf' : 'rgba(255, 255, 255, 0.2)';
        ctx.lineWidth = isCurrent ? 2 : 1;

        // Crosshair lines
        ctx.beginPath();
        ctx.moveTo(tx - 12, ty); ctx.lineTo(tx + 12, ty);
        ctx.moveTo(tx, ty - 12); ctx.lineTo(tx, ty + 12);
        ctx.stroke();

        // Target boundary ring
        ctx.beginPath();
        ctx.arc(tx, ty, isCurrent ? 16 : 10, 0, Math.PI * 2);
        ctx.stroke();

        if (isCurrent) {
          ctx.fillStyle = 'rgba(0, 229, 255, 0.12)';
          ctx.fill();
        }

        // Target ID number badge
        ctx.font = isCurrent ? 'bold 11px sans-serif' : '10px sans-serif';
        ctx.fillStyle = isCurrent ? '#00e5ff' : '#94a3b8';
        ctx.textAlign = 'center';
        ctx.textBaseline = 'bottom';
        ctx.fillText(`${pt.id}`, tx, ty - (isCurrent ? 20 : 14));

        // Offset label badge if non-zero
        if (hasOffset) {
          ctx.font = '9px monospace';
          ctx.fillStyle = '#2dd4bf';
          ctx.textBaseline = 'top';
          const dxSign = pt.dx_mm >= 0 ? '+' : '';
          const dySign = pt.dy_mm >= 0 ? '+' : '';
          ctx.fillText(`${dxSign}${pt.dx_mm.toFixed(0)},${dySign}${pt.dy_mm.toFixed(0)}`, tx, ty + (isCurrent ? 20 : 14));
        }

        // 2. For the Active Point: draw Pre-correction Sample and Corrected Marker
        if (isCurrent) {
          // Pre-correction sample position (Amber / Orange)
          if (pt.captured) {
            const sx = padX + pt.sample_norm_x * wallW;
            const sy = padY + pt.sample_norm_y * wallH;

            // Sample point
            ctx.beginPath();
            ctx.arc(sx, sy, 5, 0, Math.PI * 2);
            ctx.fillStyle = '#f59e0b';
            ctx.fill();
            ctx.strokeStyle = '#ffffff';
            ctx.lineWidth = 1;
            ctx.stroke();

            // Label "Sample"
            ctx.font = '9px sans-serif';
            ctx.fillStyle = '#f59e0b';
            ctx.textAlign = 'center';
            ctx.textBaseline = 'top';
            ctx.fillText('نمونه (Pre)', sx, sy + 8);

            // 3. Corrected Marker (Emerald Green): sample + (dx, dy)
            // dx > 0 moves right (+X)
            // dy > 0 moves UP (-Y in screen coords)
            const cx = sx + (pt.dx_mm / (manualGrid?.display.width_mm || 2000.0)) * wallW;
            const cy = sy - (pt.dy_mm / (manualGrid?.display.height_mm || 1125.0)) * wallH;

            // Connection line between sample and corrected marker
            ctx.setLineDash([3, 3]);
            ctx.strokeStyle = 'rgba(16, 185, 129, 0.6)';
            ctx.lineWidth = 1.5;
            ctx.beginPath();
            ctx.moveTo(sx, sy);
            ctx.lineTo(cx, cy);
            ctx.stroke();
            ctx.setLineDash([]);

            // Corrected marker reticle
            ctx.strokeStyle = '#10b981';
            ctx.lineWidth = 2.5;
            ctx.beginPath();
            ctx.arc(cx, cy, 12, 0, Math.PI * 2);
            ctx.stroke();

            ctx.beginPath();
            ctx.moveTo(cx - 16, cy); ctx.lineTo(cx + 16, cy);
            ctx.moveTo(cx, cy - 16); ctx.lineTo(cx, cy + 16);
            ctx.stroke();

            ctx.fillStyle = 'rgba(16, 185, 129, 0.25)';
            ctx.beginPath();
            ctx.arc(cx, cy, 12, 0, Math.PI * 2);
            ctx.fill();

            // Label "Corrected"
            ctx.font = 'bold 10px sans-serif';
            ctx.fillStyle = '#10b981';
            ctx.textAlign = 'center';
            ctx.textBaseline = 'bottom';
            ctx.fillText('نشانگر اصلاح‌شده', cx, cy - 18);
          }
        }
      });

      // 4. Live touch tracks (always visible with target crosshair, pulsating glow when live_test is active)
      if (state?.touches && state.touches.length > 0) {
        state.touches.forEach((touch) => {
          const lx = padX + touch.norm_x * wallW;
          const ly = padY + touch.norm_y * wallH;

          // Outer reticle ring
          ctx.strokeStyle = manualGrid?.live_test ? '#a855f7' : 'rgba(168, 85, 247, 0.75)';
          ctx.lineWidth = manualGrid?.live_test ? 2.5 : 1.5;
          ctx.beginPath();
          ctx.arc(lx, ly, manualGrid?.live_test ? 18 : 12, 0, Math.PI * 2);
          ctx.stroke();

          // Crosshairs
          ctx.beginPath();
          ctx.moveTo(lx - 8, ly); ctx.lineTo(lx + 8, ly);
          ctx.moveTo(lx, ly - 8); ctx.lineTo(lx, ly + 8);
          ctx.stroke();

          ctx.fillStyle = manualGrid?.live_test ? 'rgba(168, 85, 247, 0.4)' : 'rgba(168, 85, 247, 0.2)';
          ctx.beginPath();
          ctx.arc(lx, ly, 5, 0, Math.PI * 2);
          ctx.fill();

          ctx.font = '9px monospace';
          ctx.fillStyle = manualGrid?.live_test ? '#c084fc' : '#a855f7';
          ctx.textAlign = 'center';
          ctx.fillText(`TOUCH #${touch.id}`, lx, ly - (manualGrid?.live_test ? 22 : 16));
        });
      }

      ctx.restore();
      animId = requestAnimationFrame(render);
    };

    render();
    return () => cancelAnimationFrame(animId);
  }, [points, activePt, manualGrid, state?.touches]);

  // Canvas click to select target point
  const handleCanvasClick = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    const clickX = e.clientX - rect.left;
    const clickY = e.clientY - rect.top;

    const padX = 40;
    const padY = 40;
    const wallW = rect.width - padX * 2;
    const wallH = rect.height - padY * 2;

    let closestId = 1;
    let minDist = 1e9;

    points.forEach((pt) => {
      const tx = padX + pt.target_norm_x * wallW;
      const ty = padY + pt.target_norm_y * wallH;
      const dist = Math.hypot(clickX - tx, clickY - ty);
      if (dist < minDist) {
        minDist = dist;
        closestId = pt.id;
      }
    });

    if (minDist < 60) {
      onSendCommand({ action: 'manual_grid_select_point', point_id: closestId });
    }
  };

  const stability = manualGrid?.stability;
  const isStable = stability?.is_stable;
  const stabilityText = isStable
    ? 'پایدار (Stable)'
    : stability?.sample_count && stability.sample_count > 0
    ? `در حال دریافت (${stability.sample_count})`
    : 'در انتظار لمس هدف...';

  const dxSign = (activePt?.dx_mm || 0) >= 0 ? '+' : '';
  const dySign = (activePt?.dy_mm || 0) >= 0 ? '+' : '';

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16, maxWidth: 1280, margin: '0 auto', padding: '0 20px' }}>
      {/* Top Banner / Invalidation Alert */}
      {!manualGrid?.is_valid && (
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: 12,
            padding: '12px 16px',
            backgroundColor: 'rgba(239, 68, 68, 0.12)',
            border: '1px solid #ef4444',
            borderRadius: 8,
            color: '#fca5a5',
            fontSize: 13,
          }}
        >
          <AlertTriangle size={20} color="#ef4444" />
          <div style={{ flex: 1 }}>
            <span style={{ fontWeight: 700 }}>تنظیم دستی نیاز به بازبینی دارد: </span>
            {manualGrid?.invalidation_reason || 'هندسهٔ نصب یا کالیبراسیون پایه تغییر یافته است. لطفاً اصلاحات را بررسی و ذخیره نمایید.'}
          </div>
          <button
            onClick={() => onSendCommand({ action: 'manual_grid_reset_all' })}
            style={{
              padding: '6px 12px',
              backgroundColor: 'rgba(239, 68, 68, 0.25)',
              border: '1px solid #ef4444',
              borderRadius: 6,
              color: '#fff',
              fontSize: 12,
              fontWeight: 600,
              cursor: 'pointer',
            }}
          >
            تنظیم مجدد شبکه (Reset)
          </button>
        </div>
      )}

      {/* Main Header / Status Strip (Exactly as specified in user prompt) */}
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          padding: '14px 20px',
          backgroundColor: 'var(--bg-surface)',
          border: '1px solid var(--border-subtle)',
          borderRadius: 10,
          boxShadow: '0 4px 16px rgba(0, 0, 0, 0.25)',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: 18 }}>
          <div
            style={{
              width: 38,
              height: 38,
              borderRadius: 8,
              backgroundColor: 'rgba(0, 229, 255, 0.1)',
              border: '1px solid var(--accent-cyan)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
            }}
          >
            <Grid size={20} color="var(--accent-cyan)" />
          </div>
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
              <h2 style={{ fontSize: 16, fontWeight: 800, color: '#fff', margin: 0 }}>
                نقطهٔ {activePt?.id || 1} از {manualGrid?.total_points || 20}
              </h2>
              <span style={{ fontSize: 13, color: 'var(--text-secondary)' }}>•</span>
              <span style={{ fontSize: 14, fontWeight: 700, color: '#10b981' }}>
                اصلاح افقی: {dxSign}{activePt?.dx_mm.toFixed(0) || 0} mm
              </span>
              <span style={{ fontSize: 13, color: 'var(--text-secondary)' }}>•</span>
              <span style={{ fontSize: 14, fontWeight: 700, color: '#00e5ff' }}>
                اصلاح عمودی: {dySign}{activePt?.dy_mm.toFixed(0) || 0} mm
              </span>
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginTop: 4 }}>
              <span style={{ fontSize: 12, color: isStable ? '#10b981' : '#f59e0b', fontWeight: 600 }}>
                وضعیت نمونه: {stabilityText}
              </span>
              <span style={{ fontSize: 12, color: 'var(--text-tertiary)' }}>—</span>
              <span style={{ fontSize: 12, color: manualGrid?.has_unsaved_changes ? '#f59e0b' : '#94a3b8', fontWeight: 500 }}>
                {manualGrid?.has_unsaved_changes ? 'تغییرات ذخیره نشده' : 'ذخیره شده'}
              </span>
              <span style={{ fontSize: 12, color: 'var(--text-tertiary)' }}>—</span>
              <span
                style={{
                  fontSize: 11,
                  padding: '2px 8px',
                  borderRadius: 4,
                  fontWeight: 700,
                  backgroundColor: manualGrid?.is_active_for_pipeline ? 'rgba(16, 185, 129, 0.2)' : 'rgba(239, 68, 68, 0.2)',
                  color: manualGrid?.is_active_for_pipeline ? '#10b981' : '#f87171',
                }}
              >
                {manualGrid?.is_active_for_pipeline ? 'خط لوله: اعمال روی نشانگر و UDP' : (manualGrid?.enabled ? 'خط لوله: بدون آفست فعال' : 'خط لوله: اصلاح غیرفعال')}
              </span>
              {manualGrid?.is_bypassed && (
                <span style={{ fontSize: 11, backgroundColor: 'rgba(244, 63, 94, 0.2)', color: '#f43f5e', padding: '2px 8px', borderRadius: 4, fontWeight: 700 }}>
                  مقایسه (اصلاح موقتاً خاموش)
                </span>
              )}
            </div>
          </div>
        </div>

        {/* Global Save / Cancel / Compare / Enable Actions */}
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          {/* Global Enable / Disable Toggle */}
          <button
            onClick={() => onSendCommand({ action: 'manual_grid_toggle_enable', enabled: !manualGrid?.enabled })}
            title={manualGrid?.enabled ? 'تنظیم دستی روشن است — کلیک برای خاموش‌کردن موقت (کلید E)' : 'تنظیم دستی خاموش است — کلیک برای فعال‌سازی و اعمال روی خروجی (کلید E)'}
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: 6,
              padding: '7px 12px',
              backgroundColor: manualGrid?.enabled ? 'rgba(16, 185, 129, 0.15)' : 'rgba(239, 68, 68, 0.15)',
              border: `1px solid ${manualGrid?.enabled ? '#10b981' : '#ef4444'}`,
              borderRadius: 6,
              color: manualGrid?.enabled ? '#10b981' : '#f87171',
              fontSize: 12,
              fontWeight: 700,
              cursor: 'pointer',
            }}
          >
            <Power size={14} />
            {manualGrid?.enabled ? 'اصلاح: روشن' : 'اصلاح: خاموش (روشن‌کردن)'}
          </button>
          {/* Compare Before/After Toggle */}
          <button
            onClick={() => onSendCommand({ action: 'manual_grid_toggle_bypass' })}
            title="خاموش و روشن کردن موقت اصلاح برای مقایسه (Bypass)"
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: 6,
              padding: '7px 12px',
              backgroundColor: manualGrid?.is_bypassed ? '#f43f5e' : 'rgba(255, 255, 255, 0.06)',
              border: `1px solid ${manualGrid?.is_bypassed ? '#f43f5e' : 'var(--border-subtle)'}`,
              borderRadius: 6,
              color: '#fff',
              fontSize: 12,
              fontWeight: 600,
              cursor: 'pointer',
            }}
          >
            {manualGrid?.is_bypassed ? <EyeOff size={14} /> : <Eye size={14} />}
            مقایسه قبل/بعد
          </button>

          {/* Live Test Toggle */}
          <button
            onClick={() => onSendCommand({ action: 'manual_grid_toggle_live_test', enabled: !manualGrid?.live_test })}
            title="تست زنده روی دادهٔ لحظه‌ای سنسور"
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: 6,
              padding: '7px 12px',
              backgroundColor: manualGrid?.live_test ? '#a855f7' : 'rgba(255, 255, 255, 0.06)',
              border: `1px solid ${manualGrid?.live_test ? '#a855f7' : 'var(--border-subtle)'}`,
              borderRadius: 6,
              color: '#fff',
              fontSize: 12,
              fontWeight: 600,
              cursor: 'pointer',
            }}
          >
            <Sparkles size={14} />
            {manualGrid?.live_test ? 'تست زنده: روشن' : 'تست زنده'}
          </button>

          {/* Reset Point Button */}
          <button
            onClick={() => onSendCommand({ action: 'manual_grid_reset_point', point_id: activePt?.id })}
            title="صفرکردن اصلاح این نقطه"
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: 6,
              padding: '7px 12px',
              backgroundColor: 'rgba(255, 255, 255, 0.06)',
              border: '1px solid var(--border-subtle)',
              borderRadius: 6,
              color: 'var(--text-secondary)',
              fontSize: 12,
              fontWeight: 600,
              cursor: 'pointer',
            }}
          >
            <RotateCcw size={14} />
            صفرکردن نقطه
          </button>

          {/* Cancel Button */}
          <button
            onClick={() => onSendCommand({ action: 'manual_grid_cancel' })}
            disabled={!manualGrid?.has_unsaved_changes}
            title="کنارگذاشتن تغییرات این جلسه و بازگشت به تنظیم ذخیره‌شده"
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: 6,
              padding: '7px 14px',
              backgroundColor: 'transparent',
              border: '1px solid var(--border-subtle)',
              borderRadius: 6,
              color: manualGrid?.has_unsaved_changes ? '#fca5a5' : 'var(--text-tertiary)',
              fontSize: 12,
              fontWeight: 600,
              cursor: manualGrid?.has_unsaved_changes ? 'pointer' : 'not-allowed',
              opacity: manualGrid?.has_unsaved_changes ? 1 : 0.5,
            }}
          >
            <X size={14} />
            لغو (Cancel)
          </button>

          {/* Save Button */}
          <button
            onClick={() => onSendCommand({ action: 'manual_grid_save' })}
            disabled={!manualGrid?.has_unsaved_changes}
            title="اعمال نهایی و ذخیره در فایل دائمی"
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: 6,
              padding: '7px 18px',
              backgroundColor: manualGrid?.has_unsaved_changes ? '#10b981' : 'rgba(16, 185, 129, 0.2)',
              border: '1px solid #10b981',
              borderRadius: 6,
              color: '#fff',
              fontSize: 12,
              fontWeight: 700,
              cursor: manualGrid?.has_unsaved_changes ? 'pointer' : 'default',
              boxShadow: manualGrid?.has_unsaved_changes ? '0 0 12px rgba(16, 185, 129, 0.4)' : 'none',
            }}
          >
            <Save size={14} />
            ذخیره (Save)
          </button>
        </div>
      </div>

      {/* Main Interactive Workspace Area: Canvas + Control Deck */}
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 340px', gap: 16 }}>
        {/* Left: 20-Target Wall Canvas */}
        <div
          style={{
            position: 'relative',
            backgroundColor: '#080a10',
            border: '1px solid var(--border-subtle)',
            borderRadius: 10,
            overflow: 'hidden',
            aspectRatio: `${manualGrid?.display.width_mm || 2000} / ${manualGrid?.display.height_mm || 1125}`,
            minHeight: 460,
          }}
        >
          <canvas
            ref={canvasRef}
            onClick={handleCanvasClick}
            style={{ width: '100%', height: '100%', display: 'block', cursor: 'crosshair' }}
          />

          {/* Color Legend Overlay */}
          <div
            style={{
              position: 'absolute',
              bottom: 12,
              left: 12,
              display: 'flex',
              alignItems: 'center',
              gap: 16,
              padding: '6px 14px',
              backgroundColor: 'rgba(8, 10, 16, 0.88)',
              backdropFilter: 'blur(8px)',
              border: '1px solid rgba(255, 255, 255, 0.1)',
              borderRadius: 6,
              fontSize: 11,
              fontWeight: 600,
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              <div style={{ width: 10, height: 10, borderRadius: '50%', border: '2px solid #00e5ff' }} />
              <span style={{ color: '#00e5ff' }}>هدف ثابت (Target)</span>
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              <div style={{ width: 8, height: 8, borderRadius: '50%', backgroundColor: '#f59e0b' }} />
              <span style={{ color: '#f59e0b' }}>نمونه قبل از اصلاح (Sample)</span>
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              <div style={{ width: 10, height: 10, borderRadius: '50%', border: '2px solid #10b981', backgroundColor: 'rgba(16, 185, 129, 0.3)' }} />
              <span style={{ color: '#10b981' }}>نشانگر اصلاح‌شده (Corrected)</span>
            </div>
          </div>

          {/* Quick Target Step Bar Overlay (Top-Right) */}
          <div
            style={{
              position: 'absolute',
              top: 12,
              right: 12,
              display: 'flex',
              alignItems: 'center',
              gap: 6,
              padding: '4px 8px',
              backgroundColor: 'rgba(8, 10, 16, 0.85)',
              border: '1px solid var(--border-subtle)',
              borderRadius: 6,
            }}
          >
            <button
              onClick={() => {
                const cur = activePt?.id || 1;
                const prev = cur <= 1 ? (manualGrid?.total_points || 20) : cur - 1;
                onSendCommand({ action: 'manual_grid_select_point', point_id: prev });
              }}
              style={{ padding: '4px 8px', backgroundColor: 'transparent', color: 'var(--text-secondary)', cursor: 'pointer' }}
              title="نقطهٔ قبلی (Shift + Tab)"
            >
              <ArrowLeft size={14} />
            </button>
            <span style={{ fontSize: 11, fontWeight: 700, color: '#fff', minWidth: 60, textAlign: 'center' }}>
              {activePt?.id || 1} / {manualGrid?.total_points || 20}
            </span>
            <button
              onClick={() => {
                const cur = activePt?.id || 1;
                const next = cur >= (manualGrid?.total_points || 20) ? 1 : cur + 1;
                onSendCommand({ action: 'manual_grid_select_point', point_id: next });
              }}
              style={{ padding: '4px 8px', backgroundColor: 'transparent', color: 'var(--text-secondary)', cursor: 'pointer' }}
              title="نقطهٔ بعدی (Tab / Enter)"
            >
              <ArrowRight size={14} />
            </button>
          </div>
        </div>

        {/* Right: Point Control Deck & Step Adjusters */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          {/* Step 1: Sample Capture Card */}
          <div
            style={{
              padding: 16,
              backgroundColor: 'var(--bg-surface)',
              border: '1px solid var(--border-subtle)',
              borderRadius: 8,
              display: 'flex',
              flexDirection: 'column',
              gap: 12,
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
              <span style={{ fontSize: 13, fontWeight: 700, color: '#fff' }}>مرحله ۱: ثبت نمونهٔ پایدار</span>
              <span
                style={{
                  fontSize: 10,
                  fontWeight: 700,
                  padding: '2px 8px',
                  borderRadius: 4,
                  backgroundColor: activePt?.captured ? 'rgba(16, 185, 129, 0.2)' : 'rgba(245, 158, 11, 0.2)',
                  color: activePt?.captured ? '#10b981' : '#f59e0b',
                }}
              >
                {activePt?.captured ? 'ثبت شده' : 'ثبت نشده'}
              </span>
            </div>
            <p style={{ fontSize: 11, color: 'var(--text-secondary)', margin: 0, lineHeight: 1.4 }}>
              انگشت یا ابزار تست را روی نقطهٔ {activePt?.id} نگه دارید تا موقعیت استخراج شود.
            </p>

            {/* Stability Progress Bar */}
            <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11, color: 'var(--text-secondary)' }}>
                <span>پایداری داده</span>
                <span>{stability?.is_stable ? '۱۰۰٪ پایدار' : `${Math.round((stability?.progress || 0) * 100)}%`}</span>
              </div>
              <div style={{ height: 6, backgroundColor: 'var(--bg-base)', borderRadius: 3, overflow: 'hidden' }}>
                <div
                  style={{
                    height: '100%',
                    width: `${Math.min(100, Math.round((stability?.progress || 0) * 100))}%`,
                    backgroundColor: stability?.is_stable ? '#10b981' : '#f59e0b',
                    transition: 'width 0.15s ease',
                  }}
                />
              </div>
            </div>

            {/* Capture Sample Button */}
            <button
              onClick={() => onSendCommand({ action: 'manual_grid_capture_sample', point_id: activePt?.id })}
              disabled={!stability?.is_stable && !activePt?.captured}
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                gap: 8,
                padding: '9px 14px',
                backgroundColor: stability?.is_stable ? 'var(--accent-cyan)' : 'rgba(255, 255, 255, 0.08)',
                color: stability?.is_stable ? '#000' : 'var(--text-secondary)',
                border: 'none',
                borderRadius: 6,
                fontSize: 12,
                fontWeight: 700,
                cursor: stability?.is_stable || activePt?.captured ? 'pointer' : 'not-allowed',
              }}
            >
              <CheckCircle2 size={16} />
              {activePt?.captured ? 'ثبت مجدد نمونه (Space)' : 'ثبت نمونهٔ ثابت (Space)'}
            </button>
          </div>

          {/* Step 2: Offset Adjustment & Virtual Directional Pad */}
          <div
            style={{
              padding: 16,
              backgroundColor: 'var(--bg-surface)',
              border: '1px solid var(--border-subtle)',
              borderRadius: 8,
              display: 'flex',
              flexDirection: 'column',
              gap: 12,
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
              <span style={{ fontSize: 13, fontWeight: 700, color: '#fff' }}>مرحله ۲: تنظیم با فلش‌ها</span>
              <span style={{ fontSize: 11, color: 'var(--text-tertiary)' }}>کلیدهای جهت‌دار</span>
            </div>

            {/* D-Pad Buttons */}
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 6, margin: '6px auto', width: 170 }}>
              <div />
              <button
                onClick={() => onSendCommand({ action: 'manual_grid_adjust_offset', point_id: activePt?.id, delta_x_mm: 0.0, delta_y_mm: fineStep })}
                style={{ height: 42, backgroundColor: 'var(--bg-base)', border: '1px solid var(--border-subtle)', borderRadius: 6, color: '#fff', display: 'flex', alignItems: 'center', justifyContent: 'center', cursor: 'pointer' }}
                title="بالا (Up Arrow)"
              >
                <ArrowUp size={18} />
              </button>
              <div />
              <button
                onClick={() => onSendCommand({ action: 'manual_grid_adjust_offset', point_id: activePt?.id, delta_x_mm: -fineStep, delta_y_mm: 0.0 })}
                style={{ height: 42, backgroundColor: 'var(--bg-base)', border: '1px solid var(--border-subtle)', borderRadius: 6, color: '#fff', display: 'flex', alignItems: 'center', justifyContent: 'center', cursor: 'pointer' }}
                title="چپ (Left Arrow)"
              >
                <ArrowLeft size={18} />
              </button>
              <button
                onClick={() => onSendCommand({ action: 'manual_grid_reset_point', point_id: activePt?.id })}
                style={{ height: 42, backgroundColor: 'rgba(255, 255, 255, 0.04)', border: '1px solid var(--border-subtle)', borderRadius: 6, color: 'var(--text-tertiary)', fontSize: 10, fontWeight: 700, display: 'flex', alignItems: 'center', justifyContent: 'center', cursor: 'pointer' }}
                title="صفر کردن (Reset)"
              >
                0,0
              </button>
              <button
                onClick={() => onSendCommand({ action: 'manual_grid_adjust_offset', point_id: activePt?.id, delta_x_mm: fineStep, delta_y_mm: 0.0 })}
                style={{ height: 42, backgroundColor: 'var(--bg-base)', border: '1px solid var(--border-subtle)', borderRadius: 6, color: '#fff', display: 'flex', alignItems: 'center', justifyContent: 'center', cursor: 'pointer' }}
                title="راست (Right Arrow)"
              >
                <ArrowRight size={18} />
              </button>
              <div />
              <button
                onClick={() => onSendCommand({ action: 'manual_grid_adjust_offset', point_id: activePt?.id, delta_x_mm: 0.0, delta_y_mm: -fineStep })}
                style={{ height: 42, backgroundColor: 'var(--bg-base)', border: '1px solid var(--border-subtle)', borderRadius: 6, color: '#fff', display: 'flex', alignItems: 'center', justifyContent: 'center', cursor: 'pointer' }}
                title="پایین (Down Arrow)"
              >
                <ArrowDown size={18} />
              </button>
              <div />
            </div>

            {/* Step Size Configuration */}
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10, marginTop: 4 }}>
              <div>
                <label style={{ fontSize: 10, color: 'var(--text-secondary)', display: 'block', marginBottom: 4 }}>
                  گام عادی (Arrow)
                </label>
                <div style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
                  <input
                    type="number"
                    min="0.1"
                    max="20"
                    step="0.5"
                    value={fineStep}
                    onChange={(e) => handleStepChange(parseFloat(e.target.value) || 1.0, coarseStep)}
                    style={{
                      width: '100%',
                      padding: '5px 8px',
                      backgroundColor: 'var(--bg-base)',
                      border: '1px solid var(--border-subtle)',
                      borderRadius: 4,
                      color: '#fff',
                      fontSize: 12,
                      fontWeight: 600,
                    }}
                  />
                  <span style={{ fontSize: 11, color: 'var(--text-tertiary)' }}>mm</span>
                </div>
              </div>
              <div>
                <label style={{ fontSize: 10, color: 'var(--text-secondary)', display: 'block', marginBottom: 4 }}>
                  گام درشت (Shift+)
                </label>
                <div style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
                  <input
                    type="number"
                    min="1"
                    max="100"
                    step="1"
                    value={coarseStep}
                    onChange={(e) => handleStepChange(fineStep, parseFloat(e.target.value) || 10.0)}
                    style={{
                      width: '100%',
                      padding: '5px 8px',
                      backgroundColor: 'var(--bg-base)',
                      border: '1px solid var(--border-subtle)',
                      borderRadius: 4,
                      color: '#fff',
                      fontSize: 12,
                      fontWeight: 600,
                    }}
                  />
                  <span style={{ fontSize: 11, color: 'var(--text-tertiary)' }}>mm</span>
                </div>
              </div>
            </div>

            {/* Advance to next point button */}
            <button
              onClick={() => {
                const cur = activePt?.id || 1;
                const next = cur >= (manualGrid?.total_points || 20) ? 1 : cur + 1;
                onSendCommand({ action: 'manual_grid_select_point', point_id: next });
              }}
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                gap: 6,
                padding: '8px 12px',
                backgroundColor: 'rgba(255, 255, 255, 0.06)',
                border: '1px solid var(--border-subtle)',
                borderRadius: 6,
                color: '#fff',
                fontSize: 12,
                fontWeight: 600,
                cursor: 'pointer',
                marginTop: 6,
              }}
            >
              ثبت و نقطهٔ بعدی (Enter)
              <ArrowRight size={14} />
            </button>
          </div>

          {/* Quick Help / Shortcuts Accordion */}
          <div
            style={{
              padding: 12,
              backgroundColor: 'var(--bg-surface)',
              border: '1px solid var(--border-subtle)',
              borderRadius: 8,
              fontSize: 11,
              color: 'var(--text-secondary)',
            }}
          >
            <div
              onClick={() => setShowHelp(!showHelp)}
              style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', cursor: 'pointer', fontWeight: 600, color: '#fff' }}
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                <HelpCircle size={14} color="var(--accent-cyan)" />
                راهنمای کلیدها و جریان کار
              </div>
              <span style={{ fontSize: 10, color: 'var(--text-tertiary)' }}>{showHelp ? 'بستن ▲' : 'مشاهده ▼'}</span>
            </div>
            {showHelp && (
              <ul style={{ margin: '8px 0 0 0', paddingRight: 16, lineHeight: 1.6, fontSize: 11 }}>
                <li><b>کلیک روی هر هدف:</b> انتخاب نقطه برای تنظیم</li>
                <li><b>کلیدهای جهت‌دار:</b> حرکت نشانگر اصلاح‌شده در جهت دلخواه</li>
                <li><b>Shift + Arrow:</b> حرکت با گام درشت ({coarseStep} mm)</li>
                <li><b>Space:</b> ثبت و قفل کردن نمونهٔ استخراج‌شده</li>
                <li><b>Enter:</b> تایید نقطه و رفتن به نقطهٔ بعدی</li>
                <li><b>Tab / Shift+Tab:</b> حرکت بین اهداف</li>
                <li><b>درونیابی پیوسته:</b> اصلاح بین نقاط به صورت نرم و بدون پرش اعمال می‌شود</li>
              </ul>
            )}
          </div>
        </div>
      </div>

      {/* Bottom Grid Overview Matrix (20 Targets Summary Table) */}
      <div
        style={{
          padding: 16,
          backgroundColor: 'var(--bg-surface)',
          border: '1px solid var(--border-subtle)',
          borderRadius: 8,
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 12 }}>
          <h3 style={{ fontSize: 13, fontWeight: 700, color: '#fff', margin: 0 }}>
            وضعیت ۲۰ نقطهٔ شبکه (۵ ستون × ۴ ردیف)
          </h3>
          <span style={{ fontSize: 11, color: 'var(--text-secondary)' }}>
            نقاط تنظیم‌شده: {points.filter((p) => Math.abs(p.dx_mm) > 0.05 || Math.abs(p.dy_mm) > 0.05).length} از ۲۰
          </span>
        </div>

        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(5, 1fr)', gap: 8 }}>
          {points.map((p) => {
            const isSel = p.id === activePt?.id;
            const hasOff = Math.abs(p.dx_mm) > 0.05 || Math.abs(p.dy_mm) > 0.05;
            return (
              <div
                key={p.id}
                onClick={() => onSendCommand({ action: 'manual_grid_select_point', point_id: p.id })}
                style={{
                  padding: '8px 10px',
                  backgroundColor: isSel ? 'rgba(0, 229, 255, 0.12)' : 'var(--bg-base)',
                  border: `1px solid ${isSel ? 'var(--accent-cyan)' : hasOff ? '#2dd4bf' : 'var(--border-subtle)'}`,
                  borderRadius: 6,
                  cursor: 'pointer',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  transition: 'all 0.15s ease',
                }}
              >
                <div>
                  <div style={{ fontSize: 11, fontWeight: isSel ? 700 : 600, color: isSel ? '#00e5ff' : '#fff' }}>
                    {p.name}
                  </div>
                  <div style={{ fontSize: 10, color: hasOff ? '#10b981' : 'var(--text-tertiary)', fontFamily: 'monospace', marginTop: 2 }}>
                    {hasOff ? `dx:${p.dx_mm >= 0 ? '+' : ''}${p.dx_mm.toFixed(0)} dy:${p.dy_mm >= 0 ? '+' : ''}${p.dy_mm.toFixed(0)}` : 'بدون اصلاح'}
                  </div>
                </div>
                {p.captured && (
                  <div style={{ width: 6, height: 6, borderRadius: '50%', backgroundColor: '#10b981' }} title="نمونه ثبت شده" />
                )}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
};

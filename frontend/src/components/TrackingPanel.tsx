import React, { useState, useEffect, useRef, useCallback } from 'react';
import { Sliders, Target, Activity, RotateCcw } from 'lucide-react';
import { AppConfig, LidarState, FilterConfig, TrackerConfig } from '../types';
import {
  SliderField,
  NumericField,
  SelectField,
  ToggleField,
  SectionPanel,
} from './ui/Controls';
import { ParamTooltip } from './ui/Tooltip';

interface Props {
  config: AppConfig;
  state: LidarState | null;
  onUpdateConfig: (newConfig: AppConfig) => void;
  onSendCommand: (cmd: Record<string, any>) => void;
}

type TrackingSection = 'filters' | 'clustering' | 'estimator';

export const TrackingPanel: React.FC<Props> = ({
  config,
  state,
  onUpdateConfig,
}) => {
  const [section, setSection] = useState<TrackingSection>('filters');
  const containerRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [canvasSize, setCanvasSize] = useState({ width: 640, height: 480 });

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const ro = new ResizeObserver((entries) => {
      for (const entry of entries) {
        setCanvasSize({
          width: Math.max(320, Math.floor(entry.contentRect.width)),
          height: Math.max(300, Math.floor(entry.contentRect.height)),
        });
      }
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const updateFiltering = (partial: Partial<FilterConfig>) => {
    const next = { ...config.filtering, ...partial };
    // Enforce valid min < max range invariant smoothly
    if (next.max_distance_m <= next.min_distance_m) {
      if (partial.min_distance_m !== undefined) {
        next.max_distance_m = Number((next.min_distance_m + 0.25).toFixed(2));
      } else {
        next.min_distance_m = Math.max(0.02, Number((next.max_distance_m - 0.25).toFixed(2)));
      }
    }
    onUpdateConfig({ ...config, filtering: next });
  };

  const updateTracker = (partial: Partial<TrackerConfig>) => {
    const next: TrackerConfig = { ...config.tracker, ...partial };
    if (partial.hand_touch_mode !== undefined) {
      next.touch_anchor_mode = partial.hand_touch_mode;
    }
    onUpdateConfig({ ...config, tracker: next });
  };

  // === Live Tracking Radar Canvas ===
  const drawRadar = useCallback(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const dpr = window.devicePixelRatio || 1;
    const w = canvasSize.width;
    const h = canvasSize.height;
    if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
    }

    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.fillStyle = '#111316';
    ctx.fillRect(0, 0, w, h);

    const cal = config.calibration;
    const halfW =
      cal.zone_shape === 'RECTANGLE'
        ? Math.max(Math.abs(cal.rect_min_x), Math.abs(cal.rect_max_x), 1.0)
        : Math.max(Math.abs(cal.circle_center_x) + cal.circle_radius, 1.0);
    const halfH =
      cal.zone_shape === 'RECTANGLE'
        ? Math.max(Math.abs(cal.rect_min_y), Math.abs(cal.rect_max_y), 1.0)
        : Math.max(Math.abs(cal.circle_center_y) + cal.circle_radius, 1.0);

    const scale = Math.min((w - 80) / (halfW * 2), (h - 80) / (halfH * 2));
    const cx = w / 2;
    const cy = h / 2;
    const toX = (mX: number) => cx + mX * scale;
    const toY = (mY: number) => cy - mY * scale;

    // 0.5m grid
    const span = Math.ceil(Math.max(halfW, halfH)) + 2;
    for (let g = -span; g <= span; g += 0.5) {
      const gx = toX(g);
      const gy = toY(g);
      ctx.strokeStyle = Math.abs(g - Math.round(g)) < 1e-6 ? 'rgba(255,255,255,0.08)' : 'rgba(255,255,255,0.03)';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(gx, 0);
      ctx.lineTo(gx, h);
      ctx.moveTo(0, gy);
      ctx.lineTo(w, gy);
      ctx.stroke();
    }

    // Zone boundary
    ctx.strokeStyle = '#3FB950';
    ctx.lineWidth = 1.25;
    ctx.setLineDash([5, 4]);
    if (cal.zone_shape === 'RECTANGLE') {
      const x1 = toX(Math.min(cal.rect_min_x, cal.rect_max_x));
      const x2 = toX(Math.max(cal.rect_min_x, cal.rect_max_x));
      const y1 = toY(Math.max(cal.rect_min_y, cal.rect_max_y));
      const y2 = toY(Math.min(cal.rect_min_y, cal.rect_max_y));
      ctx.strokeRect(x1, y1, x2 - x1, y2 - y1);
    } else {
      ctx.beginPath();
      ctx.arc(toX(cal.circle_center_x), toY(cal.circle_center_y), cal.circle_radius * scale, 0, Math.PI * 2);
      ctx.stroke();
    }
    ctx.setLineDash([]);

    // Sensor origin marker
    const sx = toX(config.sensor.sensor_x_m);
    const sy = toY(config.sensor.sensor_y_m);
    ctx.fillStyle = '#0696D7';
    ctx.fillRect(sx - 4, sy - 4, 8, 8);

    // Filtered scan points
    if (state?.points) {
      for (const p of state.points) {
        const pX = Array.isArray(p) ? p[0] : p.x;
        const pY = Array.isArray(p) ? p[1] : p.y;
        const inZone = Array.isArray(p) ? Boolean(p[3]) : Boolean(p.in_zone);
        ctx.fillStyle = inZone ? '#6AD279' : 'rgba(169,177,188,0.28)';
        ctx.fillRect(toX(pX) - 1.5, toY(pY) - 1.5, 3, 3);
      }
    }

    // Hand Observation (Wrist vs Fingertip vs Active Anchor)
    if (state?.hand_observation) {
      const ho = state.hand_observation;
      const wx = toX(ho.wrist[0]);
      const wy = toY(ho.wrist[1]);
      const fx = toX(ho.fingertip[0]);
      const fy = toY(ho.fingertip[1]);

      ctx.strokeStyle = 'rgba(210, 153, 34, 0.5)';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(wx, wy);
      ctx.lineTo(fx, fy);
      ctx.stroke();

      ctx.fillStyle = '#D29922';
      ctx.beginPath();
      ctx.arc(wx, wy, 4, 0, Math.PI * 2);
      ctx.fill();

      ctx.fillStyle = '#58BBE8';
      ctx.beginPath();
      ctx.arc(fx, fy, 4, 0, Math.PI * 2);
      ctx.fill();
    }

    // Active Tracks + Clustering Radius Ring + Velocity Vector
    const clusterRadiusPx =
      (config.tracker.use_dbscan ? config.tracker.dbscan_epsilon_m : config.tracker.cluster_distance_m) * scale;
    const assocRadiusPx = config.tracker.association_max_distance_m * scale;

    if (state?.tracks) {
      for (const t of state.tracks) {
        if (t.state === 'LOST') continue;
        const tx = toX(t.x);
        const ty = toY(t.y);

        // Raw pre-filter dot if available
        if (Number.isFinite(t.raw_x) && Number.isFinite(t.raw_y)) {
          ctx.fillStyle = '#E5534B';
          ctx.fillRect(toX(t.raw_x) - 2, toY(t.raw_y) - 2, 4, 4);
        }

        // Clustering radius visualization
        ctx.strokeStyle = 'rgba(6, 150, 215, 0.25)';
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.arc(tx, ty, Math.max(6, clusterRadiusPx), 0, Math.PI * 2);
        ctx.stroke();

        // Track ring
        ctx.strokeStyle = t.state === 'ACTIVE' ? '#0696D7' : '#D29922';
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.arc(tx, ty, 8, 0, Math.PI * 2);
        ctx.stroke();

        // Velocity vector (scaled 0.25s lookahead)
        ctx.strokeStyle = '#ECEFF4';
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        ctx.moveTo(tx, ty);
        ctx.lineTo(tx + t.vx * 0.25 * scale, ty - t.vy * 0.25 * scale);
        ctx.stroke();

        ctx.fillStyle = '#ECEFF4';
        ctx.font = '600 10.5px "JetBrains Mono", monospace';
        ctx.fillText(
          `#${t.id} [${t.state}] conf:${Math.round(t.confidence * 100)}% v:${t.speed.toFixed(2)}m/s`,
          tx + 12,
          ty + 4
        );
      }
    }

    // Association gate legend scale bar in bottom right
    ctx.strokeStyle = 'rgba(255,255,255,0.22)';
    ctx.setLineDash([2, 3]);
    ctx.beginPath();
    ctx.arc(w - 50, h - 50, Math.min(34, assocRadiusPx * 0.35), 0, Math.PI * 2);
    ctx.stroke();
    ctx.setLineDash([]);
  }, [canvasSize, config, state]);

  useEffect(() => {
    drawRadar();
  }, [drawRadar]);

  const fs = state?.filter_stats;
  const rawCount = fs?.raw_count ?? fs?.total_raw ?? 0;
  const passedCount = fs?.valid_count ?? fs?.passed ?? 0;
  const rangeRejected =
    fs?.rejected_range ??
    (fs?.rejected_distance ?? 0) + (fs?.rejected_near_noise ?? 0) + (fs?.rejected_invalid ?? 0);
  const roiRejected = fs?.rejected_angular_roi ?? fs?.rejected_roi ?? 0;
  const zoneRejected = fs?.rejected_outside_zone ?? fs?.rejected_zone ?? 0;
  const totalRaw = Math.max(1, rawCount);

  return (
    <div className="h-full grid grid-cols-12 gap-3 min-h-0">
      {/* Left Inspector Controls */}
      <div className="col-span-12 lg:col-span-5 xl:col-span-4 flex flex-col min-h-0 gap-2.5">
        <div className="grid grid-cols-3 gap-1.5 bg-[#1C1F24] p-1.5 border border-[#2C313A] rounded-[4px] shrink-0">
          {[
            { id: 'filters' as const, label: 'Filters & ROI', icon: Sliders },
            { id: 'clustering' as const, label: 'Clustering & Hand', icon: Target },
            { id: 'estimator' as const, label: 'Kalman & Predictor', icon: Activity },
          ].map((tab) => {
            const Icon = tab.icon;
            const active = section === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => setSection(tab.id)}
                className={`flex items-center justify-center gap-1.5 px-2 py-1.5 rounded-[3px] text-[11px] font-medium border transition-colors cursor-pointer ${
                  active
                    ? 'bg-[#1D2D38] border-[#0696D7] text-[#ECEFF4]'
                    : 'bg-[#171A1E] border-[#2C313A] text-[#A9B1BC] hover:border-[#424955]'
                }`}
              >
                <Icon className={`w-3.5 h-3.5 shrink-0 ${active ? 'text-[#0696D7]' : 'text-[#707A88]'}`} />
                <span className="truncate">{tab.label}</span>
              </button>
            );
          })}
        </div>

        <div className="flex-1 min-h-0 overflow-y-auto space-y-3 pr-1">
          {section === 'filters' && (
            <>
              <SectionPanel title="Range & Reflectivity Gate">
                <div className="grid grid-cols-2 gap-2.5">
                  <NumericField
                    specKey="filtering.min_distance_m"
                    value={config.filtering.min_distance_m}
                    decimals={2}
                    onCommit={(v) => updateFiltering({ min_distance_m: v })}
                  />
                  <NumericField
                    specKey="filtering.max_distance_m"
                    value={config.filtering.max_distance_m}
                    decimals={2}
                    onCommit={(v) => updateFiltering({ max_distance_m: v })}
                  />
                </div>
                <SliderField
                  specKey="filtering.min_intensity"
                  value={config.filtering.min_intensity}
                  onChange={(v) => updateFiltering({ min_intensity: Math.round(v) })}
                />
                <ToggleField
                  specKey="filtering.near_noise_filter"
                  checked={config.filtering.near_noise_filter}
                  onChange={(v) => updateFiltering({ near_noise_filter: v })}
                />
                <NumericField
                  specKey="filtering.max_scan_age_sec"
                  value={config.filtering.max_scan_age_sec}
                  decimals={2}
                  onCommit={(v) => updateFiltering({ max_scan_age_sec: v })}
                />
              </SectionPanel>

              <SectionPanel title="Angular ROI Mask">
                <ToggleField
                  specKey="filtering.enable_angular_roi"
                  checked={config.filtering.enable_angular_roi}
                  onChange={(v) => updateFiltering({ enable_angular_roi: v })}
                />
                <div className="grid grid-cols-2 gap-2.5">
                  <NumericField
                    specKey="filtering.angle_min_deg"
                    disabled={!config.filtering.enable_angular_roi}
                    value={config.filtering.angle_min_deg}
                    decimals={1}
                    onCommit={(v) => updateFiltering({ angle_min_deg: v })}
                  />
                  <NumericField
                    specKey="filtering.angle_max_deg"
                    disabled={!config.filtering.enable_angular_roi}
                    value={config.filtering.angle_max_deg}
                    decimals={1}
                    onCommit={(v) => updateFiltering({ angle_max_deg: v })}
                  />
                </div>
              </SectionPanel>

              <SectionPanel title="Spatial Ray Continuity">
                <ToggleField
                  specKey="filtering.enable_distance_continuity_filter"
                  checked={config.filtering.enable_distance_continuity_filter}
                  onChange={(v) => updateFiltering({ enable_distance_continuity_filter: v })}
                />
                <SliderField
                  specKey="filtering.max_distance_jump_m"
                  disabled={!config.filtering.enable_distance_continuity_filter}
                  value={config.filtering.max_distance_jump_m}
                  onChange={(v) => updateFiltering({ max_distance_jump_m: v })}
                />
              </SectionPanel>
            </>
          )}

          {section === 'clustering' && (
            <>
              <SectionPanel title="Multi-Scale Spatial Clustering">
                <SelectField
                  specKey="tracker.clustering_mode"
                  value={config.tracker.clustering_mode || 'ABD_POLAR_HYBRID'}
                  options={[
                    { value: 'ABD_POLAR_HYBRID', label: 'ABD Polar Hybrid (1m–15m LED Walls)' },
                    { value: 'DBSCAN_GRID', label: 'DBSCAN Grid (Fixed Density)' },
                    { value: 'BFS_GRID', label: 'BFS Connected Grid' },
                  ]}
                  onChange={(v) =>
                    updateTracker({
                      clustering_mode: v as 'ABD_POLAR_HYBRID' | 'DBSCAN_GRID' | 'BFS_GRID',
                      use_abd_clustering: v === 'ABD_POLAR_HYBRID',
                      use_dbscan: v === 'DBSCAN_GRID',
                    })
                  }
                />
                {(config.tracker.clustering_mode || 'ABD_POLAR_HYBRID') === 'ABD_POLAR_HYBRID' ? (
                  <div className="grid grid-cols-2 gap-2.5">
                    <NumericField
                      specKey="tracker.abd_lambda_deg"
                      value={config.tracker.abd_lambda_deg ?? 12.0}
                      decimals={1}
                      onCommit={(v) => updateTracker({ abd_lambda_deg: v })}
                    />
                    <NumericField
                      specKey="tracker.cluster_distance_m"
                      value={config.tracker.cluster_distance_m}
                      decimals={3}
                      onCommit={(v) => updateTracker({ cluster_distance_m: v })}
                    />
                  </div>
                ) : config.tracker.use_dbscan ? (
                  <div className="grid grid-cols-2 gap-2.5">
                    <NumericField
                      specKey="tracker.dbscan_epsilon_m"
                      value={config.tracker.dbscan_epsilon_m}
                      decimals={3}
                      onCommit={(v) => updateTracker({ dbscan_epsilon_m: v })}
                    />
                    <NumericField
                      specKey="tracker.dbscan_min_samples"
                      value={config.tracker.dbscan_min_samples}
                      decimals={0}
                      onCommit={(v) => updateTracker({ dbscan_min_samples: Math.round(v) })}
                    />
                  </div>
                ) : (
                  <NumericField
                    specKey="tracker.cluster_distance_m"
                    value={config.tracker.cluster_distance_m}
                    decimals={3}
                    onCommit={(v) => updateTracker({ cluster_distance_m: v })}
                  />
                )}

                <div className="grid grid-cols-2 gap-2.5">
                  <NumericField
                    specKey="tracker.min_cluster_points"
                    value={config.tracker.min_cluster_points}
                    decimals={0}
                    onCommit={(v) => updateTracker({ min_cluster_points: Math.round(v) })}
                  />
                  <NumericField
                    specKey="tracker.max_cluster_radius_m"
                    value={config.tracker.max_cluster_radius_m}
                    decimals={2}
                    onCommit={(v) => updateTracker({ max_cluster_radius_m: v })}
                  />
                </div>
                <ToggleField
                  specKey="tracker.adaptive_clustering_enabled"
                  checked={config.tracker.adaptive_clustering_enabled}
                  onChange={(v) => updateTracker({ adaptive_clustering_enabled: v })}
                />
                <div className="grid grid-cols-2 gap-2">
                  <ToggleField
                    specKey="tracker.far_single_point_enabled"
                    label="Far 1-Pt (>4.5m)"
                    checked={Boolean(config.tracker.far_single_point_enabled)}
                    onChange={(v) => updateTracker({ far_single_point_enabled: v })}
                  />
                  <ToggleField
                    specKey="tracker.confidence_instant_confirm"
                    label="Instant TouchDown"
                    checked={config.tracker.confidence_instant_confirm ?? true}
                    onChange={(v) => updateTracker({ confidence_instant_confirm: v })}
                  />
                </div>
              </SectionPanel>

              <SectionPanel title="Hand Anchor & Centroid Conditioning">
                <SelectField
                  specKey="tracker.hand_touch_mode"
                  value={config.tracker.hand_touch_mode || 'WRIST_CENTROID'}
                  options={[
                    { value: 'WRIST_CENTROID', label: 'Wrist / Palm Centroid (Most Stable)' },
                    { value: 'FINGERTIP', label: 'Leading Fingertip (Closest Reach)' },
                  ]}
                  onChange={(v) =>
                    updateTracker({ hand_touch_mode: v as 'WRIST_CENTROID' | 'FINGERTIP' })
                  }
                />

                <div className="grid grid-cols-2 gap-2.5">
                  <NumericField
                    specKey="tracker.finger_cluster_distance_m"
                    value={config.tracker.finger_cluster_distance_m}
                    decimals={3}
                    onCommit={(v) => updateTracker({ finger_cluster_distance_m: v })}
                  />
                  <NumericField
                    specKey="tracker.hand_cluster_merge_distance_m"
                    value={config.tracker.hand_cluster_merge_distance_m}
                    decimals={3}
                    onCommit={(v) => updateTracker({ hand_cluster_merge_distance_m: v })}
                  />
                  <NumericField
                    specKey="tracker.min_hand_points"
                    value={config.tracker.min_hand_points}
                    decimals={0}
                    onCommit={(v) => updateTracker({ min_hand_points: Math.round(v) })}
                  />
                  <NumericField
                    specKey="tracker.max_hand_spread_m"
                    value={config.tracker.max_hand_spread_m}
                    decimals={2}
                    onCommit={(v) => updateTracker({ max_hand_spread_m: v })}
                  />
                </div>

                <div className="grid grid-cols-2 gap-2">
                  <ToggleField
                    specKey="tracker.use_trimmed_mean"
                    label="Trimmed Mean"
                    checked={config.tracker.use_trimmed_mean}
                    onChange={(v) => updateTracker({ use_trimmed_mean: v })}
                  />
                  <ToggleField
                    specKey="tracker.intensity_weighting"
                    label="Intensity Weight"
                    checked={config.tracker.intensity_weighting}
                    onChange={(v) => updateTracker({ intensity_weighting: v })}
                  />
                </div>
              </SectionPanel>
            </>
          )}

          {section === 'estimator' && (
            <>
              <SectionPanel title="Fast-Hand Kinematics & Streaming Sectors">
                <SelectField
                  specKey="tracker.filter_mode"
                  value={config.tracker.filter_mode || 'ADAPTIVE_KALMAN_ONE_EURO'}
                  options={[
                    { value: 'ADAPTIVE_KALMAN_ONE_EURO', label: 'NIS Kalman + 1€ Hybrid (Zero Lag)' },
                    { value: 'ONE_EURO', label: '1€ Adaptive Filter' },
                    { value: 'KALMAN', label: 'Constant-Velocity Kalman' },
                    { value: 'DEMA', label: 'DEMA Double Exponential' },
                  ]}
                  onChange={(v) =>
                    updateTracker({
                      filter_mode: v as 'ADAPTIVE_KALMAN_ONE_EURO' | 'KALMAN' | 'ONE_EURO' | 'DEMA',
                      use_kalman_filter: v === 'ADAPTIVE_KALMAN_ONE_EURO' || v === 'KALMAN',
                    })
                  }
                />

                <div className="grid grid-cols-2 gap-2.5">
                  <NumericField
                    specKey="tracker.one_euro_min_cutoff"
                    value={config.tracker.one_euro_min_cutoff ?? 1.6}
                    decimals={2}
                    onCommit={(v) => updateTracker({ one_euro_min_cutoff: v })}
                  />
                  <NumericField
                    specKey="tracker.one_euro_beta"
                    value={config.tracker.one_euro_beta ?? 0.06}
                    decimals={3}
                    onCommit={(v) => updateTracker({ one_euro_beta: v })}
                  />
                </div>

                <div className="pt-2 border-t border-[#2C313A] space-y-2">
                  <ToggleField
                    specKey="tracker.streaming_sector_mode"
                    checked={config.tracker.streaming_sector_mode ?? true}
                    onChange={(v) => updateTracker({ streaming_sector_mode: v })}
                  />
                  <NumericField
                    specKey="tracker.sector_flush_deg"
                    disabled={!(config.tracker.streaming_sector_mode ?? true)}
                    value={config.tracker.sector_flush_deg ?? 28.0}
                    decimals={0}
                    onCommit={(v) => updateTracker({ sector_flush_deg: v })}
                  />
                </div>

                <SliderField
                  specKey="tracker.smoothing_factor"
                  value={config.tracker.smoothing_factor}
                  onChange={(v) => updateTracker({ smoothing_factor: v })}
                />
                <ToggleField
                  specKey="tracker.adaptive_deadzone_enabled"
                  checked={config.tracker.adaptive_deadzone_enabled}
                  onChange={(v) => updateTracker({ adaptive_deadzone_enabled: v })}
                />
                <div className="grid grid-cols-2 gap-2.5">
                  <NumericField
                    specKey="tracker.deadzone_base_m"
                    disabled={!config.tracker.adaptive_deadzone_enabled}
                    value={config.tracker.deadzone_base_m}
                    decimals={4}
                    onCommit={(v) => updateTracker({ deadzone_base_m: v })}
                  />
                  <NumericField
                    specKey="tracker.deadzone_velocity_scale"
                    disabled={!config.tracker.adaptive_deadzone_enabled}
                    value={config.tracker.deadzone_velocity_scale}
                    decimals={2}
                    onCommit={(v) => updateTracker({ deadzone_velocity_scale: v })}
                  />
                </div>
              </SectionPanel>

              <SectionPanel title="NIS Kalman & Latency Compensation">
                <ToggleField
                  specKey="tracker.nis_adaptive_q"
                  checked={config.tracker.nis_adaptive_q ?? true}
                  onChange={(v) => updateTracker({ nis_adaptive_q: v })}
                />
                <div className="grid grid-cols-2 gap-2.5">
                  <NumericField
                    specKey="tracker.kalman_process_noise"
                    value={config.tracker.kalman_process_noise}
                    decimals={2}
                    onCommit={(v) => updateTracker({ kalman_process_noise: v })}
                  />
                  <NumericField
                    specKey="tracker.kalman_fast_process_noise"
                    disabled={!(config.tracker.nis_adaptive_q ?? true)}
                    value={config.tracker.kalman_fast_process_noise ?? 22.0}
                    decimals={1}
                    onCommit={(v) => updateTracker({ kalman_fast_process_noise: v })}
                  />
                </div>
                <NumericField
                  specKey="tracker.kalman_measurement_noise"
                  value={config.tracker.kalman_measurement_noise}
                  decimals={4}
                  onCommit={(v) => updateTracker({ kalman_measurement_noise: v })}
                />
                <ToggleField
                  specKey="tracker.kalman_adaptive_r"
                  checked={config.tracker.kalman_adaptive_r}
                  onChange={(v) => updateTracker({ kalman_adaptive_r: v })}
                />

                <div className="pt-2 border-t border-[#2C313A] space-y-2">
                  <ToggleField
                    specKey="tracker.prediction_enabled"
                    checked={config.tracker.prediction_enabled}
                    onChange={(v) => updateTracker({ prediction_enabled: v })}
                  />
                  <div className="grid grid-cols-2 gap-2.5">
                    <NumericField
                      specKey="tracker.prediction_horizon_ms"
                      label="Horizon"
                      unit="ms"
                      disabled={!config.tracker.prediction_enabled}
                      value={config.tracker.prediction_horizon_ms}
                      decimals={0}
                      onCommit={(v) => updateTracker({ prediction_horizon_ms: v })}
                    />
                    <NumericField
                      specKey="tracker.max_predict_displacement_mm"
                      label="Max Disp."
                      unit="mm"
                      disabled={!config.tracker.prediction_enabled}
                      value={config.tracker.max_predict_displacement_mm}
                      decimals={0}
                      onCommit={(v) => updateTracker({ max_predict_displacement_mm: v })}
                    />
                  </div>
                  <NumericField
                    specKey="tracker.prediction_velocity_deadband_mps"
                    disabled={!config.tracker.prediction_enabled}
                    value={config.tracker.prediction_velocity_deadband_mps}
                    decimals={2}
                    onCommit={(v) => updateTracker({ prediction_velocity_deadband_mps: v })}
                  />
                </div>

                <div className="pt-2 border-t border-[#2C313A] space-y-2">
                  <ToggleField
                    specKey="tracker.enable_latency_compensation"
                    checked={config.tracker.enable_latency_compensation}
                    onChange={(v) => updateTracker({ enable_latency_compensation: v })}
                  />
                  <div className="grid grid-cols-2 gap-2.5">
                    <NumericField
                      specKey="tracker.max_extrapolation_ms"
                      disabled={!config.tracker.enable_latency_compensation}
                      value={config.tracker.max_extrapolation_ms}
                      decimals={0}
                      onCommit={(v) => updateTracker({ max_extrapolation_ms: v })}
                    />
                    <NumericField
                      specKey="tracker.min_speed_for_prediction"
                      disabled={!config.tracker.enable_latency_compensation}
                      value={config.tracker.min_speed_for_prediction}
                      decimals={2}
                      onCommit={(v) => updateTracker({ min_speed_for_prediction: v })}
                    />
                  </div>
                </div>
              </SectionPanel>

              <SectionPanel title="Track Association & Lifecycle">
                <div className="grid grid-cols-2 gap-2.5">
                  <NumericField
                    specKey="tracker.association_max_distance_m"
                    value={config.tracker.association_max_distance_m}
                    decimals={2}
                    onCommit={(v) => updateTracker({ association_max_distance_m: v })}
                  />
                  <NumericField
                    specKey="tracker.jump_threshold_m"
                    value={config.tracker.jump_threshold_m}
                    decimals={2}
                    onCommit={(v) => updateTracker({ jump_threshold_m: v })}
                  />
                  <NumericField
                    specKey="tracker.confirmation_frames"
                    value={config.tracker.confirmation_frames}
                    decimals={0}
                    onCommit={(v) => updateTracker({ confirmation_frames: Math.round(v) })}
                  />
                  <NumericField
                    specKey="tracker.max_missed_frames"
                    value={config.tracker.max_missed_frames}
                    decimals={0}
                    onCommit={(v) => updateTracker({ max_missed_frames: Math.round(v) })}
                  />
                  <NumericField
                    specKey="tracker.lost_timeout_sec"
                    value={config.tracker.lost_timeout_sec}
                    decimals={2}
                    onCommit={(v) => updateTracker({ lost_timeout_sec: v })}
                  />
                  <NumericField
                    specKey="tracker.dwell_time_trigger_sec"
                    value={config.tracker.dwell_time_trigger_sec}
                    decimals={1}
                    onCommit={(v) => updateTracker({ dwell_time_trigger_sec: v })}
                  />
                </div>
                <SliderField
                  specKey="tracker.min_tracking_confidence"
                  value={config.tracker.min_tracking_confidence}
                  onChange={(v) => updateTracker({ min_tracking_confidence: v })}
                />
              </SectionPanel>
            </>
          )}
        </div>
      </div>

      {/* Right Radar + Live Filter Rejection Telemetry */}
      <div className="col-span-12 lg:col-span-7 xl:col-span-8 flex flex-col gap-3 min-h-0">
        {/* Filter Rejection Bar */}
        <div className="cad-panel p-3 shrink-0">
          <div className="flex items-center justify-between gap-2 mb-2">
            <span className="text-[11px] font-semibold uppercase tracking-[0.06em] text-[#ECEFF4]">
              Real-Time Point Rejection Funnel
            </span>
            <div className="flex items-center gap-3 text-[11px] font-mono">
              <span className="text-[#A9B1BC]">RAW: {rawCount}</span>
              <span className="text-[#6AD279]">
                PASSED: {passedCount} ({Math.round((passedCount / totalRaw) * 100)}%)
              </span>
              <span className="text-[#58BBE8]">
                LIVE TRACKS: {state?.tracks?.filter((t) => t.state !== 'LOST').length ?? 0}
              </span>
            </div>
          </div>

          <div className="grid grid-cols-3 sm:grid-cols-6 gap-2 text-[10.5px] font-mono">
            {[
              { label: 'Range Drop', val: rangeRejected, color: '#D29922' },
              { label: 'Intensity', val: fs?.rejected_intensity ?? 0, color: '#D29922' },
              { label: 'Angle ROI', val: roiRejected, color: '#0696D7' },
              { label: 'Continuity', val: fs?.rejected_continuity ?? 0, color: '#E5534B' },
              { label: 'Background', val: fs?.rejected_background ?? 0, color: '#A9B1BC' },
              { label: 'Zone Clip', val: zoneRejected, color: '#707A88' },
            ].map((item) => (
              <div key={item.label} className="cad-inset px-2 py-1.5">
                <div className="text-[#707A88] truncate">{item.label}</div>
                <div className="font-semibold text-[12px]" style={{ color: item.val > 0 ? item.color : '#5A6474' }}>
                  {item.val}
                </div>
              </div>
            ))}
          </div>
        </div>

        {/* Live 2D Radar Viewport */}
        <div className="flex-1 min-h-[280px] cad-panel flex flex-col">
          <div className="px-3.5 py-2 border-b border-[#2C313A] bg-[#20242B] flex items-center justify-between rounded-t-[4px]">
            <span className="text-[11.5px] font-semibold uppercase tracking-[0.06em] text-[#ECEFF4]">
              2D Cluster & Velocity Radar (Physical Stage Space)
            </span>
            <ParamTooltip title="Hand Anchor Summary" description="Shows smoothed track output vs raw cluster centroid & wrist/fingertip anchor.">
              <span className="text-[11px] font-mono text-[#A9B1BC]">
                Anchor: <strong className="text-[#58BBE8]">{config.tracker.hand_touch_mode}</strong> | Engine:{' '}
                <strong className="text-[#ECEFF4]">{config.tracker.filter_mode || config.tracker.filter_type}</strong>
              </span>
            </ParamTooltip>
          </div>
          <div ref={containerRef} className="relative flex-1 min-h-0 overflow-hidden bg-[#111316]">
            <canvas ref={canvasRef} className="block w-full h-full" />
            <div className="absolute bottom-2.5 left-2.5 flex flex-wrap gap-3 px-2.5 py-1 bg-[#171A1F]/90 border border-[#2C313A] rounded-[3px] text-[10.5px] font-mono text-[#A9B1BC]">
              <span className="flex items-center gap-1.5">
                <span className="w-2 h-2 bg-[#E5534B] inline-block" /> Raw Centroid
              </span>
              <span className="flex items-center gap-1.5">
                <span className="w-2.5 h-2.5 rounded-full border border-[#0696D7] inline-block" /> Filtered Track
              </span>
              <span className="flex items-center gap-1.5">
                <span className="w-2 h-2 rounded-full bg-[#D29922] inline-block" /> Wrist
              </span>
              <span className="flex items-center gap-1.5">
                <span className="w-2 h-2 rounded-full bg-[#58BBE8] inline-block" /> Fingertip
              </span>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};

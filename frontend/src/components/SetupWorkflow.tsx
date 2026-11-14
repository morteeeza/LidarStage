import React, { useState, useRef, useEffect } from 'react';
import { AppConfig, LidarState, PortInfo } from '../types';
import {
  Radio,
  RefreshCw,
  Zap,
  Power,
  PowerOff,
  Monitor,
  Move,
  RotateCw,
  Sliders,
  CheckCircle2,
  AlertTriangle,
  ArrowRight,
  ArrowLeft,
  Eye,
  SlidersHorizontal,
  Compass,
  Layers,
  Activity,
  Maximize2,
  Check,
  Flame,
  ZoomIn,
  ZoomOut,
  RotateCcw,
  Crosshair,
} from 'lucide-react';

interface SetupWorkflowProps {
  config: AppConfig | null;
  state: LidarState | null;
  ports: PortInfo[];
  onUpdateConfig: (cfg: AppConfig) => void;
  onSendCommand: (cmd: Record<string, any>) => void;
  onProceedToCalibration: () => void;
}

export const SetupWorkflow: React.FC<SetupWorkflowProps> = ({
  config,
  state,
  ports,
  onUpdateConfig,
  onSendCommand,
  onProceedToCalibration,
}) => {
  // 4 Main Steps: 1 = Hardware/Port, 2 = Display, 3 = Sensor Placement, 4 = Zone & Filter
  const [activeStep, setActiveStep] = useState<1 | 2 | 3 | 4>(1);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const [isDraggingSensor, setIsDraggingSensor] = useState(false);
  const [isRefreshingPorts, setIsRefreshingPorts] = useState(false);

  // Canvas Viewport Pan & Zoom state
  const [zoomFactor, setZoomFactor] = useState<number>(1.0);
  const [panOffset, setPanOffset] = useState<{ x: number; y: number }>({ x: 0, y: 0 });
  const [isPanning, setIsPanning] = useState(false);
  const [panStart, setPanStart] = useState<{ x: number; y: number }>({ x: 0, y: 0 });
  const [draggedZoneHandle, setDraggedZoneHandle] = useState<'TL' | 'TR' | 'BL' | 'BR' | null>(null);

  // Fallback defaults if config is loading
  const serial = config?.serial || {
    port: 'AUTO',
    baudrate: 230400,
    timeout_sec: 1.0,
    auto_reconnect: true,
    min_backoff_sec: 1.0,
    max_backoff_sec: 8.0,
    send_start_command: true,
  };

  const display = config?.display || {
    display_type: 'LED_WALL',
    physical_width: 2.0,
    physical_height: 1.125,
    unit: 'm',
    resolution_width: 1920,
    resolution_height: 1080,
    aspect_ratio: '16:9',
    output_monitor_id: 0,
    window_mode: 'BORDERLESS',
    orientation_deg: 0,
    touch_plane_offset_mm: 120.0,
  };

  const sensor = config?.sensor || {
    mount_position: 'TOP',
    offset_x_m: 0.0,
    offset_y_m: 0.6,
    distance_from_plane_m: 0.05,
    rotation_deg: 180.0,
    sensor_x_m: 0.0,
    sensor_y_m: 0.6,
    sensor_z_m: 0.05,
    sensor_yaw_deg: 180.0,
    orientation: 'PARALLEL',
    scan_direction: 'CLOCKWISE',
    flip_x: false,
    flip_y: false,
    interaction_plane_offset_m: 0.08,
    min_range_m: 0.15,
    max_range_m: 8.0,
  };

  const calibration = config?.calibration || {
    zone_shape: 'RECTANGLE',
    rect_min_x: -1.0,
    rect_max_x: 1.0,
    rect_min_y: -0.56,
    rect_max_y: 0.56,
    circle_center_x: 0.0,
    circle_center_y: 0.0,
    circle_radius: 1.5,
    translation_x: 0.0,
    translation_y: 0.0,
    rotation_deg: 0.0,
    scale_x: 1.0,
    scale_y: 1.0,
    flip_x: false,
    flip_y: false,
    sensor_height_m: 3.0,
  };

  const filtering = config?.filtering || {
    min_distance_m: 0.15,
    max_distance_m: 8.0,
    min_intensity: 15,
    near_noise_filter: true,
  };

  const tracker = config?.tracker || {
    cluster_distance_m: 0.35,
    min_cluster_points: 3,
    max_cluster_radius_m: 0.8,
    smoothing_factor: 0.3,
    max_missed_frames: 5,
    dwell_time_trigger_sec: 1.2,
    hand_cluster_merge_distance_m: 0.16,
    finger_cluster_distance_m: 0.05,
    min_hand_points: 3,
    max_hand_spread_m: 0.22,
    hand_touch_mode: 'FINGERTIP',
    touch_anchor_mode: 'WRIST_CENTROID',
    confirmation_frames: 2,
    lost_timeout_sec: 0.25,
    jump_threshold_m: 0.15,
    dbscan_epsilon_m: 0.08,
    dbscan_min_samples: 3,
    use_dbscan: false,
    adaptive_clustering_enabled: false,
    filter_type: 'DEMA',
    filter_window: 5,
    adaptive_deadzone_enabled: true,
    deadzone_base_m: 0.004,
    deadzone_velocity_scale: 0.5,
  };

  // Updaters
  const updateSerial = (key: string, val: any) => {
    if (!config) return;
    const updatedSerial = { ...serial, [key]: val };
    onUpdateConfig({ ...config, serial: updatedSerial });
  };

  const updateDisplay = (key: string, val: any) => {
    if (!config) return;
    const updatedDisp = { ...display, [key]: val };
    if (key === 'physical_width' || key === 'physical_height') {
      const w = key === 'physical_width' ? val : updatedDisp.physical_width;
      const h = key === 'physical_height' ? val : updatedDisp.physical_height;
      if (w > 0 && h > 0) {
        updatedDisp.aspect_ratio = `${(w / h).toFixed(2)}:1`;
      }
    }
    onUpdateConfig({ ...config, display: updatedDisp });
  };

  const updateSensor = (key: string, val: any) => {
    if (!config) return;
    const updatedSensor = { ...sensor, [key]: val };
    if (key === 'offset_x_m') updatedSensor.sensor_x_m = val;
    if (key === 'sensor_x_m') updatedSensor.offset_x_m = val;
    if (key === 'offset_y_m') updatedSensor.sensor_y_m = val;
    if (key === 'sensor_y_m') updatedSensor.offset_y_m = val;
    if (key === 'rotation_deg') updatedSensor.sensor_yaw_deg = val;
    if (key === 'sensor_yaw_deg') updatedSensor.rotation_deg = val;
    if (key === 'distance_from_plane_m') updatedSensor.sensor_z_m = val;
    if (key === 'sensor_z_m') updatedSensor.distance_from_plane_m = val;

    // Keep calibration flip flags in sync with sensor flips
    const updatedCal = { ...calibration };
    if (key === 'flip_x') updatedCal.flip_x = val;
    if (key === 'flip_y') updatedCal.flip_y = val;

    onUpdateConfig({
      ...config,
      sensor: updatedSensor,
      calibration: updatedCal,
    });
  };

  const updateCalibration = (key: string, val: any) => {
    if (!config) return;
    onUpdateConfig({
      ...config,
      calibration: { ...calibration, [key]: val },
    });
  };

  const updateFiltering = (key: string, val: any) => {
    if (!config) return;
    onUpdateConfig({
      ...config,
      filtering: { ...filtering, [key]: val },
    });
  };

  const updateTracker = (key: string, val: any) => {
    if (!config) return;
    onUpdateConfig({
      ...config,
      tracker: { ...tracker, [key]: val },
    });
  };

  const handleRefreshPorts = () => {
    setIsRefreshingPorts(true);
    onSendCommand({ action: 'list_ports' });
    setTimeout(() => setIsRefreshingPorts(false), 800);
  };

  const handleConnectHardware = (portToUse?: string, baudToUse?: number) => {
    const p = portToUse || serial.port;
    const b = baudToUse || serial.baudrate;
    onSendCommand({
      action: 'connect_serial',
      port: p,
      baudrate: b,
    });
  };

  const handleDisconnectHardware = () => {
    onSendCommand({ action: 'disconnect_serial' });
  };

  const handleSwitchSource = (sourceMode: 'serial' | 'mock' | 'replay') => {
    onSendCommand({ action: 'set_source', source: sourceMode });
  };

  // Convert display dimensions to meters
  const getWidthInMeters = () => {
    if (display.unit === 'mm') return display.physical_width / 1000.0;
    if (display.unit === 'cm') return display.physical_width / 100.0;
    return display.physical_width;
  };

  const getHeightInMeters = () => {
    if (display.unit === 'mm') return display.physical_height / 1000.0;
    if (display.unit === 'cm') return display.physical_height / 100.0;
    return display.physical_height;
  };

  const dispWidthM = getWidthInMeters();
  const dispHeightM = getHeightInMeters();

  // Display Presets
  const applyDisplayPreset = (type: 'LED_WALL' | 'PROJECTOR' | 'MONITOR' | 'MONITOR_72X40' | 'CUSTOM') => {
    if (!config) return;
    if (type === 'MONITOR_72X40') {
      const newDisp = {
        ...display,
        display_type: 'MONITOR',
        physical_width: 72.0,
        physical_height: 40.0,
        unit: 'cm',
        resolution_width: 1920,
        resolution_height: 1080,
        aspect_ratio: '16:9',
      };
      const newSensor = {
        ...sensor,
        mount_position: 'TOP',
        offset_x_m: 0.0,
        offset_y_m: 0.25,
        sensor_x_m: 0.0,
        sensor_y_m: 0.25,
        rotation_deg: 180.0,
        sensor_yaw_deg: 180.0,
        distance_from_plane_m: 0.05,
        sensor_z_m: 0.05,
        flip_x: false,
        flip_y: false,
      };
      const newCal = {
        ...calibration,
        zone_shape: 'RECTANGLE',
        rect_min_x: -0.36,
        rect_max_x: 0.36,
        rect_min_y: -0.20,
        rect_max_y: 0.20,
        rotation_deg: 0.0,
        homography_matrix: null,
      };
      onUpdateConfig({ ...config, display: newDisp, sensor: newSensor, calibration: newCal });
      return;
    }
    let newDisp = { ...display, display_type: type };
    if (type === 'LED_WALL') {
      newDisp = {
        ...newDisp,
        physical_width: 3.84,
        physical_height: 2.16,
        unit: 'm',
        resolution_width: 3840,
        resolution_height: 2160,
        aspect_ratio: '16:9',
      };
    } else if (type === 'PROJECTOR') {
      newDisp = {
        ...newDisp,
        physical_width: 4.0,
        physical_height: 2.25,
        unit: 'm',
        resolution_width: 1920,
        resolution_height: 1080,
        aspect_ratio: '16:9',
      };
    } else if (type === 'MONITOR') {
      newDisp = {
        ...newDisp,
        physical_width: 72.0,
        physical_height: 40.0,
        unit: 'cm',
        resolution_width: 1920,
        resolution_height: 1080,
        aspect_ratio: '16:9',
      };
    }
    onUpdateConfig({ ...config, display: newDisp });
  };

  // Mount Presets
  const applyMountPreset = (pos: 'TOP' | 'BOTTOM' | 'LEFT' | 'RIGHT' | 'CENTER' | 'CUSTOM') => {
    if (!config) return;
    const halfH = dispHeightM / 2;
    const halfW = dispWidthM / 2;
    let updated = { ...sensor, mount_position: pos };
    if (pos === 'TOP') {
      updated.offset_x_m = 0.0;
      updated.offset_y_m = parseFloat((halfH + 0.15).toFixed(2));
      updated.rotation_deg = 180.0;
    } else if (pos === 'BOTTOM') {
      updated.offset_x_m = 0.0;
      updated.offset_y_m = parseFloat((-halfH - 0.15).toFixed(2));
      updated.rotation_deg = 0.0;
    } else if (pos === 'LEFT') {
      updated.offset_x_m = parseFloat((-halfW - 0.15).toFixed(2));
      updated.offset_y_m = 0.0;
      updated.rotation_deg = 270.0;
    } else if (pos === 'RIGHT') {
      updated.offset_x_m = parseFloat((halfW + 0.15).toFixed(2));
      updated.offset_y_m = 0.0;
      updated.rotation_deg = 90.0;
    } else if (pos === 'CENTER') {
      updated.offset_x_m = 0.0;
      updated.offset_y_m = 0.0;
      updated.rotation_deg = 0.0;
    }
    updated.sensor_x_m = updated.offset_x_m;
    updated.sensor_y_m = updated.offset_y_m;
    updated.sensor_yaw_deg = updated.rotation_deg;
    updated.sensor_z_m = updated.distance_from_plane_m ?? 0.05;
    onUpdateConfig({ ...config, sensor: updated });
  };

  // Auto-fit active zone to display bounds
  const handleFitZoneToDisplay = () => {
    if (!config) return;
    const halfW = dispWidthM / 2;
    const halfH = dispHeightM / 2;
    onUpdateConfig({
      ...config,
      calibration: {
        ...calibration,
        zone_shape: 'RECTANGLE',
        rect_min_x: -halfW,
        rect_max_x: halfW,
        rect_min_y: -halfH,
        rect_max_y: halfH,
        circle_radius: parseFloat(Math.hypot(halfW, halfH).toFixed(2)),
      },
    });
  };

  // --------------------------------------------------------------------------
  // Interactive 2D Setup Canvas (Live Dragging & Real-time Point Cloud Overlay)
  // --------------------------------------------------------------------------
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const dpr = window.devicePixelRatio || 1;
    const rect = canvas.getBoundingClientRect();
    canvas.width = rect.width * dpr;
    canvas.height = rect.height * dpr;
    ctx.scale(dpr, dpr);

    const w = rect.width;
    const h = rect.height;
    const cx = w / 2 + panOffset.x;
    const cy = h / 2 + 20 + panOffset.y;

    // Dark canvas background
    ctx.fillStyle = '#080a0f';
    ctx.fillRect(0, 0, w, h);

    // Scale calculation
    // Scale calculation with zoom and pan
    const maxDimensionM = Math.max(dispWidthM, dispHeightM, 3.0);
    const baseCanvasScale = Math.min(w / (maxDimensionM * 1.8), h / (maxDimensionM * 1.8));
    const canvasScale = baseCanvasScale * zoomFactor;

    const toScreenX = (mX: number) => cx + mX * canvasScale;
    const toScreenY = (mY: number) => cy - mY * canvasScale;

    // 1. Grid background
    ctx.lineWidth = 1;
    ctx.strokeStyle = 'rgba(255, 255, 255, 0.04)';
    const stepPx = canvasScale * 0.5; // 0.5m grid
    if (stepPx >= 8) {
      for (let x = cx % stepPx; x < w; x += stepPx) {
        ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, h); ctx.stroke();
      }
      for (let y = cy % stepPx; y < h; y += stepPx) {
        ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(w, y); ctx.stroke();
      }
    }

    // 2. Display Surface Rectangle
    const dw = dispWidthM * canvasScale;
    const dh = dispHeightM * canvasScale;
    const dx = cx - dw / 2;
    const dy = cy - dh / 2;

    ctx.fillStyle = 'rgba(56, 189, 248, 0.05)';
    ctx.fillRect(dx, dy, dw, dh);
    ctx.lineWidth = 2;
    ctx.strokeStyle = '#38bdf8';
    ctx.strokeRect(dx, dy, dw, dh);

    // Corner Markers
    const corners = [
      { name: 'Top-Left', x: dx, y: dy, lx: dx + 8, ly: dy + 18, align: 'left' },
      { name: 'Top-Right', x: dx + dw, y: dy, lx: dx + dw - 8, ly: dy + 18, align: 'right' },
      { name: 'Bottom-Left', x: dx, y: dy + dh, lx: dx + 8, ly: dy + dh - 8, align: 'left' },
      { name: 'Bottom-Right', x: dx + dw, y: dy + dh, lx: dx + dw - 8, ly: dy + dh - 8, align: 'right' },
    ];
    ctx.font = '10px "JetBrains Mono", monospace';
    corners.forEach((c) => {
      ctx.beginPath();
      ctx.arc(c.x, c.y, 4, 0, Math.PI * 2);
      ctx.fillStyle = '#38bdf8';
      ctx.fill();
      ctx.fillStyle = 'rgba(255, 255, 255, 0.5)';
      ctx.textAlign = c.align as any;
      ctx.fillText(c.name, c.lx, c.ly);
    });

    // Display Center Cross & Dimension Label
    ctx.strokeStyle = 'rgba(56, 189, 248, 0.4)';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(cx - 10, cy); ctx.lineTo(cx + 10, cy);
    ctx.moveTo(cx, cy - 10); ctx.lineTo(cx, cy + 10);
    ctx.stroke();

    ctx.fillStyle = '#ffffff';
    ctx.font = 'bold 11px "JetBrains Mono", monospace';
    ctx.textAlign = 'center';
    ctx.fillText(
      `${dispWidthM.toFixed(2)}m × ${dispHeightM.toFixed(2)}m (${display.resolution_width} × ${display.resolution_height} px)`,
      cx,
      dy - 12
    );

    // 3. Sensor Representation & Puck (Drawn before zone so zone overlays clearly)
    const sensorScreenX = toScreenX(sensor.offset_x_m);
    const sensorScreenY = toScreenY(sensor.offset_y_m);
    const sensorRad = (((sensor.rotation_deg || 0) - 90) * Math.PI) / 180.0;

    // 3. Sensor Scan Field / Coverage
    const fovRangePx = Math.min((sensor.max_range_m || 6.0) * canvasScale, Math.max(w, h) * 2);
    const hasAngularROI = Boolean(filtering.enable_angular_roi);

    if (hasAngularROI) {
      const aMinRad = ((((filtering.angle_min_deg || 0) - 90) * Math.PI) / 180.0);
      const aMaxRad = ((((filtering.angle_max_deg || 360) - 90) * Math.PI) / 180.0);

      const fovGrad = ctx.createRadialGradient(
        sensorScreenX, sensorScreenY, 5,
        sensorScreenX, sensorScreenY, fovRangePx
      );
      fovGrad.addColorStop(0, 'rgba(0, 255, 170, 0.12)');
      fovGrad.addColorStop(1, 'rgba(0, 255, 170, 0.0)');

      ctx.beginPath();
      ctx.moveTo(sensorScreenX, sensorScreenY);
      ctx.arc(sensorScreenX, sensorScreenY, fovRangePx, aMinRad, aMaxRad);
      ctx.closePath();
      ctx.fillStyle = fovGrad;
      ctx.fill();

      // Explicit ROI Cutoff Lines
      ctx.lineWidth = 1;
      ctx.strokeStyle = 'rgba(0, 255, 170, 0.4)';
      ctx.beginPath();
      ctx.moveTo(sensorScreenX, sensorScreenY);
      ctx.lineTo(sensorScreenX + Math.cos(aMinRad) * fovRangePx, sensorScreenY + Math.sin(aMinRad) * fovRangePx);
      ctx.moveTo(sensorScreenX, sensorScreenY);
      ctx.lineTo(sensorScreenX + Math.cos(aMaxRad) * fovRangePx, sensorScreenY + Math.sin(aMaxRad) * fovRangePx);
      ctx.stroke();
    } else {
      // 360-degree full omnidirectional planar scan coverage (No artificial angle clipping)
      const fovGrad = ctx.createRadialGradient(
        sensorScreenX, sensorScreenY, 5,
        sensorScreenX, sensorScreenY, fovRangePx
      );
      fovGrad.addColorStop(0, 'rgba(0, 255, 170, 0.10)');
      fovGrad.addColorStop(1, 'rgba(0, 255, 170, 0.0)');

      ctx.beginPath();
      ctx.arc(sensorScreenX, sensorScreenY, fovRangePx, 0, Math.PI * 2);
      ctx.fillStyle = fovGrad;
      ctx.fill();
    }

    // 4. Live Range Filter Rings (Min Dist & Max Dist from Sensor)
    if (filtering.min_distance_m > 0.02) {
      const minR = filtering.min_distance_m * canvasScale;
      ctx.beginPath();
      ctx.arc(sensorScreenX, sensorScreenY, minR, 0, Math.PI * 2);
      ctx.fillStyle = 'rgba(239, 68, 68, 0.07)';
      ctx.fill();
      ctx.lineWidth = 1.2;
      ctx.strokeStyle = 'rgba(239, 68, 68, 0.65)';
      ctx.setLineDash([3, 3]);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillStyle = 'rgba(239, 68, 68, 0.85)';
      ctx.font = '9px "JetBrains Mono", monospace';
      ctx.textAlign = 'center';
      ctx.fillText(`MIN CLIP: ${filtering.min_distance_m.toFixed(2)}m`, sensorScreenX, sensorScreenY + minR + 11);
    }

    const maxDistM = filtering.max_distance_m ?? 8.0;
    if (maxDistM < 25.0) {
      const maxR = maxDistM * canvasScale;
      ctx.beginPath();
      ctx.arc(sensorScreenX, sensorScreenY, maxR, 0, Math.PI * 2);
      ctx.lineWidth = 1;
      ctx.strokeStyle = 'rgba(56, 189, 248, 0.35)';
      ctx.setLineDash([6, 5]);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillStyle = 'rgba(56, 189, 248, 0.7)';
      ctx.font = '9px "JetBrains Mono", monospace';
      ctx.textAlign = 'center';
      ctx.fillText(`MAX RANGE: ${maxDistM.toFixed(1)}m`, sensorScreenX, sensorScreenY + maxR - 6);
    }

    // 5. Active Precision Interaction Zone (Zero-Feather Boundary)
    if (calibration.zone_shape === 'RECTANGLE') {
      const minX = Math.min(calibration.rect_min_x, calibration.rect_max_x);
      const maxX = Math.max(calibration.rect_min_x, calibration.rect_max_x);
      const minY = Math.min(calibration.rect_min_y, calibration.rect_max_y);
      const maxY = Math.max(calibration.rect_min_y, calibration.rect_max_y);

      const zx1 = toScreenX(minX);
      const zx2 = toScreenX(maxX);
      const zy1 = toScreenY(maxY);
      const zy2 = toScreenY(minY);
      const zw = zx2 - zx1;
      const zh = zy2 - zy1;

      // Glow fill
      ctx.fillStyle = 'rgba(0, 255, 170, 0.04)';
      ctx.fillRect(zx1, zy1, zw, zh);

      // Sharp boundary line
      ctx.strokeStyle = '#00ffaa';
      ctx.lineWidth = 1.8;
      ctx.setLineDash([6, 4]);
      ctx.strokeRect(zx1, zy1, zw, zh);
      ctx.setLineDash([]);

      // Interactive Corner Dragging Handles
      const handleR = 6;
      const handles = [
        { id: 'TL', x: zx1, y: zy1 },
        { id: 'TR', x: zx2, y: zy1 },
        { id: 'BL', x: zx1, y: zy2 },
        { id: 'BR', x: zx2, y: zy2 },
      ];
      handles.forEach((hnd) => {
        ctx.beginPath();
        ctx.arc(hnd.x, hnd.y, handleR, 0, Math.PI * 2);
        ctx.fillStyle = draggedZoneHandle === hnd.id ? '#00ffaa' : '#0a0d14';
        ctx.fill();
        ctx.lineWidth = 2;
        ctx.strokeStyle = '#00ffaa';
        ctx.stroke();
      });

      // Zone dimension tag
      ctx.fillStyle = '#00ffaa';
      ctx.font = 'bold 10px "JetBrains Mono", monospace';
      ctx.textAlign = 'left';
      ctx.fillText(`ZONE: ${(maxX - minX).toFixed(2)}m × ${(maxY - minY).toFixed(2)}m (Zero-Feather)`, zx1 + 6, zy1 - 8);
    } else {
      const zcx = toScreenX(calibration.circle_center_x);
      const zcy = toScreenY(calibration.circle_center_y);
      const zr = calibration.circle_radius * canvasScale;
      ctx.strokeStyle = 'rgba(168, 85, 247, 0.85)';
      ctx.lineWidth = 1.8;
      ctx.setLineDash([6, 4]);
      ctx.beginPath();
      ctx.arc(zcx, zcy, zr, 0, Math.PI * 2);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillStyle = 'rgba(168, 85, 247, 0.05)';
      ctx.fill();

      // Dimension tag
      ctx.fillStyle = '#a855f7';
      ctx.font = 'bold 10px "JetBrains Mono", monospace';
      ctx.textAlign = 'left';
      ctx.fillText(`ZONE: R=${calibration.circle_radius.toFixed(2)}m`, zcx + 8, zcy - zr - 6);
    }

    // 6. Live Point Cloud Overlay (Inside Zone vs Outside Zone)
    if (state?.points && state.points.length > 0) {
      for (let i = 0; i < state.points.length; i++) {
        const pt = state.points[i];
        const px = toScreenX(pt[0]);
        const py = toScreenY(pt[1]);
        const inZone = pt[3] === 1;

        ctx.beginPath();
        ctx.arc(px, py, inZone ? 3.0 : 2.0, 0, Math.PI * 2);
        ctx.fillStyle = inZone ? '#00ffaa' : 'rgba(56, 189, 248, 0.75)';
        ctx.fill();

        if (inZone) {
          ctx.lineWidth = 1;
          ctx.strokeStyle = '#ffffff';
          ctx.stroke();
        }
      }
    }

    // 7. Live Tracked Targets, Anchors & Adaptive Deadzone
    if (state?.tracks && state.tracks.length > 0) {
      for (const track of state.tracks) {
        const tx = toScreenX(track.x);
        const ty = toScreenY(track.y);
        const tRadius = Math.max(12, track.radius * canvasScale);

        // Movement trail
        if (track.trail && track.trail.length > 1) {
          ctx.beginPath();
          for (let i = 0; i < track.trail.length; i++) {
            const ptx = toScreenX(track.trail[i][0]);
            const pty = toScreenY(track.trail[i][1]);
            if (i === 0) ctx.moveTo(ptx, pty);
            else ctx.lineTo(ptx, pty);
          }
          ctx.strokeStyle = track.triggered ? 'rgba(255, 51, 102, 0.4)' : 'rgba(0, 255, 170, 0.35)';
          ctx.lineWidth = 2;
          ctx.stroke();
        }

        // Track Aura & Entity circle
        ctx.beginPath();
        ctx.arc(tx, ty, tRadius, 0, Math.PI * 2);
        ctx.fillStyle = track.triggered ? 'rgba(255, 51, 102, 0.18)' : 'rgba(0, 255, 170, 0.12)';
        ctx.fill();
        ctx.strokeStyle = track.triggered ? '#ff3366' : '#00ffaa';
        ctx.lineWidth = 1.5;
        ctx.stroke();

        // Adaptive Deadzone Ring
        if (tracker.adaptive_deadzone_enabled !== false) {
          const dzR = Math.max(3, (tracker.deadzone_base_m ?? 0.004) * canvasScale);
          ctx.beginPath();
          ctx.arc(tx, ty, dzR, 0, Math.PI * 2);
          ctx.strokeStyle = 'rgba(168, 85, 247, 0.7)';
          ctx.lineWidth = 1;
          ctx.setLineDash([2, 2]);
          ctx.stroke();
          ctx.setLineDash([]);
        }

        // Anchor Target Crosshair
        ctx.strokeStyle = '#ffffff';
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        ctx.moveTo(tx - 6, ty); ctx.lineTo(tx + 6, ty);
        ctx.moveTo(tx, ty - 6); ctx.lineTo(tx, ty + 6);
        ctx.stroke();
        ctx.beginPath();
        ctx.arc(tx, ty, 2.5, 0, Math.PI * 2);
        ctx.fillStyle = '#ffffff';
        ctx.fill();

        // Track Badge
        ctx.fillStyle = '#ffffff';
        ctx.font = 'bold 9px "JetBrains Mono", monospace';
        ctx.textAlign = 'center';
        ctx.fillText(`T${track.id} [${tracker.touch_anchor_mode || 'WRIST'}]`, tx, ty - tRadius - 4);
      }
    }

    // 8. Sensor Puck Core & Heading Beam
    // Center Orientation Beam
    ctx.strokeStyle = 'rgba(0, 255, 170, 0.9)';
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.moveTo(sensorScreenX, sensorScreenY);
    ctx.lineTo(
      sensorScreenX + Math.cos(sensorRad) * 45,
      sensorScreenY + Math.sin(sensorRad) * 45
    );
    ctx.stroke();

    // Draggable Sensor Puck Body
    ctx.shadowBlur = isDraggingSensor ? 16 : 8;
    ctx.shadowColor = '#00ffaa';
    ctx.beginPath();
    ctx.arc(sensorScreenX, sensorScreenY, 14, 0, Math.PI * 2);
    ctx.fillStyle = '#12151c';
    ctx.fill();
    ctx.lineWidth = 2.5;
    ctx.strokeStyle = '#00ffaa';
    ctx.stroke();
    ctx.shadowBlur = 0;

    // Center Puck Core
    ctx.beginPath();
    ctx.arc(sensorScreenX, sensorScreenY, 5, 0, Math.PI * 2);
    ctx.fillStyle = '#00ffaa';
    ctx.fill();

    // Puck Label
    ctx.fillStyle = '#00ffaa';
    ctx.font = 'bold 10px "JetBrains Mono", monospace';
    ctx.textAlign = 'center';
    const dirStr = sensor.scan_direction === 'COUNTER_CLOCKWISE' ? '↺ CCW' : '↻ CW';
    const flipStr = `${sensor.flip_x ? ' [FlipX]' : ''}${sensor.flip_y ? ' [FlipY]' : ''}`;
    ctx.fillText(
      `LiDAR (${sensor.offset_x_m.toFixed(2)}m, ${sensor.offset_y_m.toFixed(2)}m) • ${dirStr}${flipStr}`,
      sensorScreenX,
      sensorScreenY - 20
    );
  }, [
    display,
    sensor,
    calibration,
    filtering,
    tracker,
    state,
    dispWidthM,
    dispHeightM,
    isDraggingSensor,
    zoomFactor,
    panOffset,
    draggedZoneHandle,
  ]);

  // Zoom on mouse wheel
  const handleCanvasWheel = (e: React.WheelEvent<HTMLCanvasElement>) => {
    e.preventDefault();
    const factor = e.deltaY < 0 ? 1.15 : 0.87;
    setZoomFactor((prev) => Math.max(0.4, Math.min(15.0, prev * factor)));
  };

  // Reset zoom & pan
  const handleResetCanvasView = () => {
    setZoomFactor(1.0);
    setPanOffset({ x: 0, y: 0 });
  };

  // Canvas mouse handlers (Puck drag, Zone resize handle drag, or Viewport pan)
  const handleCanvasMouseDown = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    const clickX = e.clientX - rect.left;
    const clickY = e.clientY - rect.top;

    const w = rect.width;
    const h = rect.height;
    const cx = w / 2 + panOffset.x;
    const cy = h / 2 + 20 + panOffset.y;

    const maxDimensionM = Math.max(dispWidthM, dispHeightM, 3.0);
    const canvasScale = Math.min(w / (maxDimensionM * 1.8), h / (maxDimensionM * 1.8)) * zoomFactor;

    // 1. Check if clicking on Zone Corner Resize Handles (Rectangle mode)
    if (calibration.zone_shape === 'RECTANGLE') {
      const minX = Math.min(calibration.rect_min_x, calibration.rect_max_x);
      const maxX = Math.max(calibration.rect_min_x, calibration.rect_max_x);
      const minY = Math.min(calibration.rect_min_y, calibration.rect_max_y);
      const maxY = Math.max(calibration.rect_min_y, calibration.rect_max_y);

      const zx1 = cx + minX * canvasScale;
      const zx2 = cx + maxX * canvasScale;
      const zy1 = cy - maxY * canvasScale;
      const zy2 = cy - minY * canvasScale;

      const handleHitDist = 12;
      if (Math.hypot(clickX - zx1, clickY - zy1) <= handleHitDist) {
        setDraggedZoneHandle('TL');
        return;
      }
      if (Math.hypot(clickX - zx2, clickY - zy1) <= handleHitDist) {
        setDraggedZoneHandle('TR');
        return;
      }
      if (Math.hypot(clickX - zx1, clickY - zy2) <= handleHitDist) {
        setDraggedZoneHandle('BL');
        return;
      }
      if (Math.hypot(clickX - zx2, clickY - zy2) <= handleHitDist) {
        setDraggedZoneHandle('BR');
        return;
      }
    }

    // 2. Check if clicking on Sensor Puck
    const sensorX = cx + sensor.offset_x_m * canvasScale;
    const sensorY = cy - sensor.offset_y_m * canvasScale;
    if (Math.hypot(clickX - sensorX, clickY - sensorY) <= 25) {
      setIsDraggingSensor(true);
      return;
    }

    // 3. Otherwise: Start panning the canvas
    setIsPanning(true);
    setPanStart({ x: e.clientX - panOffset.x, y: e.clientY - panOffset.y });
  };

  const handleCanvasMouseMove = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    const currX = e.clientX - rect.left;
    const currY = e.clientY - rect.top;

    const w = rect.width;
    const h = rect.height;
    const cx = w / 2 + panOffset.x;
    const cy = h / 2 + 20 + panOffset.y;

    const maxDimensionM = Math.max(dispWidthM, dispHeightM, 3.0);
    const canvasScale = Math.min(w / (maxDimensionM * 1.8), h / (maxDimensionM * 1.8)) * zoomFactor;

    // Handle Zone Corner Resizing
    if (draggedZoneHandle) {
      const curStageX = parseFloat(((currX - cx) / canvasScale).toFixed(2));
      const curStageY = parseFloat((-(currY - cy) / canvasScale).toFixed(2));

      const updated = { ...calibration };
      if (draggedZoneHandle === 'TL') {
        updated.rect_min_x = Math.min(curStageX, updated.rect_max_x - 0.05);
        updated.rect_max_y = Math.max(curStageY, updated.rect_min_y + 0.05);
      } else if (draggedZoneHandle === 'TR') {
        updated.rect_max_x = Math.max(curStageX, updated.rect_min_x + 0.05);
        updated.rect_max_y = Math.max(curStageY, updated.rect_min_y + 0.05);
      } else if (draggedZoneHandle === 'BL') {
        updated.rect_min_x = Math.min(curStageX, updated.rect_max_x - 0.05);
        updated.rect_min_y = Math.min(curStageY, updated.rect_max_y - 0.05);
      } else if (draggedZoneHandle === 'BR') {
        updated.rect_max_x = Math.max(curStageX, updated.rect_min_x + 0.05);
        updated.rect_min_y = Math.min(curStageY, updated.rect_max_y - 0.05);
      }

      if (config) {
        onUpdateConfig({ ...config, calibration: updated });
      }
      return;
    }

    // Handle Sensor Dragging
    if (isDraggingSensor) {
      const newOffsetX = parseFloat(((currX - cx) / canvasScale).toFixed(2));
      const newOffsetY = parseFloat((-(currY - cy) / canvasScale).toFixed(2));

      if (config) {
        onUpdateConfig({
          ...config,
          sensor: {
            ...sensor,
            offset_x_m: newOffsetX,
            sensor_x_m: newOffsetX,
            offset_y_m: newOffsetY,
            sensor_y_m: newOffsetY,
          },
        });
      }
      return;
    }

    // Handle Viewport Panning
    if (isPanning) {
      setPanOffset({
        x: e.clientX - panStart.x,
        y: e.clientY - panStart.y,
      });
    }
  };

  const handleCanvasMouseUp = () => {
    setIsDraggingSensor(false);
    setIsPanning(false);
    setDraggedZoneHandle(null);
  };

  // Status computation
  const isSerial = state?.source === 'serial';
  const isMock = state?.source === 'mock';
  const isConnected = !!(state?.is_serial_connected || (isSerial && state?.connected));
  const isStreaming = !!state?.is_streaming;

  return (
    <div style={{ maxWidth: 1160, margin: '0 auto', padding: '0 24px', display: 'flex', flexDirection: 'column', gap: 20 }}>
      {/* 4-Step Navigation Banner */}
      <div
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          backgroundColor: 'var(--bg-surface)',
          padding: '12px 18px',
          borderRadius: 12,
          border: '1px solid var(--border-subtle)',
          boxShadow: '0 4px 20px rgba(0,0,0,0.2)',
        }}
      >
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          {[
            { id: 1, label: '1. Hardware & Port', icon: Radio },
            { id: 2, label: '2. Display Surface', icon: Monitor },
            { id: 3, label: '3. Sensor Mount', icon: Move },
            { id: 4, label: '4. Zone & Filter', icon: SlidersHorizontal },
          ].map((s) => {
            const Icon = s.icon;
            const isActive = activeStep === s.id;
            return (
              <button
                key={s.id}
                onClick={() => setActiveStep(s.id as any)}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: 8,
                  padding: '8px 16px',
                  borderRadius: 8,
                  fontSize: 13,
                  fontWeight: 600,
                  backgroundColor: isActive ? 'var(--accent-cyan)' : 'var(--bg-surface-active)',
                  color: isActive ? '#000' : '#fff',
                  border: isActive ? '1px solid var(--accent-cyan)' : '1px solid var(--border-subtle)',
                  transition: 'all 0.15s ease',
                }}
              >
                <Icon size={15} color={isActive ? '#000' : 'var(--accent-cyan)'} />
                {s.label}
              </button>
            );
          })}
        </div>

        <button
          onClick={onProceedToCalibration}
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: 8,
            padding: '9px 20px',
            backgroundColor: '#10b981',
            borderRadius: 8,
            color: '#fff',
            fontWeight: 700,
            fontSize: 13,
            boxShadow: '0 2px 10px rgba(16, 185, 129, 0.3)',
          }}
        >
          Proceed to Calibration <ArrowRight size={16} />
        </button>
      </div>

      {/* Main Content Grid */}
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1.15fr', gap: 24, alignItems: 'start' }}>
        {/* Left Column: Contextual Controls for the Active Step */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>

          {/* STEP 1: HARDWARE SERIAL PORT & SENSOR SELECTION */}
          {activeStep === 1 && (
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
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 4 }}>
                  <h3 style={{ fontSize: 16, fontWeight: 700, color: '#fff', display: 'flex', alignItems: 'center', gap: 8 }}>
                    <Radio size={18} color="var(--accent-cyan)" /> Hardware LiDAR Connection
                  </h3>
                  <span
                    style={{
                      padding: '3px 10px',
                      borderRadius: 12,
                      fontSize: 11,
                      fontWeight: 700,
                      backgroundColor: isConnected ? 'rgba(0,255,170,0.15)' : isMock ? 'rgba(245,158,11,0.15)' : 'rgba(244,63,94,0.15)',
                      color: isConnected ? '#00ffaa' : isMock ? '#f59e0b' : '#f43f5e',
                      border: `1px solid ${isConnected ? '#00ffaa' : isMock ? '#f59e0b' : '#f43f5e'}`,
                    }}
                  >
                    {isConnected ? '● HARDWARE LIVE' : isMock ? '● VIRTUAL MOCK' : '● DISCONNECTED'}
                  </span>
                </div>
                <p style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                  Select the COM port of your USB-UART adapter (D500 / STL-19P / LD19 / LD14).
                </p>
              </div>

              {/* Source Mode Switcher */}
              <div>
                <label style={{ display: 'block', fontSize: 12, fontWeight: 600, color: 'var(--text-secondary)', marginBottom: 8 }}>
                  Source Stream Mode
                </label>
                <div style={{ display: 'grid', gridTemplateColumns: '1.2fr 1fr 1fr', gap: 8 }}>
                  <button
                    onClick={() => handleSwitchSource('serial')}
                    style={{
                      padding: '10px 8px',
                      borderRadius: 8,
                      fontSize: 12,
                      fontWeight: 700,
                      backgroundColor: isSerial ? 'var(--accent-cyan)' : 'var(--bg-surface-active)',
                      color: isSerial ? '#000' : '#fff',
                      border: '1px solid var(--border-strong)',
                    }}
                  >
                    Hardware Serial
                  </button>
                  <button
                    onClick={() => handleSwitchSource('mock')}
                    style={{
                      padding: '10px 8px',
                      borderRadius: 8,
                      fontSize: 12,
                      fontWeight: 700,
                      backgroundColor: isMock ? '#f59e0b' : 'var(--bg-surface-active)',
                      color: isMock ? '#000' : '#fff',
                      border: '1px solid var(--border-strong)',
                    }}
                  >
                    Virtual Mock
                  </button>
                  <button
                    onClick={() => handleSwitchSource('replay')}
                    style={{
                      padding: '10px 8px',
                      borderRadius: 8,
                      fontSize: 12,
                      fontWeight: 700,
                      backgroundColor: state?.source === 'replay' ? '#a855f7' : 'var(--bg-surface-active)',
                      color: state?.source === 'replay' ? '#000' : '#fff',
                      border: '1px solid var(--border-strong)',
                    }}
                  >
                    Replay File
                  </button>
                </div>
              </div>

              {/* Port & Baud Rate Row */}
              <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
                <div>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                    <label style={{ fontSize: 12, fontWeight: 600, color: 'var(--text-secondary)' }}>
                      Serial COM Port
                    </label>
                    <button
                      onClick={handleRefreshPorts}
                      style={{
                        padding: '3px 8px',
                        backgroundColor: 'transparent',
                        color: 'var(--text-secondary)',
                        fontSize: 11,
                        display: 'flex',
                        alignItems: 'center',
                        gap: 4,
                      }}
                      title="Rescan Windows COM ports"
                    >
                      <RefreshCw size={12} className={isRefreshingPorts ? 'animate-spin' : ''} /> Rescan Ports
                    </button>
                  </div>
                  <select
                    value={serial.port}
                    onChange={(e) => {
                      updateSerial('port', e.target.value);
                      if (isSerial) handleConnectHardware(e.target.value);
                    }}
                    style={{
                      width: '100%',
                      padding: '11px 14px',
                      backgroundColor: 'var(--bg-surface-active)',
                      border: '1px solid var(--border-strong)',
                      borderRadius: 8,
                      color: '#fff',
                      fontSize: 13,
                      fontWeight: 500,
                    }}
                  >
                    <option value="AUTO">AUTO (Auto-Detect USB LiDAR)</option>
                    {ports.map((p) => (
                      <option key={p.port} value={p.port}>
                        {p.port} — {p.description || 'Serial Device'}
                      </option>
                    ))}
                    <option value="MOCK">MOCK (Virtual Mock Sensor)</option>
                  </select>
                </div>

                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
                  <div>
                    <label style={{ display: 'block', fontSize: 12, fontWeight: 600, color: 'var(--text-secondary)', marginBottom: 6 }}>
                      Baud Rate
                    </label>
                    <select
                      value={serial.baudrate}
                      onChange={(e) => {
                        const b = parseInt(e.target.value);
                        updateSerial('baudrate', b);
                        if (isSerial) handleConnectHardware(serial.port, b);
                      }}
                      style={{
                        width: '100%',
                        padding: '11px 14px',
                        backgroundColor: 'var(--bg-surface-active)',
                        border: '1px solid var(--border-strong)',
                        borderRadius: 8,
                        color: '#fff',
                        fontSize: 13,
                        fontWeight: 500,
                      }}
                    >
                      <option value={230400}>230400 (D500 / STL-19P / LD19)</option>
                      <option value={115200}>115200 (LD14 fallback)</option>
                    </select>
                  </div>

                  <div style={{ display: 'flex', alignItems: 'flex-end' }}>
                    {isConnected ? (
                      <button
                        onClick={handleDisconnectHardware}
                        style={{
                          width: '100%',
                          padding: '11px 14px',
                          backgroundColor: 'rgba(244,63,94,0.15)',
                          border: '1px solid #f43f5e',
                          borderRadius: 8,
                          color: '#fff',
                          fontSize: 13,
                          fontWeight: 700,
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'center',
                          gap: 8,
                        }}
                      >
                        <PowerOff size={15} color="#f43f5e" /> Disconnect
                      </button>
                    ) : (
                      <button
                        onClick={() => handleConnectHardware()}
                        style={{
                          width: '100%',
                          padding: '11px 14px',
                          backgroundColor: 'var(--accent-cyan)',
                          border: 'none',
                          borderRadius: 8,
                          color: '#000',
                          fontSize: 13,
                          fontWeight: 700,
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'center',
                          gap: 8,
                        }}
                      >
                        <Power size={15} color="#000" /> Connect Port
                      </button>
                    )}
                  </div>
                </div>

                {/* Serial Port Advanced Connection Options */}
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12, padding: '10px 12px', backgroundColor: 'var(--bg-base)', borderRadius: 8, border: '1px solid var(--border-subtle)' }}>
                  <label style={{ display: 'flex', alignItems: 'center', gap: 8, cursor: 'pointer', fontSize: 12, color: '#fff' }}>
                    <input
                      type="checkbox"
                      checked={!!serial.auto_reconnect}
                      onChange={(e) => updateSerial('auto_reconnect', e.target.checked)}
                      style={{ width: 16, height: 16, accentColor: 'var(--accent-cyan)', cursor: 'pointer' }}
                    />
                    <span>Auto-Reconnect</span>
                  </label>
                  <label style={{ display: 'flex', alignItems: 'center', gap: 8, cursor: 'pointer', fontSize: 12, color: '#fff' }}>
                    <input
                      type="checkbox"
                      checked={!!serial.send_start_command}
                      onChange={(e) => updateSerial('send_start_command', e.target.checked)}
                      style={{ width: 16, height: 16, accentColor: 'var(--accent-cyan)', cursor: 'pointer' }}
                    />
                    <span>Send Start Cmd (0x54)</span>
                  </label>
                </div>
              </div>

              {/* Hardware Telemetry Cards */}
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 10, marginTop: 4 }}>
                <div style={{ backgroundColor: 'var(--bg-base)', padding: '10px 12px', borderRadius: 8, border: '1px solid var(--border-subtle)' }}>
                  <span style={{ fontSize: 10, color: 'var(--text-tertiary)', textTransform: 'uppercase', display: 'block', marginBottom: 2 }}>Scan Speed</span>
                  <span style={{ fontSize: 16, fontWeight: 700, color: 'var(--accent-cyan)', fontFamily: 'var(--text-mono)' }}>
                    {state?.speed_hz ? `${state.speed_hz} Hz` : '--'}
                  </span>
                </div>
                <div style={{ backgroundColor: 'var(--bg-base)', padding: '10px 12px', borderRadius: 8, border: '1px solid var(--border-subtle)' }}>
                  <span style={{ fontSize: 10, color: 'var(--text-tertiary)', textTransform: 'uppercase', display: 'block', marginBottom: 2 }}>Active Points</span>
                  <span style={{ fontSize: 16, fontWeight: 700, color: '#38bdf8', fontFamily: 'var(--text-mono)' }}>
                    {state?.point_count || 0}
                  </span>
                </div>
                <div style={{ backgroundColor: 'var(--bg-base)', padding: '10px 12px', borderRadius: 8, border: '1px solid var(--border-subtle)' }}>
                  <span style={{ fontSize: 10, color: 'var(--text-tertiary)', textTransform: 'uppercase', display: 'block', marginBottom: 2 }}>Pipeline FPS</span>
                  <span style={{ fontSize: 16, fontWeight: 700, color: '#a855f7', fontFamily: 'var(--text-mono)' }}>
                    {state?.fps ? `${state.fps.toFixed(1)}` : '--'}
                  </span>
                </div>
              </div>

              <button
                onClick={() => setActiveStep(2)}
                style={{
                  marginTop: 6,
                  padding: '11px',
                  backgroundColor: 'var(--bg-surface-active)',
                  border: '1px solid var(--border-strong)',
                  borderRadius: 8,
                  color: '#fff',
                  fontWeight: 600,
                  fontSize: 13,
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  gap: 8,
                }}
              >
                Next: Configure Display Surface <ArrowRight size={15} />
              </button>
            </div>
          )}

          {/* STEP 2: DISPLAY SURFACE CONFIGURATION */}
          {activeStep === 2 && (
            <div
              style={{
                backgroundColor: 'var(--bg-surface)',
                padding: 24,
                borderRadius: 12,
                border: '1px solid var(--border-subtle)',
                display: 'flex',
                flexDirection: 'column',
                gap: 18,
              }}
            >
              <div>
                <h3 style={{ fontSize: 16, fontWeight: 700, color: '#fff', marginBottom: 4, display: 'flex', alignItems: 'center', gap: 8 }}>
                  <Monitor size={18} color="#38bdf8" /> Display Surface Geometry
                </h3>
                <p style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                  Define the exact physical dimensions of your LED wall, projection screen, or monitor.
                </p>
              </div>

              {/* Display Presets */}
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
                {[
                  { id: 'MONITOR_72X40', label: '★ 72×40 cm Monitor (Top 5cm)', highlight: true },
                  { id: 'MONITOR', label: 'Standard Monitor' },
                  { id: 'LED_WALL', label: 'LED Wall (Large)' },
                  { id: 'PROJECTOR', label: 'Projector Surface' },
                  { id: 'CUSTOM', label: 'Custom Dimension' },
                ].map((item) => (
                  <button
                    key={item.id}
                    onClick={() => applyDisplayPreset(item.id as any)}
                    style={{
                      padding: '9px 12px',
                      borderRadius: 8,
                      fontSize: 12,
                      fontWeight: item.highlight ? 700 : 600,
                      backgroundColor: item.highlight
                        ? 'rgba(0, 255, 170, 0.18)'
                        : (display.display_type === item.id ? '#38bdf8' : 'var(--bg-surface-active)'),
                      color: item.highlight
                        ? '#00ffaa'
                        : (display.display_type === item.id ? '#000' : '#fff'),
                      border: `1px solid ${item.highlight ? '#00ffaa' : 'var(--border-strong)'}`,
                      gridColumn: item.highlight ? '1 / span 2' : undefined,
                    }}
                  >
                    {item.label}
                  </button>
                ))}
              </div>

              {/* Dimensions Input */}
              <div style={{ display: 'grid', gridTemplateColumns: '2fr 2fr 1.5fr', gap: 10 }}>
                <div>
                  <label style={{ fontSize: 11, color: 'var(--text-tertiary)', display: 'block', marginBottom: 4 }}>Width</label>
                  <input
                    type="number"
                    step={display.unit === 'm' ? '0.01' : '1'}
                    value={display.physical_width}
                    onChange={(e) => updateDisplay('physical_width', parseFloat(e.target.value) || 1)}
                    style={{
                      width: '100%',
                      padding: '9px 12px',
                      backgroundColor: 'var(--bg-surface-active)',
                      border: '1px solid var(--border-strong)',
                      borderRadius: 6,
                      color: '#fff',
                      fontFamily: 'var(--text-mono)',
                    }}
                  />
                </div>
                <div>
                  <label style={{ fontSize: 11, color: 'var(--text-tertiary)', display: 'block', marginBottom: 4 }}>Height</label>
                  <input
                    type="number"
                    step={display.unit === 'm' ? '0.01' : '1'}
                    value={display.physical_height}
                    onChange={(e) => updateDisplay('physical_height', parseFloat(e.target.value) || 1)}
                    style={{
                      width: '100%',
                      padding: '9px 12px',
                      backgroundColor: 'var(--bg-surface-active)',
                      border: '1px solid var(--border-strong)',
                      borderRadius: 6,
                      color: '#fff',
                      fontFamily: 'var(--text-mono)',
                    }}
                  />
                </div>
                <div>
                  <label style={{ fontSize: 11, color: 'var(--text-tertiary)', display: 'block', marginBottom: 4 }}>Unit</label>
                  <select
                    value={display.unit}
                    onChange={(e) => updateDisplay('unit', e.target.value)}
                    style={{
                      width: '100%',
                      padding: '9px 12px',
                      backgroundColor: 'var(--bg-surface-active)',
                      border: '1px solid var(--border-strong)',
                      borderRadius: 6,
                      color: '#fff',
                    }}
                  >
                    <option value="m">Meters (m)</option>
                    <option value="cm">Centimeters (cm)</option>
                    <option value="mm">Millimeters (mm)</option>
                  </select>
                </div>
              </div>

              {/* Resolution Input */}
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
                <div>
                  <label style={{ fontSize: 11, color: 'var(--text-tertiary)', display: 'block', marginBottom: 4 }}>Pixel Width</label>
                  <input
                    type="number"
                    value={display.resolution_width}
                    onChange={(e) => updateDisplay('resolution_width', parseInt(e.target.value) || 1920)}
                    style={{
                      width: '100%',
                      padding: '9px 12px',
                      backgroundColor: 'var(--bg-surface-active)',
                      border: '1px solid var(--border-strong)',
                      borderRadius: 6,
                      color: '#fff',
                      fontFamily: 'var(--text-mono)',
                    }}
                  />
                </div>
                <div>
                  <label style={{ fontSize: 11, color: 'var(--text-tertiary)', display: 'block', marginBottom: 4 }}>Pixel Height</label>
                  <input
                    type="number"
                    value={display.resolution_height}
                    onChange={(e) => updateDisplay('resolution_height', parseInt(e.target.value) || 1080)}
                    style={{
                      width: '100%',
                      padding: '9px 12px',
                      backgroundColor: 'var(--bg-surface-active)',
                      border: '1px solid var(--border-strong)',
                      borderRadius: 6,
                      color: '#fff',
                      fontFamily: 'var(--text-mono)',
                    }}
                  />
                </div>
              </div>

              {/* Orientation & Window Mode */}
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
                <div>
                  <label style={{ fontSize: 11, color: 'var(--text-tertiary)', display: 'block', marginBottom: 4 }}>Display Orientation</label>
                  <select
                    value={display.orientation_deg}
                    onChange={(e) => updateDisplay('orientation_deg', parseInt(e.target.value))}
                    style={{
                      width: '100%',
                      padding: '9px 12px',
                      backgroundColor: 'var(--bg-surface-active)',
                      border: '1px solid var(--border-strong)',
                      borderRadius: 6,
                      color: '#fff',
                    }}
                  >
                    <option value={0}>0° (Landscape Normal)</option>
                    <option value={90}>90° (Portrait Right)</option>
                    <option value={180}>180° (Inverted)</option>
                    <option value={270}>270° (Portrait Left)</option>
                  </select>
                </div>
                <div>
                  <label style={{ fontSize: 11, color: 'var(--text-tertiary)', display: 'block', marginBottom: 4 }}>Window Mode</label>
                  <select
                    value={display.window_mode}
                    onChange={(e) => updateDisplay('window_mode', e.target.value)}
                    style={{
                      width: '100%',
                      padding: '9px 12px',
                      backgroundColor: 'var(--bg-surface-active)',
                      border: '1px solid var(--border-strong)',
                      borderRadius: 6,
                      color: '#fff',
                    }}
                  >
                    <option value="BORDERLESS">Borderless Fullscreen</option>
                    <option value="WINDOWED">Windowed</option>
                    <option value="FULLSCREEN">Exclusive Fullscreen</option>
                  </select>
                </div>
              </div>

              {/* Virtual Touch Plane Distance / Offset */}
              <div style={{ backgroundColor: 'var(--bg-base)', padding: 14, borderRadius: 8, border: '1px solid var(--border-subtle)' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                  <label style={{ fontSize: 12, fontWeight: 700, color: 'var(--accent-cyan)' }}>
                    Virtual Touch Plane Offset (from Display)
                  </label>
                  <span style={{ fontSize: 13, fontWeight: 700, color: '#00ffaa', fontFamily: 'var(--text-mono)' }}>
                    {display.touch_plane_offset_mm ?? 120} mm
                  </span>
                </div>
                <p style={{ fontSize: 11, color: 'var(--text-secondary)', marginBottom: 10 }}>
                  Distance between the physical LED wall / screen and the parallel LiDAR scanning plane (e.g. 120 mm).
                </p>
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 110px', gap: 12, alignItems: 'center' }}>
                  <input
                    type="range"
                    min="10"
                    max="500"
                    step="5"
                    value={display.touch_plane_offset_mm ?? 120}
                    onChange={(e) => updateDisplay('touch_plane_offset_mm', parseFloat(e.target.value))}
                    style={{ width: '100%', accentColor: 'var(--accent-cyan)', cursor: 'pointer' }}
                  />
                  <div style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
                    <input
                      type="number"
                      min="10"
                      max="500"
                      step="5"
                      value={display.touch_plane_offset_mm ?? 120}
                      onChange={(e) => updateDisplay('touch_plane_offset_mm', parseFloat(e.target.value) || 120)}
                      style={{
                        width: '100%',
                        padding: '6px 8px',
                        backgroundColor: 'var(--bg-surface-active)',
                        border: '1px solid var(--border-strong)',
                        borderRadius: 6,
                        color: '#fff',
                        fontSize: 12,
                        fontFamily: 'var(--text-mono)',
                      }}
                    />
                    <span style={{ fontSize: 11, color: 'var(--text-tertiary)' }}>mm</span>
                  </div>
                </div>
              </div>

              <div style={{ display: 'flex', gap: 10, marginTop: 6 }}>
                <button
                  onClick={() => setActiveStep(1)}
                  style={{
                    flex: 1,
                    padding: '11px',
                    backgroundColor: 'var(--bg-surface-active)',
                    border: '1px solid var(--border-strong)',
                    borderRadius: 8,
                    color: '#fff',
                    fontWeight: 600,
                    fontSize: 13,
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    gap: 8,
                  }}
                >
                  <ArrowLeft size={15} /> Back
                </button>
                <button
                  onClick={() => setActiveStep(3)}
                  style={{
                    flex: 1.5,
                    padding: '11px',
                    backgroundColor: 'var(--bg-surface-active)',
                    border: '1px solid var(--border-strong)',
                    borderRadius: 8,
                    color: '#fff',
                    fontWeight: 600,
                    fontSize: 13,
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    gap: 8,
                  }}
                >
                  Next: Sensor Mount Placement <ArrowRight size={15} />
                </button>
              </div>
            </div>
          )}

          {/* STEP 3: SENSOR PLACEMENT & MOUNT DIAGRAM */}
          {activeStep === 3 && (
            <div
              style={{
                backgroundColor: 'var(--bg-surface)',
                padding: 24,
                borderRadius: 12,
                border: '1px solid var(--border-subtle)',
                display: 'flex',
                flexDirection: 'column',
                gap: 18,
              }}
            >
              <div>
                <h3 style={{ fontSize: 16, fontWeight: 700, color: '#fff', marginBottom: 4, display: 'flex', alignItems: 'center', gap: 8 }}>
                  <Move size={18} color="var(--accent-cyan)" /> Sensor Mount Placement
                </h3>
                <p style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                  Drag the sensor puck on the canvas or enter exact physical offsets.
                </p>
              </div>

              {/* Mount Presets */}
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 8 }}>
                {[
                  { id: 'TOP', label: 'Top Center' },
                  { id: 'BOTTOM', label: 'Bottom Center' },
                  { id: 'LEFT', label: 'Left Side' },
                  { id: 'RIGHT', label: 'Right Side' },
                  { id: 'CENTER', label: 'Center Front' },
                  { id: 'CUSTOM', label: 'Custom' },
                ].map((item) => (
                  <button
                    key={item.id}
                    onClick={() => applyMountPreset(item.id as any)}
                    style={{
                      padding: '8px',
                      borderRadius: 6,
                      fontSize: 11,
                      fontWeight: 600,
                      backgroundColor: sensor.mount_position === item.id ? 'var(--accent-cyan)' : 'var(--bg-surface-active)',
                      color: sensor.mount_position === item.id ? '#000' : '#fff',
                      border: '1px solid var(--border-strong)',
                    }}
                  >
                    {item.label}
                  </button>
                ))}
              </div>

              {/* Offset X & Y */}
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
                <div>
                  <label style={{ fontSize: 11, color: 'var(--text-tertiary)', display: 'block', marginBottom: 4 }}>Offset X (meters)</label>
                  <input
                    type="number"
                    step="0.05"
                    value={sensor.offset_x_m}
                    onChange={(e) => updateSensor('offset_x_m', parseFloat(e.target.value) || 0)}
                    style={{
                      width: '100%',
                      padding: '9px 12px',
                      backgroundColor: 'var(--bg-surface-active)',
                      border: '1px solid var(--border-strong)',
                      borderRadius: 6,
                      color: '#fff',
                      fontFamily: 'var(--text-mono)',
                    }}
                  />
                </div>
                <div>
                  <label style={{ fontSize: 11, color: 'var(--text-tertiary)', display: 'block', marginBottom: 4 }}>Offset Y (meters)</label>
                  <input
                    type="number"
                    step="0.05"
                    value={sensor.offset_y_m}
                    onChange={(e) => updateSensor('offset_y_m', parseFloat(e.target.value) || 0)}
                    style={{
                      width: '100%',
                      padding: '9px 12px',
                      backgroundColor: 'var(--bg-surface-active)',
                      border: '1px solid var(--border-strong)',
                      borderRadius: 6,
                      color: '#fff',
                      fontFamily: 'var(--text-mono)',
                    }}
                  />
                </div>
              </div>

              {/* Sensor Distance to Display Plane & 3D Tilt */}
              <div style={{ display: 'grid', gridTemplateColumns: '1.2fr 1fr 1fr', gap: 10 }}>
                <div>
                  <label style={{ fontSize: 11, color: 'var(--text-tertiary)', display: 'block', marginBottom: 4 }}>
                    Dist to Plane Z (m)
                  </label>
                  <input
                    type="number"
                    step="0.01"
                    value={sensor.distance_from_plane_m ?? 0.05}
                    onChange={(e) => updateSensor('distance_from_plane_m', parseFloat(e.target.value) || 0.05)}
                    style={{
                      width: '100%',
                      padding: '9px 12px',
                      backgroundColor: 'var(--bg-surface-active)',
                      border: '1px solid var(--border-strong)',
                      borderRadius: 6,
                      color: '#fff',
                      fontFamily: 'var(--text-mono)',
                    }}
                    title="LiDAR mount distance in front of screen plane in meters (e.g. 0.05m = 5cm)"
                  />
                </div>
                <div>
                  <label style={{ fontSize: 11, color: 'var(--text-tertiary)', display: 'block', marginBottom: 4 }}>
                    Pitch Tilt (°)
                  </label>
                  <input
                    type="number"
                    step="1"
                    value={sensor.sensor_pitch_deg ?? 0.0}
                    onChange={(e) => updateSensor('sensor_pitch_deg', parseFloat(e.target.value) || 0.0)}
                    style={{
                      width: '100%',
                      padding: '9px 12px',
                      backgroundColor: 'var(--bg-surface-active)',
                      border: '1px solid var(--border-strong)',
                      borderRadius: 6,
                      color: '#fff',
                      fontFamily: 'var(--text-mono)',
                    }}
                  />
                </div>
                <div>
                  <label style={{ fontSize: 11, color: 'var(--text-tertiary)', display: 'block', marginBottom: 4 }}>
                    Roll Tilt (°)
                  </label>
                  <input
                    type="number"
                    step="1"
                    value={sensor.sensor_roll_deg ?? 0.0}
                    onChange={(e) => updateSensor('sensor_roll_deg', parseFloat(e.target.value) || 0.0)}
                    style={{
                      width: '100%',
                      padding: '9px 12px',
                      backgroundColor: 'var(--bg-surface-active)',
                      border: '1px solid var(--border-strong)',
                      borderRadius: 6,
                      color: '#fff',
                      fontFamily: 'var(--text-mono)',
                    }}
                  />
                </div>
              </div>

              {/* Rotation & Scan Direction */}
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
                <div>
                  <label style={{ fontSize: 11, color: 'var(--text-tertiary)', display: 'block', marginBottom: 4 }}>Mount Rotation (°)</label>
                  <input
                    type="number"
                    step="5"
                    value={sensor.rotation_deg}
                    onChange={(e) => updateSensor('rotation_deg', parseFloat(e.target.value) || 0)}
                    style={{
                      width: '100%',
                      padding: '9px 12px',
                      backgroundColor: 'var(--bg-surface-active)',
                      border: '1px solid var(--border-strong)',
                      borderRadius: 6,
                      color: '#fff',
                      fontFamily: 'var(--text-mono)',
                    }}
                  />
                </div>
                <div>
                  <label style={{ fontSize: 11, color: 'var(--text-tertiary)', display: 'block', marginBottom: 4 }}>Scan Direction</label>
                  <select
                    value={sensor.scan_direction}
                    onChange={(e) => updateSensor('scan_direction', e.target.value)}
                    style={{
                      width: '100%',
                      padding: '9px 12px',
                      backgroundColor: 'var(--bg-surface-active)',
                      border: '1px solid var(--border-strong)',
                      borderRadius: 6,
                      color: '#fff',
                    }}
                  >
                    <option value="CLOCKWISE">Clockwise (CW)</option>
                    <option value="COUNTER_CLOCKWISE">Counter-Clockwise (CCW)</option>
                  </select>
                </div>
              </div>

              {/* Flip Switches & Threshold */}
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 10 }}>
                <button
                  onClick={() => updateSensor('flip_x', !sensor.flip_x)}
                  style={{
                    padding: '8px',
                    borderRadius: 6,
                    fontSize: 11,
                    fontWeight: 600,
                    backgroundColor: sensor.flip_x ? '#f59e0b' : 'var(--bg-surface-active)',
                    color: sensor.flip_x ? '#000' : '#fff',
                    border: '1px solid var(--border-strong)',
                  }}
                >
                  Flip X: {sensor.flip_x ? 'ON' : 'OFF'}
                </button>
                <button
                  onClick={() => updateSensor('flip_y', !sensor.flip_y)}
                  style={{
                    padding: '8px',
                    borderRadius: 6,
                    fontSize: 11,
                    fontWeight: 600,
                    backgroundColor: sensor.flip_y ? '#f59e0b' : 'var(--bg-surface-active)',
                    color: sensor.flip_y ? '#000' : '#fff',
                    border: '1px solid var(--border-strong)',
                  }}
                >
                  Flip Y: {sensor.flip_y ? 'ON' : 'OFF'}
                </button>
                <div>
                  <input
                    type="number"
                    step="0.01"
                    value={sensor.interaction_plane_offset_m}
                    onChange={(e) => updateSensor('interaction_plane_offset_m', parseFloat(e.target.value) || 0.08)}
                    placeholder="Depth threshold"
                    title="Active touch threshold offset (meters)"
                    style={{
                      width: '100%',
                      padding: '8px',
                      backgroundColor: 'var(--bg-surface-active)',
                      border: '1px solid var(--border-strong)',
                      borderRadius: 6,
                      color: '#fff',
                      fontSize: 12,
                      fontFamily: 'var(--text-mono)',
                    }}
                  />
                </div>
              </div>

              <div style={{ display: 'flex', gap: 10, marginTop: 6 }}>
                <button
                  onClick={() => setActiveStep(2)}
                  style={{
                    flex: 1,
                    padding: '11px',
                    backgroundColor: 'var(--bg-surface-active)',
                    border: '1px solid var(--border-strong)',
                    borderRadius: 8,
                    color: '#fff',
                    fontWeight: 600,
                    fontSize: 13,
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    gap: 8,
                  }}
                >
                  <ArrowLeft size={15} /> Back
                </button>
                <button
                  onClick={() => setActiveStep(4)}
                  style={{
                    flex: 1.5,
                    padding: '11px',
                    backgroundColor: 'var(--bg-surface-active)',
                    border: '1px solid var(--border-strong)',
                    borderRadius: 8,
                    color: '#fff',
                    fontWeight: 600,
                    fontSize: 13,
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    gap: 8,
                  }}
                >
                  Next: Active Zone & Filters <ArrowRight size={15} />
                </button>
              </div>
            </div>
          )}

          {/* STEP 4: INTERACTION ZONE & FILTERING */}
          {activeStep === 4 && (
            <div
              style={{
                backgroundColor: 'var(--bg-surface)',
                padding: 24,
                borderRadius: 12,
                border: '1px solid var(--border-subtle)',
                display: 'flex',
                flexDirection: 'column',
                gap: 18,
              }}
            >
              <div>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
                  <h3 style={{ fontSize: 16, fontWeight: 700, color: '#fff', display: 'flex', alignItems: 'center', gap: 8 }}>
                    <SlidersHorizontal size={18} color="#a855f7" /> Interaction Zone & Filters
                  </h3>
                  <button
                    onClick={handleFitZoneToDisplay}
                    style={{
                      padding: '4px 10px',
                      backgroundColor: 'rgba(56,189,248,0.15)',
                      border: '1px solid #38bdf8',
                      borderRadius: 6,
                      color: '#38bdf8',
                      fontSize: 11,
                      fontWeight: 600,
                    }}
                  >
                    Fit to Display
                  </button>
                </div>
                <p style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                  Set boundary limits and noise filtering to reject spurious ambient reflections.
                </p>
              </div>

              {/* Zone Shape */}
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
                <button
                  onClick={() => updateCalibration('zone_shape', 'RECTANGLE')}
                  style={{
                    padding: '9px',
                    borderRadius: 8,
                    fontSize: 12,
                    fontWeight: 600,
                    backgroundColor: calibration.zone_shape === 'RECTANGLE' ? 'var(--accent-cyan)' : 'var(--bg-surface-active)',
                    color: calibration.zone_shape === 'RECTANGLE' ? '#000' : '#fff',
                    border: '1px solid var(--border-strong)',
                  }}
                >
                  Rectangle Zone
                </button>
                <button
                  onClick={() => updateCalibration('zone_shape', 'CIRCLE')}
                  style={{
                    padding: '9px',
                    borderRadius: 8,
                    fontSize: 12,
                    fontWeight: 600,
                    backgroundColor: calibration.zone_shape === 'CIRCLE' ? '#a855f7' : 'var(--bg-surface-active)',
                    color: calibration.zone_shape === 'CIRCLE' ? '#000' : '#fff',
                    border: '1px solid var(--border-strong)',
                  }}
                >
                  Circle Zone
                </button>
              </div>

              {/* Zone Coordinates */}
              {calibration.zone_shape === 'RECTANGLE' ? (
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
                  <div>
                    <label style={{ fontSize: 11, color: 'var(--text-tertiary)', display: 'block', marginBottom: 4 }}>Min X (m)</label>
                    <input
                      type="number"
                      step="0.05"
                      value={calibration.rect_min_x}
                      onChange={(e) => updateCalibration('rect_min_x', parseFloat(e.target.value) || -1)}
                      style={{
                        width: '100%',
                        padding: '8px 10px',
                        backgroundColor: 'var(--bg-surface-active)',
                        border: '1px solid var(--border-strong)',
                        borderRadius: 6,
                        color: '#fff',
                        fontFamily: 'var(--text-mono)',
                      }}
                    />
                  </div>
                  <div>
                    <label style={{ fontSize: 11, color: 'var(--text-tertiary)', display: 'block', marginBottom: 4 }}>Max X (m)</label>
                    <input
                      type="number"
                      step="0.05"
                      value={calibration.rect_max_x}
                      onChange={(e) => updateCalibration('rect_max_x', parseFloat(e.target.value) || 1)}
                      style={{
                        width: '100%',
                        padding: '8px 10px',
                        backgroundColor: 'var(--bg-surface-active)',
                        border: '1px solid var(--border-strong)',
                        borderRadius: 6,
                        color: '#fff',
                        fontFamily: 'var(--text-mono)',
                      }}
                    />
                  </div>
                  <div>
                    <label style={{ fontSize: 11, color: 'var(--text-tertiary)', display: 'block', marginBottom: 4 }}>Min Y (m)</label>
                    <input
                      type="number"
                      step="0.05"
                      value={calibration.rect_min_y}
                      onChange={(e) => updateCalibration('rect_min_y', parseFloat(e.target.value) || -1)}
                      style={{
                        width: '100%',
                        padding: '8px 10px',
                        backgroundColor: 'var(--bg-surface-active)',
                        border: '1px solid var(--border-strong)',
                        borderRadius: 6,
                        color: '#fff',
                        fontFamily: 'var(--text-mono)',
                      }}
                    />
                  </div>
                  <div>
                    <label style={{ fontSize: 11, color: 'var(--text-tertiary)', display: 'block', marginBottom: 4 }}>Max Y (m)</label>
                    <input
                      type="number"
                      step="0.05"
                      value={calibration.rect_max_y}
                      onChange={(e) => updateCalibration('rect_max_y', parseFloat(e.target.value) || 1)}
                      style={{
                        width: '100%',
                        padding: '8px 10px',
                        backgroundColor: 'var(--bg-surface-active)',
                        border: '1px solid var(--border-strong)',
                        borderRadius: 6,
                        color: '#fff',
                        fontFamily: 'var(--text-mono)',
                      }}
                    />
                  </div>
                </div>
              ) : (
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
                  <div>
                    <label style={{ fontSize: 11, color: 'var(--text-tertiary)', display: 'block', marginBottom: 4 }}>Center X (m)</label>
                    <input
                      type="number"
                      step="0.05"
                      value={calibration.circle_center_x}
                      onChange={(e) => updateCalibration('circle_center_x', parseFloat(e.target.value) || 0)}
                      style={{
                        width: '100%',
                        padding: '8px 10px',
                        backgroundColor: 'var(--bg-surface-active)',
                        border: '1px solid var(--border-strong)',
                        borderRadius: 6,
                        color: '#fff',
                        fontFamily: 'var(--text-mono)',
                      }}
                    />
                  </div>
                  <div>
                    <label style={{ fontSize: 11, color: 'var(--text-tertiary)', display: 'block', marginBottom: 4 }}>Center Y (m)</label>
                    <input
                      type="number"
                      step="0.05"
                      value={calibration.circle_center_y}
                      onChange={(e) => updateCalibration('circle_center_y', parseFloat(e.target.value) || 0)}
                      style={{
                        width: '100%',
                        padding: '8px 10px',
                        backgroundColor: 'var(--bg-surface-active)',
                        border: '1px solid var(--border-strong)',
                        borderRadius: 6,
                        color: '#fff',
                        fontFamily: 'var(--text-mono)',
                      }}
                    />
                  </div>
                  <div>
                    <label style={{ fontSize: 11, color: 'var(--text-tertiary)', display: 'block', marginBottom: 4 }}>Radius (m)</label>
                    <input
                      type="number"
                      step="0.05"
                      value={calibration.circle_radius}
                      onChange={(e) => updateCalibration('circle_radius', parseFloat(e.target.value) || 1.5)}
                      style={{
                        width: '100%',
                        padding: '8px 10px',
                        backgroundColor: 'var(--bg-surface-active)',
                        border: '1px solid var(--border-strong)',
                        borderRadius: 6,
                        color: '#fff',
                        fontFamily: 'var(--text-mono)',
                      }}
                    />
                  </div>
                </div>
              )}

              {/* Background Subtraction Model */}
              <div style={{ borderTop: '1px solid var(--border-subtle)', paddingTop: 14, display: 'flex', flexDirection: 'column', gap: 10 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <div>
                    <h4 style={{ fontSize: 13, fontWeight: 700, color: '#fff', display: 'flex', alignItems: 'center', gap: 6 }}>
                      <Layers size={15} color="var(--accent-cyan)" /> Background Subtraction Model
                    </h4>
                    <p style={{ fontSize: 11, color: 'var(--text-secondary)', marginTop: 2 }}>
                      Learns static scene obstacles & bezels over 3 seconds to filter them out of touches.
                    </p>
                  </div>
                  <span
                    style={{
                      padding: '2px 8px',
                      borderRadius: 4,
                      fontSize: 10,
                      fontWeight: 700,
                      backgroundColor: state?.background?.is_capturing
                        ? 'rgba(56, 189, 248, 0.2)'
                        : state?.background?.is_calibrated
                        ? 'rgba(0, 255, 170, 0.2)'
                        : 'rgba(255, 255, 255, 0.08)',
                      color: state?.background?.is_capturing
                        ? '#38bdf8'
                        : state?.background?.is_calibrated
                        ? '#00ffaa'
                        : 'var(--text-tertiary)',
                      border: `1px solid ${
                        state?.background?.is_capturing
                          ? '#38bdf8'
                          : state?.background?.is_calibrated
                          ? '#00ffaa'
                          : 'var(--border-subtle)'
                      }`,
                    }}
                  >
                    {state?.background?.is_capturing
                      ? `CAPTURING (${Math.round((state.background.progress || 0) * 100)}%)`
                      : state?.background?.is_calibrated
                      ? 'CALIBRATED'
                      : 'NO BASELINE'}
                  </span>
                </div>

                {state?.background?.is_capturing && (
                  <div style={{ height: 4, borderRadius: 2, backgroundColor: 'rgba(255,255,255,0.1)', overflow: 'hidden' }}>
                    <div
                      style={{
                        height: '100%',
                        width: `${Math.round((state.background.progress || 0) * 100)}%`,
                        backgroundColor: '#38bdf8',
                        transition: 'width 0.2s ease',
                      }}
                    />
                  </div>
                )}

                <div style={{ display: 'grid', gridTemplateColumns: '1.2fr 1fr', gap: 10 }}>
                  <button
                    onClick={() => onSendCommand({ action: 'bg_start_capture', duration_sec: 3.0 })}
                    disabled={state?.background?.is_capturing}
                    style={{
                      padding: '8px 12px',
                      backgroundColor: 'rgba(0, 255, 170, 0.15)',
                      border: '1px solid #00ffaa',
                      borderRadius: 6,
                      color: '#00ffaa',
                      fontSize: 12,
                      fontWeight: 600,
                      cursor: state?.background?.is_capturing ? 'not-allowed' : 'pointer',
                    }}
                  >
                    Capture Background (3s)
                  </button>
                  <button
                    onClick={() => onSendCommand({ action: 'bg_clear' })}
                    style={{
                      padding: '8px 12px',
                      backgroundColor: 'var(--bg-surface-active)',
                      border: '1px solid var(--border-strong)',
                      borderRadius: 6,
                      color: '#fff',
                      fontSize: 12,
                      fontWeight: 600,
                      cursor: 'pointer',
                    }}
                  >
                    Clear Background
                  </button>
                </div>
              </div>

              {/* Signal Filtering Controls */}
              <div style={{ borderTop: '1px solid var(--border-subtle)', paddingTop: 14, display: 'flex', flexDirection: 'column', gap: 10 }}>
                <h4 style={{ fontSize: 13, fontWeight: 700, color: '#fff', display: 'flex', alignItems: 'center', gap: 6 }}>
                  <Sliders size={15} color="#38bdf8" /> Signal & Range Filtering
                </h4>
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 10 }}>
                  <div>
                    <label style={{ fontSize: 11, color: 'var(--text-tertiary)', display: 'block', marginBottom: 2 }}>Min Dist (m)</label>
                    <input
                      type="number"
                      step="0.05"
                      value={filtering.min_distance_m}
                      onChange={(e) => updateFiltering('min_distance_m', parseFloat(e.target.value) || 0.15)}
                      style={{
                        width: '100%',
                        padding: '8px 10px',
                        backgroundColor: 'var(--bg-surface-active)',
                        border: '1px solid var(--border-strong)',
                        borderRadius: 6,
                        color: '#fff',
                        fontFamily: 'var(--text-mono)',
                      }}
                    />
                    <span style={{ fontSize: 10, color: 'var(--text-tertiary)', marginTop: 2, display: 'block' }}>
                      Clip close reflections & casing
                    </span>
                  </div>
                  <div>
                    <label style={{ fontSize: 11, color: 'var(--text-tertiary)', display: 'block', marginBottom: 2 }}>Max Dist (m)</label>
                    <input
                      type="number"
                      step="0.5"
                      value={filtering.max_distance_m ?? 8.0}
                      onChange={(e) => updateFiltering('max_distance_m', parseFloat(e.target.value) || 8.0)}
                      style={{
                        width: '100%',
                        padding: '8px 10px',
                        backgroundColor: 'var(--bg-surface-active)',
                        border: '1px solid var(--border-strong)',
                        borderRadius: 6,
                        color: '#fff',
                        fontFamily: 'var(--text-mono)',
                      }}
                    />
                    <span style={{ fontSize: 10, color: 'var(--text-tertiary)', marginTop: 2, display: 'block' }}>
                      Far-field range cutoff
                    </span>
                  </div>
                  <div>
                    <label style={{ fontSize: 11, color: 'var(--text-tertiary)', display: 'block', marginBottom: 2 }}>Min Intensity</label>
                    <input
                      type="number"
                      step="1"
                      value={filtering.min_intensity}
                      onChange={(e) => updateFiltering('min_intensity', parseInt(e.target.value) || 0)}
                      style={{
                        width: '100%',
                        padding: '8px 10px',
                        backgroundColor: 'var(--bg-surface-active)',
                        border: '1px solid var(--border-strong)',
                        borderRadius: 6,
                        color: '#fff',
                        fontFamily: 'var(--text-mono)',
                      }}
                    />
                    <span style={{ fontSize: 10, color: 'var(--text-tertiary)', marginTop: 2, display: 'block' }}>
                      Filter low reflectivity glare & dust
                    </span>
                  </div>
                </div>

                <label style={{ display: 'flex', alignItems: 'center', gap: 8, cursor: 'pointer', fontSize: 12, color: '#fff', marginTop: 4 }}>
                  <input
                    type="checkbox"
                    checked={!!filtering.near_noise_filter}
                    onChange={(e) => updateFiltering('near_noise_filter', e.target.checked)}
                    style={{ width: 16, height: 16, accentColor: 'var(--accent-cyan)', cursor: 'pointer' }}
                  />
                  <span>Suppress Near-Noise Reflection Halo (&lt; 0.15m)
                    <span style={{ fontSize: 10, color: 'var(--text-tertiary)', marginLeft: 6 }}>
                      (Eliminates sensor lens optical crosstalk & housing reflections)
                    </span>
                  </span>
                </label>
              </div>

              {/* Tracking & Micro-Jitter Suppression */}
              <div style={{ borderTop: '1px solid var(--border-subtle)', paddingTop: 14, display: 'flex', flexDirection: 'column', gap: 12 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <h4 style={{ fontSize: 13, fontWeight: 700, color: '#fff', display: 'flex', alignItems: 'center', gap: 6 }}>
                    <Activity size={15} color="#a855f7" /> Tracking & Micro-Jitter Filtration
                  </h4>
                  <span style={{ fontSize: 11, color: 'var(--text-tertiary)', fontFamily: 'var(--text-mono)' }}>
                    Filter: {tracker.filter_type || 'DEMA'}
                  </span>
                </div>

                <div style={{ display: 'grid', gridTemplateColumns: '1.2fr 1fr', gap: 10 }}>
                  <div>
                    <label style={{ fontSize: 11, color: 'var(--text-tertiary)', display: 'block', marginBottom: 2 }}>Filter Algorithm</label>
                    <select
                      value={tracker.filter_type || 'DEMA'}
                      onChange={(e) => updateTracker('filter_type', e.target.value)}
                      style={{
                        width: '100%',
                        padding: '8px 10px',
                        backgroundColor: 'var(--bg-surface-active)',
                        border: '1px solid var(--border-strong)',
                        borderRadius: 6,
                        color: '#fff',
                        fontSize: 12,
                      }}
                    >
                      <option value="DEMA">DEMA (Double EMA - Low Lag)</option>
                      <option value="EMA">EMA (Standard Exponential)</option>
                      <option value="MEDIAN">MEDIAN (Outlier Rolling Median)</option>
                    </select>
                    <span style={{ fontSize: 10, color: 'var(--text-tertiary)', marginTop: 2, display: 'block' }}>
                      {tracker.filter_type === 'MEDIAN'
                        ? 'Rejects sudden 1-frame outlier spikes'
                        : tracker.filter_type === 'EMA'
                        ? 'Standard exponential smoothing'
                        : 'Predictive double-EMA with ~40% lower lag'}
                    </span>
                  </div>
                  <div>
                    <label style={{ fontSize: 11, color: 'var(--text-tertiary)', display: 'block', marginBottom: 2 }}>
                      Smoothing Alpha ({tracker.smoothing_factor ?? 0.3})
                    </label>
                    <input
                      type="range"
                      min="0.05"
                      max="0.95"
                      step="0.05"
                      value={tracker.smoothing_factor ?? 0.3}
                      onChange={(e) => updateTracker('smoothing_factor', parseFloat(e.target.value))}
                      style={{ width: '100%', accentColor: '#a855f7', cursor: 'pointer', marginTop: 6 }}
                    />
                    <span style={{ fontSize: 10, color: 'var(--text-tertiary)', marginTop: 2, display: 'block' }}>
                      Lower = smoother, Higher = faster reaction
                    </span>
                  </div>
                </div>

                {/* Adaptive Deadzone & Touch Anchor */}
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
                  <div>
                    <label style={{ fontSize: 11, color: 'var(--text-tertiary)', display: 'block', marginBottom: 2 }}>
                      Adaptive Deadzone (mm)
                    </label>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                      <input
                        type="checkbox"
                        checked={tracker.adaptive_deadzone_enabled !== false}
                        onChange={(e) => updateTracker('adaptive_deadzone_enabled', e.target.checked)}
                        style={{ width: 16, height: 16, accentColor: '#a855f7', cursor: 'pointer' }}
                        title="Enable adaptive velocity-scaled deadzone"
                      />
                      <input
                        type="number"
                        step="0.5"
                        min="0"
                        max="25"
                        value={((tracker.deadzone_base_m ?? 0.004) * 1000).toFixed(1)}
                        onChange={(e) => updateTracker('deadzone_base_m', (parseFloat(e.target.value) || 4) / 1000)}
                        style={{
                          flex: 1,
                          padding: '7px 8px',
                          backgroundColor: 'var(--bg-surface-active)',
                          border: '1px solid var(--border-strong)',
                          borderRadius: 6,
                          color: '#fff',
                          fontFamily: 'var(--text-mono)',
                          fontSize: 12,
                        }}
                      />
                      <span style={{ fontSize: 11, color: 'var(--text-tertiary)' }}>mm</span>
                    </div>
                    <span style={{ fontSize: 10, color: 'var(--text-tertiary)', marginTop: 2, display: 'block' }}>
                      Kills stationary jitter, contracts dynamically when moving
                    </span>
                  </div>

                  <div>
                    <label style={{ fontSize: 11, color: 'var(--text-tertiary)', display: 'block', marginBottom: 2 }}>
                      Touch Anchor Mode
                    </label>
                    <select
                      value={tracker.touch_anchor_mode || 'WRIST_CENTROID'}
                      onChange={(e) => updateTracker('touch_anchor_mode', e.target.value)}
                      style={{
                        width: '100%',
                        padding: '8px 10px',
                        backgroundColor: 'var(--bg-surface-active)',
                        border: '1px solid var(--border-strong)',
                        borderRadius: 6,
                        color: '#fff',
                        fontSize: 12,
                      }}
                    >
                      <option value="WRIST_CENTROID">WRIST_CENTROID (Ultra-Stable)</option>
                      <option value="LEADING_EDGE">LEADING_EDGE (Fast Reach)</option>
                      <option value="FINGERTIP_PROXY">FINGERTIP_PROXY (Pen-Point)</option>
                    </select>
                    <span style={{ fontSize: 10, color: 'var(--text-tertiary)', marginTop: 2, display: 'block' }}>
                      {tracker.touch_anchor_mode === 'FINGERTIP_PROXY'
                        ? '2D PCA extremity detection for pointing'
                        : tracker.touch_anchor_mode === 'LEADING_EDGE'
                        ? 'Nearest cluster point to display perimeter'
                        : 'Spatial median of cluster (maximum stability)'}
                    </span>
                  </div>
                </div>

                {/* Hand Touch Mode, Confirmation & Timeout */}
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 10 }}>
                  <div>
                    <label style={{ fontSize: 11, color: 'var(--text-tertiary)', display: 'block', marginBottom: 2 }}>
                      Hand Touch Mode
                    </label>
                    <select
                      value={tracker.hand_touch_mode || 'FINGERTIP'}
                      onChange={(e) => updateTracker('hand_touch_mode', e.target.value)}
                      style={{
                        width: '100%',
                        padding: '7px 8px',
                        backgroundColor: 'var(--bg-surface-active)',
                        border: '1px solid var(--border-strong)',
                        borderRadius: 6,
                        color: '#fff',
                        fontSize: 11,
                      }}
                    >
                      <option value="FINGERTIP">FINGERTIP</option>
                      <option value="CENTROID">CENTROID</option>
                    </select>
                    <span style={{ fontSize: 10, color: 'var(--text-tertiary)', marginTop: 2, display: 'block' }}>
                      Calibration point mode
                    </span>
                  </div>
                  <div>
                    <label style={{ fontSize: 11, color: 'var(--text-tertiary)', display: 'block', marginBottom: 2 }}>
                      Confirm (frames)
                    </label>
                    <input
                      type="number"
                      min="1"
                      max="10"
                      value={tracker.confirmation_frames ?? 2}
                      onChange={(e) => updateTracker('confirmation_frames', parseInt(e.target.value) || 2)}
                      style={{
                        width: '100%',
                        padding: '7px 8px',
                        backgroundColor: 'var(--bg-surface-active)',
                        border: '1px solid var(--border-strong)',
                        borderRadius: 6,
                        color: '#fff',
                        fontFamily: 'var(--text-mono)',
                        fontSize: 12,
                      }}
                    />
                    <span style={{ fontSize: 10, color: 'var(--text-tertiary)', marginTop: 2, display: 'block' }}>
                      Frames to confirm touch
                    </span>
                  </div>
                  <div>
                    <label style={{ fontSize: 11, color: 'var(--text-tertiary)', display: 'block', marginBottom: 2 }}>
                      Lost Timeout (ms)
                    </label>
                    <input
                      type="number"
                      min="20"
                      max="1000"
                      step="20"
                      value={Math.round((tracker.lost_timeout_sec ?? 0.12) * 1000)}
                      onChange={(e) => updateTracker('lost_timeout_sec', (parseInt(e.target.value) || 120) / 1000)}
                      style={{
                        width: '100%',
                        padding: '7px 8px',
                        backgroundColor: 'var(--bg-surface-active)',
                        border: '1px solid var(--border-strong)',
                        borderRadius: 6,
                        color: '#fff',
                        fontFamily: 'var(--text-mono)',
                        fontSize: 12,
                      }}
                    />
                    <span style={{ fontSize: 10, color: 'var(--text-tertiary)', marginTop: 2, display: 'block' }}>
                      Hold window before release
                    </span>
                  </div>
                </div>

                {/* Advanced Tracker Settings */}
                <div style={{ borderTop: '1px solid var(--border-subtle)', paddingTop: 12, display: 'flex', flexDirection: 'column', gap: 10, marginTop: 4 }}>
                  <h5 style={{ fontSize: 12, fontWeight: 700, color: 'var(--text-secondary)', display: 'flex', alignItems: 'center', gap: 6, marginBottom: 0 }}>
                    <SlidersHorizontal size={13} color="#a855f7" /> Advanced Tracker Settings
                  </h5>
                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
                    <div>
                      <label style={{ fontSize: 11, color: 'var(--text-tertiary)', display: 'block', marginBottom: 2 }}>
                        Jump Threshold (mm)
                      </label>
                      <input
                        type="number"
                        min="50"
                        max="500"
                        step="10"
                        value={Math.round(((tracker as any).jump_threshold_m ?? 0.15) * 1000)}
                        onChange={(e) => updateTracker('jump_threshold_m', (parseInt(e.target.value) || 150) / 1000)}
                        style={{
                          width: '100%',
                          padding: '7px 8px',
                          backgroundColor: 'var(--bg-surface-active)',
                          border: '1px solid var(--border-strong)',
                          borderRadius: 6,
                          color: '#fff',
                          fontFamily: 'var(--text-mono)',
                          fontSize: 12,
                        }}
                      />
                      <span style={{ fontSize: 10, color: 'var(--text-tertiary)', marginTop: 2, display: 'block' }}>
                        Max allowed displacement before new track
                      </span>
                    </div>
                    <div>
                      <label style={{ fontSize: 11, color: 'var(--text-tertiary)', display: 'block', marginBottom: 2 }}>
                        Min Cluster Points
                      </label>
                      <input
                        type="number"
                        min="1"
                        max="20"
                        value={tracker.min_cluster_points ?? 3}
                        onChange={(e) => updateTracker('min_cluster_points', parseInt(e.target.value) || 3)}
                        style={{
                          width: '100%',
                          padding: '7px 8px',
                          backgroundColor: 'var(--bg-surface-active)',
                          border: '1px solid var(--border-strong)',
                          borderRadius: 6,
                          color: '#fff',
                          fontFamily: 'var(--text-mono)',
                          fontSize: 12,
                        }}
                      />
                      <span style={{ fontSize: 10, color: 'var(--text-tertiary)', marginTop: 2, display: 'block' }}>
                        Min reflections to form a valid entity
                      </span>
                    </div>
                  </div>

                  {/* DBSCAN toggle */}
                  <div style={{ padding: '10px 12px', backgroundColor: 'rgba(168,85,247,0.07)', border: '1px solid rgba(168,85,247,0.2)', borderRadius: 8, display: 'flex', flexDirection: 'column', gap: 8 }}>
                    <label style={{ display: 'flex', alignItems: 'center', gap: 8, cursor: 'pointer', fontSize: 12, color: '#fff' }}>
                      <input
                        type="checkbox"
                        checked={!!(tracker as any).use_dbscan}
                        onChange={(e) => updateTracker('use_dbscan', e.target.checked)}
                        style={{ width: 16, height: 16, accentColor: '#a855f7', cursor: 'pointer' }}
                      />
                      <span>Use DBSCAN Clustering
                        <span style={{ fontSize: 10, color: '#00ffaa', marginLeft: 6 }}>(Density-based noise rejection)</span>
                      </span>
                    </label>
                    <span style={{ fontSize: 10, color: 'var(--text-secondary)' }}>
                      Uses density-reachability clustering to separate touch blobs from scattered ambient noise.
                    </span>
                    {!!(tracker as any).use_dbscan && (
                      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
                        <div>
                          <label style={{ fontSize: 11, color: 'var(--text-tertiary)', display: 'block', marginBottom: 2 }}>DBSCAN ε (mm)</label>
                          <input
                            type="number"
                            min="20"
                            max="300"
                            step="5"
                            value={Math.round(((tracker as any).dbscan_epsilon_m ?? 0.08) * 1000)}
                            onChange={(e) => updateTracker('dbscan_epsilon_m', (parseInt(e.target.value) || 80) / 1000)}
                            style={{ width: '100%', padding: '7px 8px', backgroundColor: 'var(--bg-surface-active)', border: '1px solid var(--border-strong)', borderRadius: 6, color: '#fff', fontFamily: 'var(--text-mono)', fontSize: 12 }}
                          />
                          <span style={{ fontSize: 10, color: 'var(--text-tertiary)', marginTop: 2, display: 'block' }}>
                            Neighborhood search radius
                          </span>
                        </div>
                        <div>
                          <label style={{ fontSize: 11, color: 'var(--text-tertiary)', display: 'block', marginBottom: 2 }}>Min Samples</label>
                          <input
                            type="number"
                            min="1"
                            max="20"
                            value={(tracker as any).dbscan_min_samples ?? 3}
                            onChange={(e) => updateTracker('dbscan_min_samples', parseInt(e.target.value) || 3)}
                            style={{ width: '100%', padding: '7px 8px', backgroundColor: 'var(--bg-surface-active)', border: '1px solid var(--border-strong)', borderRadius: 6, color: '#fff', fontFamily: 'var(--text-mono)', fontSize: 12 }}
                          />
                          <span style={{ fontSize: 10, color: 'var(--text-tertiary)', marginTop: 2, display: 'block' }}>
                            Density threshold for core point
                          </span>
                        </div>
                      </div>
                    )}
                  </div>

                  {/* Bounded Forward Latency Predictor */}
                  <div style={{ padding: '10px 12px', backgroundColor: 'rgba(0, 229, 255, 0.07)', border: '1px solid rgba(0, 229, 255, 0.25)', borderRadius: 8, display: 'flex', flexDirection: 'column', gap: 8 }}>
                    <label style={{ display: 'flex', alignItems: 'center', gap: 8, cursor: 'pointer', fontSize: 12, color: '#fff' }}>
                      <input
                        type="checkbox"
                        checked={!!tracker.prediction_enabled}
                        onChange={(e) => updateTracker('prediction_enabled', e.target.checked)}
                        style={{ width: 16, height: 16, accentColor: 'var(--accent-cyan)', cursor: 'pointer' }}
                      />
                      <span>Forward Motion Predictor
                        <span style={{ fontSize: 10, color: 'var(--accent-cyan)', marginLeft: 6 }}>(Latency Compensation)</span>
                      </span>
                    </label>
                    <span style={{ fontSize: 10, color: 'var(--text-secondary)' }}>
                      Bounded velocity-based forward extrapolation to compensate for sensor-to-display visual lag.
                    </span>
                    {!!tracker.prediction_enabled && (
                      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 10 }}>
                        <div>
                          <label style={{ fontSize: 11, color: 'var(--text-tertiary)', display: 'block', marginBottom: 2 }}>Horizon (ms)</label>
                          <input
                            type="number"
                            min="5"
                            max="150"
                            step="5"
                            value={Math.round(tracker.prediction_horizon_ms ?? 30)}
                            onChange={(e) => updateTracker('prediction_horizon_ms', parseFloat(e.target.value) || 30)}
                            style={{ width: '100%', padding: '7px 8px', backgroundColor: 'var(--bg-surface-active)', border: '1px solid var(--border-strong)', borderRadius: 6, color: '#fff', fontFamily: 'var(--text-mono)', fontSize: 12 }}
                          />
                          <span style={{ fontSize: 10, color: 'var(--text-tertiary)', marginTop: 2, display: 'block' }}>
                            Lookahead time
                          </span>
                        </div>
                        <div>
                          <label style={{ fontSize: 11, color: 'var(--text-tertiary)', display: 'block', marginBottom: 2 }}>Max Clamp (mm)</label>
                          <input
                            type="number"
                            min="10"
                            max="150"
                            step="5"
                            value={Math.round(tracker.max_predict_displacement_mm ?? 35)}
                            onChange={(e) => updateTracker('max_predict_displacement_mm', parseFloat(e.target.value) || 35)}
                            style={{ width: '100%', padding: '7px 8px', backgroundColor: 'var(--bg-surface-active)', border: '1px solid var(--border-strong)', borderRadius: 6, color: '#fff', fontFamily: 'var(--text-mono)', fontSize: 12 }}
                          />
                          <span style={{ fontSize: 10, color: 'var(--text-tertiary)', marginTop: 2, display: 'block' }}>
                            Overshoot guard
                          </span>
                        </div>
                        <div>
                          <label style={{ fontSize: 11, color: 'var(--text-tertiary)', display: 'block', marginBottom: 2 }}>Deadband (cm/s)</label>
                          <input
                            type="number"
                            min="1"
                            max="50"
                            step="1"
                            value={Math.round((tracker.prediction_velocity_deadband_mps ?? 0.06) * 100)}
                            onChange={(e) => updateTracker('prediction_velocity_deadband_mps', (parseFloat(e.target.value) || 6) / 100)}
                            style={{ width: '100%', padding: '7px 8px', backgroundColor: 'var(--bg-surface-active)', border: '1px solid var(--border-strong)', borderRadius: 6, color: '#fff', fontFamily: 'var(--text-mono)', fontSize: 12 }}
                          />
                          <span style={{ fontSize: 10, color: 'var(--text-tertiary)', marginTop: 2, display: 'block' }}>
                            Rest deadband
                          </span>
                        </div>
                      </div>
                    )}
                  </div>
                </div>
              </div>

              <div style={{ display: 'flex', gap: 10, marginTop: 6 }}>
                <button
                  onClick={() => setActiveStep(3)}
                  style={{
                    flex: 1,
                    padding: '11px',
                    backgroundColor: 'var(--bg-surface-active)',
                    border: '1px solid var(--border-strong)',
                    borderRadius: 8,
                    color: '#fff',
                    fontWeight: 600,
                    fontSize: 13,
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    gap: 8,
                  }}
                >
                  <ArrowLeft size={15} /> Back
                </button>
                <button
                  onClick={onProceedToCalibration}
                  style={{
                    flex: 1.5,
                    padding: '11px',
                    backgroundColor: '#10b981',
                    border: 'none',
                    borderRadius: 8,
                    color: '#fff',
                    fontWeight: 700,
                    fontSize: 13,
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    gap: 8,
                  }}
                >
                  Proceed to Calibration <ArrowRight size={15} />
                </button>
              </div>
            </div>
          )}
        </div>

        {/* Right Column: Live Interactive 2D Setup Diagram & Radar View */}
        <div
          style={{
            backgroundColor: 'var(--bg-surface)',
            borderRadius: 12,
            border: '1px solid var(--border-subtle)',
            overflow: 'hidden',
            display: 'flex',
            flexDirection: 'column',
            boxShadow: '0 4px 24px rgba(0,0,0,0.3)',
          }}
        >
          {/* Canvas Title Bar */}
          <div
            style={{
              padding: '10px 18px',
              borderBottom: '1px solid var(--border-subtle)',
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              backgroundColor: 'var(--bg-surface-active)',
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <Eye size={16} color="var(--accent-cyan)" />
              <span style={{ fontSize: 13, fontWeight: 700 }}>2D Top-Down Interactive Diagram</span>
            </div>

            {/* Viewport Zoom & Pan Controls */}
            <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  backgroundColor: 'var(--bg-base)',
                  borderRadius: 6,
                  border: '1px solid var(--border-subtle)',
                  padding: 2,
                }}
              >
                <button
                  onClick={() => setZoomFactor((z) => Math.max(0.4, parseFloat((z / 1.25).toFixed(2))))}
                  style={{
                    padding: '3px 7px',
                    backgroundColor: 'transparent',
                    border: 'none',
                    color: '#fff',
                    cursor: 'pointer',
                    borderRadius: 4,
                  }}
                  title="Zoom Out (Mouse Wheel Down)"
                >
                  <ZoomOut size={13} />
                </button>
                <span
                  style={{
                    fontSize: 11,
                    fontFamily: 'var(--text-mono)',
                    padding: '0 6px',
                    color: 'var(--accent-cyan)',
                    fontWeight: 700,
                  }}
                >
                  {Math.round(zoomFactor * 100)}%
                </span>
                <button
                  onClick={() => setZoomFactor((z) => Math.min(15.0, parseFloat((z * 1.25).toFixed(2))))}
                  style={{
                    padding: '3px 7px',
                    backgroundColor: 'transparent',
                    border: 'none',
                    color: '#fff',
                    cursor: 'pointer',
                    borderRadius: 4,
                  }}
                  title="Zoom In (Mouse Wheel Up)"
                >
                  <ZoomIn size={13} />
                </button>
                <button
                  onClick={handleResetCanvasView}
                  style={{
                    padding: '3px 7px',
                    backgroundColor: 'transparent',
                    border: 'none',
                    color: 'var(--text-tertiary)',
                    cursor: 'pointer',
                    borderRadius: 4,
                  }}
                  title="Reset View (100% Zoom & Pan Center)"
                >
                  <RotateCcw size={13} />
                </button>
              </div>

              <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                <div
                  style={{
                    width: 8,
                    height: 8,
                    borderRadius: '50%',
                    backgroundColor: isConnected ? '#00ffaa' : '#f59e0b',
                  }}
                />
                <span style={{ fontSize: 11, fontWeight: 600, color: isConnected ? '#00ffaa' : '#f59e0b' }}>
                  {isConnected ? 'LIVE LIDAR' : isMock ? 'SYNTHETIC' : 'OFFLINE'}
                </span>
              </div>
            </div>
          </div>

          {/* Canvas Element */}
          <div
            style={{
              position: 'relative',
              width: '100%',
              height: 500,
              cursor: isDraggingSensor
                ? 'grabbing'
                : draggedZoneHandle
                ? 'crosshair'
                : isPanning
                ? 'grab'
                : 'default',
            }}
          >
            <canvas
              ref={canvasRef}
              style={{ width: '100%', height: '100%', display: 'block' }}
              onWheel={handleCanvasWheel}
              onMouseDown={handleCanvasMouseDown}
              onMouseMove={handleCanvasMouseMove}
              onMouseUp={handleCanvasMouseUp}
              onMouseLeave={handleCanvasMouseUp}
            />

            {/* Bottom Floating Canvas Legend & HUD */}
            <div
              style={{
                position: 'absolute',
                bottom: 12,
                left: 12,
                right: 12,
                display: 'flex',
                justifyContent: 'space-between',
                padding: '6px 14px',
                backgroundColor: 'rgba(10, 12, 16, 0.88)',
                backdropFilter: 'blur(6px)',
                borderRadius: 8,
                border: '1px solid var(--border-subtle)',
                fontSize: 11,
                color: 'var(--text-secondary)',
              }}
            >
              <div style={{ display: 'flex', gap: 14, alignItems: 'center' }}>
                <span style={{ display: 'flex', alignItems: 'center', gap: 5 }}>
                  <div style={{ width: 10, height: 2, backgroundColor: '#38bdf8' }} /> Display
                </span>
                <span style={{ display: 'flex', alignItems: 'center', gap: 5 }}>
                  <div style={{ width: 10, height: 2, backgroundColor: '#00ffaa', borderStyle: 'dashed' }} /> Zone
                </span>
                <span style={{ display: 'flex', alignItems: 'center', gap: 5 }}>
                  <div style={{ width: 7, height: 7, borderRadius: '50%', backgroundColor: '#00ffaa' }} /> In-Zone: (
                  <strong style={{ color: '#00ffaa' }}>{state?.points?.filter((p) => p[3] === 1).length || 0}</strong>)
                </span>
                <span style={{ display: 'flex', alignItems: 'center', gap: 5 }}>
                  <div style={{ width: 6, height: 6, borderRadius: '50%', backgroundColor: 'rgba(56, 189, 248, 0.75)' }} /> Outside: (
                  <strong style={{ color: '#38bdf8' }}>{state?.points?.filter((p) => p[3] === 0).length || 0}</strong>)
                </span>
                <span style={{ color: 'var(--text-tertiary)' }}>
                  Total Points: <strong style={{ color: '#fff' }}>{state?.points?.length || 0}</strong>
                </span>
              </div>
              <div style={{ fontFamily: 'var(--text-mono)', color: 'var(--text-tertiary)', display: 'flex', gap: 12, alignItems: 'center' }}>
                <span style={{ color: state?.speed_hz ? 'var(--accent-cyan)' : 'var(--text-tertiary)', fontWeight: 600 }}>
                  {state?.speed_hz ? `${state.speed_hz} Hz` : '0 Hz'}
                </span>
                <span style={{ color: tracker.use_dbscan ? '#a855f7' : 'var(--accent-cyan)', fontWeight: 600 }}>
                  {tracker.use_dbscan ? 'DBSCAN' : 'BFS'} • {tracker.filter_type || 'DEMA'}
                </span>
                <span style={{ color: '#00ffaa', fontWeight: 600 }}>
                  Tracks: {state?.tracks?.length || 0}
                </span>
                <span>Offset: X={sensor.offset_x_m.toFixed(2)}m, Y={sensor.offset_y_m.toFixed(2)}m</span>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};

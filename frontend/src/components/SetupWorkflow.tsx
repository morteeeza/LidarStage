import React, { useState, useEffect, useRef, useCallback } from 'react';
import {
  Usb,
  RefreshCw,
  Monitor,
  Square,
  Eraser,
  Maximize2,
  RotateCcw,
  Radio,
  Cpu,
  Link2,
} from 'lucide-react';
import {
  AppConfig,
  LidarState,
  PortInfo,
  MonitorInfo,
  SensorMasterCalibration,
  DisplayConfig,
  SensorPlacementConfig,
  CalibrationConfig,
  SerialConfig,
  FilterConfig,
} from '../types';
import {
  NumericField,
  SelectField,
  ToggleField,
  SliderField,
  SectionPanel,
} from './ui/Controls';
import { ParamTooltip } from './ui/Tooltip';
import { TargetDisplayRouter } from './TargetDisplayRouter';

interface Props {
  config: AppConfig;
  state: LidarState | null;
  ports: PortInfo[];
  monitors: MonitorInfo[];
  sensorMaster: SensorMasterCalibration | null;
  onUpdateConfig: (newConfig: AppConfig) => void;
  onSendCommand: (cmd: Record<string, any>) => void;
  onNavigateTab: (tab: 'calibrate' | 'tracking' | 'stage' | 'outputs' | 'diagnostics') => void;
}

type SetupSection = 'hardware' | 'display_sensor' | 'zone_baseline';

type DragHandle =
  | { kind: 'sensor_move' }
  | { kind: 'sensor_rotate' }
  | { kind: 'display_corner'; sx: -1 | 1; sy: -1 | 1 }
  | { kind: 'zone_move'; startStageX: number; startStageY: number; origRect?: [number, number, number, number]; origCircle?: [number, number] }
  | { kind: 'zone_rect'; left?: boolean; right?: boolean; top?: boolean; bottom?: boolean }
  | { kind: 'zone_circle_radius' }
  | { kind: 'pan'; startScreenX: number; startScreenY: number; origPanX: number; origPanY: number };

const UNIT_FACTORS: Record<'m' | 'cm' | 'mm', number> = {
  m: 1,
  cm: 100,
  mm: 1000,
};

function toMeters(val: number, unit: 'm' | 'cm' | 'mm'): number {
  return val / (UNIT_FACTORS[unit] || 1);
}

function fromMeters(meters: number, unit: 'm' | 'cm' | 'mm'): number {
  const raw = meters * (UNIT_FACTORS[unit] || 1);
  if (unit === 'mm') return Math.round(raw * 10) / 10;
  if (unit === 'cm') return Math.round(raw * 100) / 100;
  return Math.round(raw * 10000) / 10000;
}

function gcd(a: number, b: number): number {
  let x = Math.abs(Math.round(a));
  let y = Math.abs(Math.round(b));
  while (y !== 0) {
    const t = y;
    y = x % y;
    x = t;
  }
  return x || 1;
}

function formatAspect(w: number, h: number): string {
  if (w <= 0 || h <= 0) return 'Custom';
  const d = gcd(w, h);
  const rw = Math.round(w / d);
  const rh = Math.round(h / d);
  if (rw <= 32 && rh <= 32) return `${rw}:${rh}`;
  return `${(w / h).toFixed(2)}:1`;
}

export const SetupWorkflow: React.FC<Props> = ({
  config,
  state,
  ports,
  monitors,
  sensorMaster,
  onUpdateConfig,
  onSendCommand,
  onNavigateTab,
}) => {
  const [section, setSection] = useState<SetupSection>('display_sensor');
  const [selectedPort, setSelectedPort] = useState(config.serial.port || 'AUTO');
  const [baudrate, setBaudrate] = useState(config.serial.baudrate || 230400);
  const [bgDuration, setBgDuration] = useState(3.0);

  // Intrinsic SensorMaster draft state
  const [smRangeScale, setSmRangeScale] = useState(sensorMaster?.range_scale_factor ?? 1.0);
  const [smAngleOffset, setSmAngleOffset] = useState(sensorMaster?.angle_offset_deg ?? 0.0);

  // Interactive CAD Blueprint state
  const canvasContainerRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [canvasSize, setCanvasSize] = useState({ width: 640, height: 480 });
  const [viewZoom, setViewZoom] = useState(1.0);
  const [panPx, setPanPx] = useState({ x: 0, y: 0 });
  const [showRawRays, setShowRawRays] = useState(true);
  const [linkZoneToDisplay, setLinkZoneToDisplay] = useState(true);
  const [snapToGrid, setSnapToGrid] = useState(false);

  // Smooth local drag config so interactive handles update at 60fps with zero WS latency
  const [dragConfig, setDragConfig] = useState<AppConfig | null>(null);
  const activeDragRef = useRef<DragHandle | null>(null);
  const lastDragCommitRef = useRef<number>(0);
  const [hoverCursor, setHoverCursor] = useState<string>('default');
  const [hoverHint, setHoverHint] = useState<string | null>(null);

  const activeCfg = dragConfig ?? config;

  useEffect(() => {
    setSelectedPort(config.serial.port || 'AUTO');
    setBaudrate(config.serial.baudrate || 230400);
  }, [config.serial.port, config.serial.baudrate]);

  useEffect(() => {
    if (sensorMaster) {
      setSmRangeScale(sensorMaster.range_scale_factor);
      setSmAngleOffset(sensorMaster.angle_offset_deg);
    }
  }, [sensorMaster]);

  useEffect(() => {
    const container = canvasContainerRef.current;
    if (!container) return;
    const ro = new ResizeObserver((entries) => {
      for (const entry of entries) {
        const w = Math.max(320, Math.floor(entry.contentRect.width));
        const h = Math.max(320, Math.floor(entry.contentRect.height));
        setCanvasSize({ width: w, height: h });
      }
    });
    ro.observe(container);
    return () => ro.disconnect();
  }, []);

  const updateSerial = (partial: Partial<SerialConfig>) => {
    onUpdateConfig({ ...activeCfg, serial: { ...activeCfg.serial, ...partial } });
  };

  const updateFiltering = (partial: Partial<FilterConfig>) => {
    onUpdateConfig({ ...activeCfg, filtering: { ...activeCfg.filtering, ...partial } });
  };

  const updateDisplay = (partial: Partial<DisplayConfig>, syncZoneIfLinked = false) => {
    const nextDisplay: DisplayConfig = { ...activeCfg.display, ...partial };
    if (
      (partial.resolution_width !== undefined || partial.resolution_height !== undefined) &&
      partial.aspect_ratio === undefined
    ) {
      nextDisplay.aspect_ratio = formatAspect(nextDisplay.resolution_width, nextDisplay.resolution_height);
    }

    let nextCal = activeCfg.calibration;
    if (syncZoneIfLinked && linkZoneToDisplay) {
      const wM = Math.max(0.1, toMeters(nextDisplay.physical_width, nextDisplay.unit));
      const hM = Math.max(0.1, toMeters(nextDisplay.physical_height, nextDisplay.unit));
      const hw = Number((wM / 2).toFixed(4));
      const hh = Number((hM / 2).toFixed(4));
      if (nextCal.zone_shape === 'RECTANGLE') {
        nextCal = {
          ...nextCal,
          rect_min_x: -hw,
          rect_max_x: hw,
          rect_min_y: -hh,
          rect_max_y: hh,
        };
      } else {
        nextCal = {
          ...nextCal,
          circle_center_x: 0,
          circle_center_y: 0,
          circle_radius: Number(Math.hypot(hw, hh).toFixed(4)),
        };
      }
    }
    onUpdateConfig({ ...activeCfg, display: nextDisplay, calibration: nextCal });
  };

  const handleUnitChange = (newUnit: 'm' | 'cm' | 'mm') => {
    const oldUnit = activeCfg.display.unit || 'm';
    if (newUnit === oldUnit) return;
    const wMeters = toMeters(activeCfg.display.physical_width, oldUnit);
    const hMeters = toMeters(activeCfg.display.physical_height, oldUnit);
    updateDisplay({
      unit: newUnit,
      physical_width: fromMeters(wMeters, newUnit),
      physical_height: fromMeters(hMeters, newUnit),
    });
  };

  const updateSensor = (partial: Partial<SensorPlacementConfig>) => {
    const nextSensor: SensorPlacementConfig = { ...activeCfg.sensor, ...partial };
    if (partial.sensor_x_m !== undefined) nextSensor.offset_x_m = partial.sensor_x_m;
    if (partial.sensor_y_m !== undefined) nextSensor.offset_y_m = partial.sensor_y_m;
    if (partial.sensor_z_m !== undefined) nextSensor.distance_from_plane_m = partial.sensor_z_m;
    if (partial.sensor_yaw_deg !== undefined) nextSensor.rotation_deg = partial.sensor_yaw_deg;

    const nextCal: CalibrationConfig = {
      ...activeCfg.calibration,
      flip_x: nextSensor.flip_x,
      flip_y: nextSensor.flip_y,
    };
    onUpdateConfig({ ...activeCfg, sensor: nextSensor, calibration: nextCal });
  };

  const updateCalibration = (partial: Partial<CalibrationConfig>) => {
    onUpdateConfig({ ...activeCfg, calibration: { ...activeCfg.calibration, ...partial } });
  };

  const dispW_m = Math.max(0.05, toMeters(activeCfg.display.physical_width, activeCfg.display.unit));
  const dispH_m = Math.max(0.05, toMeters(activeCfg.display.physical_height, activeCfg.display.unit));

  const applyMountPreset = (pos: 'TOP' | 'BOTTOM' | 'LEFT' | 'RIGHT' | 'CENTER') => {
    const clearance = 0.08;
    let sx = 0;
    let sy = 0;
    let yaw = 0;
    if (pos === 'TOP') {
      sy = Number((dispH_m / 2 + clearance).toFixed(3));
      yaw = 180;
    } else if (pos === 'BOTTOM') {
      sy = Number((-dispH_m / 2 - clearance).toFixed(3));
      yaw = 0;
    } else if (pos === 'LEFT') {
      sx = Number((-dispW_m / 2 - clearance).toFixed(3));
      yaw = 270;
    } else if (pos === 'RIGHT') {
      sx = Number((dispW_m / 2 + clearance).toFixed(3));
      yaw = 90;
    }
    updateSensor({
      mount_position: pos,
      sensor_x_m: sx,
      sensor_y_m: sy,
      sensor_yaw_deg: yaw,
      offset_x_m: sx,
      offset_y_m: sy,
      rotation_deg: yaw,
    });
  };

  const fitZoneToDisplay = () => {
    const halfW = Number((dispW_m / 2).toFixed(4));
    const halfH = Number((dispH_m / 2).toFixed(4));
    if (activeCfg.calibration.zone_shape === 'RECTANGLE') {
      updateCalibration({
        rect_min_x: -halfW,
        rect_max_x: halfW,
        rect_min_y: -halfH,
        rect_max_y: halfH,
      });
    } else {
      const r = Number(Math.hypot(halfW, halfH).toFixed(4));
      updateCalibration({
        circle_center_x: 0,
        circle_center_y: 0,
        circle_radius: r,
      });
    }
  };

  const commitSensorMaster = () => {
    onSendCommand({
      action: 'sensor_master_set',
      calibration: {
        range_scale_factor: smRangeScale,
        angle_offset_deg: smAngleOffset,
        scan_direction: activeCfg.sensor.scan_direction,
        flip_x: activeCfg.sensor.flip_x,
        flip_y: activeCfg.sensor.flip_y,
      },
    });
  };

  // === Geometry Mapping Helpers for Interactive CAD Canvas ===
  const getBlueprintTransform = useCallback(
    (cfg: AppConfig) => {
      const w = canvasSize.width;
      const h = canvasSize.height;
      const dw = Math.max(0.05, toMeters(cfg.display.physical_width, cfg.display.unit));
      const dh = Math.max(0.05, toMeters(cfg.display.physical_height, cfg.display.unit));
      const sx = cfg.sensor.sensor_x_m ?? 0;
      const sy = cfg.sensor.sensor_y_m ?? 0;
      const cal = cfg.calibration;

      const zSpanX =
        cal.zone_shape === 'RECTANGLE'
          ? Math.max(Math.abs(cal.rect_min_x), Math.abs(cal.rect_max_x))
          : Math.abs(cal.circle_center_x) + cal.circle_radius;
      const zSpanY =
        cal.zone_shape === 'RECTANGLE'
          ? Math.max(Math.abs(cal.rect_min_y), Math.abs(cal.rect_max_y))
          : Math.abs(cal.circle_center_y) + cal.circle_radius;

      const neededHalfW = Math.max(dw / 2, zSpanX, Math.abs(sx) + 0.45, 1.4);
      const neededHalfH = Math.max(dh / 2, zSpanY, Math.abs(sy) + 0.45, 1.0);
      const baseScale = Math.min((w - 110) / (neededHalfW * 2), (h - 110) / (neededHalfH * 2));
      const pxPerM = Math.max(24, baseScale * viewZoom);
      const cx = w / 2 + panPx.x;
      const cy = h / 2 + panPx.y;

      return {
        w,
        h,
        dw,
        dh,
        pxPerM,
        cx,
        cy,
        toScreenX: (mX: number) => cx + mX * pxPerM,
        toScreenY: (mY: number) => cy - mY * pxPerM,
        toStageX: (px: number) => (px - cx) / pxPerM,
        toStageY: (py: number) => (cy - py) / pxPerM,
      };
    },
    [canvasSize, viewZoom, panPx]
  );

  // Freeze transform scale slightly while dragging so canvas zoom doesn't jump mid-drag!
  const dragTransformRef = useRef<ReturnType<typeof getBlueprintTransform> | null>(null);

  const hitTestHandles = useCallback(
    (mx: number, my: number, cfg: AppConfig): { handle: DragHandle; cursor: string; hint: string } | null => {
      const tr = dragTransformRef.current ?? getBlueprintTransform(cfg);
      const sx = cfg.sensor.sensor_x_m ?? 0;
      const sy = cfg.sensor.sensor_y_m ?? 0;
      const scx = tr.toScreenX(sx);
      const scy = tr.toScreenY(sy);
      const yawRad = ((cfg.sensor.sensor_yaw_deg || 0) * Math.PI) / 180;
      const fwdX = -Math.sin(yawRad);
      const fwdY = Math.cos(yawRad);
      const tipX = scx + fwdX * 42;
      const tipY = scy - fwdY * 42;

      // 1. Sensor Rotation Handle (tip of optical heading arrow)
      if (Math.hypot(mx - tipX, my - tipY) <= 11) {
        return {
          handle: { kind: 'sensor_rotate' },
          cursor: 'grab',
          hint: 'Drag to rotate sensor yaw (Shift: 15° snap)',
        };
      }

      // 2. Sensor Puck Move Handle
      if (Math.hypot(mx - scx, my - scy) <= 13) {
        return {
          handle: { kind: 'sensor_move' },
          cursor: 'move',
          hint: 'Drag to reposition LiDAR sensor (Shift: 5cm grid snap)',
        };
      }

      // 3. Display Frame Corner Handles (symmetric physical width/height resize)
      const dxLeft = tr.toScreenX(-tr.dw / 2);
      const dxRight = tr.toScreenX(tr.dw / 2);
      const dyTop = tr.toScreenY(tr.dh / 2);
      const dyBottom = tr.toScreenY(-tr.dh / 2);
      const dispCorners: { x: number; y: number; sx: -1 | 1; sy: -1 | 1; cur: string }[] = [
        { x: dxLeft, y: dyTop, sx: -1, sy: 1, cur: 'nwse-resize' },
        { x: dxRight, y: dyTop, sx: 1, sy: 1, cur: 'nesw-resize' },
        { x: dxLeft, y: dyBottom, sx: -1, sy: -1, cur: 'nesw-resize' },
        { x: dxRight, y: dyBottom, sx: 1, sy: -1, cur: 'nwse-resize' },
      ];
      for (const c of dispCorners) {
        if (Math.abs(mx - c.x) <= 9 && Math.abs(my - c.y) <= 9) {
          return {
            handle: { kind: 'display_corner', sx: c.sx, sy: c.sy },
            cursor: c.cur,
            hint: 'Drag corner to resize Physical Display Surface dimensions',
          };
        }
      }

      // 4. Interaction Zone / Coverage Frame Handles
      const cal = cfg.calibration;
      if (cal.zone_shape === 'RECTANGLE') {
        const minX = Math.min(cal.rect_min_x, cal.rect_max_x);
        const maxX = Math.max(cal.rect_min_x, cal.rect_max_x);
        const minY = Math.min(cal.rect_min_y, cal.rect_max_y);
        const maxY = Math.max(cal.rect_min_y, cal.rect_max_y);
        const zx1 = tr.toScreenX(minX);
        const zx2 = tr.toScreenX(maxX);
        const zy1 = tr.toScreenY(maxY);
        const zy2 = tr.toScreenY(minY);
        const zMidX = (zx1 + zx2) / 2;
        const zMidY = (zy1 + zy2) / 2;

        // Zone corners & edge handles
        const zonePts: {
          x: number;
          y: number;
          h: DragHandle;
          cur: string;
        }[] = [
          { x: zx1, y: zy1, h: { kind: 'zone_rect', left: true, top: true }, cur: 'nwse-resize' },
          { x: zx2, y: zy1, h: { kind: 'zone_rect', right: true, top: true }, cur: 'nesw-resize' },
          { x: zx1, y: zy2, h: { kind: 'zone_rect', left: true, bottom: true }, cur: 'nesw-resize' },
          { x: zx2, y: zy2, h: { kind: 'zone_rect', right: true, bottom: true }, cur: 'nwse-resize' },
          { x: zMidX, y: zy1, h: { kind: 'zone_rect', top: true }, cur: 'ns-resize' },
          { x: zMidX, y: zy2, h: { kind: 'zone_rect', bottom: true }, cur: 'ns-resize' },
          { x: zx1, y: zMidY, h: { kind: 'zone_rect', left: true }, cur: 'ew-resize' },
          { x: zx2, y: zMidY, h: { kind: 'zone_rect', right: true }, cur: 'ew-resize' },
        ];
        for (const zp of zonePts) {
          if (Math.abs(mx - zp.x) <= 9 && Math.abs(my - zp.y) <= 9) {
            return {
              handle: zp.h,
              cursor: zp.cur,
              hint: 'Drag to resize Sensor Coverage Zone bounds',
            };
          }
        }

        // Zone center move handle
        if (Math.hypot(mx - zMidX, my - zMidY) <= 13) {
          return {
            handle: {
              kind: 'zone_move',
              startStageX: tr.toStageX(mx),
              startStageY: tr.toStageY(my),
              origRect: [minX, maxX, minY, maxY],
            },
            cursor: 'move',
            hint: 'Drag center grip to shift Coverage Zone position',
          };
        }
      } else {
        const zcx = tr.toScreenX(cal.circle_center_x);
        const zcy = tr.toScreenY(cal.circle_center_y);
        const zr = Math.max(0.05, cal.circle_radius) * tr.pxPerM;
        const radHandleX = zcx + zr;
        const radHandleY = zcy;
        if (Math.hypot(mx - radHandleX, my - radHandleY) <= 10) {
          return {
            handle: { kind: 'zone_circle_radius' },
            cursor: 'ew-resize',
            hint: 'Drag handle to adjust Circular Coverage Radius',
          };
        }
        if (Math.hypot(mx - zcx, my - zcy) <= 13) {
          return {
            handle: {
              kind: 'zone_move',
              startStageX: tr.toStageX(mx),
              startStageY: tr.toStageY(my),
              origCircle: [cal.circle_center_x, cal.circle_center_y],
            },
            cursor: 'move',
            hint: 'Drag handle to move Circular Coverage Center',
          };
        }
      }

      return null;
    },
    [getBlueprintTransform]
  );

  // === Pointer Events on CAD Blueprint Canvas ===
  const handleCanvasPointerDown = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    canvas.setPointerCapture(e.pointerId);
    const rect = canvas.getBoundingClientRect();
    const mx = e.clientX - rect.left;
    const my = e.clientY - rect.top;

    // Right click / Middle click always pans background
    if (e.button === 1 || e.button === 2) {
      e.preventDefault();
      activeDragRef.current = {
        kind: 'pan',
        startScreenX: e.clientX,
        startScreenY: e.clientY,
        origPanX: panPx.x,
        origPanY: panPx.y,
      };
      setHoverCursor('grabbing');
      return;
    }

    const tr = getBlueprintTransform(activeCfg);
    const hit = hitTestHandles(mx, my, activeCfg);
    if (hit) {
      dragTransformRef.current = tr;
      activeDragRef.current = hit.handle;
      setDragConfig(activeCfg);
      setHoverCursor(hit.cursor);
      setHoverHint(hit.hint);
    } else {
      // Background pan when clicking empty space
      activeDragRef.current = {
        kind: 'pan',
        startScreenX: e.clientX,
        startScreenY: e.clientY,
        origPanX: panPx.x,
        origPanY: panPx.y,
      };
      setHoverCursor('grabbing');
    }
  };

  const handleCanvasPointerMove = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    const mx = e.clientX - rect.left;
    const my = e.clientY - rect.top;
    const drag = activeDragRef.current;

    if (!drag) {
      const hit = hitTestHandles(mx, my, activeCfg);
      if (hit) {
        setHoverCursor(hit.cursor);
        setHoverHint(hit.hint);
      } else {
        setHoverCursor('grab');
        setHoverHint(null);
      }
      return;
    }

    if (drag.kind === 'pan') {
      setPanPx({
        x: drag.origPanX + (e.clientX - drag.startScreenX),
        y: drag.origPanY + (e.clientY - drag.startScreenY),
      });
      return;
    }

    const tr = dragTransformRef.current ?? getBlueprintTransform(activeCfg);
    const rawStageX = tr.toStageX(mx);
    const rawStageY = tr.toStageY(my);
    const doSnap = snapToGrid || e.shiftKey;
    const snapVal = (v: number, step = 0.05) =>
      doSnap ? Math.round(v / step) * step : Math.round(v * 1000) / 1000;

    let next: AppConfig = activeCfg;

    if (drag.kind === 'sensor_move') {
      const sx = snapVal(Math.max(-10, Math.min(10, rawStageX)));
      const sy = snapVal(Math.max(-10, Math.min(10, rawStageY)));
      next = {
        ...activeCfg,
        sensor: {
          ...activeCfg.sensor,
          mount_position: 'CUSTOM',
          sensor_x_m: sx,
          sensor_y_m: sy,
          offset_x_m: sx,
          offset_y_m: sy,
        },
      };
    } else if (drag.kind === 'sensor_rotate') {
      const dx = rawStageX - (activeCfg.sensor.sensor_x_m ?? 0);
      const dy = rawStageY - (activeCfg.sensor.sensor_y_m ?? 0);
      // Forward vector in Stage XY is (-sin(yaw), cos(yaw)) -> yaw = atan2(-dx, dy)
      let deg = (Math.atan2(-dx, dy) * 180) / Math.PI;
      deg = ((deg % 360) + 360) % 360;
      if (doSnap) {
        deg = Math.round(deg / 15) * 15;
      } else {
        deg = Math.round(deg * 10) / 10;
      }
      next = {
        ...activeCfg,
        sensor: {
          ...activeCfg.sensor,
          sensor_yaw_deg: deg,
          rotation_deg: deg,
        },
      };
    } else if (drag.kind === 'display_corner') {
      const halfW = Math.max(0.15, Math.min(20, Math.abs(snapVal(rawStageX))));
      const halfH = Math.max(0.15, Math.min(20, Math.abs(snapVal(rawStageY))));
      const unit = activeCfg.display.unit;
      const nextDisplay: DisplayConfig = {
        ...activeCfg.display,
        physical_width: fromMeters(halfW * 2, unit),
        physical_height: fromMeters(halfH * 2, unit),
      };
      let nextCal = activeCfg.calibration;
      if (linkZoneToDisplay) {
        if (nextCal.zone_shape === 'RECTANGLE') {
          nextCal = {
            ...nextCal,
            rect_min_x: Number((-halfW).toFixed(4)),
            rect_max_x: Number(halfW.toFixed(4)),
            rect_min_y: Number((-halfH).toFixed(4)),
            rect_max_y: Number(halfH.toFixed(4)),
          };
        } else {
          nextCal = {
            ...nextCal,
            circle_center_x: 0,
            circle_center_y: 0,
            circle_radius: Number(Math.hypot(halfW, halfH).toFixed(4)),
          };
        }
      }
      next = { ...activeCfg, display: nextDisplay, calibration: nextCal };
    } else if (drag.kind === 'zone_rect') {
      const c = { ...activeCfg.calibration };
      let minX = Math.min(c.rect_min_x, c.rect_max_x);
      let maxX = Math.max(c.rect_min_x, c.rect_max_x);
      let minY = Math.min(c.rect_min_y, c.rect_max_y);
      let maxY = Math.max(c.rect_min_y, c.rect_max_y);
      const sx = snapVal(Math.max(-15, Math.min(15, rawStageX)));
      const sy = snapVal(Math.max(-15, Math.min(15, rawStageY)));

      if (drag.left) minX = Math.min(maxX - 0.1, sx);
      if (drag.right) maxX = Math.max(minX + 0.1, sx);
      if (drag.bottom) minY = Math.min(maxY - 0.1, sy);
      if (drag.top) maxY = Math.max(minY + 0.1, sy);

      c.rect_min_x = Number(minX.toFixed(4));
      c.rect_max_x = Number(maxX.toFixed(4));
      c.rect_min_y = Number(minY.toFixed(4));
      c.rect_max_y = Number(maxY.toFixed(4));
      next = { ...activeCfg, calibration: c };
    } else if (drag.kind === 'zone_circle_radius') {
      const cxM = activeCfg.calibration.circle_center_x;
      const cyM = activeCfg.calibration.circle_center_y;
      const r = Math.max(0.15, Math.min(15, snapVal(Math.hypot(rawStageX - cxM, rawStageY - cyM))));
      next = {
        ...activeCfg,
        calibration: { ...activeCfg.calibration, circle_radius: Number(r.toFixed(4)) },
      };
    } else if (drag.kind === 'zone_move') {
      const dx = snapVal(rawStageX - drag.startStageX);
      const dy = snapVal(rawStageY - drag.startStageY);
      const c = { ...activeCfg.calibration };
      if (c.zone_shape === 'RECTANGLE' && drag.origRect) {
        c.rect_min_x = Number((drag.origRect[0] + dx).toFixed(4));
        c.rect_max_x = Number((drag.origRect[1] + dx).toFixed(4));
        c.rect_min_y = Number((drag.origRect[2] + dy).toFixed(4));
        c.rect_max_y = Number((drag.origRect[3] + dy).toFixed(4));
      } else if (c.zone_shape === 'CIRCLE' && drag.origCircle) {
        c.circle_center_x = Number((drag.origCircle[0] + dx).toFixed(4));
        c.circle_center_y = Number((drag.origCircle[1] + dy).toFixed(4));
      }
      next = { ...activeCfg, calibration: c };
    }

    setDragConfig(next);
    const now = performance.now();
    if (now - lastDragCommitRef.current > 110) {
      lastDragCommitRef.current = now;
      onUpdateConfig(next);
    }
  };

  const handleCanvasPointerUp = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current;
    if (canvas && canvas.hasPointerCapture(e.pointerId)) {
      canvas.releasePointerCapture(e.pointerId);
    }
    const drag = activeDragRef.current;
    activeDragRef.current = null;
    dragTransformRef.current = null;

    if (drag && drag.kind !== 'pan' && dragConfig) {
      onUpdateConfig(dragConfig);
    }
    setDragConfig(null);
    setHoverCursor('grab');
  };

  // === Draw Interactive CAD Stage Blueprint ===
  const drawBlueprint = useCallback(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const cfg = activeCfg;
    const tr = dragTransformRef.current ?? getBlueprintTransform(cfg);
    const dpr = window.devicePixelRatio || 1;
    const { w, h, dw, dh, pxPerM, cx, cy, toScreenX, toScreenY } = tr;
    if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
    }

    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.fillStyle = '#111316';
    ctx.fillRect(0, 0, w, h);

    // 1. Metric CAD Grid
    const gridStepM = pxPerM > 140 ? 0.25 : pxPerM > 65 ? 0.5 : 1.0;
    const maxGridM = Math.ceil(Math.max(w, h) / pxPerM) + 2;
    for (let gx = -maxGridM; gx <= maxGridM; gx += gridStepM) {
      const xPos = toScreenX(gx);
      ctx.strokeStyle =
        Math.abs(gx - Math.round(gx)) < 1e-6 ? 'rgba(255,255,255,0.08)' : 'rgba(255,255,255,0.03)';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(xPos, 0);
      ctx.lineTo(xPos, h);
      ctx.stroke();
    }
    for (let gy = -maxGridM; gy <= maxGridM; gy += gridStepM) {
      const yPos = toScreenY(gy);
      ctx.strokeStyle =
        Math.abs(gy - Math.round(gy)) < 1e-6 ? 'rgba(255,255,255,0.08)' : 'rgba(255,255,255,0.03)';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(0, yPos);
      ctx.lineTo(w, yPos);
      ctx.stroke();
    }

    // Center Axes
    ctx.strokeStyle = 'rgba(255, 255, 255, 0.14)';
    ctx.lineWidth = 1;
    ctx.setLineDash([4, 4]);
    ctx.beginPath();
    ctx.moveTo(0, cy);
    ctx.lineTo(w, cy);
    ctx.moveTo(cx, 0);
    ctx.lineTo(cx, h);
    ctx.stroke();
    ctx.setLineDash([]);

    // 2. Display Physical Frame + Corner Resize Grips
    const dx1 = toScreenX(-dw / 2);
    const dy1 = toScreenY(dh / 2);
    const dPxW = dw * pxPerM;
    const dPxH = dh * pxPerM;

    ctx.fillStyle = 'rgba(6, 150, 215, 0.06)';
    ctx.fillRect(dx1, dy1, dPxW, dPxH);
    ctx.strokeStyle = '#0696D7';
    ctx.lineWidth = 1.75;
    ctx.strokeRect(dx1, dy1, dPxW, dPxH);

    // Sub-region indicator
    if (cfg.display.sub_region_enabled && cfg.display.canvas_width > 0 && cfg.display.touch_width > 0) {
      const ratioW = cfg.display.touch_width / cfg.display.canvas_width;
      const ratioH = cfg.display.touch_height / Math.max(1, cfg.display.canvas_height);
      const ratioX = cfg.display.touch_offset_x / cfg.display.canvas_width;
      const ratioY = cfg.display.touch_offset_y / Math.max(1, cfg.display.canvas_height);
      ctx.strokeStyle = '#58BBE8';
      ctx.setLineDash([3, 3]);
      ctx.strokeRect(dx1 + ratioX * dPxW, dy1 + ratioY * dPxH, ratioW * dPxW, ratioH * dPxH);
      ctx.setLineDash([]);
    }

    // Display corner resize handles
    ctx.fillStyle = '#0696D7';
    ctx.strokeStyle = '#ECEFF4';
    ctx.lineWidth = 1;
    for (const [hx, hy] of [
      [dx1, dy1],
      [dx1 + dPxW, dy1],
      [dx1, dy1 + dPxH],
      [dx1 + dPxW, dy1 + dPxH],
    ]) {
      ctx.fillRect(hx - 4, hy - 4, 8, 8);
      ctx.strokeRect(hx - 4, hy - 4, 8, 8);
    }

    // Dimension Label above display top
    ctx.fillStyle = '#58BBE8';
    ctx.font = '600 10.5px "JetBrains Mono", monospace';
    ctx.textAlign = 'center';
    ctx.fillText(
      `DISPLAY ${dw.toFixed(2)}m × ${dh.toFixed(2)}m (${cfg.display.resolution_width}×${cfg.display.resolution_height})`,
      dx1 + dPxW / 2,
      dy1 - 10
    );

    // 3. Sensor Coverage Frame (Interaction Zone) + Interactive Edge/Corner/Move Grips
    const cal = cfg.calibration;
    ctx.strokeStyle = '#3FB950';
    ctx.fillStyle = 'rgba(63, 185, 80, 0.05)';
    ctx.lineWidth = 1.5;
    ctx.setLineDash([6, 4]);
    if (cal.zone_shape === 'RECTANGLE') {
      const minX = Math.min(cal.rect_min_x, cal.rect_max_x);
      const maxX = Math.max(cal.rect_min_x, cal.rect_max_x);
      const minY = Math.min(cal.rect_min_y, cal.rect_max_y);
      const maxY = Math.max(cal.rect_min_y, cal.rect_max_y);
      const zx1 = toScreenX(minX);
      const zx2 = toScreenX(maxX);
      const zy1 = toScreenY(maxY);
      const zy2 = toScreenY(minY);
      ctx.fillRect(zx1, zy1, zx2 - zx1, zy2 - zy1);
      ctx.strokeRect(zx1, zy1, zx2 - zx1, zy2 - zy1);
      ctx.setLineDash([]);

      // 8 edge & corner grips
      const zMidX = (zx1 + zx2) / 2;
      const zMidY = (zy1 + zy2) / 2;
      ctx.fillStyle = '#3FB950';
      ctx.strokeStyle = '#111316';
      ctx.lineWidth = 1;
      for (const [gx, gy] of [
        [zx1, zy1],
        [zx2, zy1],
        [zx1, zy2],
        [zx2, zy2],
        [zMidX, zy1],
        [zMidX, zy2],
        [zx1, zMidY],
        [zx2, zMidY],
      ]) {
        ctx.fillRect(gx - 3.5, gy - 3.5, 7, 7);
        ctx.strokeRect(gx - 3.5, gy - 3.5, 7, 7);
      }

      // Center move grip
      ctx.strokeStyle = '#3FB950';
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.arc(zMidX, zMidY, 6, 0, Math.PI * 2);
      ctx.stroke();
      ctx.fillStyle = '#6AD279';
      ctx.font = '600 9.5px "JetBrains Mono", monospace';
      ctx.textAlign = 'left';
      ctx.fillText(
        `ZONE ${(maxX - minX).toFixed(2)}×${(maxY - minY).toFixed(2)}m`,
        zx1 + 6,
        zy2 - 6
      );
    } else {
      const zcx = toScreenX(cal.circle_center_x);
      const zcy = toScreenY(cal.circle_center_y);
      const zr = Math.max(0.05, cal.circle_radius) * pxPerM;
      ctx.beginPath();
      ctx.arc(zcx, zcy, zr, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
      ctx.setLineDash([]);

      ctx.fillStyle = '#3FB950';
      ctx.fillRect(zcx + zr - 4, zcy - 4, 8, 8);
      ctx.beginPath();
      ctx.arc(zcx, zcy, 6, 0, Math.PI * 2);
      ctx.strokeStyle = '#3FB950';
      ctx.stroke();
    }

    // 4. Sensor Range Rings & Angular ROI Sector
    const sx = cfg.sensor.sensor_x_m ?? 0;
    const sy = cfg.sensor.sensor_y_m ?? 0;
    const scx = toScreenX(sx);
    const scy = toScreenY(sy);
    const yawRad = ((cfg.sensor.sensor_yaw_deg || 0) * Math.PI) / 180;

    const minR_px = Math.max(0.02, cfg.filtering.min_distance_m) * pxPerM;
    const maxR_px = Math.max(0.2, cfg.filtering.max_distance_m) * pxPerM;

    ctx.strokeStyle = 'rgba(210, 153, 34, 0.35)';
    ctx.lineWidth = 1;
    ctx.setLineDash([2, 4]);
    ctx.beginPath();
    ctx.arc(scx, scy, minR_px, 0, Math.PI * 2);
    ctx.stroke();
    ctx.strokeStyle = 'rgba(255, 255, 255, 0.08)';
    ctx.beginPath();
    ctx.arc(scx, scy, maxR_px, 0, Math.PI * 2);
    ctx.stroke();
    ctx.setLineDash([]);

    if (cfg.filtering.enable_angular_roi) {
      const a1 = -(((cfg.filtering.angle_min_deg || 0) * Math.PI) / 180 + yawRad);
      const a2 = -(((cfg.filtering.angle_max_deg || 360) * Math.PI) / 180 + yawRad);
      ctx.fillStyle = 'rgba(6, 150, 215, 0.1)';
      ctx.strokeStyle = 'rgba(6, 150, 215, 0.55)';
      ctx.beginPath();
      ctx.moveTo(scx, scy);
      ctx.arc(scx, scy, Math.min(maxR_px, Math.max(w, h)), a1, a2, true);
      ctx.closePath();
      ctx.fill();
      ctx.stroke();
    }

    // 5. Live Point Cloud & Tracks
    if (showRawRays && state?.points && state.points.length > 0) {
      for (const pt of state.points) {
        const ptX = Array.isArray(pt) ? pt[0] : pt.x;
        const ptY = Array.isArray(pt) ? pt[1] : pt.y;
        const inZone = Array.isArray(pt) ? Boolean(pt[3]) : Boolean(pt.in_zone);
        const px = toScreenX(ptX);
        const py = toScreenY(ptY);
        if (px < -10 || px > w + 10 || py < -10 || py > h + 10) continue;
        ctx.fillStyle = inZone ? '#6AD279' : 'rgba(169, 177, 188, 0.32)';
        ctx.fillRect(px - 1.5, py - 1.5, 3, 3);
      }
    }

    if (state?.tracks) {
      for (const trk of state.tracks) {
        if (trk.state === 'LOST') continue;
        const tx = toScreenX(trk.x);
        const ty = toScreenY(trk.y);
        ctx.strokeStyle = '#E3B341';
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        ctx.arc(tx, ty, 7, 0, Math.PI * 2);
        ctx.stroke();
      }
    }

    // 6. Draggable Sensor Body & Rotatable Optical Heading Arrow
    const fwdX = -Math.sin(yawRad);
    const fwdY = Math.cos(yawRad);
    const fwdCanvasAngle = Math.atan2(-fwdY, fwdX);
    const tipX = scx + fwdX * 42;
    const tipY = scy - fwdY * 42;

    ctx.save();
    ctx.translate(scx, scy);
    ctx.rotate(fwdCanvasAngle);
    ctx.strokeStyle = '#E5534B';
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(0, 0);
    ctx.lineTo(40, 0);
    ctx.stroke();
    ctx.fillStyle = '#E5534B';
    ctx.beginPath();
    ctx.moveTo(46, 0);
    ctx.lineTo(36, -5);
    ctx.lineTo(36, 5);
    ctx.closePath();
    ctx.fill();

    ctx.fillStyle = '#1C1F24';
    ctx.strokeStyle = '#ECEFF4';
    ctx.lineWidth = 2.25;
    ctx.beginPath();
    ctx.arc(0, 0, 8, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();
    ctx.restore();

    // Rotation knob circle at arrow tip
    ctx.fillStyle = '#E5534B';
    ctx.strokeStyle = '#ECEFF4';
    ctx.lineWidth = 1.25;
    ctx.beginPath();
    ctx.arc(tipX, tipY, 5, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();

    ctx.fillStyle = '#ECEFF4';
    ctx.font = '600 10px "JetBrains Mono", monospace';
    ctx.textAlign = 'center';
    ctx.fillText(
      `LIDAR (${sx.toFixed(2)}, ${sy.toFixed(2)}m | ${(cfg.sensor.sensor_yaw_deg || 0).toFixed(0)}°)`,
      scx,
      scy - 15
    );

    ctx.fillStyle = '#707A88';
    ctx.font = '500 9.5px "JetBrains Mono", monospace';
    ctx.textAlign = 'left';
    ctx.fillText('(0,0) DISPLAY CENTER', cx + 6, cy - 6);
  }, [activeCfg, getBlueprintTransform, showRawRays, state?.points, state?.tracks]);

  useEffect(() => {
    drawBlueprint();
  }, [drawBlueprint]);

  const sections: { id: SetupSection; label: string; icon: any }[] = [
    { id: 'hardware', label: '1. Serial & Link', icon: Usb },
    { id: 'display_sensor', label: '2. Display & Sensor', icon: Monitor },
    { id: 'zone_baseline', label: '3. Coverage & BG', icon: Square },
  ];

  const pixelDensityX = Math.round(activeCfg.display.resolution_width / dispW_m);
  const pixelDensityY = Math.round(activeCfg.display.resolution_height / dispH_m);

  return (
    <div className="lg:h-full grid grid-cols-12 gap-3 min-h-0">
      {/* Left Inspector Column */}
      <div className="col-span-12 lg:col-span-5 xl:col-span-4 flex flex-col min-h-[420px] lg:min-h-0 gap-2.5">
        <div className="grid grid-cols-3 gap-1.5 bg-[#1C1F24] p-1.5 border border-[#2C313A] rounded-[4px] shrink-0">
          {sections.map((s) => {
            const Icon = s.icon;
            const active = section === s.id;
            return (
              <button
                key={s.id}
                type="button"
                onClick={() => setSection(s.id)}
                className={`flex items-center justify-center gap-1.5 px-2 py-1.5 rounded-[3px] text-[11px] font-medium border transition-colors cursor-pointer ${
                  active
                    ? 'bg-[#1D2D38] border-[#0696D7] text-[#ECEFF4]'
                    : 'bg-[#171A1E] border-[#2C313A] text-[#A9B1BC] hover:border-[#424955]'
                }`}
              >
                <Icon className={`w-3.5 h-3.5 shrink-0 ${active ? 'text-[#0696D7]' : 'text-[#707A88]'}`} />
                <span className="truncate">{s.label}</span>
              </button>
            );
          })}
        </div>

        {/* Scrollable Inspector Controls */}
        <div className="flex-1 min-h-0 overflow-y-auto space-y-3 pr-1">
          {section === 'hardware' && (
            <>
              <SectionPanel
                title="Input Data Source"
                subtitle={`Active feed: ${(state?.source ?? 'mock').toUpperCase()}`}
                rightSlot={
                  <span className={`cad-badge ${state?.is_streaming ? 'cad-badge-green' : 'cad-badge-amber'}`}>
                    {state?.is_streaming ? 'STREAMING' : state?.connected ? 'IDLE' : 'OFFLINE'}
                  </span>
                }
              >
                <ParamTooltip specKey="serial.source">
                  <div className="grid grid-cols-2 gap-2">
                    <button
                      type="button"
                      onClick={() => onSendCommand({ action: 'set_source', source: 'serial' })}
                      className={`cad-btn ${state?.source === 'serial' ? 'cad-btn-primary' : ''}`}
                    >
                      <Usb className="w-3.5 h-3.5" />
                      <span>Live LiDAR Hardware</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => onSendCommand({ action: 'set_source', source: 'mock' })}
                      className={`cad-btn ${state?.source === 'mock' ? 'cad-btn-primary' : ''}`}
                    >
                      <Cpu className="w-3.5 h-3.5" />
                      <span>Synthetic Mock</span>
                    </button>
                  </div>
                </ParamTooltip>

                <div className="flex items-end gap-2">
                  <div className="flex-1 min-w-0">
                    <SelectField
                      specKey="serial.port"
                      value={selectedPort}
                      options={[
                        { value: 'AUTO', label: 'AUTO — Scan CP210x / CH340 / FTDI' },
                        ...ports.map((p) => ({
                          value: p.port,
                          label: `${p.port} — ${p.description}`,
                        })),
                      ]}
                      onChange={(val) => {
                        setSelectedPort(val);
                        updateSerial({ port: val });
                      }}
                    />
                  </div>
                  <button
                    type="button"
                    onClick={() => onSendCommand({ action: 'list_ports' })}
                    className="cad-btn shrink-0"
                    title="Scan COM Ports"
                  >
                    <RefreshCw className="w-3.5 h-3.5" />
                  </button>
                </div>

                <SelectField
                  specKey="serial.baudrate"
                  value={baudrate}
                  options={[
                    { value: 115200, label: '115200 bps (Legacy)' },
                    { value: 230400, label: '230400 bps (LD19 / STL-19P / D500)' },
                    { value: 460800, label: '460800 bps' },
                    { value: 921600, label: '921600 bps' },
                  ]}
                  onChange={(val) => {
                    const b = Number(val);
                    setBaudrate(b);
                    updateSerial({ baudrate: b });
                  }}
                />

                <div className="grid grid-cols-2 gap-2">
                  <button
                    type="button"
                    onClick={() =>
                      onSendCommand({ action: 'connect_serial', port: selectedPort, baudrate })
                    }
                    className="cad-btn cad-btn-success"
                  >
                    Connect Serial
                  </button>
                  <button
                    type="button"
                    onClick={() => onSendCommand({ action: 'disconnect_serial' })}
                    className="cad-btn cad-btn-danger"
                  >
                    Disconnect
                  </button>
                </div>

                <div className="space-y-2 pt-1 border-t border-[#2C313A]">
                  <ToggleField
                    specKey="serial.auto_reconnect"
                    checked={activeCfg.serial.auto_reconnect}
                    onChange={(v) => updateSerial({ auto_reconnect: v })}
                  />
                  <ToggleField
                    specKey="serial.send_start_command"
                    checked={activeCfg.serial.send_start_command}
                    onChange={(v) => updateSerial({ send_start_command: v })}
                  />
                  <NumericField
                    specKey="serial.timeout_sec"
                    value={activeCfg.serial.timeout_sec}
                    decimals={1}
                    onCommit={(v) => updateSerial({ timeout_sec: v })}
                  />
                </div>
              </SectionPanel>

              <SectionPanel title="Quick Hardware Status">
                <div className="grid grid-cols-2 gap-2 text-[11px] font-mono">
                  <div className="cad-inset p-2">
                    <div className="text-[10px] text-[#707A88]">ACTIVE PORT</div>
                    <div className="text-[#ECEFF4] truncate">{state?.port ?? activeCfg.serial.port}</div>
                  </div>
                  <div className="cad-inset p-2">
                    <div className="text-[10px] text-[#707A88]">ROTOR SPEED</div>
                    <div className="text-[#ECEFF4]">{(state?.speed_hz ?? 0).toFixed(1)} Hz</div>
                  </div>
                  <div className="cad-inset p-2">
                    <div className="text-[10px] text-[#707A88]">RAW POINTS</div>
                    <div className="text-[#ECEFF4]">{state?.point_count ?? 0}</div>
                  </div>
                  <div className="cad-inset p-2">
                    <div className="text-[10px] text-[#707A88]">RECONNECTS</div>
                    <div className="text-[#ECEFF4]">{state?.reconnect_count ?? 0}</div>
                  </div>
                </div>
              </SectionPanel>
            </>
          )}

          {section === 'display_sensor' && (
            <>
              <SectionPanel
                title="Display Surface & Active ROI"
                subtitle={`${dispW_m.toFixed(2)}×${dispH_m.toFixed(2)} m · ${pixelDensityX}×${pixelDensityY} px/m`}
                rightSlot={
                  <button
                    type="button"
                    onClick={fitZoneToDisplay}
                    className="cad-btn h-6 text-[10.5px]"
                    title="Set Sensor Coverage Frame to exact Display size"
                  >
                    <Link2 className="w-3 h-3 text-[#0696D7]" />
                    <span>Fit Coverage</span>
                  </button>
                }
              >
                <div className="grid grid-cols-2 gap-2.5">
                  <SelectField
                    specKey="display.display_type"
                    value={activeCfg.display.display_type}
                    options={[
                      { value: 'LED_WALL', label: 'LED Wall' },
                      { value: 'PROJECTOR', label: 'Projector' },
                      { value: 'MONITOR', label: 'Monitor' },
                      { value: 'CUSTOM', label: 'Custom Surface' },
                    ]}
                    onChange={(v) => updateDisplay({ display_type: v })}
                  />
                  <SelectField
                    specKey="display.unit"
                    value={activeCfg.display.unit}
                    options={[
                      { value: 'm', label: 'Meters (m)' },
                      { value: 'cm', label: 'Centimeters (cm)' },
                      { value: 'mm', label: 'Millimeters (mm)' },
                    ]}
                    onChange={(v) => handleUnitChange(v as 'm' | 'cm' | 'mm')}
                  />
                </div>

                <div className="grid grid-cols-2 gap-2.5">
                  <NumericField
                    specKey="display.physical_width"
                    unit={activeCfg.display.unit}
                    value={activeCfg.display.physical_width}
                    step={activeCfg.display.unit === 'm' ? 0.05 : activeCfg.display.unit === 'cm' ? 1 : 10}
                    decimals={activeCfg.display.unit === 'mm' ? 0 : activeCfg.display.unit === 'cm' ? 1 : 3}
                    min={fromMeters(0.1, activeCfg.display.unit)}
                    max={fromMeters(50, activeCfg.display.unit)}
                    onCommit={(v) => updateDisplay({ physical_width: v }, true)}
                  />
                  <NumericField
                    specKey="display.physical_height"
                    unit={activeCfg.display.unit}
                    value={activeCfg.display.physical_height}
                    step={activeCfg.display.unit === 'm' ? 0.05 : activeCfg.display.unit === 'cm' ? 1 : 10}
                    decimals={activeCfg.display.unit === 'mm' ? 0 : activeCfg.display.unit === 'cm' ? 1 : 3}
                    min={fromMeters(0.1, activeCfg.display.unit)}
                    max={fromMeters(50, activeCfg.display.unit)}
                    onCommit={(v) => updateDisplay({ physical_height: v }, true)}
                  />
                  <NumericField
                    specKey="display.resolution_width"
                    value={activeCfg.display.resolution_width}
                    decimals={0}
                    onCommit={(v) => updateDisplay({ resolution_width: Math.round(v) })}
                  />
                  <NumericField
                    specKey="display.resolution_height"
                    value={activeCfg.display.resolution_height}
                    decimals={0}
                    onCommit={(v) => updateDisplay({ resolution_height: Math.round(v) })}
                  />
                </div>

                <div className="flex flex-wrap gap-1.5">
                  {[
                    { label: '1920×1080', w: 1920, h: 1080, ar: '16:9' },
                    { label: '3840×2160', w: 3840, h: 2160, ar: '16:9' },
                    { label: '1920×1200', w: 1920, h: 1200, ar: '16:10' },
                    { label: '2184×672', w: 2184, h: 672, ar: '13:4' },
                  ].map((r) => (
                    <button
                      key={r.label}
                      type="button"
                      onClick={() =>
                        updateDisplay({
                          resolution_width: r.w,
                          resolution_height: r.h,
                          aspect_ratio: r.ar,
                        })
                      }
                      className="cad-btn text-[10.5px] h-6 px-2 font-mono"
                    >
                      {r.label}
                    </button>
                  ))}
                </div>

                <div className="pt-2 border-t border-[#2C313A]">
                  <TargetDisplayRouter
                    config={activeCfg}
                    monitors={monitors}
                    onUpdateDisplay={(p) => updateDisplay(p)}
                    onSendCommand={onSendCommand}
                    compact
                  />
                </div>
              </SectionPanel>

              <SectionPanel
                title="Sensor Mount & Pose (Also Draggable on Blueprint)"
                subtitle={`Position: ${activeCfg.sensor.mount_position}`}
              >
                <ParamTooltip specKey="sensor.mount_position">
                  <div className="grid grid-cols-5 gap-1">
                    {(['TOP', 'BOTTOM', 'LEFT', 'RIGHT', 'CENTER'] as const).map((pos) => (
                      <button
                        key={pos}
                        type="button"
                        onClick={() => applyMountPreset(pos)}
                        className={`cad-btn text-[10.5px] px-1 ${
                          activeCfg.sensor.mount_position === pos ? 'cad-btn-primary' : ''
                        }`}
                      >
                        {pos}
                      </button>
                    ))}
                  </div>
                </ParamTooltip>

                <div className="grid grid-cols-3 gap-2">
                  <NumericField
                    specKey="sensor.sensor_x_m"
                    label="Pos X"
                    unit="m"
                    value={activeCfg.sensor.sensor_x_m}
                    decimals={3}
                    onCommit={(v) => updateSensor({ sensor_x_m: v, mount_position: 'CUSTOM' })}
                  />
                  <NumericField
                    specKey="sensor.sensor_y_m"
                    label="Pos Y"
                    unit="m"
                    value={activeCfg.sensor.sensor_y_m}
                    decimals={3}
                    onCommit={(v) => updateSensor({ sensor_y_m: v, mount_position: 'CUSTOM' })}
                  />
                  <NumericField
                    specKey="sensor.sensor_z_m"
                    label="Clear Z"
                    unit="m"
                    value={activeCfg.sensor.sensor_z_m}
                    decimals={3}
                    onCommit={(v) => updateSensor({ sensor_z_m: v })}
                  />
                  <NumericField
                    specKey="sensor.sensor_yaw_deg"
                    label="Yaw"
                    unit="deg"
                    value={activeCfg.sensor.sensor_yaw_deg}
                    decimals={1}
                    onCommit={(v) => updateSensor({ sensor_yaw_deg: ((v % 360) + 360) % 360 })}
                  />
                  <NumericField
                    specKey="sensor.sensor_pitch_deg"
                    label="Pitch"
                    unit="deg"
                    value={activeCfg.sensor.sensor_pitch_deg}
                    decimals={1}
                    onCommit={(v) => updateSensor({ sensor_pitch_deg: v })}
                  />
                  <NumericField
                    specKey="sensor.sensor_roll_deg"
                    label="Roll"
                    unit="deg"
                    value={activeCfg.sensor.sensor_roll_deg}
                    decimals={1}
                    onCommit={(v) => updateSensor({ sensor_roll_deg: v })}
                  />
                </div>

                <SelectField
                  specKey="sensor.scan_direction"
                  value={activeCfg.sensor.scan_direction}
                  options={[
                    { value: 'CLOCKWISE', label: 'Clockwise (Standard)' },
                    { value: 'COUNTER_CLOCKWISE', label: 'Counter-Clockwise' },
                  ]}
                  onChange={(v) =>
                    updateSensor({ scan_direction: v as 'CLOCKWISE' | 'COUNTER_CLOCKWISE' })
                  }
                />

                <div className="grid grid-cols-2 gap-2">
                  <ToggleField
                    specKey="sensor.flip_x"
                    checked={activeCfg.sensor.flip_x}
                    onChange={(v) => updateSensor({ flip_x: v })}
                  />
                  <ToggleField
                    specKey="sensor.flip_y"
                    checked={activeCfg.sensor.flip_y}
                    onChange={(v) => updateSensor({ flip_y: v })}
                  />
                </div>
              </SectionPanel>

              <SectionPanel
                title="SensorMaster Intrinsic Trim"
                rightSlot={
                  <button
                    type="button"
                    onClick={() => {
                      setSmRangeScale(1.0);
                      setSmAngleOffset(0.0);
                      onSendCommand({
                        action: 'sensor_master_set',
                        calibration: {
                          range_scale_factor: 1.0,
                          angle_offset_deg: 0.0,
                          scan_direction: activeCfg.sensor.scan_direction,
                          flip_x: activeCfg.sensor.flip_x,
                          flip_y: activeCfg.sensor.flip_y,
                        },
                      });
                    }}
                    className="cad-btn h-6 text-[10.5px]"
                  >
                    <RotateCcw className="w-3 h-3" />
                    <span>Zero</span>
                  </button>
                }
              >
                <div className="grid grid-cols-2 gap-2">
                  <NumericField
                    specKey="sensorMaster.range_scale_factor"
                    value={smRangeScale}
                    decimals={4}
                    onCommit={(v) => setSmRangeScale(v)}
                  />
                  <NumericField
                    specKey="sensorMaster.angle_offset_deg"
                    value={smAngleOffset}
                    decimals={2}
                    onCommit={(v) => setSmAngleOffset(v)}
                  />
                </div>
                <button
                  type="button"
                  onClick={commitSensorMaster}
                  className="cad-btn cad-btn-primary w-full"
                >
                  Save Intrinsic Sensor Calibration
                </button>
              </SectionPanel>
            </>
          )}

          {section === 'zone_baseline' && (
            <>
              <SectionPanel
                title="Sensor Coverage Frame (Also Resizable on Blueprint)"
                rightSlot={
                  <button type="button" onClick={fitZoneToDisplay} className="cad-btn h-6 text-[11px]">
                    Fit to Display
                  </button>
                }
              >
                <SelectField
                  specKey="calibration.zone_shape"
                  value={activeCfg.calibration.zone_shape}
                  options={[
                    { value: 'RECTANGLE', label: 'Rectangle (Walls / Monitors)' },
                    { value: 'CIRCLE', label: 'Circle (Floors / Tables)' },
                  ]}
                  onChange={(v) =>
                    updateCalibration({ zone_shape: v as 'RECTANGLE' | 'CIRCLE' })
                  }
                />

                {activeCfg.calibration.zone_shape === 'RECTANGLE' ? (
                  <div className="grid grid-cols-2 gap-2">
                    <NumericField
                      specKey="calibration.rect_bounds"
                      label="Min X (Left)"
                      unit="m"
                      value={activeCfg.calibration.rect_min_x}
                      decimals={3}
                      onCommit={(v) => updateCalibration({ rect_min_x: v })}
                    />
                    <NumericField
                      specKey="calibration.rect_bounds"
                      label="Max X (Right)"
                      unit="m"
                      value={activeCfg.calibration.rect_max_x}
                      decimals={3}
                      onCommit={(v) => updateCalibration({ rect_max_x: v })}
                    />
                    <NumericField
                      specKey="calibration.rect_bounds"
                      label="Min Y (Bottom)"
                      unit="m"
                      value={activeCfg.calibration.rect_min_y}
                      decimals={3}
                      onCommit={(v) => updateCalibration({ rect_min_y: v })}
                    />
                    <NumericField
                      specKey="calibration.rect_bounds"
                      label="Max Y (Top)"
                      unit="m"
                      value={activeCfg.calibration.rect_max_y}
                      decimals={3}
                      onCommit={(v) => updateCalibration({ rect_max_y: v })}
                    />
                  </div>
                ) : (
                  <div className="grid grid-cols-3 gap-2">
                    <NumericField
                      specKey="calibration.circle_center"
                      label="Center X"
                      unit="m"
                      value={activeCfg.calibration.circle_center_x}
                      decimals={3}
                      onCommit={(v) => updateCalibration({ circle_center_x: v })}
                    />
                    <NumericField
                      specKey="calibration.circle_center"
                      label="Center Y"
                      unit="m"
                      value={activeCfg.calibration.circle_center_y}
                      decimals={3}
                      onCommit={(v) => updateCalibration({ circle_center_y: v })}
                    />
                    <NumericField
                      specKey="calibration.circle_radius"
                      value={activeCfg.calibration.circle_radius}
                      decimals={3}
                      onCommit={(v) => updateCalibration({ circle_radius: v })}
                    />
                  </div>
                )}

                <div className="pt-2 border-t border-[#2C313A] space-y-2">
                  <ToggleField
                    specKey="filtering.enable_angular_roi"
                    checked={activeCfg.filtering.enable_angular_roi}
                    onChange={(v) => updateFiltering({ enable_angular_roi: v })}
                  />
                  {activeCfg.filtering.enable_angular_roi && (
                    <div className="grid grid-cols-2 gap-2">
                      <SliderField
                        specKey="filtering.angle_min_deg"
                        value={activeCfg.filtering.angle_min_deg}
                        onChange={(v) => updateFiltering({ angle_min_deg: v })}
                      />
                      <SliderField
                        specKey="filtering.angle_max_deg"
                        value={activeCfg.filtering.angle_max_deg}
                        onChange={(v) => updateFiltering({ angle_max_deg: v })}
                      />
                    </div>
                  )}
                </div>

                <div className="pt-2 border-t border-[#2C313A] grid grid-cols-2 gap-2">
                  <NumericField
                    specKey="calibration.global_offset_mm"
                    label="Global Trim X"
                    unit="mm"
                    value={activeCfg.calibration.calibration_offset_x_mm ?? 0}
                    decimals={1}
                    onCommit={(v) => updateCalibration({ calibration_offset_x_mm: v })}
                  />
                  <NumericField
                    specKey="calibration.global_offset_mm"
                    label="Global Trim Y"
                    unit="mm"
                    value={activeCfg.calibration.calibration_offset_y_mm ?? 0}
                    decimals={1}
                    onCommit={(v) => updateCalibration({ calibration_offset_y_mm: v })}
                  />
                </div>
              </SectionPanel>

              <SectionPanel
                title="Static Background Subtraction"
                rightSlot={
                  <span
                    className={`cad-badge ${
                      state?.background.is_calibrated
                        ? 'cad-badge-green'
                        : state?.background.is_capturing
                        ? 'cad-badge-amber'
                        : ''
                    }`}
                  >
                    {state?.background.is_capturing
                      ? `CAPTURING ${Math.round((state.background.progress || 0) * 100)}%`
                      : state?.background.is_calibrated
                      ? 'READY'
                      : 'NONE'}
                  </span>
                }
              >
                <div className="space-y-2">
                  <div className="flex items-center gap-2">
                    <span className="text-[11px] text-[#A9B1BC]">Window:</span>
                    {[1.0, 3.0, 5.0].map((sec) => (
                      <button
                        key={sec}
                        type="button"
                        onClick={() => setBgDuration(sec)}
                        className={`cad-btn h-6 text-[11px] px-2 font-mono ${
                          bgDuration === sec ? 'cad-btn-primary' : ''
                        }`}
                      >
                        {sec}s
                      </button>
                    ))}
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    <button
                      type="button"
                      disabled={Boolean(state?.background.is_capturing)}
                      onClick={() =>
                        onSendCommand({ action: 'bg_start_capture', duration_sec: bgDuration })
                      }
                      className="cad-btn cad-btn-primary"
                    >
                      <Radio className="w-3.5 h-3.5" />
                      <span>Capture Empty Stage</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => onSendCommand({ action: 'bg_clear' })}
                      className="cad-btn"
                    >
                      <Eraser className="w-3.5 h-3.5" />
                      <span>Clear Baseline</span>
                    </button>
                  </div>
                </div>
                {state?.background.is_valid === false && (
                  <div className="text-[11px] text-[#E3B341] bg-[#D29922]/10 border border-[#D29922]/40 rounded-[3px] px-2.5 py-1.5">
                    Sensor hardware transform changed since background capture — please recapture empty stage.
                  </div>
                )}
              </SectionPanel>

              <SectionPanel title="Fallback Affine Transform" subtitle="Used when no Homography is active">
                <div className="grid grid-cols-3 gap-2">
                  <NumericField
                    specKey="calibration.translation"
                    label="Offset X"
                    unit="m"
                    value={activeCfg.calibration.translation_x}
                    decimals={3}
                    onCommit={(v) => updateCalibration({ translation_x: v })}
                  />
                  <NumericField
                    specKey="calibration.translation"
                    label="Offset Y"
                    unit="m"
                    value={activeCfg.calibration.translation_y}
                    decimals={3}
                    onCommit={(v) => updateCalibration({ translation_y: v })}
                  />
                  <NumericField
                    specKey="calibration.rotation_deg"
                    label="Rot"
                    unit="deg"
                    value={activeCfg.calibration.rotation_deg}
                    decimals={1}
                    onCommit={(v) => updateCalibration({ rotation_deg: v })}
                  />
                </div>
              </SectionPanel>
            </>
          )}
        </div>

        {/* Sticky Next Action */}
        <div className="cad-panel p-2.5 flex items-center justify-between gap-2 shrink-0">
          <div className="text-[11px] text-[#A9B1BC] truncate">
            {activeCfg.calibration.homography_matrix
              ? `Homography Active (${activeCfg.calibration.calibration_quality ?? 'READY'})`
              : 'Ready to project targets & calibrate'}
          </div>
          <button
            type="button"
            onClick={() => onNavigateTab('calibrate')}
            className="cad-btn cad-btn-primary shrink-0"
          >
            Go to Calibrate →
          </button>
        </div>
      </div>

      {/* Right Interactive Mouse-Editable CAD Stage Blueprint */}
      <div className="col-span-12 lg:col-span-7 xl:col-span-8 cad-panel flex flex-col min-h-[380px]">
        <div className="px-3.5 py-2 border-b border-[#2C313A] bg-[#20242B] flex flex-wrap items-center justify-between gap-2 rounded-t-[4px]">
          <div className="flex items-center gap-2.5 flex-wrap">
            <span className="text-[11.5px] font-semibold uppercase tracking-[0.06em] text-[#ECEFF4]">
              Interactive CAD Stage Blueprint
            </span>
            <span className="cad-badge cad-badge-blue">DRAG HANDLES</span>
            <label className="flex items-center gap-1.5 text-[11px] text-[#A9B1BC] cursor-pointer">
              <input
                type="checkbox"
                checked={linkZoneToDisplay}
                onChange={(e) => setLinkZoneToDisplay(e.target.checked)}
                className="cad-checkbox"
              />
              <span>Link Zone = Display</span>
            </label>
            <label className="flex items-center gap-1.5 text-[11px] text-[#A9B1BC] cursor-pointer">
              <input
                type="checkbox"
                checked={snapToGrid}
                onChange={(e) => setSnapToGrid(e.target.checked)}
                className="cad-checkbox"
              />
              <span>Snap 5cm / 15°</span>
            </label>
          </div>

          <div className="flex items-center gap-2 text-[11px]">
            <label className="flex items-center gap-1.5 text-[#A9B1BC] cursor-pointer">
              <input
                type="checkbox"
                checked={showRawRays}
                onChange={(e) => setShowRawRays(e.target.checked)}
                className="cad-checkbox"
              />
              <span>Cloud</span>
            </label>
            <button
              type="button"
              onClick={fitZoneToDisplay}
              className="cad-btn h-6 px-2 text-[10.5px]"
              title="Match Zone Frame to Display Frame"
            >
              Match Zone
            </button>
            <div className="flex items-center gap-1 border-l border-[#2C313A] pl-2">
              <button
                type="button"
                onClick={() => setViewZoom((z) => Math.max(0.4, Number((z - 0.15).toFixed(2))))}
                className="cad-btn h-6 w-6 p-0 font-mono"
              >
                -
              </button>
              <span className="font-mono text-[11px] text-[#ECEFF4] w-11 text-center">
                {Math.round(viewZoom * 100)}%
              </span>
              <button
                type="button"
                onClick={() => setViewZoom((z) => Math.min(3.5, Number((z + 0.15).toFixed(2))))}
                className="cad-btn h-6 w-6 p-0 font-mono"
              >
                +
              </button>
              <button
                type="button"
                onClick={() => {
                  setViewZoom(1.0);
                  setPanPx({ x: 0, y: 0 });
                }}
                className="cad-btn h-6 px-2 text-[10.5px]"
                title="Reset Zoom & Pan"
              >
                <Maximize2 className="w-3 h-3" />
              </button>
            </div>
          </div>
        </div>

        <div ref={canvasContainerRef} className="relative flex-1 min-h-0 overflow-hidden bg-[#111316]">
          <canvas
            ref={canvasRef}
            onPointerDown={handleCanvasPointerDown}
            onPointerMove={handleCanvasPointerMove}
            onPointerUp={handleCanvasPointerUp}
            onPointerCancel={handleCanvasPointerUp}
            onContextMenu={(e) => e.preventDefault()}
            onWheel={(e) => {
              e.preventDefault();
              const factor = e.deltaY < 0 ? 1.1 : 0.9;
              setViewZoom((z) => Math.max(0.4, Math.min(4.0, Number((z * factor).toFixed(2)))));
            }}
            style={{ cursor: hoverCursor, touchAction: 'none' }}
            className="block w-full h-full"
          />

          {/* Interactive CAD Grip Tooltip & Status Legend */}
          <div className="absolute bottom-2.5 left-2.5 right-2.5 flex flex-wrap items-center justify-between gap-2 pointer-events-none">
            <div className="flex flex-wrap gap-3 px-2.5 py-1.5 bg-[#171A1F]/90 border border-[#2C313A] rounded-[3px] text-[10.5px] font-mono text-[#A9B1BC]">
              <span className="flex items-center gap-1.5">
                <span className="w-2.5 h-2.5 bg-[#0696D7] inline-block" /> Display Resize Grips
              </span>
              <span className="flex items-center gap-1.5">
                <span className="w-2.5 h-2.5 bg-[#3FB950] inline-block" /> Coverage Zone Grips
              </span>
              <span className="flex items-center gap-1.5">
                <span className="w-2.5 h-2.5 rounded-full bg-[#E5534B] inline-block" /> Sensor / Heading Knob
              </span>
            </div>
            <div className="px-2.5 py-1 bg-[#171A1F]/95 border border-[#39404B] rounded-[3px] text-[10.5px] font-mono text-[#58BBE8]">
              {hoverHint ?? 'Drag sensor puck, red heading knob, blue display corners or green zone grips · Hold Shift to snap · Wheel to zoom'}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};

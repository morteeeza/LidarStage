"""
LidarStage - Pure 4-Tier Geometric Pipeline & Coordinate Transforms

COORDINATE FRAMES & CONVENTIONS:
1. Polar Frame (r, theta):
   - r: Distance in meters (converted from raw mm).
   - theta: Angle in degrees [0.0, 360.0). Standard scan direction is CCW or CW,
     normalized by SensorMaster. 0 deg is typically front-facing optical axis.
2. Sensor Cartesian Frame (raw_x, raw_y):
   - Origin: LiDAR optical spinning center (0, 0, 0).
   - Units: meters.
   - raw_x = r * cos(theta), raw_y = r * sin(theta), adjusted for intrinsic flips and offsets.
3. Stage Physical Frame (stage_x, stage_y):
   - Origin: Center of the physical display surface (0, 0).
   - Units: physical meters.
   - Orientation: +X points rightwards across display, +Y points upwards (+Z away from display surface).
   - Transform: Rigid body 2D rotation by sensor_yaw_deg + translation (mount_x, mount_y).
4. Normalized Display Frame (norm_x, norm_y):
   - Origin: Top-Left corner of screen/projection surface (0.0, 0.0).
   - Range: [0.0, 1.0] across display width (u) and display height (v).
   - Bottom-Right corner: (1.0, 1.0).
   - Transform: 3x3 Direct Linear Transformation (DLT) Projective Homography + optional IDW grid warp.
5. Screen Pixel Frame (px, py):
   - Origin: (0, 0) top-left screen pixel.
   - Range: [0..resolution_width - 1] x [0..resolution_height - 1].
"""

from dataclasses import dataclass
import logging
import math
import time
from typing import List, Tuple, Optional, Any
from backend.config import CalibrationConfig, FilterConfig, SensorPlacementConfig, DisplayConfig
from backend.protocol import RawPoint
from backend.sensor_master import SensorMasterCalibration
from backend.background import BackgroundModel

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class StagePoint:
    # Sensor-local coordinate space (meters, optical center origin)
    raw_x: float
    raw_y: float
    # Physical exhibition stage coordinate space (meters, display center origin)
    x: float
    y: float
    # Normalized interaction display coordinate space [0.0, 1.0] (top-left=0,0, bottom-right=1,1)
    norm_x: float
    norm_y: float
    # Sensor attributes
    angle_deg: float
    distance_m: float
    intensity: int
    inside_zone: bool
    # Derived & Physical coordinates
    stage_x: Optional[float] = None
    stage_y: Optional[float] = None
    mm_x: float = 0.0
    mm_y: float = 0.0
    pixel_x: int = 0
    pixel_y: int = 0
    is_background: bool = False
    z: float = 0.0  # Interaction plane offset / height
    timestamp: float = 0.0
    pre_manual_norm_x: float = 0.0
    pre_manual_norm_y: float = 0.0

    def __post_init__(self):
        if self.stage_x is None:
            self.stage_x = self.x
        if self.stage_y is None:
            self.stage_y = self.y


class StagePipeline:
    """
    Industrial-grade 4-tier coordinate pipeline.
    Tier 1: Raw Polar Filter (range clipping, intensity, near-noise).
    Tier 2: Sensor Master Calibration (intrinsic scale, angle offset, CCW reversal, flip).
    Tier 3: Mount Transform (sensor_x, sensor_y, and single rotation sensor_yaw_deg) -> Stage XY (meters).
    Tier 4: Projective Homography (+ optional local warp) -> Normalized [0..1], Wall mm, and Screen Pixels.
    """
    def __init__(
        self,
        calibration: CalibrationConfig,
        filtering: FilterConfig,
        sensor: Optional[SensorPlacementConfig] = None,
        display: Optional[DisplayConfig] = None,
        sensor_master: Optional[SensorMasterCalibration] = None,
        background_model: Optional[BackgroundModel] = None,
        local_warp: Optional[Any] = None,
        manual_grid: Optional[Any] = None
    ):
        self.cal = calibration
        self.flt = filtering
        self.sensor = sensor or SensorPlacementConfig()
        self.display = display or DisplayConfig()
        self.sensor_master = sensor_master or SensorMasterCalibration.load()
        self.background_model = background_model
        self.local_warp = local_warp
        self.manual_grid = manual_grid
        self.last_filter_stats: Dict[str, int] = {
            "raw_count": 0,
            "rejected_invalid": 0,
            "rejected_distance": 0,
            "rejected_intensity": 0,
            "rejected_near_noise": 0,
            "rejected_angular_roi": 0,
            "rejected_continuity": 0,
            "rejected_background": 0,
            "rejected_outside_zone": 0,
            "valid_count": 0,
        }
        self._precompute_transforms()

    def update_configs(
        self,
        calibration: CalibrationConfig,
        filtering: FilterConfig,
        sensor: Optional[SensorPlacementConfig] = None,
        display: Optional[DisplayConfig] = None,
        sensor_master: Optional[SensorMasterCalibration] = None,
        background_model: Optional[BackgroundModel] = None,
        local_warp: Optional[Any] = None,
        manual_grid: Optional[Any] = None
    ):
        self.cal = calibration
        self.flt = filtering
        if sensor is not None:
            self.sensor = sensor
        if display is not None:
            self.display = display
        if sensor_master is not None:
            self.sensor_master = sensor_master
        if background_model is not None:
            self.background_model = background_model
        if local_warp is not None:
            self.local_warp = local_warp
        if manual_grid is not None:
            self.manual_grid = manual_grid
        self._precompute_transforms()

    def _precompute_transforms(self):
        # 1. Synchronize intrinsic sensor master properties (Scan Direction & Hardware Inversion)
        if self.sensor_master is not None and self.sensor is not None:
            if hasattr(self.sensor, "scan_direction") and self.sensor.scan_direction:
                self.sensor_master.scan_direction = self.sensor.scan_direction
            effective_flip_x = bool(getattr(self.sensor, "flip_x", False))
            effective_flip_y = bool(getattr(self.sensor, "flip_y", False))
            self.sensor_master.flip_x = effective_flip_x
            self.sensor_master.flip_y = effective_flip_y

        # Validate background model against current sensor_master parameters
        if self.background_model and self.background_model.is_calibrated and self.sensor_master is not None:
            try:
                from backend.background import compute_sensor_state_hash
                current_hash = compute_sensor_state_hash(self.sensor_master)
                if self.background_model.sensor_state_hash and self.background_model.sensor_state_hash != current_hash:
                    logger.warning(
                        "[Pipeline] Sensor master parameters changed (old=%s, new=%s). Background model invalidated.",
                        self.background_model.sensor_state_hash, current_hash
                    )
                    self.background_model.clear()
                    self.background_model.is_valid = False
            except Exception as e:
                logger.warning("[Pipeline] Error validating background sensor state: %s", e)

        # 2. Tier 4: Check if homography is present
        self.has_homography = False
        self.h00, self.h01, self.h02 = 1.0, 0.0, 0.0
        self.h10, self.h11, self.h12 = 0.0, 1.0, 0.0
        self.h20, self.h21, self.h22 = 0.0, 0.0, 1.0
        if self.cal.homography_matrix and len(self.cal.homography_matrix) == 9:
            self.h00, self.h01, self.h02 = self.cal.homography_matrix[0:3]
            self.h10, self.h11, self.h12 = self.cal.homography_matrix[3:6]
            self.h20, self.h21, self.h22 = self.cal.homography_matrix[6:9]
            if any(abs(v) > 1e-6 for v in self.cal.homography_matrix):
                self.has_homography = True

        if getattr(self.cal, "local_warp", None) and (self.local_warp is None or not self.local_warp.points):
            try:
                from backend.calibration import LocalGridWarp
                self.local_warp = LocalGridWarp.from_dict(self.cal.local_warp)
            except Exception as e:
                logger.warning(f"[Pipeline] Failed to load local_warp: {e}")

        # 3. Tier 3: Physical Mount Transform
        # Defines the rigid body transformation from the sensor frame to the physical stage frame (in meters).
        # Must be strictly invariant between calibration and live tracking to ensure identical Homography domain contract.
        yaw_deg = self.sensor.sensor_yaw_deg if self.sensor.sensor_yaw_deg != 0.0 else (
            self.sensor.rotation_deg if self.sensor.rotation_deg != 0.0 else getattr(self.cal, "rotation_deg", 0.0)
        )
        pitch_deg = getattr(self.sensor, "sensor_pitch_deg", 0.0)
        roll_deg = getattr(self.sensor, "sensor_roll_deg", 0.0)

        self.sensor_mount_x = self.sensor.sensor_x_m + getattr(self.cal, "translation_x", 0.0)
        self.sensor_mount_y = self.sensor.sensor_y_m + getattr(self.cal, "translation_y", 0.0)
        self.sensor_mount_z = getattr(self.sensor, "sensor_z_m", getattr(self.sensor, "distance_from_plane_m", 0.05))
        self.scale_x = 1.0
        self.scale_y = 1.0

        rad_yaw = math.radians(yaw_deg)
        rad_pitch = math.radians(pitch_deg)
        rad_roll = math.radians(roll_deg)

        cos_y = math.cos(rad_yaw)
        sin_y = math.sin(rad_yaw)
        cos_p = math.cos(rad_pitch)
        sin_p = math.sin(rad_pitch)
        cos_r = math.cos(rad_roll)
        sin_r = math.sin(rad_roll)

        # 3D Tait-Bryan Rotation matrix: R = R_z(yaw) @ R_y(pitch) @ R_x(roll)
        # Transforms sensor plane points [raw_x, raw_y, 0]^T into physical stage space:
        # [stage_x, stage_y, stage_z]^T = R @ [raw_x, raw_y, 0]^T + [mount_x, mount_y, mount_z]^T
        self.r00 = cos_y * cos_p
        self.r01 = cos_y * sin_p * sin_r - sin_y * cos_r
        self.r10 = sin_y * cos_p
        self.r11 = sin_y * sin_p * sin_r + cos_y * cos_r
        self.r20 = -sin_p
        self.r21 = cos_p * sin_r

        # Legacy backward-compatibility aliases
        self.cos_yaw = cos_y
        self.sin_yaw = sin_y
        self.yaw_deg = yaw_deg
        self.pitch_deg = pitch_deg
        self.roll_deg = roll_deg
        self.interaction_offset_m = self.sensor_mount_z

        # 3. Display Surface Dimensions (in mm and pixels)
        self.disp_w_m = max(0.01, self.display.get_width_in_meters())
        self.disp_h_m = max(0.01, self.display.get_height_in_meters())
        self.disp_w_mm = self.disp_w_m * 1000.0
        self.disp_h_mm = self.disp_h_m * 1000.0
        self.res_w = max(1, self.display.resolution_width)
        self.res_h = max(1, self.display.resolution_height)

        # 4. Fallback Zone Dimensions (when homography is not yet calibrated)
        min_zx = min(self.cal.rect_min_x, self.cal.rect_max_x)
        max_zx = max(self.cal.rect_min_x, self.cal.rect_max_x)
        min_zy = min(self.cal.rect_min_y, self.cal.rect_max_y)
        max_zy = max(self.cal.rect_min_y, self.cal.rect_max_y)
        if self.cal.zone_shape == "RECTANGLE":
            self.zone_w = max(0.001, max_zx - min_zx)
            self.zone_h = max(0.001, max_zy - min_zy)
        else:
            r = max(0.001, self.cal.circle_radius)
            self.zone_w = max(0.001, 2.0 * r)
            self.zone_h = max(0.001, 2.0 * r)

    def project_stage_to_pre_manual_norm(self, stage_x: float, stage_y: float) -> Tuple[float, float]:
        """Projects stage coordinates (meters) to base normalized [0, 1] before ManualGrid offsets."""
        if self.has_homography:
            w = self.h20 * stage_x + self.h21 * stage_y + self.h22
            if w > 1e-7:
                u = (self.h00 * stage_x + self.h01 * stage_y + self.h02) / w
                v = (self.h10 * stage_x + self.h11 * stage_y + self.h12) / w
                if self.local_warp is not None and self.local_warp.points:
                    u, v = self.local_warp.apply(u, v)
            else:
                u, v = 0.5, 0.5
        else:
            if self.cal.zone_shape == "RECTANGLE":
                min_zx = min(self.cal.rect_min_x, self.cal.rect_max_x)
                max_zy = max(self.cal.rect_min_y, self.cal.rect_max_y)
                u = (stage_x - min_zx) / max(0.001, self.zone_w)
                v = (max_zy - stage_y) / max(0.001, self.zone_h)
            else:
                r = max(0.001, self.cal.circle_radius)
                u = (stage_x - (self.cal.circle_center_x - r)) / (2.0 * r)
                v = ((self.cal.circle_center_y + r) - stage_y) / (2.0 * r)
        nx = -0.25 if u < -0.25 else (1.25 if u > 1.25 else float(u))
        ny = -0.25 if v < -0.25 else (1.25 if v > 1.25 else float(v))
        return nx, ny

    def process_frame(
        self,
        raw_points: List[RawPoint],
        is_calibrating: bool = False,
        arrival_mono: Optional[float] = None,
        drop_background: bool = True
    ) -> List[StagePoint]:
        """
        Processes a raw LiDAR point frame through the strict 4-tier pipeline.
        Returns transformed StagePoints in Stage XY (meters), Normalized [0..1],
        Wall physical mm, and Screen pixels.
        Strictly enforces the interaction zone geometry for noise and obstacle rejection.
        """
        stage_points: List[StagePoint] = []
        now_t = arrival_mono if arrival_mono is not None else time.perf_counter()

        min_dist_mm = int(self.flt.min_distance_m * 1000)
        max_dist_mm = int(self.flt.max_distance_m * 1000)
        min_int = self.flt.min_intensity
        near_noise = getattr(self.flt, "near_noise_filter", True)
        use_roi = getattr(self.flt, "enable_angular_roi", False)
        amin = getattr(self.flt, "angle_min_deg", 0.0) % 360.0
        amax = getattr(self.flt, "angle_max_deg", 360.0) % 360.0
        use_cont = getattr(self.flt, "enable_distance_continuity_filter", False)
        max_jump = getattr(self.flt, "max_distance_jump_m", 0.5)

        sm = self.sensor_master
        range_scale_val = getattr(sm, "range_scale_factor", 1.0)
        ang_offset = getattr(sm, "angle_offset_deg", 0.0)
        is_ccw = getattr(sm, "scan_direction", "CLOCKWISE").upper() == "COUNTER_CLOCKWISE"
        flip_x = getattr(sm, "flip_x", False)
        flip_y = getattr(sm, "flip_y", False)
        deg2rad = math.pi / 180.0

        # Check if background model is currently capturing
        if self.background_model and self.background_model.is_capturing:
            raw_polar = []
            for pt in raw_points:
                if pt.distance > 0:
                    dist_m, cal_angle = sm.apply_polar(pt.distance, pt.angle)
                    raw_polar.append((dist_m, cal_angle, pt.intensity))
            self.background_model.feed_scan(raw_polar)

        min_zx = min(self.cal.rect_min_x, self.cal.rect_max_x)
        max_zx = max(self.cal.rect_min_x, self.cal.rect_max_x)
        min_zy = min(self.cal.rect_min_y, self.cal.rect_max_y)
        max_zy = max(self.cal.rect_min_y, self.cal.rect_max_y)
        is_rect = (self.cal.zone_shape == "RECTANGLE")
        circle_cx = self.cal.circle_center_x
        circle_cy = self.cal.circle_center_y
        circle_r = self.cal.circle_radius
        circle_r_sq = max(0.001, circle_r) ** 2

        use_homography = self.has_homography and not is_calibrating
        bg_model = self.background_model if (self.background_model and self.background_model.is_calibrated) else None
        local_warp = self.local_warp
        manual_grid_active = (
            self.manual_grid is not None
            and getattr(self.manual_grid, "is_active_for_pipeline", lambda: False)()
        )
        manual_apply = (
            getattr(self.manual_grid, "apply_fast", None) or getattr(self.manual_grid, "apply", None)
        ) if (manual_grid_active and not is_calibrating) else None

        rej_invalid = 0
        rej_distance = 0
        rej_intensity = 0
        rej_near_noise = 0
        rej_angular_roi = 0
        rej_continuity = 0
        rej_background = 0
        rej_outside_zone = 0
        valid_count = 0

        cal_off_x_norm = getattr(self.cal, "calibration_offset_x_mm", 0.0) / self.disp_w_mm
        cal_off_y_norm = getattr(self.cal, "calibration_offset_y_mm", 0.0) / self.disp_h_mm
        has_cal_offset = (cal_off_x_norm != 0.0 or cal_off_y_norm != 0.0)

        last_valid_dist_m: Optional[float] = None
        h00, h01, h02 = self.h00, self.h01, self.h02
        h10, h11, h12 = self.h10, self.h11, self.h12
        h20, h21, h22 = self.h20, self.h21, self.h22
        r00, r01, r10, r11, r20, r21 = self.r00, self.r01, self.r10, self.r11, self.r20, self.r21
        mx, my, mz = self.sensor_mount_x, self.sensor_mount_y, self.sensor_mount_z
        flat_z = (r20 == 0.0 and r21 == 0.0)
        disp_w_mm, disp_h_mm = self.disp_w_mm, self.disp_h_mm
        res_wm1, res_hm1 = max(1, self.res_w - 1), max(1, self.res_h - 1)
        zone_w, zone_h = self.zone_w, self.zone_h
        fallback_x0 = circle_cx - circle_r
        fallback_y0 = circle_cy + circle_r
        inv_zone_w = 1.0 / zone_w
        inv_zone_h = 1.0 / zone_h
        mm_to_m_scale = 0.001 * range_scale_val

        append_pt = stage_points.append
        cos_fn, sin_fn = math.cos, math.sin

        for pt in raw_points:
            d_mm = pt.distance
            if d_mm <= 0:
                rej_invalid += 1
                continue
            if d_mm < min_dist_mm or d_mm > max_dist_mm:
                rej_distance += 1
                continue
            if pt.intensity < min_int:
                rej_intensity += 1
                continue
            if near_noise and d_mm < 30:
                rej_near_noise += 1
                continue

            if use_roi:
                ang = pt.angle % 360.0
                in_roi = (amin <= ang <= amax) if amin <= amax else (ang >= amin or ang <= amax)
                if not in_roi:
                    rej_angular_roi += 1
                    continue

            dist_m = d_mm * mm_to_m_scale
            cal_angle = (pt.angle + ang_offset) % 360.0
            if is_ccw:
                cal_angle = (360.0 - cal_angle) % 360.0
            rad = cal_angle * deg2rad
            raw_x = dist_m * cos_fn(rad)
            raw_y = dist_m * sin_fn(rad)
            if flip_x:
                raw_x = -raw_x
            if flip_y:
                raw_y = -raw_y

            if use_cont and last_valid_dist_m is not None:
                if abs(dist_m - last_valid_dist_m) > max_jump:
                    rej_continuity += 1
                    continue
            last_valid_dist_m = dist_m

            stage_x = raw_x * r00 + raw_y * r01 + mx
            stage_y = raw_x * r10 + raw_y * r11 + my
            stage_z = mz if flat_z else (raw_x * r20 + raw_y * r21 + mz)

            if bg_model is not None and bg_model.is_static(dist_m, cal_angle):
                rej_background += 1
                if drop_background and not is_calibrating:
                    continue
                is_bg = True
            else:
                is_bg = False

            if is_rect:
                in_physical_zone = (min_zx <= stage_x <= max_zx and min_zy <= stage_y <= max_zy)
            else:
                dx = stage_x - circle_cx
                dy = stage_y - circle_cy
                in_physical_zone = ((dx * dx + dy * dy) <= circle_r_sq)

            if not in_physical_zone:
                rej_outside_zone += 1

            inside = in_physical_zone
            if use_homography:
                w = h20 * stage_x + h21 * stage_y + h22
                if w > 1e-7:
                    u = (h00 * stage_x + h01 * stage_y + h02) / w
                    v = (h10 * stage_x + h11 * stage_y + h12) / w
                    if local_warp is not None:
                        u, v = local_warp.apply(u, v)
                    pre_u, pre_v = u, v
                    if manual_apply is not None:
                        u, v = manual_apply(u, v, disp_w_mm, disp_h_mm)
                    if has_cal_offset:
                        u += cal_off_x_norm
                        v += cal_off_y_norm
                    norm_x = 0.0 if u < 0.0 else (1.0 if u > 1.0 else u)
                    norm_y = 0.0 if v < 0.0 else (1.0 if v > 1.0 else v)
                    if manual_apply is not None or has_cal_offset:
                        pre_manual_norm_x = -0.25 if pre_u < -0.25 else (1.25 if pre_u > 1.25 else pre_u)
                        pre_manual_norm_y = -0.25 if pre_v < -0.25 else (1.25 if pre_v > 1.25 else pre_v)
                    else:
                        pre_manual_norm_x = norm_x
                        pre_manual_norm_y = norm_y
                else:
                    norm_x = 0.5
                    norm_y = 0.5
                    pre_manual_norm_x = 0.5
                    pre_manual_norm_y = 0.5
            else:
                if is_rect:
                    u = (stage_x - min_zx) * inv_zone_w
                    v = (max_zy - stage_y) * inv_zone_h
                else:
                    u = (stage_x - fallback_x0) * inv_zone_w
                    v = (fallback_y0 - stage_y) * inv_zone_h
                pre_u, pre_v = u, v
                if manual_apply is not None:
                    u, v = manual_apply(u, v, disp_w_mm, disp_h_mm)
                if has_cal_offset:
                    u += cal_off_x_norm
                    v += cal_off_y_norm
                norm_x = 0.0 if u < 0.0 else (1.0 if u > 1.0 else u)
                norm_y = 0.0 if v < 0.0 else (1.0 if v > 1.0 else v)
                if manual_apply is not None or has_cal_offset:
                    pre_manual_norm_x = -0.25 if pre_u < -0.25 else (1.25 if pre_u > 1.25 else pre_u)
                    pre_manual_norm_y = -0.25 if pre_v < -0.25 else (1.25 if pre_v > 1.25 else pre_v)
                else:
                    pre_manual_norm_x = norm_x
                    pre_manual_norm_y = norm_y

            if inside and not is_bg:
                valid_count += 1

            mm_x = norm_x * disp_w_mm
            mm_y = norm_y * disp_h_mm
            px_x = int(norm_x * res_wm1 + 0.5)
            px_y = int(norm_y * res_hm1 + 0.5)

            append_pt(StagePoint(
                raw_x, raw_y, stage_x, stage_y, norm_x, norm_y,
                pt.angle, dist_m, pt.intensity, inside,
                stage_x, stage_y, mm_x, mm_y, px_x, px_y,
                is_bg, stage_z, now_t, pre_manual_norm_x, pre_manual_norm_y,
            ))

        self.last_filter_stats = {
            "raw_count": len(raw_points),
            "rejected_invalid": rej_invalid,
            "rejected_distance": rej_distance,
            "rejected_intensity": rej_intensity,
            "rejected_near_noise": rej_near_noise,
            "rejected_angular_roi": rej_angular_roi,
            "rejected_continuity": rej_continuity,
            "rejected_background": rej_background,
            "rejected_outside_zone": rej_outside_zone,
            "valid_count": valid_count,
        }
        return stage_points

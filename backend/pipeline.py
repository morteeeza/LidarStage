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


@dataclass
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
        now_t = arrival_mono if arrival_mono is not None else time.monotonic()

        min_dist_mm = int(self.flt.min_distance_m * 1000)
        max_dist_mm = int(self.flt.max_distance_m * 1000)
        min_int = self.flt.min_intensity

        # Check if background model is currently capturing
        if self.background_model and self.background_model.is_capturing:
            raw_polar = []
            for pt in raw_points:
                if pt.distance > 0:
                    dist_m, cal_angle = self.sensor_master.apply_polar(pt.distance, pt.angle)
                    raw_polar.append((dist_m, cal_angle, pt.intensity))
            self.background_model.feed_scan(raw_polar)

        min_zx = min(self.cal.rect_min_x, self.cal.rect_max_x)
        max_zx = max(self.cal.rect_min_x, self.cal.rect_max_x)
        min_zy = min(self.cal.rect_min_y, self.cal.rect_max_y)
        max_zy = max(self.cal.rect_min_y, self.cal.rect_max_y)
        circle_cx = self.cal.circle_center_x
        circle_cy = self.cal.circle_center_y
        circle_r_sq = max(0.001, self.cal.circle_radius) ** 2

        use_homography = self.has_homography and not is_calibrating

        stats = {
            "raw_count": len(raw_points),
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

        cal_off_x_norm = getattr(self.cal, "calibration_offset_x_mm", 0.0) / self.disp_w_mm
        cal_off_y_norm = getattr(self.cal, "calibration_offset_y_mm", 0.0) / self.disp_h_mm

        last_valid_dist_m: Optional[float] = None

        for pt in raw_points:
            # ----------------------------------------------------------------
            # Tier 1: Raw Polar Filter
            # ----------------------------------------------------------------
            if pt.distance <= 0:
                stats["rejected_invalid"] += 1
                continue
            if pt.distance < min_dist_mm or pt.distance > max_dist_mm:
                stats["rejected_distance"] += 1
                continue
            if pt.intensity < min_int:
                stats["rejected_intensity"] += 1
                continue
            if getattr(self.flt, "near_noise_filter", True) and pt.distance < 30:
                stats["rejected_near_noise"] += 1
                continue

            # Optional Angular ROI filtering
            if getattr(self.flt, "enable_angular_roi", False):
                amin = getattr(self.flt, "angle_min_deg", 0.0) % 360.0
                amax = getattr(self.flt, "angle_max_deg", 360.0) % 360.0
                ang = pt.angle % 360.0
                in_roi = (amin <= ang <= amax) if amin <= amax else (ang >= amin or ang <= amax)
                if not in_roi:
                    stats["rejected_angular_roi"] += 1
                    continue

            # ----------------------------------------------------------------
            # Tier 2: Intrinsic Sensor Master Calibration
            # ----------------------------------------------------------------
            dist_m, cal_angle = self.sensor_master.apply_polar(pt.distance, pt.angle)
            raw_x, raw_y = self.sensor_master.to_cartesian(dist_m, cal_angle)

            # Optional Distance Continuity Filter
            if getattr(self.flt, "enable_distance_continuity_filter", False) and last_valid_dist_m is not None:
                max_jump = getattr(self.flt, "max_distance_jump_m", 0.5)
                if abs(dist_m - last_valid_dist_m) > max_jump:
                    stats["rejected_continuity"] += 1
                    continue
            last_valid_dist_m = dist_m

            # ----------------------------------------------------------------
            # Tier 3: Mount Transform -> Physical Stage XYZ (meters)
            # ----------------------------------------------------------------
            stage_x = raw_x * self.r00 + raw_y * self.r01 + self.sensor_mount_x
            stage_y = raw_x * self.r10 + raw_y * self.r11 + self.sensor_mount_y
            stage_z = raw_x * self.r20 + raw_y * self.r21 + self.sensor_mount_z

            # Check static background model
            is_bg = False
            if self.background_model and self.background_model.is_calibrated:
                is_bg = self.background_model.is_static(dist_m, cal_angle)
            if is_bg:
                stats["rejected_background"] += 1
                if drop_background and not is_calibrating:
                    continue

            # ----------------------------------------------------------------
            # Precision Interaction Zone Geometric Evaluation (Zero-Feather)
            # ----------------------------------------------------------------
            if self.cal.zone_shape == "RECTANGLE":
                in_physical_zone = (min_zx <= stage_x <= max_zx and min_zy <= stage_y <= max_zy)
            else:
                dx = stage_x - circle_cx
                dy = stage_y - circle_cy
                in_physical_zone = ((dx * dx + dy * dy) <= circle_r_sq)

            if not in_physical_zone:
                stats["rejected_outside_zone"] += 1

            # ----------------------------------------------------------------
            # Tier 4: Homography & Projection -> Normalized [0..1], mm, Pixels
            # ----------------------------------------------------------------
            inside = in_physical_zone
            norm_x = 0.5
            norm_y = 0.5

            if use_homography:
                # Direct projective mapping from Stage XY (meters) to Normalized [0..1]
                w = self.h20 * stage_x + self.h21 * stage_y + self.h22
                if abs(w) > 1e-7 and w > 0:
                    u = (self.h00 * stage_x + self.h01 * stage_y + self.h02) / w
                    v = (self.h10 * stage_x + self.h11 * stage_y + self.h12) / w

                    # Apply optional local grid warp residual
                    if self.local_warp is not None:
                        u, v = self.local_warp.apply(u, v)

                    pre_u, pre_v = u, v

                    # Apply continuous manual precision grid correction
                    if self.manual_grid is not None and getattr(self.manual_grid, "is_active_for_pipeline", lambda: False)():
                        u, v = self.manual_grid.apply(u, v, self.disp_w_mm, self.disp_h_mm)

                    # Apply explicit physical calibration offsets if present
                    u += cal_off_x_norm
                    v += cal_off_y_norm

                    norm_x = max(0.0, min(1.0, u))
                    norm_y = max(0.0, min(1.0, v))
                    pre_manual_norm_x = max(0.0, min(1.0, pre_u))
                    pre_manual_norm_y = max(0.0, min(1.0, pre_v))
                else:
                    norm_x = 0.5
                    norm_y = 0.5
                    pre_manual_norm_x = 0.5
                    pre_manual_norm_y = 0.5
            else:
                # Fallback to display surface / zone when uncalibrated or calibrating
                inside = in_physical_zone
                if self.cal.zone_shape == "RECTANGLE":
                    u = (stage_x - min_zx) / self.zone_w
                    v = (max_zy - stage_y) / self.zone_h
                else:
                    u = (stage_x - (circle_cx - self.cal.circle_radius)) / self.zone_w
                    v = (circle_cy + self.cal.circle_radius - stage_y) / self.zone_h

                pre_u, pre_v = u, v

                if not is_calibrating and self.manual_grid is not None and getattr(self.manual_grid, "is_active_for_pipeline", lambda: False)():
                    u, v = self.manual_grid.apply(u, v, self.disp_w_mm, self.disp_h_mm)

                u += cal_off_x_norm
                v += cal_off_y_norm

                norm_x = max(0.0, min(1.0, u))
                norm_y = max(0.0, min(1.0, v))
                pre_manual_norm_x = max(0.0, min(1.0, pre_u))
                pre_manual_norm_y = max(0.0, min(1.0, pre_v))

            if inside and not is_bg:
                stats["valid_count"] += 1

            # Wall physical mm & screen pixel coordinates
            mm_x = round(norm_x * self.disp_w_mm, 2)
            mm_y = round(norm_y * self.disp_h_mm, 2)
            px_x = int(round(norm_x * (self.res_w - 1)))
            px_y = int(round(norm_y * (self.res_h - 1)))

            stage_points.append(StagePoint(
                raw_x=round(raw_x, 4),
                raw_y=round(raw_y, 4),
                x=round(stage_x, 4),
                y=round(stage_y, 4),
                stage_x=round(stage_x, 4),
                stage_y=round(stage_y, 4),
                norm_x=round(norm_x, 4),
                norm_y=round(norm_y, 4),
                mm_x=mm_x,
                mm_y=mm_y,
                pixel_x=px_x,
                pixel_y=px_y,
                angle_deg=pt.angle,
                distance_m=round(dist_m, 4),
                intensity=pt.intensity,
                inside_zone=inside,
                is_background=is_bg,
                z=round(stage_z, 4),
                timestamp=now_t,
                pre_manual_norm_x=round(pre_manual_norm_x, 4),
                pre_manual_norm_y=round(pre_manual_norm_y, 4)
            ))

        self.last_filter_stats = stats
        return stage_points

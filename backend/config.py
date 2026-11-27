"""
LidarStage - Configuration, Presets, and Calibration Profiles
Clean serializable data structures with validation, safe defaults, and atomic persistence.
"""

from dataclasses import dataclass, field, asdict, fields
import json
import os
import shutil
import tempfile
import math
from typing import Dict, Any, Optional, List, Tuple

CONFIG_FILE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lidarstage_config.json")


@dataclass
class SerialConfig:
    port: str = "AUTO"             # "AUTO" or specific COM port (e.g. "COM3")
    baudrate: int = 230400         # LD19/STL-19P/D500 default: 230400
    timeout_sec: float = 1.0
    auto_reconnect: bool = True
    min_backoff_sec: float = 1.0
    max_backoff_sec: float = 8.0
    send_start_command: bool = True  # Send 0xA0 command if no data received


@dataclass
class DisplayConfig:
    """Operator configuration for the interactive display surface (LED wall, projector, or monitor)."""
    display_type: str = "LED_WALL"     # "LED_WALL", "PROJECTOR", "MONITOR", "CUSTOM"
    physical_width: float = 2.0        # Physical width value
    physical_height: float = 1.125     # Physical height value
    unit: str = "m"                    # "m", "cm", "mm"
    resolution_width: int = 1920
    resolution_height: int = 1080
    aspect_ratio: str = "16:9"
    output_monitor_id: int = 0
    output_monitor_name: str = ""
    window_mode: str = "BORDERLESS"    # "WINDOWED", "BORDERLESS", "FULLSCREEN"
    orientation_deg: int = 0           # 0, 90, 180, 270
    touch_plane_offset_mm: float = 120.0 # Fixed distance of 2D LiDAR scan plane from LED surface

    # Sub-Region / ROI Support for Ultrawide LED Walls (e.g. NovaStar 3360x672 with Left 2184x672 Touch)
    sub_region_enabled: bool = False
    canvas_width: int = 0              # Total LED wall canvas width in pixels (e.g. 3360)
    canvas_height: int = 0             # Total LED wall canvas height in pixels (e.g. 672)
    touch_width: int = 0               # Active interactive touch width in pixels (e.g. 2184)
    touch_height: int = 0              # Active interactive touch height in pixels (e.g. 672)
    touch_offset_x: int = 0            # Horizontal offset from left edge in pixels (e.g. 0 for left-aligned)
    touch_offset_y: int = 0            # Vertical offset from top edge in pixels (e.g. 0)

    def __init__(
        self,
        display_type: str = "LED_WALL",
        physical_width: float = 2.0,
        physical_height: float = 1.125,
        unit: str = "m",
        resolution_width: int = 1920,
        resolution_height: int = 1080,
        aspect_ratio: str = "16:9",
        output_monitor_id: int = 0,
        output_monitor_name: str = "",
        window_mode: str = "BORDERLESS",
        orientation_deg: int = 0,
        touch_plane_offset_mm: float = 120.0,
        width: Optional[float] = None,
        height: Optional[float] = None,
        size_unit: Optional[str] = None,
        sub_region_enabled: bool = False,
        canvas_width: int = 0,
        canvas_height: int = 0,
        touch_width: int = 0,
        touch_height: int = 0,
        touch_offset_x: int = 0,
        touch_offset_y: int = 0
    ):
        if width is not None:
            physical_width = width
        if height is not None:
            physical_height = height
        if size_unit is not None:
            u_clean = size_unit.strip().lower()
            if "milli" in u_clean or u_clean == "mm":
                unit = "mm"
            elif "centi" in u_clean or u_clean == "cm":
                unit = "cm"
            else:
                unit = "m"

        self.display_type = display_type
        self.physical_width = float(physical_width)
        self.physical_height = float(physical_height)
        self.unit = unit
        self.resolution_width = int(resolution_width)
        self.resolution_height = int(resolution_height)
        self.aspect_ratio = aspect_ratio
        self.output_monitor_id = int(output_monitor_id)
        self.output_monitor_name = str(output_monitor_name)
        self.window_mode = window_mode
        self.orientation_deg = orientation_deg
        self.touch_plane_offset_mm = float(touch_plane_offset_mm)

        self.sub_region_enabled = bool(sub_region_enabled)
        self.canvas_width = int(canvas_width)
        self.canvas_height = int(canvas_height)
        self.touch_width = int(touch_width)
        self.touch_height = int(touch_height)
        self.touch_offset_x = int(touch_offset_x)
        self.touch_offset_y = int(touch_offset_y)

    @property
    def width(self) -> float:
        return self.physical_width

    @property
    def height(self) -> float:
        return self.physical_height

    def get_width_in_meters(self) -> float:
        if self.unit == "mm":
            return self.physical_width / 1000.0
        elif self.unit == "cm":
            return self.physical_width / 100.0
        return self.physical_width

    def get_height_in_meters(self) -> float:
        if self.unit == "mm":
            return self.physical_height / 1000.0
        elif self.unit == "cm":
            return self.physical_height / 100.0
        return self.physical_height

    def get_width_in_mm(self) -> float:
        return self.get_width_in_meters() * 1000.0

    def get_height_in_mm(self) -> float:
        return self.get_height_in_meters() * 1000.0

    def get_effective_canvas_res(self) -> Tuple[int, int]:
        cw = self.canvas_width if self.sub_region_enabled and self.canvas_width > 0 else self.resolution_width
        ch = self.canvas_height if self.sub_region_enabled and self.canvas_height > 0 else self.resolution_height
        return (cw, ch)

    def get_effective_touch_res(self) -> Tuple[int, int]:
        tw = self.touch_width if self.sub_region_enabled and self.touch_width > 0 else self.resolution_width
        th = self.touch_height if self.sub_region_enabled and self.touch_height > 0 else self.resolution_height
        return (tw, th)


@dataclass
class SensorPlacementConfig:
    """Physical mount placement and explicit 3D pose of the LiDAR sensor relative to the display center."""
    mount_position: str = "TOP"        # "TOP", "BOTTOM", "LEFT", "RIGHT", "CENTER", "CUSTOM"
    # Explicit 3D Pose in physical meters relative to display center (0, 0, 0)
    sensor_x_m: float = 0.0            # Horizontal offset (meters, +Right, -Left)
    sensor_y_m: float = 0.0            # Vertical offset (meters, +Up, -Down)
    sensor_z_m: float = 0.05           # Height/distance from display surface plane (meters)
    sensor_yaw_deg: float = 0.0        # Mounting rotation around Z axis in degrees (0..360)
    sensor_pitch_deg: float = 0.0      # Forward/backward tilt angle in degrees
    sensor_roll_deg: float = 0.0       # Sideways roll angle in degrees
    # Legacy compatibility aliases
    offset_x_m: float = 0.0
    offset_y_m: float = 0.0
    distance_from_plane_m: float = 0.05
    rotation_deg: float = 0.0
    orientation: str = "PARALLEL"      # "PARALLEL", "PERPENDICULAR", "ANGLED"
    scan_direction: str = "CLOCKWISE"  # "CLOCKWISE" or "COUNTER_CLOCKWISE"
    flip_x: bool = False
    flip_y: bool = False
    interaction_plane_offset_m: float = 0.08  # Active touch plane threshold from surface (meters)
    min_range_m: float = 0.15
    max_range_m: float = 8.0

    def __post_init__(self):
        # Sync legacy fields with explicit pose fields
        if self.offset_x_m != 0.0 and self.sensor_x_m == 0.0:
            self.sensor_x_m = self.offset_x_m
        elif self.sensor_x_m != 0.0 and self.offset_x_m == 0.0:
            self.offset_x_m = self.sensor_x_m
        else:
            self.offset_x_m = self.sensor_x_m

        if self.offset_y_m != 0.0 and self.sensor_y_m == 0.0:
            self.sensor_y_m = self.offset_y_m
        elif self.sensor_y_m != 0.0 and self.offset_y_m == 0.0:
            self.offset_y_m = self.sensor_y_m
        else:
            self.offset_y_m = self.sensor_y_m

        if self.distance_from_plane_m != 0.05 and self.sensor_z_m == 0.05:
            self.sensor_z_m = self.distance_from_plane_m
        elif self.sensor_z_m != 0.05 and self.distance_from_plane_m == 0.05:
            self.distance_from_plane_m = self.sensor_z_m
        else:
            self.distance_from_plane_m = self.sensor_z_m

        if self.rotation_deg != 0.0 and self.sensor_yaw_deg == 0.0:
            self.sensor_yaw_deg = self.rotation_deg
        elif self.sensor_yaw_deg != 0.0 and self.rotation_deg == 0.0:
            self.rotation_deg = self.sensor_yaw_deg
        else:
            self.rotation_deg = self.sensor_yaw_deg


@dataclass
class CalibrationConfig:
    # Interaction zone geometry
    zone_shape: str = "RECTANGLE"    # "RECTANGLE" or "CIRCLE"
    # Rectangular bounds (in meters)
    rect_min_x: float = -2.0
    rect_max_x: float = 2.0
    rect_min_y: float = -2.0
    rect_max_y: float = 2.0
    # Circular bounds (in meters)
    circle_center_x: float = 0.0
    circle_center_y: float = 0.0
    circle_radius: float = 2.5
    # Transformations
    translation_x: float = 0.0
    translation_y: float = 0.0
    rotation_deg: float = 0.0
    scale_x: float = 1.0
    scale_y: float = 1.0
    flip_x: bool = False
    flip_y: bool = False
    sensor_height_m: float = 3.0    # Ceiling height above interactive surface
    # Homography / Projective Matrix (9 numbers for 3x3 matrix)
    homography_matrix: Optional[List[float]] = None
    local_warp: Optional[List[Dict[str, Any]]] = None
    background_model: Optional[Dict[str, Any]] = None
    calibration_mode: str = "4_POINT"
    calibration_quality: str = "PENDING"
    calibration_profile_name: str = "Default Setup"
    profile_fingerprint: str = ""
    profile_status: str = "VALID"
    zone_revision: int = 1
    calibration_offset_x_mm: float = 0.0
    calibration_offset_y_mm: float = 0.0

    def normalize_and_validate_zone(self, stage_w: float = 2.0, stage_h: float = 1.125) -> Tuple[bool, List[str]]:
        """
        Validates and normalizes the interaction zone geometry:
        - Enforces valid shape ('RECTANGLE' or 'CIRCLE')
        - Ensures all numbers are finite and non-NaN, rejects non-finite or negative radius with ValueError
        - Enforces min < max (swaps if inverted with warning)
        - Enforces minimum span of 20mm (0.02m) with warning
        - Only increments zone_revision if effective geometry for the active shape actually changed
        Returns (is_valid, list_of_warning_messages)
        """
        warnings = []
        old_shape = getattr(self, "zone_shape", None)
        shape = str(old_shape or "RECTANGLE").upper().strip()
        if shape not in ("RECTANGLE", "CIRCLE"):
            warnings.append(f"Invalid zone shape '{shape}', defaulting to RECTANGLE.")
            shape = "RECTANGLE"
        self.zone_shape = shape

        if shape == "RECTANGLE":
            raw_input_geom = (shape, self.rect_min_x, self.rect_max_x, self.rect_min_y, self.rect_max_y)
            try:
                min_x = float(self.rect_min_x)
                max_x = float(self.rect_max_x)
                min_y = float(self.rect_min_y)
                max_y = float(self.rect_max_y)
            except (ValueError, TypeError):
                raise ValueError("Rectangle bounds must be valid numbers")

            if not (math.isfinite(min_x) and math.isfinite(max_x) and math.isfinite(min_y) and math.isfinite(max_y)):
                raise ValueError("Rectangle bounds must be finite numbers")

            # Swap if inverted
            if min_x > max_x:
                min_x, max_x = max_x, min_x
                warnings.append(f"Normalized inverted X bounds to [{min_x:.3f}, {max_x:.3f}].")
            if min_y > max_y:
                min_y, max_y = max_y, min_y
                warnings.append(f"Normalized inverted Y bounds to [{min_y:.3f}, {max_y:.3f}].")

            # Minimum span check (at least 20mm = 0.02m)
            if (max_x - min_x) < 0.02:
                cx = (min_x + max_x) / 2.0
                min_x, max_x = cx - 0.01, cx + 0.01
                warnings.append("Clamped rectangle width to minimum 20mm span.")
            if (max_y - min_y) < 0.02:
                cy = (min_y + max_y) / 2.0
                min_y, max_y = cy - 0.01, cy + 0.01
                warnings.append("Clamped rectangle height to minimum 20mm span.")

            new_min_x = round(min_x, 4)
            new_max_x = round(max_x, 4)
            new_min_y = round(min_y, 4)
            new_max_y = round(max_y, 4)
            self.rect_min_x = new_min_x
            self.rect_max_x = new_max_x
            self.rect_min_y = new_min_y
            self.rect_max_y = new_max_y
            new_geom = (shape, new_min_x, new_max_x, new_min_y, new_max_y)

            last_geom = getattr(self, "_last_effective_geom", None)
            changed = (last_geom != new_geom) if last_geom is not None else (raw_input_geom != new_geom)

            if changed:
                self.zone_revision = getattr(self, "zone_revision", 0) + 1
            self._last_effective_geom = new_geom

        elif shape == "CIRCLE":
            raw_input_geom = (shape, self.circle_center_x, self.circle_center_y, self.circle_radius)
            try:
                cx = float(self.circle_center_x)
                cy = float(self.circle_center_y)
                r = float(self.circle_radius)
            except (ValueError, TypeError):
                raise ValueError("Circle parameters must be valid numbers")

            if not (math.isfinite(cx) and math.isfinite(cy) and math.isfinite(r)):
                raise ValueError("Circle parameters must be finite numbers")

            if r <= 0.0:
                raise ValueError("Circle radius must be strictly positive")

            if r < 0.01:
                r = 0.01
                warnings.append("Clamped circle radius to minimum 10mm (20mm diameter).")

            new_cx = round(cx, 4)
            new_cy = round(cy, 4)
            new_r = round(r, 4)
            self.circle_center_x = new_cx
            self.circle_center_y = new_cy
            self.circle_radius = new_r
            new_geom = (shape, new_cx, new_cy, new_r)

            last_geom = getattr(self, "_last_effective_geom", None)
            changed = (last_geom != new_geom) if last_geom is not None else (raw_input_geom != new_geom)

            if changed:
                self.zone_revision = getattr(self, "zone_revision", 0) + 1
            self._last_effective_geom = new_geom

        return len(warnings) == 0, warnings


@dataclass
class FilterConfig:
    min_distance_m: float = 0.15     # Clip sensor casing / close noise
    max_distance_m: float = 8.0      # Maximum reliable range for DTOF
    min_intensity: int = 15          # Filter low-reflectivity optical noise
    near_noise_filter: bool = True   # Enable near-range spike filter
    # Extended configurable filters
    enable_angular_roi: bool = False
    angle_min_deg: float = 0.0
    angle_max_deg: float = 360.0
    enable_distance_continuity_filter: bool = False
    max_distance_jump_m: float = 0.5
    max_scan_age_sec: float = 0.40


@dataclass
class TrackerConfig:
    cluster_distance_m: float = 0.09 # Safe BFS fallback distance (90mm, prevents runaway chaining)
    min_cluster_points: int = 2      # Minimum points to form a valid entity (2 allows distant hands)
    
    # Phase 1: Kalman Filter Control
    use_kalman_filter: bool = False  # Set True to activate
    kalman_process_noise: float = 0.8  # sigma_a (m/s²) - process noise for acceleration
    kalman_measurement_noise: float = 0.006  # sigma_m (meters, 6mm) - sensor measurement noise
    kalman_adaptive_r: bool = True  # Use cluster spread for dynamic measurement noise
    
    # Phase 2: Latency Compensation
    enable_latency_compensation: bool = False
    measured_latency_ms: float = 0.0
    max_extrapolation_ms: float = 150.0
    min_speed_for_prediction: float = 0.1
    
    max_cluster_radius_m: float = 0.35# Max spatial spread of a single hand/wrist entity
    smoothing_factor: float = 0.45   # Exponential filter (0: infinite history, 1: instantaneous)
    max_missed_frames: int = 4       # Frames to persist track before declaring lost
    association_max_distance_m: float = 0.6  # Max gating distance for track association
    dwell_time_trigger_sec: float = 1.2      # Dwell time to fire trigger event
    jump_threshold_m: float = 0.15           # Max allowed single-frame jump before treating as a new track
    # Hand tracking & touch aggregation
    hand_cluster_merge_distance_m: float = 0.16  # Distance to merge finger clusters into a hand
    finger_cluster_distance_m: float = 0.05      # Fine-grained clustering distance for fingers/features
    min_hand_points: int = 2                     # Minimum points to form a valid hand cluster
    max_hand_spread_m: float = 0.22              # Maximum allowable hand spread/radius
    hand_touch_mode: str = "WRIST_CENTROID"      # Primary default: WRIST_CENTROID
    # Multi-touch and Touch Anchors
    touch_anchor_mode: str = "WRIST_CENTROID"    # Primary default: WRIST_CENTROID
    confirmation_frames: int = 2                 # Number of frames to confirm touch before touch_down
    lost_timeout_sec: float = 0.35               # 0.35s prevents single-frame sensor drop flickers
    display_width_mm: float = 2000.0             # Physical display width in mm (synced from DisplayConfig)
    display_height_mm: float = 1125.0            # Physical display height in mm (synced from DisplayConfig)
    # DBSCAN clustering parameters (Phase 2)
    dbscan_epsilon_m: float = 0.08              # DBSCAN epsilon — neighbourhood radius in meters (80mm)
    dbscan_min_samples: int = 2                 # DBSCAN minimum cluster size (2 for far-distance hands)
    use_dbscan: bool = True                     # DBSCAN is the primary and default clustering method
    adaptive_clustering_enabled: bool = False    # Range-dependent adaptive clustering distance
    # Advanced Centroid Options
    use_trimmed_mean: bool = False               # Trim extreme outliers before centroid calculation
    intensity_weighting: bool = False            # Weight points by return intensity
    min_tracking_confidence: float = 0.25        # Minimum confidence threshold
    # Filtration & Micro-jitter suppression
    filter_type: str = "DEMA"                    # Legacy ("DEMA", "EMA", "MEDIAN")
    filter_mode: str = "AUTO"                    # "AUTO" (C++: NIS Kalman+1-Euro, Py: DEMA/Kalman), or explicit mode
    filter_window: int = 5                       # Rolling window for median filter
    adaptive_deadzone_enabled: bool = True       # Velocity-adaptive micro-jitter deadzone
    deadzone_base_m: float = 0.002               # Base deadzone at stationary rest (2mm)
    deadzone_velocity_scale: float = 0.5         # Deadzone decay factor with velocity
    one_euro_min_cutoff: float = 1.6             # 1-Euro resting cutoff (Hz)
    one_euro_beta: float = 0.06                  # 1-Euro velocity responsiveness slope
    one_euro_d_cutoff: float = 1.0               # 1-Euro derivative cutoff (Hz)
    nis_adaptive_q: bool = True                  # Dynamic Kalman Q boost on fast hand acceleration
    kalman_fast_process_noise: float = 22.0      # Boosted sigma_a (m/s^2) during fast flicks
    # Clustering & Large LED Wall Scaling
    clustering_mode: str = "AUTO"                # "AUTO" (C++: ABD, Py: DBSCAN/BFS), or "ABD_POLAR_HYBRID", "DBSCAN_GRID", "BFS_GRID"
    use_abd_clustering: bool = False             # Explicit Python ABD opt-in (C++ uses ABD by default)
    abd_lambda_deg: float = 12.0                 # ABD incidence parameter (deg)
    abd_sigma_r_m: float = 0.015                 # ABD range noise std (m)
    abd_max_gap_m: float = 0.35                  # ABD max spatial gap cap (m)
    far_single_point_enabled: bool = False       # Allow 1-pt confirmation beyond 4.5m on giant LED walls
    confidence_instant_confirm: bool = False     # 1-frame touch_down for >=3 pt dense hands (enable in presets/UI)
    # Low-Latency Sector Streaming & Kinematic Continuity
    streaming_sector_mode: bool = True           # Process and emit immediately per angular sector
    sector_flush_deg: float = 28.0               # Angular sweep slice width (deg)
    kinematic_decay_rate: float = 4.0            # Velocity decay (1/s) during inter-sweep extrapolation
    correction_blend_ms: float = 16.0            # Smooth correction residual blend time constant (ms)
    # Phase 3 Bounded Latency Predictor
    prediction_enabled: bool = False             # Bounded forward latency extrapolation
    prediction_horizon_ms: float = 30.0          # Extrapolation horizon in milliseconds
    max_predict_displacement_mm: float = 35.0    # Hard displacement cap to prevent visual jumping (35mm)
    prediction_velocity_deadband_mps: float = 0.06 # Velocity deadband below which prediction is suppressed (6 cm/s)


@dataclass
class OutputConfig:
    # Unified High-Speed UDP Output (TouchDesigner / Unity / Unreal Engine)
    udp_enabled: bool = True
    udp_host: str = "127.0.0.1"
    udp_port: int = 9000
    udp_format: str = "JSON"          # "JSON" or "BINARY" ("LSTP" v1 zero-GC)
    udp_rate_hz: int = 120            # 60, 120, or 240 Hz output cadence
    # Deprecated legacy OSC fields retained silently only for config backward compatibility
    osc_enabled: bool = False
    osc_host: str = "127.0.0.1"
    osc_port: int = 8000
    osc_prefix: str = "/lidarstage"
    # Mouse Control (Windows) - Delegated to PointerEngine
    mouse_enabled: bool = False       # Strictly false by default for safety!
    mouse_dry_run: bool = False       # Safe test / dry-run mode: logs moves without injecting into OS
    mouse_track_id: Optional[int] = None # None = nearest track to center
    mouse_screen_width: int = 1920
    mouse_screen_height: int = 1080
    mouse_click_on_dwell: bool = False
    mouse_pointer_speed: float = 1.0
    mouse_smoothing_factor: float = 0.35
    mouse_dwell_duration_sec: float = 1.0
    mouse_edge_dead_zone_px: int = 20
    mouse_max_jump_px: float = 600.0  # Configurable jump limit preventing hitching on fast waves
    mouse_min_confidence: float = 0.25# Suppress pointer injection below this confidence
    stale_timeout_sec: float = 0.40   # Bounded stale frame timeout aligned with lost_timeout_sec
    allow_edge_clicks: bool = False

    def __init__(
        self,
        osc_enabled: bool = False,
        osc_host: str = "127.0.0.1",
        osc_port: int = 8000,
        osc_prefix: str = "/lidarstage",
        udp_enabled: bool = True,
        udp_host: str = "127.0.0.1",
        udp_port: int = 9000,
        udp_format: str = "JSON",
        udp_rate_hz: int = 120,
        mouse_enabled: bool = False,
        mouse_dry_run: bool = False,
        mouse_track_id: Optional[int] = None,
        mouse_screen_width: int = 1920,
        mouse_screen_height: int = 1080,
        mouse_click_on_dwell: bool = False,
        mouse_pointer_speed: float = 1.0,
        mouse_smoothing_factor: float = 0.35,
        mouse_dwell_duration_sec: float = 1.0,
        mouse_edge_dead_zone_px: int = 20,
        mouse_max_jump_px: float = 600.0,
        mouse_min_confidence: float = 0.25,
        stale_timeout_sec: float = 0.40,
        allow_edge_clicks: bool = False,
        osc_ip: Optional[str] = None,
        udp_ip: Optional[str] = None,
        dry_run: Optional[bool] = None
    ):
        if osc_ip is not None:
            osc_host = osc_ip
        if udp_ip is not None:
            udp_host = udp_ip
        if dry_run is not None:
            mouse_dry_run = dry_run
        self.osc_enabled = bool(osc_enabled)
        self.osc_host = osc_host
        self.osc_port = osc_port
        self.osc_prefix = osc_prefix
        self.udp_enabled = bool(udp_enabled)
        self.udp_host = udp_host
        self.udp_port = int(udp_port)
        self.udp_format = str(udp_format or "JSON").upper()
        self.udp_rate_hz = max(30, min(240, int(udp_rate_hz)))
        self.mouse_enabled = mouse_enabled
        self.mouse_dry_run = mouse_dry_run
        self.mouse_track_id = mouse_track_id
        self.mouse_screen_width = mouse_screen_width
        self.mouse_screen_height = mouse_screen_height
        self.mouse_click_on_dwell = mouse_click_on_dwell
        self.mouse_pointer_speed = mouse_pointer_speed
        self.mouse_smoothing_factor = mouse_smoothing_factor
        self.mouse_dwell_duration_sec = mouse_dwell_duration_sec
        self.mouse_edge_dead_zone_px = mouse_edge_dead_zone_px
        self.mouse_max_jump_px = mouse_max_jump_px
        self.mouse_min_confidence = mouse_min_confidence
        self.stale_timeout_sec = stale_timeout_sec
        self.allow_edge_clicks = allow_edge_clicks


@dataclass
class AppConfig:
    preset_name: str = "Exhibition"
    serial: SerialConfig = field(default_factory=SerialConfig)
    display: DisplayConfig = field(default_factory=DisplayConfig)
    sensor: SensorPlacementConfig = field(default_factory=SensorPlacementConfig)
    calibration: CalibrationConfig = field(default_factory=CalibrationConfig)
    filtering: FilterConfig = field(default_factory=FilterConfig)
    tracker: TrackerConfig = field(default_factory=TrackerConfig)
    outputs: OutputConfig = field(default_factory=OutputConfig)

    def __post_init__(self):
        self.sync_display_to_tracker()

    def sync_display_to_tracker(self):
        if hasattr(self, "display") and hasattr(self, "tracker"):
            self.tracker.display_width_mm = self.display.get_width_in_mm()
            self.tracker.display_height_mm = self.display.get_height_in_mm()

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AppConfig":
        def _safe_instantiate(cls_target, d):
            if not isinstance(d, dict):
                return cls_target()
            d_clean = dict(d)
            if cls_target is DisplayConfig:
                if "width" in d_clean and "physical_width" not in d_clean:
                    d_clean["physical_width"] = d_clean["width"]
                if "height" in d_clean and "physical_height" not in d_clean:
                    d_clean["physical_height"] = d_clean["height"]
                if "size_unit" in d_clean and "unit" not in d_clean:
                    d_clean["unit"] = d_clean["size_unit"]
            elif cls_target is SensorPlacementConfig:
                if "offset_x_m" in d_clean and "sensor_x_m" not in d_clean:
                    d_clean["sensor_x_m"] = d_clean["offset_x_m"]
                elif "sensor_x_m" in d_clean and "offset_x_m" not in d_clean:
                    d_clean["offset_x_m"] = d_clean["sensor_x_m"]
                elif "offset_x_m" in d_clean and "sensor_x_m" in d_clean:
                    # Sync to offset_x_m from UI
                    d_clean["sensor_x_m"] = d_clean["offset_x_m"]

                if "offset_y_m" in d_clean and "sensor_y_m" not in d_clean:
                    d_clean["sensor_y_m"] = d_clean["offset_y_m"]
                elif "sensor_y_m" in d_clean and "offset_y_m" not in d_clean:
                    d_clean["offset_y_m"] = d_clean["sensor_y_m"]
                elif "offset_y_m" in d_clean and "sensor_y_m" in d_clean:
                    d_clean["sensor_y_m"] = d_clean["offset_y_m"]

                if "rotation_deg" in d_clean and "sensor_yaw_deg" not in d_clean:
                    d_clean["sensor_yaw_deg"] = d_clean["rotation_deg"]
                elif "sensor_yaw_deg" in d_clean and "rotation_deg" not in d_clean:
                    d_clean["rotation_deg"] = d_clean["sensor_yaw_deg"]
                elif "rotation_deg" in d_clean and "sensor_yaw_deg" in d_clean:
                    d_clean["sensor_yaw_deg"] = d_clean["rotation_deg"]

                if "distance_from_plane_m" in d_clean and "sensor_z_m" not in d_clean:
                    d_clean["sensor_z_m"] = d_clean["distance_from_plane_m"]
                elif "sensor_z_m" in d_clean and "distance_from_plane_m" not in d_clean:
                    d_clean["distance_from_plane_m"] = d_clean["sensor_z_m"]
                elif "distance_from_plane_m" in d_clean and "sensor_z_m" in d_clean:
                    d_clean["sensor_z_m"] = d_clean["distance_from_plane_m"]
            valid_keys = {f.name for f in fields(cls_target)}
            return cls_target(**{k: v for k, v in d_clean.items() if k in valid_keys})

        cfg = cls()
        if "preset_name" in data:
            cfg.preset_name = data["preset_name"]
        if "serial" in data:
            cfg.serial = _safe_instantiate(SerialConfig, data["serial"])
        if "display" in data:
            cfg.display = _safe_instantiate(DisplayConfig, data["display"])
        if "sensor" in data:
            cfg.sensor = _safe_instantiate(SensorPlacementConfig, data["sensor"])
        if "calibration" in data:
            cfg.calibration = _safe_instantiate(CalibrationConfig, data["calibration"])
        if "filtering" in data:
            cfg.filtering = _safe_instantiate(FilterConfig, data["filtering"])
        if "tracker" in data:
            cfg.tracker = _safe_instantiate(TrackerConfig, data["tracker"])
        if "outputs" in data:
            cfg.outputs = _safe_instantiate(OutputConfig, data["outputs"])
        cfg.sync_display_to_tracker()
        return cfg

    def validate(self) -> Tuple[bool, List[str]]:
        """
        Validates all configuration values at startup with clear warnings and errors.
        Returns (is_valid, list_of_warning_or_error_messages).
        """
        warnings: List[str] = []
        # Serial validation
        if getattr(self.serial, "baudrate", 230400) <= 0:
            warnings.append(f"Invalid baudrate: {self.serial.baudrate}")

        # Display validation
        w_m = self.display.get_width_in_meters()
        h_m = self.display.get_height_in_meters()
        if w_m <= 0.0 or h_m <= 0.0:
            warnings.append(f"Invalid display dimensions: width={w_m}m, height={h_m}m")
        if self.display.resolution_width <= 0 or self.display.resolution_height <= 0:
            warnings.append(f"Invalid display resolution: {self.display.resolution_width}x{self.display.resolution_height}")

        # Filter validation
        if self.filtering.min_distance_m < 0:
            warnings.append(f"min_distance_m ({self.filtering.min_distance_m}) cannot be negative")
        if self.filtering.max_distance_m <= self.filtering.min_distance_m:
            warnings.append(f"max_distance_m ({self.filtering.max_distance_m}) must be greater than min_distance_m ({self.filtering.min_distance_m})")

        # Tracker validation
        if self.tracker.lost_timeout_sec < 0.10:
            warnings.append(f"lost_timeout_sec ({self.tracker.lost_timeout_sec}s) is dangerously short (< 0.10s), risk of tracking flicker")
        if self.tracker.cluster_distance_m > 0.20 and not self.tracker.use_dbscan:
            warnings.append(f"cluster_distance_m ({self.tracker.cluster_distance_m}m) is excessively large for BFS clustering, risking hand-chaining")
        if self.tracker.min_cluster_points < 1:
            warnings.append("min_cluster_points must be at least 1")

        # Calibration validation
        zone_valid, zone_warns = self.calibration.normalize_and_validate_zone(w_m, h_m)
        warnings.extend(zone_warns)

        # Outputs validation
        if self.outputs.udp_enabled and not (1024 <= self.outputs.udp_port <= 65535):
            warnings.append(f"UDP port {self.outputs.udp_port} out of range [1024, 65535]")

        return len(warnings) == 0, warnings


PRESETS: Dict[str, Dict[str, Any]] = {
    "Exhibition": {
        "display": {
            "display_type": "LED_WALL", "physical_width": 2.0, "physical_height": 1.125,
            "unit": "m", "resolution_width": 1920, "resolution_height": 1080, "aspect_ratio": "16:9"
        },
        "sensor": {
            "mount_position": "TOP", "offset_x_m": 0.0, "offset_y_m": 0.6,
            "rotation_deg": 180.0, "distance_from_plane_m": 0.05
        },
        "calibration": {
            "zone_shape": "RECTANGLE",
            "rect_min_x": -2.5, "rect_max_x": 2.5,
            "rect_min_y": -2.5, "rect_max_y": 2.5,
            "rotation_deg": 0.0, "scale_x": 1.0, "scale_y": 1.0,
            "flip_x": False, "flip_y": False, "sensor_height_m": 3.0
        },
        "filtering": {"min_distance_m": 0.2, "max_distance_m": 7.0, "min_intensity": 15, "near_noise_filter": True},
        "tracker": {"cluster_distance_m": 0.40, "min_cluster_points": 4, "max_cluster_radius_m": 0.8,
                    "smoothing_factor": 0.35, "max_missed_frames": 6, "dwell_time_trigger_sec": 1.5,
                    "lost_timeout_sec": 0.25, "jump_threshold_m": 0.15},
        "outputs": {"osc_enabled": False, "udp_enabled": True, "udp_port": 9000, "udp_format": "JSON", "udp_rate_hz": 120, "mouse_enabled": False}
    },
    "Interactive Floor": {
        "display": {
            "display_type": "PROJECTOR", "physical_width": 3.0, "physical_height": 3.0,
            "unit": "m", "resolution_width": 1920, "resolution_height": 1920, "aspect_ratio": "1:1"
        },
        "sensor": {
            "mount_position": "CENTER", "offset_x_m": 0.0, "offset_y_m": 0.0,
            "rotation_deg": 0.0, "distance_from_plane_m": 3.5
        },
        "calibration": {
            "zone_shape": "CIRCLE",
            "circle_center_x": 0.0, "circle_center_y": 0.0, "circle_radius": 3.0,
            "rotation_deg": 0.0, "scale_x": 1.0, "scale_y": 1.0,
            "flip_x": False, "flip_y": False, "sensor_height_m": 3.5
        },
        "filtering": {"min_distance_m": 0.3, "max_distance_m": 5.0, "min_intensity": 20, "near_noise_filter": True},
        "tracker": {"cluster_distance_m": 0.30, "min_cluster_points": 3, "max_cluster_radius_m": 0.6,
                    "smoothing_factor": 0.45, "max_missed_frames": 4, "dwell_time_trigger_sec": 1.0,
                    "lost_timeout_sec": 0.25, "jump_threshold_m": 0.15},
        "outputs": {"osc_enabled": False, "udp_enabled": True, "udp_port": 9000, "udp_format": "JSON", "udp_rate_hz": 120, "mouse_enabled": False}
    },
    "Wall Projection": {
        "display": {
            "display_type": "PROJECTOR", "physical_width": 4.0, "physical_height": 2.25,
            "unit": "m", "resolution_width": 3840, "resolution_height": 2160, "aspect_ratio": "16:9"
        },
        "sensor": {
            "mount_position": "TOP", "offset_x_m": 0.0, "offset_y_m": 1.15,
            "rotation_deg": 180.0, "distance_from_plane_m": 0.08
        },
        "calibration": {
            "zone_shape": "RECTANGLE",
            "rect_min_x": -3.0, "rect_max_x": 3.0,
            "rect_min_y": 0.1, "rect_max_y": 2.5,
            "rotation_deg": 90.0, "scale_x": 1.0, "scale_y": 1.0,
            "flip_x": False, "flip_y": False, "sensor_height_m": 2.5
        },
        "filtering": {"min_distance_m": 0.1, "max_distance_m": 6.0, "min_intensity": 10, "near_noise_filter": True},
        "tracker": {"cluster_distance_m": 0.25, "min_cluster_points": 3, "max_cluster_radius_m": 0.5,
                    "smoothing_factor": 0.5, "max_missed_frames": 4, "dwell_time_trigger_sec": 0.8,
                    "lost_timeout_sec": 0.25, "jump_threshold_m": 0.15},
        "outputs": {"osc_enabled": False, "udp_enabled": True, "udp_port": 9000, "udp_format": "JSON", "udp_rate_hz": 120, "mouse_enabled": False}
    },
    "TouchDesigner": {
        "display": {
            "display_type": "CUSTOM", "physical_width": 1.0, "physical_height": 1.0,
            "unit": "m", "resolution_width": 1000, "resolution_height": 1000, "aspect_ratio": "1:1"
        },
        "calibration": {
            "zone_shape": "RECTANGLE",
            "rect_min_x": -2.0, "rect_max_x": 2.0,
            "rect_min_y": -2.0, "rect_max_y": 2.0,
            "rotation_deg": 0.0, "scale_x": 1.0, "scale_y": 1.0,
            "flip_x": False, "flip_y": False, "sensor_height_m": 3.0
        },
        "filtering": {"min_distance_m": 0.2, "max_distance_m": 8.0, "min_intensity": 15, "near_noise_filter": True},
        "tracker": {"cluster_distance_m": 0.35, "min_cluster_points": 4, "max_cluster_radius_m": 0.8,
                    "smoothing_factor": 0.3, "max_missed_frames": 5, "dwell_time_trigger_sec": 1.0,
                    "lost_timeout_sec": 0.25, "jump_threshold_m": 0.15},
        "outputs": {"osc_enabled": False, "udp_enabled": True, "udp_port": 9000, "udp_format": "BINARY", "udp_rate_hz": 120, "mouse_enabled": False}
    },
    "Monitor 72x40cm (Top Mount)": {
        "display": {
            "display_type": "MONITOR", "physical_width": 72.0, "physical_height": 40.0,
            "unit": "cm", "resolution_width": 1920, "resolution_height": 1080, "aspect_ratio": "16:9"
        },
        "sensor": {
            "mount_position": "TOP",
            "sensor_x_m": 0.0, "sensor_y_m": 0.25, "sensor_z_m": 0.05,
            "sensor_yaw_deg": 180.0, "sensor_pitch_deg": 0.0, "sensor_roll_deg": 0.0,
            "offset_x_m": 0.0, "offset_y_m": 0.25, "distance_from_plane_m": 0.05, "rotation_deg": 180.0,
            "interaction_plane_offset_m": 0.08, "flip_x": False, "flip_y": False,
            "scan_direction": "CLOCKWISE"
        },
        "calibration": {
            "zone_shape": "RECTANGLE",
            "rect_min_x": -0.36, "rect_max_x": 0.36,
            "rect_min_y": -0.20, "rect_max_y": 0.20,
            "rotation_deg": 0.0, "scale_x": 1.0, "scale_y": 1.0,
            "flip_x": False, "flip_y": False, "sensor_height_m": 1.0
        },
        "filtering": {"min_distance_m": 0.10, "max_distance_m": 4.0, "min_intensity": 10, "near_noise_filter": True},
        "tracker": {"cluster_distance_m": 0.15, "min_cluster_points": 3, "max_cluster_radius_m": 0.3,
                    "smoothing_factor": 0.35, "max_missed_frames": 4, "dwell_time_trigger_sec": 0.8,
                    "lost_timeout_sec": 0.15, "jump_threshold_m": 0.12},
        "outputs": {"osc_enabled": False, "udp_enabled": True, "udp_port": 9000, "udp_format": "JSON", "udp_rate_hz": 120, "mouse_enabled": False}
    },
    "Debug": {
        "calibration": {
            "zone_shape": "RECTANGLE",
            "rect_min_x": -5.0, "rect_max_x": 5.0,
            "rect_min_y": -5.0, "rect_max_y": 5.0,
            "rotation_deg": 0.0, "scale_x": 1.0, "scale_y": 1.0,
            "flip_x": False, "flip_y": False, "sensor_height_m": 3.0
        },
        "filtering": {"min_distance_m": 0.05, "max_distance_m": 12.0, "min_intensity": 0, "near_noise_filter": False},
        "tracker": {"cluster_distance_m": 0.40, "min_cluster_points": 2, "max_cluster_radius_m": 1.2,
                    "smoothing_factor": 0.2, "max_missed_frames": 10, "dwell_time_trigger_sec": 2.0,
                    "lost_timeout_sec": 0.35, "jump_threshold_m": 0.20},
        "outputs": {"osc_enabled": False, "udp_enabled": True, "udp_port": 9000, "udp_format": "JSON", "udp_rate_hz": 120, "mouse_enabled": False}
    },
    "NovaStar 3360x672 (Touch Right 2184x672)": {
        "display": {
            "display_type": "LED_WALL", "physical_width": 3.5, "physical_height": 1.077,
            "unit": "m", "resolution_width": 2184, "resolution_height": 672, "aspect_ratio": "13:4",
            "sub_region_enabled": True,
            "canvas_width": 3360, "canvas_height": 672,
            "touch_width": 2184, "touch_height": 672,
            "touch_offset_x": 1176, "touch_offset_y": 0,
            "window_mode": "BORDERLESS"
        },
        "sensor": {
            "mount_position": "TOP", "offset_x_m": 0.0, "offset_y_m": 0.3,
            "rotation_deg": 180.0, "distance_from_plane_m": 0.05,
            "scan_direction": "CLOCKWISE"
        },
        "calibration": {
            "zone_shape": "RECTANGLE",
            "rect_min_x": -1.75, "rect_max_x": 1.75,
            "rect_min_y": -0.6, "rect_max_y": 0.6,
            "rotation_deg": 0.0, "scale_x": 1.0, "scale_y": 1.0,
            "flip_x": True, "flip_y": False, "sensor_height_m": 1.5
        },
        "filtering": {"min_distance_m": 0.1, "max_distance_m": 6.0, "min_intensity": 10, "near_noise_filter": True},
        "tracker": {
            "cluster_distance_m": 0.25, "min_cluster_points": 2, "max_cluster_radius_m": 0.5,
            "smoothing_factor": 0.35, "max_missed_frames": 4, "dwell_time_trigger_sec": 0.8,
            "lost_timeout_sec": 0.25, "jump_threshold_m": 0.15,
            "dbscan_epsilon_m": 0.08, "dbscan_min_samples": 2, "use_dbscan": True,
            "adaptive_clustering_enabled": True, "min_hand_points": 2,
            "finger_cluster_distance_m": 0.08, "hand_cluster_merge_distance_m": 0.20,
            "max_hand_spread_m": 0.30
        },
        "outputs": {"osc_enabled": False, "udp_enabled": True, "udp_port": 9000, "udp_format": "JSON", "udp_rate_hz": 120, "mouse_enabled": False}
    },
    "NovaStar 3360x672 (Touch Left 2184x672)": {
        "display": {
            "display_type": "LED_WALL", "physical_width": 3.5, "physical_height": 1.077,
            "unit": "m", "resolution_width": 2184, "resolution_height": 672, "aspect_ratio": "13:4",
            "sub_region_enabled": True,
            "canvas_width": 3360, "canvas_height": 672,
            "touch_width": 2184, "touch_height": 672,
            "touch_offset_x": 0, "touch_offset_y": 0,
            "window_mode": "BORDERLESS"
        },
        "sensor": {
            "mount_position": "TOP", "offset_x_m": 0.0, "offset_y_m": 0.3,
            "rotation_deg": 180.0, "distance_from_plane_m": 0.05,
            "scan_direction": "CLOCKWISE"
        },
        "calibration": {
            "zone_shape": "RECTANGLE",
            "rect_min_x": -1.75, "rect_max_x": 1.75,
            "rect_min_y": -0.6, "rect_max_y": 0.6,
            "rotation_deg": 0.0, "scale_x": 1.0, "scale_y": 1.0,
            "flip_x": True, "flip_y": False, "sensor_height_m": 1.5
        },
        "filtering": {"min_distance_m": 0.1, "max_distance_m": 6.0, "min_intensity": 10, "near_noise_filter": True},
        "tracker": {
            "cluster_distance_m": 0.25, "min_cluster_points": 2, "max_cluster_radius_m": 0.5,
            "smoothing_factor": 0.35, "max_missed_frames": 4, "dwell_time_trigger_sec": 0.8,
            "lost_timeout_sec": 0.25, "jump_threshold_m": 0.15,
            "dbscan_epsilon_m": 0.08, "dbscan_min_samples": 2, "use_dbscan": True,
            "adaptive_clustering_enabled": True, "min_hand_points": 2,
            "finger_cluster_distance_m": 0.08, "hand_cluster_merge_distance_m": 0.20,
            "max_hand_spread_m": 0.30
        },
        "outputs": {"osc_enabled": False, "udp_enabled": True, "udp_port": 9000, "udp_format": "JSON", "udp_rate_hz": 120, "mouse_enabled": False}
    },
    "NovaStar 3360x672 (Touch Center 2184x672)": {
        "display": {
            "display_type": "LED_WALL", "physical_width": 3.5, "physical_height": 1.077,
            "unit": "m", "resolution_width": 2184, "resolution_height": 672, "aspect_ratio": "13:4",
            "sub_region_enabled": True,
            "canvas_width": 3360, "canvas_height": 672,
            "touch_width": 2184, "touch_height": 672,
            "touch_offset_x": 588, "touch_offset_y": 0,
            "window_mode": "BORDERLESS"
        },
        "sensor": {
            "mount_position": "TOP", "offset_x_m": 0.0, "offset_y_m": 0.3,
            "rotation_deg": 180.0, "distance_from_plane_m": 0.05,
            "scan_direction": "CLOCKWISE"
        },
        "calibration": {
            "zone_shape": "RECTANGLE",
            "rect_min_x": -1.75, "rect_max_x": 1.75,
            "rect_min_y": -0.6, "rect_max_y": 0.6,
            "rotation_deg": 0.0, "scale_x": 1.0, "scale_y": 1.0,
            "flip_x": True, "flip_y": False, "sensor_height_m": 1.5
        },
        "filtering": {"min_distance_m": 0.1, "max_distance_m": 6.0, "min_intensity": 10, "near_noise_filter": True},
        "tracker": {
            "cluster_distance_m": 0.25, "min_cluster_points": 2, "max_cluster_radius_m": 0.5,
            "smoothing_factor": 0.35, "max_missed_frames": 4, "dwell_time_trigger_sec": 0.8,
            "lost_timeout_sec": 0.25, "jump_threshold_m": 0.15,
            "dbscan_epsilon_m": 0.08, "dbscan_min_samples": 2, "use_dbscan": True,
            "adaptive_clustering_enabled": True, "min_hand_points": 2,
            "finger_cluster_distance_m": 0.08, "hand_cluster_merge_distance_m": 0.20,
            "max_hand_spread_m": 0.30
        },
        "outputs": {"osc_enabled": False, "udp_enabled": True, "udp_port": 9000, "udp_format": "JSON", "udp_rate_hz": 120, "mouse_enabled": False}
    }
}


def apply_preset(cfg: AppConfig, preset_name: str) -> None:
    if preset_name not in PRESETS:
        return
    cfg.preset_name = preset_name
    p = PRESETS[preset_name]

    # Preserve local serial & monitor routing while resetting domain configs cleanly
    saved_serial = SerialConfig(**asdict(cfg.serial))
    saved_monitor_id = cfg.display.output_monitor_id
    saved_monitor_name = cfg.display.output_monitor_name

    cfg.display = DisplayConfig()
    cfg.display.output_monitor_id = saved_monitor_id
    cfg.display.output_monitor_name = saved_monitor_name
    cfg.sensor = SensorPlacementConfig()
    cfg.calibration = CalibrationConfig()
    cfg.filtering = FilterConfig()
    cfg.tracker = TrackerConfig()
    cfg.outputs = OutputConfig()
    cfg.serial = saved_serial

    section_map = {
        "display": cfg.display,
        "sensor": cfg.sensor,
        "calibration": cfg.calibration,
        "filtering": cfg.filtering,
        "tracker": cfg.tracker,
        "outputs": cfg.outputs,
    }
    for key, val in p.items():
        target = section_map.get(key)
        if target is not None and isinstance(val, dict):
            for k, v in val.items():
                if hasattr(target, k):
                    setattr(target, k, v)

    # Synchronize legacy SensorPlacementConfig aliases and flip flags
    sensor_vals = p.get("sensor", {})
    if "offset_x_m" in sensor_vals and "sensor_x_m" not in sensor_vals:
        cfg.sensor.sensor_x_m = cfg.sensor.offset_x_m
    elif "sensor_x_m" in sensor_vals:
        cfg.sensor.offset_x_m = cfg.sensor.sensor_x_m

    if "offset_y_m" in sensor_vals and "sensor_y_m" not in sensor_vals:
        cfg.sensor.sensor_y_m = cfg.sensor.offset_y_m
    elif "sensor_y_m" in sensor_vals:
        cfg.sensor.offset_y_m = cfg.sensor.sensor_y_m

    if "distance_from_plane_m" in sensor_vals and "sensor_z_m" not in sensor_vals:
        cfg.sensor.sensor_z_m = cfg.sensor.distance_from_plane_m
    elif "sensor_z_m" in sensor_vals:
        cfg.sensor.distance_from_plane_m = cfg.sensor.sensor_z_m

    if "rotation_deg" in sensor_vals and "sensor_yaw_deg" not in sensor_vals:
        cfg.sensor.sensor_yaw_deg = cfg.sensor.rotation_deg
    elif "sensor_yaw_deg" in sensor_vals:
        cfg.sensor.rotation_deg = cfg.sensor.sensor_yaw_deg

    # Ensure sensor and calibration flip flags agree (calibration preset value or sensor value)
    if "flip_x" in p.get("calibration", {}) and "flip_x" not in sensor_vals:
        cfg.sensor.flip_x = bool(cfg.calibration.flip_x)
    else:
        cfg.calibration.flip_x = bool(cfg.sensor.flip_x)

    if "flip_y" in p.get("calibration", {}) and "flip_y" not in sensor_vals:
        cfg.sensor.flip_y = bool(cfg.calibration.flip_y)
    else:
        cfg.calibration.flip_y = bool(cfg.sensor.flip_y)

    cfg.sync_display_to_tracker()


def load_config(path: str = CONFIG_FILE_PATH) -> AppConfig:
    if not os.path.exists(path):
        cfg = AppConfig()
        save_config(cfg, path)
        return cfg
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
            return AppConfig.from_dict(data)
    except Exception as e:
        print(f"[Config] Error reading {path}: {e}. Returning safe defaults.")
        return AppConfig()


def save_config(cfg: AppConfig, path: str = CONFIG_FILE_PATH) -> bool:
    """Atomic file write with tempfile replacement and fsync to guarantee zero corruption."""
    temp_path = None
    try:
        dir_name = os.path.dirname(os.path.abspath(path))
        os.makedirs(dir_name, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", dir=dir_name, delete=False, encoding="utf-8") as tf:
            json.dump(cfg.to_dict(), tf, indent=2)
            tf.flush()
            os.fsync(tf.fileno())
            temp_path = tf.name
        os.replace(temp_path, path)
        return True
    except Exception as e:
        if temp_path and os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except OSError:
                pass
        print(f"[Config] Error saving config to {path}: {e}")
        return False

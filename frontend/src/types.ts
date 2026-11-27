export interface DisplayConfig {
  display_type: string;
  physical_width: number;
  physical_height: number;
  unit: 'm' | 'cm' | 'mm';
  resolution_width: number;
  resolution_height: number;
  aspect_ratio: string;
  output_monitor_id: number;
  output_monitor_name: string;
  window_mode?: string;
  orientation_deg?: number;
  touch_plane_offset_mm?: number;
  // Sub-Region / ROI Support
  sub_region_enabled: boolean;
  canvas_width: number;
  canvas_height: number;
  touch_width: number;
  touch_height: number;
  touch_offset_x: number;
  touch_offset_y: number;
}

export interface MonitorInfo {
  id?: number;
  monitor_id: number;
  name: string;
  left: number;
  top: number;
  right: number;
  bottom: number;
  width: number;
  height: number;
  is_primary: boolean;
  aspect_ratio?: string;
}

export interface SensorPlacementConfig {
  mount_position: 'TOP' | 'BOTTOM' | 'LEFT' | 'RIGHT' | 'CENTER' | 'CUSTOM';
  sensor_x_m: number;
  sensor_y_m: number;
  sensor_z_m: number;
  sensor_yaw_deg: number;
  sensor_pitch_deg: number;
  sensor_roll_deg: number;
  offset_x_m: number;
  offset_y_m: number;
  distance_from_plane_m: number;
  rotation_deg: number;
  orientation: 'PARALLEL' | 'PERPENDICULAR' | 'ANGLED';
  scan_direction: 'CLOCKWISE' | 'COUNTER_CLOCKWISE';
  flip_x: boolean;
  flip_y: boolean;
  interaction_plane_offset_m?: number;
  min_range_m?: number;
  max_range_m?: number;
}

export interface SensorMasterCalibration {
  range_scale_factor: number;
  angle_offset_deg: number;
  scan_direction: 'CLOCKWISE' | 'COUNTER_CLOCKWISE';
  flip_x: boolean;
  flip_y: boolean;
  hardware_id: string;
  calibrated_at: string;
  notes: string;
}

export interface SerialConfig {
  port: string;
  baudrate: number;
  timeout_sec: number;
  auto_reconnect: boolean;
  min_backoff_sec: number;
  max_backoff_sec: number;
  send_start_command: boolean;
}

export interface CalibrationConfig {
  zone_shape: 'RECTANGLE' | 'CIRCLE';
  rect_min_x: number;
  rect_max_x: number;
  rect_min_y: number;
  rect_max_y: number;
  circle_center_x: number;
  circle_center_y: number;
  circle_radius: number;
  translation_x: number;
  translation_y: number;
  rotation_deg: number;
  scale_x: number;
  scale_y: number;
  flip_x: boolean;
  flip_y: boolean;
  sensor_height_m: number;
  homography_matrix?: number[] | null;
  local_warp?: any[] | null;
  background_model?: any | null;
  calibration_mode?: string;
  calibration_quality?: string;
  calibration_profile_name?: string;
  profile_fingerprint?: string;
  profile_status?: string;
  zone_revision?: number;
  calibration_offset_x_mm: number;
  calibration_offset_y_mm: number;
}

export interface FilterConfig {
  min_distance_m: number;
  max_distance_m: number;
  min_intensity: number;
  near_noise_filter: boolean;
  enable_angular_roi: boolean;
  angle_min_deg: number;
  angle_max_deg: number;
  enable_distance_continuity_filter: boolean;
  max_distance_jump_m: number;
  max_scan_age_sec: number;
}

export interface TrackerConfig {
  cluster_distance_m: number;
  min_cluster_points: number;
  max_cluster_radius_m: number;

  // Phase 1 Kalman
  use_kalman_filter: boolean;
  kalman_process_noise: number;
  kalman_measurement_noise: number;
  kalman_adaptive_r: boolean;

  // Phase 2 Latency Compensation
  enable_latency_compensation: boolean;
  measured_latency_ms: number;
  max_extrapolation_ms: number;
  min_speed_for_prediction: number;

  // Smoothing & Lifecycle
  smoothing_factor: number;
  max_missed_frames: number;
  association_max_distance_m: number;
  dwell_time_trigger_sec: number;
  jump_threshold_m: number;

  // Hand & Touch Anchor
  hand_cluster_merge_distance_m: number;
  finger_cluster_distance_m: number;
  min_hand_points: number;
  max_hand_spread_m: number;
  hand_touch_mode: 'WRIST_CENTROID' | 'FINGERTIP';
  touch_anchor_mode: 'WRIST_CENTROID' | 'FINGERTIP';
  confirmation_frames: number;
  lost_timeout_sec: number;
  display_width_mm: number;
  display_height_mm: number;

  // DBSCAN & Adaptive Clustering
  dbscan_epsilon_m: number;
  dbscan_min_samples: number;
  use_dbscan: boolean;
  adaptive_clustering_enabled: boolean;

  // Advanced Centroid
  use_trimmed_mean: boolean;
  intensity_weighting: boolean;
  min_tracking_confidence: number;

  // Filtration & Adaptive Deadzone
  filter_type: 'DEMA' | 'EMA' | 'MEDIAN';
  filter_mode?: 'ADAPTIVE_KALMAN_ONE_EURO' | 'KALMAN' | 'ONE_EURO' | 'DEMA' | 'EMA' | 'MEDIAN';
  filter_window: number;
  adaptive_deadzone_enabled: boolean;
  deadzone_base_m: number;
  deadzone_velocity_scale: number;
  one_euro_min_cutoff?: number;
  one_euro_beta?: number;
  one_euro_d_cutoff?: number;
  nis_adaptive_q?: boolean;
  kalman_fast_process_noise?: number;

  // Clustering & Mega Wall Scaling
  clustering_mode?: 'ABD_POLAR_HYBRID' | 'DBSCAN_GRID' | 'BFS_GRID';
  use_abd_clustering?: boolean;
  abd_lambda_deg?: number;
  abd_sigma_r_m?: number;
  abd_max_gap_m?: number;
  far_single_point_enabled?: boolean;
  confidence_instant_confirm?: boolean;

  // Low-Latency Sector Streaming & Kinematic Propagation
  streaming_sector_mode?: boolean;
  sector_flush_deg?: number;
  kinematic_decay_rate?: number;
  correction_blend_ms?: number;

  // Phase 3 Bounded Predictor
  prediction_enabled: boolean;
  prediction_horizon_ms: number;
  max_predict_displacement_mm: number;
  prediction_velocity_deadband_mps: number;
}

export interface OutputConfig {
  udp_enabled: boolean;
  udp_host: string;
  udp_port: number;
  udp_format: 'JSON' | 'BINARY' | string;
  udp_rate_hz?: number;
  osc_enabled?: boolean;
  osc_host?: string;
  osc_port?: number;
  osc_prefix?: string;
  mouse_enabled: boolean;
  mouse_dry_run: boolean;
  mouse_track_id: number | null;
  mouse_screen_width: number;
  mouse_screen_height: number;
  mouse_click_on_dwell: boolean;
  mouse_pointer_speed: number;
  mouse_smoothing_factor: number;
  mouse_dwell_duration_sec: number;
  mouse_edge_dead_zone_px: number;
  mouse_max_jump_px: number;
  mouse_min_confidence: number;
  stale_timeout_sec: number;
  allow_edge_clicks: boolean;
}

export interface AppConfig {
  preset_name: string;
  serial: SerialConfig;
  display: DisplayConfig;
  sensor: SensorPlacementConfig;
  calibration: CalibrationConfig;
  filtering: FilterConfig;
  tracker: TrackerConfig;
  outputs: OutputConfig;
}

export interface LidarPoint {
  x: number;
  y: number;
  raw_x: number;
  raw_y: number;
  intensity: number;
  norm_x: number;
  norm_y: number;
  mm_x: number;
  mm_y: number;
  in_zone: boolean;
}

export type RawPointTuple = [number, number, number, number];

export interface Track {
  id: number;
  logical_id: number;
  raw_x: number;
  raw_y: number;
  raw_norm_x: number;
  raw_norm_y: number;
  x: number;
  y: number;
  norm_x: number;
  norm_y: number;
  pre_manual_norm_x?: number;
  pre_manual_norm_y?: number;
  mm_x: number;
  mm_y: number;
  vx: number;
  vy: number;
  speed: number;
  confidence: number;
  point_count: number;
  radius: number;
  state: 'NEW' | 'ENTERING' | 'CONFIRMING' | 'ACTIVE' | 'COASTING' | 'LOST';
  age_frames: number;
  dwell_time_sec: number;
  triggered: boolean;
  trail: [number, number][];
  pred_x: number;
  pred_y: number;
  pred_norm_x: number;
  pred_norm_y: number;
}

export type TrackData = Track;

export interface TouchEvent {
  id: number;
  logical_id?: number;
  norm_x: number;
  norm_y: number;
  pre_manual_norm_x?: number;
  pre_manual_norm_y?: number;
  pred_norm_x: number;
  pred_norm_y: number;
  mm_x: number;
  mm_y: number;
  state: string;
  confidence: number;
}

export interface CalibrationPointData {
  id: number;
  name: string;
  norm_x: number;
  norm_y: number;
  screen_x: number;
  screen_y: number;
  captured: boolean;
  captured_sensor_x: number;
  captured_sensor_y: number;
  captured_stage_x: number;
  captured_stage_y: number;
  pixel_error: number;
  physical_error_mm: number;
  is_validation: boolean;
  samples_count: number;
  adaptive_min_pts?: number;
  expected_dispersion_m?: number;
}

export interface CalibrationMetricsData {
  mean_pixel_error: number;
  max_pixel_error: number;
  rms_pixel_error: number;
  p95_pixel_error: number;
  mean_physical_error_mm: number;
  max_physical_error_mm: number;
  rms_physical_error_mm: number;
  p95_physical_error_mm: number;
  val_mean_mm: number;
  val_rms_mm: number;
  val_p95_mm: number;
  val_max_mm: number;
  val_mean_px: number;
  val_rms_px: number;
  raw_dlt_rms_mm: number;
  raw_dlt_max_mm: number;
  local_warp_max_residual_mm: number;
  loocv_mean_mm: number;
  loocv_p95_mm: number;
  loocv_max_mm: number;
  estimated_pitch_deg: number;
  estimated_roll_deg: number;
  parallelism_status: 'OPTIMAL' | 'SLIGHT_TILT' | 'CHECK_ALIGNMENT';
  error_map: any[];
  quality: 'EXCELLENT' | 'GOOD' | 'NEEDS_REVIEW' | 'FAILED' | 'PENDING';
  passed: boolean;
  failure_reason: string;
  warning: string;
}

export type CalibrationMode =
  | '4_POINT'
  | '5_POINT'
  | '9_POINT'
  | '9_POINT_VAL'
  | '12_POINT'
  | '16_POINT'
  | '25_POINT'
  | 'AUTO_GRID';

export interface CalibrationSessionData {
  session_id: string | null;
  generation: number;
  active: boolean;
  mode: CalibrationMode;
  current_index: number;
  total_points: number;
  completed: boolean;
  points: CalibrationPointData[];
  metrics: CalibrationMetricsData;
  has_matrix: boolean;
  homography: number[] | null;
  local_warp: any[];
  progress: number;
  live_candidate: [number, number] | null;
  can_capture: boolean;
  auto_capture_enabled: boolean;
  min_separation_m: number;
  rejection_reason: string;
  hand_cluster_points: number[][];
  sample_count: number;
  target_samples: number;
  dispersion_mm: number;
  dispersion_threshold_mm: number;
  dispersion_quality: string;
  velocity_mps: number;
  max_velocity_mps: number;
  is_velocity_stable: boolean;
  phase: string;
  recent_samples: number[][];
  display: {
    width_mm: number;
    height_mm: number;
    res_width: number;
    res_height: number;
  };
}

export interface ManualGridPointData {
  id: number;
  row: number;
  col: number;
  name: string;
  target_norm_x: number;
  target_norm_y: number;
  target_mm_x: number;
  target_mm_y: number;
  captured: boolean;
  sample_norm_x: number;
  sample_norm_y: number;
  sample_mm_x: number;
  sample_mm_y: number;
  dx_mm: number;
  dy_mm: number;
  sample_quality: 'PENDING' | 'EXCELLENT' | 'GOOD' | 'UNSTABLE';
  dispersion_mm: number;
  samples_count: number;
  auto_dx_mm: number;
  auto_dy_mm: number;
  residual_error_mm: number;
  raw_offset_mm: number;
}

export interface ManualGridState {
  enabled: boolean;
  is_valid: boolean;
  invalidation_reason: string;
  is_bypassed: boolean;
  is_active_for_pipeline: boolean;
  has_active_offsets: boolean;
  live_test: boolean;
  has_unsaved_changes: boolean;
  active_point_id: number;
  total_points: number;
  cols: number;
  rows: number;
  step_fine_mm: number;
  step_coarse_mm: number;
  auto_record_on_stable: boolean;
  auto_advance: boolean;
  auto_select_nearest: boolean;
  last_auto_recorded_id: number | null;
  display: {
    width_mm: number;
    height_mm: number;
    res_width: number;
    res_height: number;
  };
  active_point: ManualGridPointData | null;
  stability: {
    is_stable: boolean;
    progress: number;
    sample_count: number;
    dispersion_mm: number;
    quality: string;
    phase: string;
    live_offset_dx_mm?: number;
    live_offset_dy_mm?: number;
    live_error_mm?: number;
    live_touch_norm_x?: number | null;
    live_touch_norm_y?: number | null;
  };
  points: ManualGridPointData[];
}

export interface HandObservationData {
  centroid: [number, number];
  wrist: [number, number];
  fingertip: [number, number];
  active_point: [number, number];
  point_count: number;
  spread_m: number;
  confidence: number;
  projected_points?: number[][];
  merged_points?: number[][];
}

export interface PointerState {
  pointer_enabled: boolean;
  click_enabled: boolean;
  safe_test_mode: boolean;
  dry_run: boolean;
  emergency_stop: boolean;
  emergency_reason: string;
  use_prediction: boolean;
  has_homography: boolean;
  active_touch: boolean;
  cursor_x: number;
  cursor_y: number;
  raw_cursor_x: number;
  raw_cursor_y: number;
  norm_x: number;
  norm_y: number;
  dwell_progress: number;
  is_clicking: boolean;
  last_click_time: number;
  pointer_speed: number;
  smoothing_factor: number;
  dwell_duration_sec: number;
  edge_dead_zone_px: number;
  allow_edge_clicks: boolean;
  max_jump_px: number;
  min_confidence: number;
  stale_timeout_sec: number;
  desktop_offset_x: number;
  desktop_offset_y: number;
  last_error: string;
  moves_dispatched: number;
  dry_run_moves: number;
  clicks_dispatched: number;
  dry_run_clicks: number;
  total_suppressed: number;
}

export interface ProfileSummary {
  name: string;
  filename: string;
  timestamp: string;
  mode: string;
  quality: string;
  display_res: string;
  monitor_name?: string;
  has_local_warp: boolean;
  has_background?: boolean;
  fingerprint?: string;
}

export interface TelemetrySummary {
  total_frames?: number;
  total_frames_recorded?: number;
  uptime_sec?: number;
  latency_mean_ms?: number;
  latency_p50_ms?: number;
  latency_p95_ms?: number;
  latency_p99_ms?: number;
  latency_max_ms?: number;
  avg_points?: number;
  avg_tracks?: number;
  point_drops?: number;
  jump_anomalies?: number;
  recent_events?: { timestamp: number; frame: number; category: string; message: string }[];
  latency_history?: number[];
  host_processing_total_ms?: { p50?: number; p95?: number };
  serial_to_udp_ms_last?: number;
  frame_interval_ms_mean?: number;
  frame_interval_std_jitter_ms?: number;
  measured_udp_hz?: number;
  sector_flushes?: number;
}

export interface FilterStats {
  raw_count?: number;
  rejected_invalid?: number;
  rejected_distance?: number;
  rejected_intensity?: number;
  rejected_near_noise?: number;
  rejected_angular_roi?: number;
  rejected_continuity?: number;
  rejected_background?: number;
  rejected_outside_zone?: number;
  valid_count?: number;
  total_raw?: number;
  rejected_range?: number;
  rejected_roi?: number;
  rejected_zone?: number;
  passed?: number;
}

export interface LidarState {
  type: 'state';
  server_instance_id?: string;
  seq?: number;
  time: number;
  fps: number;
  latency_ms: number;
  speed_hz: number;
  source: 'serial' | 'mock' | 'replay' | 'disconnected';
  connected: boolean;
  is_serial_connected: boolean;
  is_streaming: boolean;
  port: string;
  configured_port: string;
  baudrate: number;
  reconnect_count: number;
  display: DisplayConfig;
  sensor: SensorPlacementConfig;
  zone: {
    shape: 'RECTANGLE' | 'CIRCLE';
    revision?: number;
    rect: [number, number, number, number];
    circle: [number, number, number];
    rotation: number;
    scale: [number, number];
    flip: [boolean, boolean];
    homography: number[] | null;
    calibration_quality: string;
    profile_name: string;
  };
  calibration_session: CalibrationSessionData;
  manual_grid?: ManualGridState;
  hand_observation: HandObservationData | null;
  raw_cluster_centroid: [number, number] | null;
  pointer: PointerState;
  points: (LidarPoint | RawPointTuple)[];
  point_count: number;
  tracks: Track[];
  touches: TouchEvent[];
  background: {
    is_calibrated: boolean;
    is_capturing: boolean;
    progress: number;
    sensor_state_hash?: string | null;
    is_valid?: boolean;
  };
  filter_stats: FilterStats;
  diagnostics: {
    total_packets?: number;
    valid_packets?: number;
    packets_received?: number;
    packets_decoded?: number;
    crc_errors?: number;
    crc_failures?: number;
    header_resyncs?: number;
    discarded_bytes?: number;
    invalid_samples?: number;
    completed_scans?: number;
    sector_flushes?: number;
    total_points_parsed?: number;
    bytes_received: number;
    last_speed_hz: number;
    last_packet_time?: number;
    udp_sent: number;
    udp_send_errors?: number;
    udp_rate_hz?: number;
    udp_format?: string;
    native_engine?: boolean;
    osc_sent?: number;
    mouse_moves: number;
    mouse_dry_run?: boolean;
    dry_run?: boolean;
    reconnects: number;
    osc_error?: string;
    udp_error: string;
  };
  telemetry: TelemetrySummary;
  recording: {
    is_recording: boolean;
    filename: string;
    frames: number;
  };
  replay: {
    is_loaded: boolean;
    is_playing: boolean;
    is_paused: boolean;
    speed: number;
    progress: number;
    current_frame: number;
    total_frames: number;
    filename: string;
  };
}

export interface PortInfo {
  port: string;
  description: string;
  hwid: string;
}

export interface UINotification {
  id: number;
  level: 'info' | 'success' | 'warning' | 'error';
  message: string;
  timestamp: number;
}

export type ActiveTab =
  | 'setup'
  | 'calibrate'
  | 'tracking'
  | 'stage'
  | 'outputs'
  | 'diagnostics';

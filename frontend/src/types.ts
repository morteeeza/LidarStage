export interface SerialConfig {
  port: string;
  baudrate: number;
  timeout_sec: number;
  auto_reconnect: boolean;
  min_backoff_sec: number;
  max_backoff_sec: number;
  send_start_command: boolean;
}

export interface DisplayConfig {
  display_type: 'LED_WALL' | 'PROJECTOR' | 'MONITOR' | 'CUSTOM';
  physical_width: number;
  physical_height: number;
  unit: 'm' | 'cm' | 'mm';
  resolution_width: number;
  resolution_height: number;
  aspect_ratio: string;
  output_monitor_id: number;
  output_monitor_name?: string;
  window_mode: 'WINDOWED' | 'BORDERLESS' | 'FULLSCREEN';
  orientation_deg: number;
  touch_plane_offset_mm?: number;
  sub_region_enabled?: boolean;
  canvas_width?: number;
  canvas_height?: number;
  touch_width?: number;
  touch_height?: number;
  touch_offset_x?: number;
  touch_offset_y?: number;
}

export interface SensorPlacementConfig {
  mount_position: 'TOP' | 'BOTTOM' | 'LEFT' | 'RIGHT' | 'CENTER' | 'CUSTOM';
  offset_x_m: number;
  offset_y_m: number;
  distance_from_plane_m: number;
  rotation_deg: number;
  sensor_x_m?: number;
  sensor_y_m?: number;
  sensor_z_m?: number;
  sensor_yaw_deg?: number;
  sensor_pitch_deg?: number;
  sensor_roll_deg?: number;
  orientation: 'PARALLEL' | 'PERPENDICULAR' | 'ANGLED';
  scan_direction: 'CLOCKWISE' | 'COUNTER_CLOCKWISE';
  flip_x: boolean;
  flip_y: boolean;
  interaction_plane_offset_m: number;
  min_range_m: number;
  max_range_m: number;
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
  calibration_mode?: string;
  calibration_quality?: string;
  calibration_profile_name?: string;
}

export interface FilterConfig {
  min_distance_m: number;
  max_distance_m: number;
  min_intensity: number;
  near_noise_filter: boolean;
}

export interface TrackerConfig {
  cluster_distance_m: number;
  min_cluster_points: number;
  max_cluster_radius_m: number;
  smoothing_factor: number;
  max_missed_frames: number;
  dwell_time_trigger_sec: number;
  hand_cluster_merge_distance_m?: number;
  finger_cluster_distance_m?: number;
  min_hand_points?: number;
  max_hand_spread_m?: number;
  hand_touch_mode?: 'FINGERTIP' | 'CENTROID';
  touch_anchor_mode?: 'WRIST_CENTROID' | 'LEADING_EDGE' | 'FINGERTIP_PROXY';
  confirmation_frames?: number;
  lost_timeout_sec?: number;
  adaptive_clustering_enabled?: boolean;
  filter_type?: 'DEMA' | 'EMA' | 'MEDIAN';
  filter_window?: number;
  adaptive_deadzone_enabled?: boolean;
  deadzone_base_m?: number;
  deadzone_velocity_scale?: number;
  prediction_enabled?: boolean;
  prediction_horizon_ms?: number;
  max_predict_displacement_mm?: number;
  prediction_velocity_deadband_mps?: number;
}

export interface OutputConfig {
  osc_enabled: boolean;
  osc_host: string;
  osc_port: number;
  osc_prefix: string;
  udp_enabled: boolean;
  udp_host: string;
  udp_port: number;
  mouse_enabled: boolean;
  mouse_dry_run?: boolean;
  mouse_track_id: number | null;
  mouse_screen_width: number;
  mouse_screen_height: number;
  mouse_click_on_dwell: boolean;
  mouse_pointer_speed: number;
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

export interface FilterStats {
  raw_count: number;
  rejected_invalid: number;
  rejected_distance: number;
  rejected_intensity: number;
  rejected_near_noise: number;
  rejected_angular_roi: number;
  rejected_continuity: number;
  rejected_background: number;
  rejected_outside_zone: number;
  valid_count: number;
}

export interface TrackData {
  id: number;
  logical_id?: number;
  raw_x?: number;
  raw_y?: number;
  raw_norm_x?: number;
  raw_norm_y?: number;
  x: number;
  y: number;
  norm_x: number;
  norm_y: number;
  vx: number;
  vy: number;
  speed: number;
  confidence?: number;
  point_count: number;
  radius: number;
  state: 'NEW' | 'CONFIRMING' | 'ACTIVE' | 'PREDICTED' | 'LOST' | 'ENDED';
  age_frames: number;
  dwell_time_sec: number;
  triggered: boolean;
  trail: [number, number][];
  pred_x?: number;
  pred_y?: number;
  pred_norm_x?: number;
  pred_norm_y?: number;
}

export interface ZoneData {
  shape: 'RECTANGLE' | 'CIRCLE';
  revision?: number;
  rect: [number, number, number, number];
  circle: [number, number, number];
  rotation: number;
  scale: [number, number];
  flip: [boolean, boolean];
  homography?: number[] | null;
  calibration_quality?: string;
  profile_name?: string;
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
  captured_stage_x?: number;
  captured_stage_y?: number;
  pixel_error: number;
  physical_error_mm: number;
  is_validation: boolean;
  samples_count: number;
  session_id?: string | null;
  captured_at?: number;
}

export interface CalibrationMetricsData {
  mean_pixel_error: number;
  max_pixel_error: number;
  rms_pixel_error?: number;
  mean_physical_error_mm: number;
  max_physical_error_mm: number;
  rms_physical_error_mm?: number;
  validation_pixel_error: number;
  loocv_mean_mm?: number;
  loocv_p95_mm?: number;
  loocv_max_mm?: number;
  quality: 'EXCELLENT' | 'GOOD' | 'NEEDS_REVIEW' | 'FAILED' | 'PENDING';
  passed: boolean;
  failure_reason: string;
  warning?: string;
}

export interface HandObservationData {
  position_m: [number, number, number];
  confidence: number;
  point_count: number;
  spread_m: number;
  timestamp: number;
  stable: boolean;
  rejection_reason: string;
  touch_point?: [number, number, number] | null;
  centroid?: [number, number, number] | null;
  cluster_count: number;
  merged_points: [number, number, number][];
  projected_points?: [number, number][];
  norm_x: number;
  norm_y: number;
}

export interface CalibrationSessionState {
  session_id?: string | null;
  generation?: number;
  active: boolean;
  mode: string;
  current_index: number;
  total_points: number;
  completed: boolean;
  points: CalibrationPointData[];
  metrics: CalibrationMetricsData;
  has_matrix: boolean;
  homography: number[] | null;
  progress: number;
  live_candidate?: [number, number] | null;
  can_capture?: boolean;
  auto_capture_enabled?: boolean;
  min_separation_m?: number;
  rejection_reason?: string;
  hand_cluster_points?: [number, number][];
  sample_count?: number;
  target_samples?: number;
  dispersion_mm?: number;
  dispersion_threshold_mm?: number;
  dispersion_quality?: 'EXCELLENT' | 'GOOD' | 'UNSTABLE';
  velocity_mps?: number;
  max_velocity_mps?: number;
  is_velocity_stable?: boolean;
  phase?: 'WAITING_FOR_HAND' | 'ACCUMULATING' | 'STABLE_LOCKED' | 'MOVING_TOO_FAST' | 'SPREAD_TOO_LARGE';
  recent_samples?: [number, number][];
  display: {
    monitor_id?: number;
    monitor_name?: string;
    width_mm: number;
    height_mm: number;
    res_width: number;
    res_height: number;
  };
}

export interface ProfileSummary {
  name: string;
  timestamp: string;
  quality: string;
  mean_pixel_error: number;
  res_width: number;
  res_height: number;
  width_mm: number;
  height_mm: number;
  file_size: number;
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
  auto_dx_mm?: number;
  auto_dy_mm?: number;
  residual_error_mm?: number;
  raw_offset_mm?: number;
  sample_quality: 'PENDING' | 'EXCELLENT' | 'GOOD' | 'UNSTABLE' | string;
  dispersion_mm: number;
  samples_count: number;
  captured_at?: number;
  updated_at?: number;
}

export interface ManualGridState {
  enabled: boolean;
  is_valid: boolean;
  invalidation_reason: string;
  is_bypassed: boolean;
  is_active_for_pipeline?: boolean;
  has_active_offsets?: boolean;
  live_test: boolean;
  has_unsaved_changes: boolean;
  active_point_id: number;
  total_points: number;
  cols: number;
  rows: number;
  step_fine_mm: number;
  step_coarse_mm: number;
  auto_record_on_stable?: boolean;
  auto_advance?: boolean;
  auto_select_nearest?: boolean;
  last_auto_recorded_id?: number | null;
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
  };
  points: ManualGridPointData[];
}

export interface PointerEventLog {
  time: number;
  target_id: number | null;
  state: string;
  screen_x: number;
  screen_y: number;
  event_type: string;
  reason: string;
}

export interface PointerState {
  pointer_enabled: boolean;
  click_enabled: boolean;
  safe_test_mode: boolean;
  emergency_stop: boolean;
  interaction_state: 'HOVERING' | 'CANDIDATE' | 'PRESSED' | 'DRAGGING' | 'RELEASED' | 'STALE' | 'BLOCKED';
  cursor_x: number;
  cursor_y: number;
  dwell_progress: number;
  is_button_down: boolean;
  active_track_id: number | null;
  stats: {
    moves: number;
    clicks: number;
    double_clicks: number;
    drags: number;
  };
  recent_logs: PointerEventLog[];
}

export interface MonitorInfo {
  id: number;
  name: string;
  left: number;
  top: number;
  right: number;
  bottom: number;
  width: number;
  height: number;
  is_primary: boolean;
  aspect_ratio: string;
}

export interface EventData {
  type: 'enter' | 'exit' | 'trigger' | 'touch_down' | 'touch_move' | 'touch_up' | 'leave';
  track_id: number;
  x?: number;
  y?: number;
  norm_x?: number;
  norm_y?: number;
  dwell_time?: number;
  time: number;
}

export interface DiagnosticsData {
  bytes_received: number;
  packets_received: number;
  packets_decoded: number;
  crc_failures: number;
  discarded_bytes: number;
  invalid_samples: number;
  dropped_packets: number;
  last_speed_hz: number;
  last_packet_time: number;
  osc_sent: number;
  udp_sent: number;
  mouse_moves: number;
  mouse_dry_run?: boolean;
  dry_run?: boolean;
  reconnects?: number;
  osc_error: string;
  udp_error: string;
}

export interface ReplayState {
  loaded_file: string;
  total_frames: number;
  current_frame: number;
  progress_percent: number;
  is_playing: boolean;
  is_paused: boolean;
  loop: boolean;
  speed: number;
}

export interface RecordingState {
  is_recording: boolean;
  filename: string;
  frames: number;
}

export interface LatencyMetricStats {
  p50: number;
  p95: number;
  p99: number;
  mean: number;
  min: number;
  max: number;
  std: number;
}

export interface TelemetrySummaryData {
  total_frames_recorded: number;
  buffer_frames_analyzed: number;
  status?: string;
  pipeline_latency_ms?: LatencyMetricStats;
  tracker_latency_ms?: LatencyMetricStats;
  host_total_ms?: LatencyMetricStats;
  arrival_to_dispatch_ms?: LatencyMetricStats;
  frame_interval_ms?: LatencyMetricStats;
  sensor_speed_hz?: LatencyMetricStats;
  avg_points?: number;
  avg_clusters?: number;
  avg_active_tracks?: number;
}

export interface TouchItemData {
  id: number;
  norm_x: number;
  norm_y: number;
  pred_norm_x?: number;
  pred_norm_y?: number;
  mm_x: number;
  mm_y: number;
  state: string;
  confidence: number;
}

export interface LidarState {
  type: string;
  server_instance_id?: string;
  seq?: number;
  time: number;
  fps: number;
  latency_ms: number;
  speed_hz: number;
  source: 'serial' | 'mock' | 'replay';
  connected: boolean;
  is_serial_connected?: boolean;
  is_streaming?: boolean;
  port: string;
  configured_port?: string;
  baudrate?: number;
  reconnect_count: number;
  display?: DisplayConfig;
  sensor?: SensorPlacementConfig;
  zone: ZoneData;
  calibration_session?: CalibrationSessionState;
  manual_grid?: ManualGridState;
  hand_observation?: HandObservationData | null;
  pointer?: PointerState;
  points: [number, number, number, number][]; // [x, y, intensity, inside_zone]
  point_count: number;
  tracks: TrackData[];
  touches?: TouchItemData[];
  filter_stats?: FilterStats;
  telemetry?: TelemetrySummaryData;
  events: EventData[];
  diagnostics: DiagnosticsData;
  recording: RecordingState;
  replay: ReplayState;
  background?: {
    is_calibrated: boolean;
    is_capturing: boolean;
    progress: number;
  };
}

export interface PortInfo {
  port: string;
  description: string;
  hwid: string;
}

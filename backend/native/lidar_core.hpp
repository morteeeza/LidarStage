#pragma once

#include <cstdint>

#ifdef _WIN32
#define LIDAR_API extern "C" __declspec(dllexport)
#else
#define LIDAR_API extern "C"
#endif

// ============================================================================
// Binary UDP Output Protocol: "LSTP" v1 (LidarStage High-Speed Touch Protocol)
// Little-endian, packed, zero-GC for TouchDesigner, Unity, Unreal Engine
// ============================================================================
#pragma pack(push, 1)

struct LstpHeader {
    char     magic[4];         // "LSTP"
    uint8_t  version;          // 1
    uint8_t  flags;            // bit0: sub_region_enabled
    uint16_t touch_count;      // Number of LstpTouch records following
    uint32_t seq;              // Monotonic packet sequence number
    uint64_t timestamp_us;     // Host steady clock (microseconds)
    uint16_t output_fps_x10;   // Actual output TX rate * 10 (e.g. 1200 = 120.0 Hz)
    uint16_t sensor_hz_x10;    // Measured LiDAR spin rate * 10 (e.g. 100 = 10.0 Hz)
    uint16_t canvas_w;         // Total canvas width in pixels
    uint16_t canvas_h;         // Total canvas height in pixels
    int16_t  offset_x;         // Sub-region X offset in pixels
    int16_t  offset_y;         // Sub-region Y offset in pixels
}; // 32 bytes

struct LstpTouch {
    uint32_t id;               // Persistent track ID
    uint16_t logical_id;       // 1-based reusable slot ID
    uint8_t  state;            // 0=NEW, 1=CONFIRMING, 2=ACTIVE, 3=PREDICTED, 4=LOST, 5=ENDED
    uint8_t  event_type;       // 0=NONE, 1=DOWN, 2=MOVE, 3=UP
    float    norm_x;           // Calibrated [0..1] X on touch surface
    float    norm_y;           // Calibrated [0..1] Y on touch surface
    float    canvas_norm_x;    // Calibrated [0..1] X across full canvas
    float    canvas_norm_y;    // Calibrated [0..1] Y across full canvas
    float    stage_x;          // Physical stage meters X
    float    stage_y;          // Physical stage meters Y
    float    mm_x;             // Physical wall millimeters X
    float    mm_y;             // Physical wall millimeters Y
    float    vx;               // Stage velocity X (m/s)
    float    vy;               // Stage velocity Y (m/s)
    float    speed;            // Stage speed (m/s)
    float    confidence;       // Track confidence [0..1]
    float    dwell_sec;        // Continuous dwell duration (s)
    float    radius_m;         // Cluster radius (m)
    int32_t  screen_x;         // Screen pixel X
    int32_t  screen_y;         // Screen pixel Y
    int32_t  canvas_x;         // Canvas pixel X
    int32_t  canvas_y;         // Canvas pixel Y
}; // 80 bytes

// ============================================================================
// C-ABI Configuration & Telemetry Snapshot Structs (Python <-> C++ DLL)
// ============================================================================

struct NativeRawPoint {
    float    angle_deg;
    uint16_t distance_mm;
    uint8_t  intensity;
    uint8_t  flags;            // bit0: valid
    uint64_t timestamp_ns;
};

struct NativeStagePoint {
    float    raw_x;
    float    raw_y;
    float    stage_x;
    float    stage_y;
    float    stage_z;
    float    norm_x;
    float    norm_y;
    float    pre_manual_norm_x;
    float    pre_manual_norm_y;
    float    mm_x;
    float    mm_y;
    int32_t  pixel_x;
    int32_t  pixel_y;
    float    angle_deg;
    float    cal_angle_deg;
    float    distance_m;
    uint8_t  intensity;
    uint8_t  inside_zone;
    uint8_t  is_background;
    uint8_t  reserved;
    uint64_t timestamp_ns;
};

struct NativeTrackSnapshot {
    uint32_t id;
    uint16_t logical_id;
    uint8_t  state;            // 0=NEW, 1=CONFIRMING, 2=ACTIVE, 3=PREDICTED, 4=LOST, 5=ENDED
    uint8_t  triggered;
    float    raw_x;
    float    raw_y;
    float    raw_norm_x;
    float    raw_norm_y;
    float    x;
    float    y;
    float    norm_x;
    float    norm_y;
    float    pred_x;
    float    pred_y;
    float    pred_norm_x;
    float    pred_norm_y;
    float    pre_manual_norm_x;
    float    pre_manual_norm_y;
    float    mm_x;
    float    mm_y;
    int32_t  screen_x;
    int32_t  screen_y;
    int32_t  canvas_x;
    int32_t  canvas_y;
    float    canvas_norm_x;
    float    canvas_norm_y;
    float    vx;
    float    vy;
    float    speed;
    float    confidence;
    float    radius_m;
    float    dwell_sec;
    uint32_t point_count;
    uint32_t age_frames;
    uint32_t missed_frames;
    float    uncertainty_mm;
};

struct NativeEventSnapshot {
    uint32_t track_id;
    uint16_t logical_id;
    uint8_t  event_type;       // 1=touch_down, 2=touch_move, 3=touch_up, 4=enter, 5=exit, 6=trigger
    uint8_t  reserved;
    float    x;
    float    y;
    float    norm_x;
    float    norm_y;
    float    mm_x;
    float    mm_y;
    float    confidence;
    float    dwell_sec;
    double   timestamp;
};

struct NativeEngineConfig {
    // Tier 1: Polar Filter
    float    min_distance_m;
    float    max_distance_m;
    int32_t  min_intensity;
    uint8_t  near_noise_filter;
    uint8_t  enable_angular_roi;
    uint8_t  enable_continuity_filter;
    uint8_t  drop_background;
    float    angle_min_deg;
    float    angle_max_deg;
    float    max_distance_jump_m;

    // Tier 2: Sensor Master
    float    range_scale_factor;
    float    angle_offset_deg;
    uint8_t  ccw_reversed;
    uint8_t  flip_x;
    uint8_t  flip_y;
    uint8_t  is_calibrating;

    // Tier 3: Mount Transform (3D Tait-Bryan)
    float    r00, r01;
    float    r10, r11;
    float    r20, r21;
    float    mount_x;
    float    mount_y;
    float    mount_z;

    // Interaction Zone
    uint8_t  zone_shape;       // 0 = RECTANGLE, 1 = CIRCLE
    uint8_t  has_homography;
    uint8_t  has_local_warp_lut;
    uint8_t  has_manual_grid_lut;
    float    rect_min_x, rect_max_x;
    float    rect_min_y, rect_max_y;
    float    circle_cx, circle_cy, circle_r;

    // Tier 4: Homography + Display
    double   h[9];
    float    disp_w_mm;
    float    disp_h_mm;
    int32_t  res_w;
    int32_t  res_h;
    int32_t  canvas_w;
    int32_t  canvas_h;
    int32_t  touch_offset_x;
    int32_t  touch_offset_y;
    uint8_t  sub_region_enabled;
    uint8_t  reserved_pad[3];
    float    cal_offset_x_mm;
    float    cal_offset_y_mm;

    // Clustering (Large LED Wall Ready)
    uint8_t  clustering_mode;  // 0 = ABD_POLAR_HYBRID (default), 1 = DBSCAN_GRID, 2 = BFS_GRID
    uint8_t  adaptive_clustering;
    uint8_t  far_single_point_enabled;
    uint8_t  touch_anchor_mode; // 0 = WRIST_CENTROID, 1 = FINGERTIP, 2 = LEADING_EDGE
    float    cluster_distance_m;
    float    dbscan_epsilon_m;
    int32_t  dbscan_min_samples;
    int32_t  min_cluster_points;
    float    max_cluster_radius_m;
    float    hand_merge_distance_m;
    float    max_hand_spread_m;
    float    abd_lambda_deg;   // Breakpoint incidence angle (default 12.0 deg)
    float    abd_sigma_r_m;    // Range noise std (default 0.012 m)
    float    abd_max_gap_m;    // Max adaptive gap cap (default 0.35 m)
    uint8_t  use_trimmed_mean;
    uint8_t  intensity_weighting;
    uint8_t  reserved_pad2[2];

    // Fast-Hand Kinematics & Filtering
    uint8_t  filter_mode;      // 0 = ADAPTIVE_KALMAN_ONE_EURO (default), 1 = KALMAN, 2 = DEMA, 3 = EMA, 4 = ONE_EURO
    uint8_t  kalman_adaptive_r;
    uint8_t  nis_adaptive_q;   // Boost Q dynamically on fast hand acceleration
    uint8_t  adaptive_deadzone;
    float    smoothing_factor;
    float    kalman_process_noise;      // base sigma_a (m/s^2)
    float    kalman_fast_process_noise; // boosted sigma_a during fast flicks (e.g. 22.0)
    float    kalman_meas_noise;         // base sigma_m (m)
    float    one_euro_min_cutoff;       // Hz (e.g. 1.6)
    float    one_euro_beta;             // Speed coeff (e.g. 0.045 in meters -> rad/m)
    float    one_euro_d_cutoff;         // Derivative cutoff Hz (e.g. 1.0)
    float    deadzone_base_m;
    float    deadzone_velocity_scale;

    // Prediction & Latency Compensation
    uint8_t  prediction_enabled;
    uint8_t  latency_comp_enabled;
    uint8_t  confidence_instant_confirm; // 1-frame touch_down for >=3 pt clusters
    uint8_t  reserved_pad3;
    float    prediction_horizon_ms;
    float    max_predict_disp_mm;
    float    prediction_vel_deadband;
    float    measured_latency_ms;
    float    max_extrapolation_ms;
    float    kinematic_decay_rate;      // 1/s velocity decay during inter-sweep propagation (e.g. 4.0)
    float    correction_blend_ms;       // Smooth error decay time constant (e.g. 16.0 ms)

    // Track Association & Lifecycle
    float    association_max_dist_m;
    float    jump_threshold_m;
    int32_t  confirmation_frames;
    int32_t  max_missed_frames;
    float    lost_timeout_sec;
    float    dwell_trigger_sec;

    // Streaming Sector Engine
    uint8_t  streaming_sector_mode;     // 1 = Sub-frame sector flush, 0 = Full 360 deg frame
    uint8_t  reserved_pad4[3];
    float    sector_flush_deg;          // Target flush arc width (e.g. 28.0 deg)

    // High-FPS Native UDP Output
    uint8_t  udp_enabled;
    uint8_t  udp_format;                // 0 = JSON, 1 = BINARY (LSTP)
    uint16_t udp_port;
    int32_t  udp_rate_hz;               // 60, 120, 240
    char     udp_host[64];
};

struct NativeFilterStats {
    uint32_t raw_count;
    uint32_t rejected_invalid;
    uint32_t rejected_distance;
    uint32_t rejected_intensity;
    uint32_t rejected_near_noise;
    uint32_t rejected_angular_roi;
    uint32_t rejected_continuity;
    uint32_t rejected_background;
    uint32_t rejected_outside_zone;
    uint32_t valid_count;
};

struct NativeEngineTelemetry {
    uint64_t bytes_received;
    uint64_t packets_received;
    uint64_t packets_decoded;
    uint64_t crc_failures;
    uint64_t discarded_bytes;
    uint64_t invalid_samples;
    uint64_t completed_scans;
    uint64_t sector_flushes;
    uint64_t udp_packets_sent;
    uint64_t udp_send_errors;
    uint32_t reconnect_count;
    uint8_t  is_serial_connected;
    uint8_t  is_streaming;
    uint8_t  reserved[2];
    float    sensor_hz;
    float    measured_udp_hz;
    float    processing_us_last;
    float    processing_us_p50;
    float    processing_us_p95;
    float    frame_interval_ms_mean;
    float    serial_to_udp_ms_last;
    uint32_t last_point_count;
    uint32_t last_cluster_count;
    uint32_t active_track_count;
    NativeFilterStats filter_stats;
    char     last_udp_error[128];
};

#pragma pack(pop)

// ============================================================================
// C-ABI Exports
// ============================================================================

LIDAR_API void* lidar_engine_create();
LIDAR_API void  lidar_engine_destroy(void* handle);

LIDAR_API void  lidar_engine_set_config(void* handle, const NativeEngineConfig* cfg);
LIDAR_API void  lidar_engine_set_background(void* handle, const float* medians_m, const float* stds_m, const uint32_t* hits, int32_t num_bins, float default_tol_m, uint8_t calibrated);
LIDAR_API void  lidar_engine_set_warp_lut(void* handle, int32_t lut_type, int32_t grid_w, int32_t grid_h, float u_min, float u_max, float v_min, float v_max, const float* du_grid, const float* dv_grid);

// Live Serial + High-Res UDP Threads
LIDAR_API int32_t lidar_engine_start_serial(void* handle, const char* port_name, int32_t baudrate, uint8_t send_start_cmd);
LIDAR_API void    lidar_engine_stop_serial(void* handle);
LIDAR_API void    lidar_engine_start_udp_loop(void* handle);
LIDAR_API void    lidar_engine_stop_udp_loop(void* handle);
LIDAR_API int32_t lidar_engine_send_test_udp(void* handle);

// Synchronous / Replay / Unit-Test Entry Points
LIDAR_API int32_t lidar_engine_feed_serial_bytes(void* handle, const uint8_t* data, int32_t len, uint64_t arrival_ns);
LIDAR_API int32_t lidar_engine_process_raw_frame(
    void* handle,
    const NativeRawPoint* raw_pts,
    int32_t count,
    float speed_hz,
    uint8_t is_calibrating,
    uint8_t drop_background,
    NativeStagePoint* out_stage_pts,
    int32_t max_stage_pts,
    NativeTrackSnapshot* out_tracks,
    int32_t max_tracks,
    int32_t* out_track_count,
    NativeEventSnapshot* out_events,
    int32_t max_events,
    int32_t* out_event_count
);
LIDAR_API void lidar_engine_reset_tracker(void* handle);

// Snapshot Polling for Python UI / Diagnostics (Non-blocking)
LIDAR_API void lidar_engine_get_snapshot(
    void* handle,
    NativeTrackSnapshot* out_tracks,
    int32_t max_tracks,
    int32_t* out_track_count,
    NativeStagePoint* out_points,
    int32_t max_points,
    int32_t* out_point_count,
    NativeEngineTelemetry* out_telemetry
);

LIDAR_API int32_t lidar_engine_build_udp_packet(
    void* handle,
    uint8_t format, // 0 = JSON, 1 = BINARY
    uint8_t* out_buf,
    int32_t max_buf_len
);

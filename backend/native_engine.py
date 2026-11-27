"""
LidarStage - Native C++20 HyperCore ctypes Bridge (lidar_core.dll)
Provides zero-copy high-frequency LiDAR framing, sector streaming, warp LUT evaluation,
ABD polar clustering, NIS-gated Adaptive Kalman + 1-Euro kinematics, and 120/240 Hz UDP TX.
"""

from dataclasses import dataclass
import ctypes
import logging
import math
import os
import struct
from typing import Any, Dict, List, Optional, Tuple
import numpy as np

logger = logging.getLogger("lidarstage.native")

DLL_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "native",
    "lidar_core.dll",
)

STATE_NAMES = ("NEW", "CONFIRMING", "ACTIVE", "PREDICTED", "LOST", "ENDED")
EVENT_NAMES = ("", "touch_down", "touch_move", "touch_up", "enter", "exit", "trigger")


# ============================================================================
# C-ABI Struct Definitions (Strictly packed = 1 to match lidar_core.hpp)
# ============================================================================

class LstpHeader(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("magic", ctypes.c_char * 4),
        ("version", ctypes.c_uint8),
        ("flags", ctypes.c_uint8),
        ("touch_count", ctypes.c_uint16),
        ("seq", ctypes.c_uint32),
        ("timestamp_us", ctypes.c_uint64),
        ("output_fps_x10", ctypes.c_uint16),
        ("sensor_hz_x10", ctypes.c_uint16),
        ("canvas_w", ctypes.c_uint16),
        ("canvas_h", ctypes.c_uint16),
        ("offset_x", ctypes.c_int16),
        ("offset_y", ctypes.c_int16),
    ]


class LstpTouch(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("id", ctypes.c_uint32),
        ("logical_id", ctypes.c_uint16),
        ("state", ctypes.c_uint8),
        ("event_type", ctypes.c_uint8),
        ("norm_x", ctypes.c_float),
        ("norm_y", ctypes.c_float),
        ("canvas_norm_x", ctypes.c_float),
        ("canvas_norm_y", ctypes.c_float),
        ("stage_x", ctypes.c_float),
        ("stage_y", ctypes.c_float),
        ("mm_x", ctypes.c_float),
        ("mm_y", ctypes.c_float),
        ("vx", ctypes.c_float),
        ("vy", ctypes.c_float),
        ("speed", ctypes.c_float),
        ("confidence", ctypes.c_float),
        ("dwell_sec", ctypes.c_float),
        ("radius_m", ctypes.c_float),
        ("screen_x", ctypes.c_int32),
        ("screen_y", ctypes.c_int32),
        ("canvas_x", ctypes.c_int32),
        ("canvas_y", ctypes.c_int32),
    ]


class NativeRawPoint(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("angle_deg", ctypes.c_float),
        ("distance_mm", ctypes.c_uint16),
        ("intensity", ctypes.c_uint8),
        ("flags", ctypes.c_uint8),
        ("timestamp_ns", ctypes.c_uint64),
    ]


class NativeStagePoint(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("raw_x", ctypes.c_float),
        ("raw_y", ctypes.c_float),
        ("stage_x", ctypes.c_float),
        ("stage_y", ctypes.c_float),
        ("stage_z", ctypes.c_float),
        ("norm_x", ctypes.c_float),
        ("norm_y", ctypes.c_float),
        ("pre_manual_norm_x", ctypes.c_float),
        ("pre_manual_norm_y", ctypes.c_float),
        ("mm_x", ctypes.c_float),
        ("mm_y", ctypes.c_float),
        ("pixel_x", ctypes.c_int32),
        ("pixel_y", ctypes.c_int32),
        ("angle_deg", ctypes.c_float),
        ("cal_angle_deg", ctypes.c_float),
        ("distance_m", ctypes.c_float),
        ("intensity", ctypes.c_uint8),
        ("inside_zone", ctypes.c_uint8),
        ("is_background", ctypes.c_uint8),
        ("reserved", ctypes.c_uint8),
        ("timestamp_ns", ctypes.c_uint64),
    ]


class NativeTrackSnapshot(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("id", ctypes.c_uint32),
        ("logical_id", ctypes.c_uint16),
        ("state", ctypes.c_uint8),
        ("triggered", ctypes.c_uint8),
        ("raw_x", ctypes.c_float),
        ("raw_y", ctypes.c_float),
        ("raw_norm_x", ctypes.c_float),
        ("raw_norm_y", ctypes.c_float),
        ("x", ctypes.c_float),
        ("y", ctypes.c_float),
        ("norm_x", ctypes.c_float),
        ("norm_y", ctypes.c_float),
        ("pred_x", ctypes.c_float),
        ("pred_y", ctypes.c_float),
        ("pred_norm_x", ctypes.c_float),
        ("pred_norm_y", ctypes.c_float),
        ("pre_manual_norm_x", ctypes.c_float),
        ("pre_manual_norm_y", ctypes.c_float),
        ("mm_x", ctypes.c_float),
        ("mm_y", ctypes.c_float),
        ("screen_x", ctypes.c_int32),
        ("screen_y", ctypes.c_int32),
        ("canvas_x", ctypes.c_int32),
        ("canvas_y", ctypes.c_int32),
        ("canvas_norm_x", ctypes.c_float),
        ("canvas_norm_y", ctypes.c_float),
        ("vx", ctypes.c_float),
        ("vy", ctypes.c_float),
        ("speed", ctypes.c_float),
        ("confidence", ctypes.c_float),
        ("radius_m", ctypes.c_float),
        ("dwell_sec", ctypes.c_float),
        ("point_count", ctypes.c_uint32),
        ("age_frames", ctypes.c_uint32),
        ("missed_frames", ctypes.c_uint32),
        ("uncertainty_mm", ctypes.c_float),
    ]


class NativeEventSnapshot(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("track_id", ctypes.c_uint32),
        ("logical_id", ctypes.c_uint16),
        ("event_type", ctypes.c_uint8),
        ("reserved", ctypes.c_uint8),
        ("x", ctypes.c_float),
        ("y", ctypes.c_float),
        ("norm_x", ctypes.c_float),
        ("norm_y", ctypes.c_float),
        ("mm_x", ctypes.c_float),
        ("mm_y", ctypes.c_float),
        ("confidence", ctypes.c_float),
        ("dwell_sec", ctypes.c_float),
        ("timestamp", ctypes.c_double),
    ]


class NativeEngineConfig(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        # Tier 1: Polar Filter
        ("min_distance_m", ctypes.c_float),
        ("max_distance_m", ctypes.c_float),
        ("min_intensity", ctypes.c_int32),
        ("near_noise_filter", ctypes.c_uint8),
        ("enable_angular_roi", ctypes.c_uint8),
        ("enable_continuity_filter", ctypes.c_uint8),
        ("drop_background", ctypes.c_uint8),
        ("angle_min_deg", ctypes.c_float),
        ("angle_max_deg", ctypes.c_float),
        ("max_distance_jump_m", ctypes.c_float),
        # Tier 2: Sensor Master
        ("range_scale_factor", ctypes.c_float),
        ("angle_offset_deg", ctypes.c_float),
        ("ccw_reversed", ctypes.c_uint8),
        ("flip_x", ctypes.c_uint8),
        ("flip_y", ctypes.c_uint8),
        ("is_calibrating", ctypes.c_uint8),
        # Tier 3: Mount Transform
        ("r00", ctypes.c_float),
        ("r01", ctypes.c_float),
        ("r10", ctypes.c_float),
        ("r11", ctypes.c_float),
        ("r20", ctypes.c_float),
        ("r21", ctypes.c_float),
        ("mount_x", ctypes.c_float),
        ("mount_y", ctypes.c_float),
        ("mount_z", ctypes.c_float),
        # Interaction Zone
        ("zone_shape", ctypes.c_uint8),
        ("has_homography", ctypes.c_uint8),
        ("has_local_warp_lut", ctypes.c_uint8),
        ("has_manual_grid_lut", ctypes.c_uint8),
        ("rect_min_x", ctypes.c_float),
        ("rect_max_x", ctypes.c_float),
        ("rect_min_y", ctypes.c_float),
        ("rect_max_y", ctypes.c_float),
        ("circle_cx", ctypes.c_float),
        ("circle_cy", ctypes.c_float),
        ("circle_r", ctypes.c_float),
        # Tier 4: Homography + Display
        ("h", ctypes.c_double * 9),
        ("disp_w_mm", ctypes.c_float),
        ("disp_h_mm", ctypes.c_float),
        ("res_w", ctypes.c_int32),
        ("res_h", ctypes.c_int32),
        ("canvas_w", ctypes.c_int32),
        ("canvas_h", ctypes.c_int32),
        ("touch_offset_x", ctypes.c_int32),
        ("touch_offset_y", ctypes.c_int32),
        ("sub_region_enabled", ctypes.c_uint8),
        ("reserved_pad", ctypes.c_uint8 * 3),
        ("cal_offset_x_mm", ctypes.c_float),
        ("cal_offset_y_mm", ctypes.c_float),
        # Clustering
        ("clustering_mode", ctypes.c_uint8),
        ("adaptive_clustering", ctypes.c_uint8),
        ("far_single_point_enabled", ctypes.c_uint8),
        ("touch_anchor_mode", ctypes.c_uint8),
        ("cluster_distance_m", ctypes.c_float),
        ("dbscan_epsilon_m", ctypes.c_float),
        ("dbscan_min_samples", ctypes.c_int32),
        ("min_cluster_points", ctypes.c_int32),
        ("max_cluster_radius_m", ctypes.c_float),
        ("hand_merge_distance_m", ctypes.c_float),
        ("max_hand_spread_m", ctypes.c_float),
        ("abd_lambda_deg", ctypes.c_float),
        ("abd_sigma_r_m", ctypes.c_float),
        ("abd_max_gap_m", ctypes.c_float),
        ("use_trimmed_mean", ctypes.c_uint8),
        ("intensity_weighting", ctypes.c_uint8),
        ("reserved_pad2", ctypes.c_uint8 * 2),
        # Kinematics & Filtering
        ("filter_mode", ctypes.c_uint8),
        ("kalman_adaptive_r", ctypes.c_uint8),
        ("nis_adaptive_q", ctypes.c_uint8),
        ("adaptive_deadzone", ctypes.c_uint8),
        ("smoothing_factor", ctypes.c_float),
        ("kalman_process_noise", ctypes.c_float),
        ("kalman_fast_process_noise", ctypes.c_float),
        ("kalman_meas_noise", ctypes.c_float),
        ("one_euro_min_cutoff", ctypes.c_float),
        ("one_euro_beta", ctypes.c_float),
        ("one_euro_d_cutoff", ctypes.c_float),
        ("deadzone_base_m", ctypes.c_float),
        ("deadzone_velocity_scale", ctypes.c_float),
        # Prediction & Latency Compensation
        ("prediction_enabled", ctypes.c_uint8),
        ("latency_comp_enabled", ctypes.c_uint8),
        ("confidence_instant_confirm", ctypes.c_uint8),
        ("reserved_pad3", ctypes.c_uint8),
        ("prediction_horizon_ms", ctypes.c_float),
        ("max_predict_disp_mm", ctypes.c_float),
        ("prediction_vel_deadband", ctypes.c_float),
        ("measured_latency_ms", ctypes.c_float),
        ("max_extrapolation_ms", ctypes.c_float),
        ("kinematic_decay_rate", ctypes.c_float),
        ("correction_blend_ms", ctypes.c_float),
        # Track Association & Lifecycle
        ("association_max_dist_m", ctypes.c_float),
        ("jump_threshold_m", ctypes.c_float),
        ("confirmation_frames", ctypes.c_int32),
        ("max_missed_frames", ctypes.c_int32),
        ("lost_timeout_sec", ctypes.c_float),
        ("dwell_trigger_sec", ctypes.c_float),
        # Streaming Sector Engine
        ("streaming_sector_mode", ctypes.c_uint8),
        ("reserved_pad4", ctypes.c_uint8 * 3),
        ("sector_flush_deg", ctypes.c_float),
        # High-FPS Native UDP Output
        ("udp_enabled", ctypes.c_uint8),
        ("udp_format", ctypes.c_uint8),
        ("udp_port", ctypes.c_uint16),
        ("udp_rate_hz", ctypes.c_int32),
        ("udp_host", ctypes.c_char * 64),
    ]


class NativeFilterStats(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("raw_count", ctypes.c_uint32),
        ("rejected_invalid", ctypes.c_uint32),
        ("rejected_distance", ctypes.c_uint32),
        ("rejected_intensity", ctypes.c_uint32),
        ("rejected_near_noise", ctypes.c_uint32),
        ("rejected_angular_roi", ctypes.c_uint32),
        ("rejected_continuity", ctypes.c_uint32),
        ("rejected_background", ctypes.c_uint32),
        ("rejected_outside_zone", ctypes.c_uint32),
        ("valid_count", ctypes.c_uint32),
    ]


class NativeEngineTelemetry(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("bytes_received", ctypes.c_uint64),
        ("packets_received", ctypes.c_uint64),
        ("packets_decoded", ctypes.c_uint64),
        ("crc_failures", ctypes.c_uint64),
        ("discarded_bytes", ctypes.c_uint64),
        ("invalid_samples", ctypes.c_uint64),
        ("completed_scans", ctypes.c_uint64),
        ("sector_flushes", ctypes.c_uint64),
        ("udp_packets_sent", ctypes.c_uint64),
        ("udp_send_errors", ctypes.c_uint64),
        ("reconnect_count", ctypes.c_uint32),
        ("is_serial_connected", ctypes.c_uint8),
        ("is_streaming", ctypes.c_uint8),
        ("reserved", ctypes.c_uint8 * 2),
        ("sensor_hz", ctypes.c_float),
        ("measured_udp_hz", ctypes.c_float),
        ("processing_us_last", ctypes.c_float),
        ("processing_us_p50", ctypes.c_float),
        ("processing_us_p95", ctypes.c_float),
        ("frame_interval_ms_mean", ctypes.c_float),
        ("serial_to_udp_ms_last", ctypes.c_float),
        ("last_point_count", ctypes.c_uint32),
        ("last_cluster_count", ctypes.c_uint32),
        ("active_track_count", ctypes.c_uint32),
        ("filter_stats", NativeFilterStats),
        ("last_udp_error", ctypes.c_char * 128),
    ]


# ============================================================================
# Library Loader & Bindings
# ============================================================================

_LIB: Optional[ctypes.CDLL] = None
NATIVE_AVAILABLE = False


def _load_native_lib() -> Optional[ctypes.CDLL]:
    global _LIB, NATIVE_AVAILABLE
    if _LIB is not None:
        return _LIB
    if not os.path.exists(DLL_PATH):
        logger.warning("[Native] lidar_core.dll not found at %s — using Python fallback.", DLL_PATH)
        return None
    try:
        lib = ctypes.CDLL(DLL_PATH)

        lib.lidar_engine_create.argtypes = []
        lib.lidar_engine_create.restype = ctypes.c_void_p

        lib.lidar_engine_destroy.argtypes = [ctypes.c_void_p]
        lib.lidar_engine_destroy.restype = None

        lib.lidar_engine_set_config.argtypes = [ctypes.c_void_p, ctypes.POINTER(NativeEngineConfig)]
        lib.lidar_engine_set_config.restype = None

        lib.lidar_engine_set_background.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_float),
            ctypes.POINTER(ctypes.c_float),
            ctypes.POINTER(ctypes.c_uint32),
            ctypes.c_int32,
            ctypes.c_float,
            ctypes.c_uint8,
        ]
        lib.lidar_engine_set_background.restype = None

        lib.lidar_engine_set_warp_lut.argtypes = [
            ctypes.c_void_p,
            ctypes.c_int32,
            ctypes.c_int32,
            ctypes.c_int32,
            ctypes.c_float,
            ctypes.c_float,
            ctypes.c_float,
            ctypes.c_float,
            ctypes.POINTER(ctypes.c_float),
            ctypes.POINTER(ctypes.c_float),
        ]
        lib.lidar_engine_set_warp_lut.restype = None

        lib.lidar_engine_start_serial.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int32, ctypes.c_uint8]
        lib.lidar_engine_start_serial.restype = ctypes.c_int32

        lib.lidar_engine_stop_serial.argtypes = [ctypes.c_void_p]
        lib.lidar_engine_stop_serial.restype = None

        lib.lidar_engine_start_udp_loop.argtypes = [ctypes.c_void_p]
        lib.lidar_engine_start_udp_loop.restype = None

        lib.lidar_engine_stop_udp_loop.argtypes = [ctypes.c_void_p]
        lib.lidar_engine_stop_udp_loop.restype = None

        lib.lidar_engine_send_test_udp.argtypes = [ctypes.c_void_p]
        lib.lidar_engine_send_test_udp.restype = ctypes.c_int32

        lib.lidar_engine_feed_serial_bytes.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_uint8),
            ctypes.c_int32,
            ctypes.c_uint64,
        ]
        lib.lidar_engine_feed_serial_bytes.restype = ctypes.c_int32

        lib.lidar_engine_process_raw_frame.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(NativeRawPoint),
            ctypes.c_int32,
            ctypes.c_float,
            ctypes.c_uint8,
            ctypes.c_uint8,
            ctypes.POINTER(NativeStagePoint),
            ctypes.c_int32,
            ctypes.POINTER(NativeTrackSnapshot),
            ctypes.c_int32,
            ctypes.POINTER(ctypes.c_int32),
            ctypes.POINTER(NativeEventSnapshot),
            ctypes.c_int32,
            ctypes.POINTER(ctypes.c_int32),
        ]
        lib.lidar_engine_process_raw_frame.restype = ctypes.c_int32

        lib.lidar_engine_reset_tracker.argtypes = [ctypes.c_void_p]
        lib.lidar_engine_reset_tracker.restype = None

        lib.lidar_engine_get_snapshot.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(NativeTrackSnapshot),
            ctypes.c_int32,
            ctypes.POINTER(ctypes.c_int32),
            ctypes.POINTER(NativeStagePoint),
            ctypes.c_int32,
            ctypes.POINTER(ctypes.c_int32),
            ctypes.POINTER(NativeEngineTelemetry),
        ]
        lib.lidar_engine_get_snapshot.restype = None

        lib.lidar_engine_build_udp_packet.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint8,
            ctypes.POINTER(ctypes.c_uint8),
            ctypes.c_int32,
        ]
        lib.lidar_engine_build_udp_packet.restype = ctypes.c_int32

        _LIB = lib
        NATIVE_AVAILABLE = True
        logger.info("[Native] Loaded C++20 HyperCore engine (%s)", DLL_PATH)
        return lib
    except Exception as exc:
        logger.warning("[Native] Failed to load lidar_core.dll: %s", exc)
        _LIB = None
        NATIVE_AVAILABLE = False
        return None


_load_native_lib()


def decode_lstp_packet(raw: bytes) -> Dict[str, Any]:
    """Decodes a packed binary 'LSTP' v1 UDP datagram into Python dicts."""
    hdr_size = ctypes.sizeof(LstpHeader)
    rec_size = ctypes.sizeof(LstpTouch)
    if len(raw) < hdr_size or raw[:4] != b"LSTP":
        raise ValueError("Not a valid LSTP binary packet")

    hdr = LstpHeader.from_buffer_copy(raw[:hdr_size])
    touches = []
    offset = hdr_size
    for _ in range(hdr.touch_count):
        if offset + rec_size > len(raw):
            break
        rec = LstpTouch.from_buffer_copy(raw[offset : offset + rec_size])
        offset += rec_size
        touches.append({
            "id": rec.id,
            "logical_id": rec.logical_id,
            "state": STATE_NAMES[rec.state] if rec.state < len(STATE_NAMES) else "ENDED",
            "event_type": EVENT_NAMES[rec.event_type] if rec.event_type < len(EVENT_NAMES) else "move",
            "norm_x": rec.norm_x,
            "norm_y": rec.norm_y,
            "canvas_norm_x": rec.canvas_norm_x,
            "canvas_norm_y": rec.canvas_norm_y,
            "stage_x": rec.stage_x,
            "stage_y": rec.stage_y,
            "mm_x": rec.mm_x,
            "mm_y": rec.mm_y,
            "vx": rec.vx,
            "vy": rec.vy,
            "speed": rec.speed,
            "confidence": rec.confidence,
            "dwell_sec": rec.dwell_sec,
            "radius_m": rec.radius_m,
            "screen_x": rec.screen_x,
            "screen_y": rec.screen_y,
            "canvas_x": rec.canvas_x,
            "canvas_y": rec.canvas_y,
        })

    return {
        "protocol": "LSTP",
        "version": hdr.version,
        "sub_region_enabled": bool(hdr.flags & 1),
        "seq": hdr.seq,
        "timestamp_us": hdr.timestamp_us,
        "fps": hdr.output_fps_x10 / 10.0,
        "sensor_hz": hdr.sensor_hz_x10 / 10.0,
        "canvas": {
            "width": hdr.canvas_w,
            "height": hdr.canvas_h,
            "touch_offset_x": hdr.offset_x,
            "touch_offset_y": hdr.offset_y,
            "sub_region_enabled": bool(hdr.flags & 1),
        },
        "touches": touches,
    }


def _anchor_mode_to_int(mode: str) -> int:
    m = str(mode or "WRIST_CENTROID").upper()
    if "FINGERTIP" in m:
        return 1
    if "LEADING" in m or "NEAREST" in m:
        return 2
    return 0


def _filter_mode_to_int(mode: str, use_kalman_legacy: bool = False, filter_type_legacy: str = "DEMA") -> int:
    m = str(mode or "AUTO").upper()
    if m == "AUTO" or m == "ADAPTIVE_KALMAN_ONE_EURO":
        return 0
    if m == "KALMAN":
        return 1
    if m == "DEMA":
        return 2
    if m == "EMA" or m == "MEDIAN":
        return 3
    if m in ("ONE_EURO", "1EURO"):
        return 4
    if use_kalman_legacy:
        return 1
    return 0


def _clustering_mode_to_int(trk: Any) -> int:
    mode = str(getattr(trk, "clustering_mode", "") or "AUTO").upper()
    if mode in ("AUTO", "ABD", "ABD_POLAR_HYBRID"):
        return 0
    if mode == "DBSCAN_GRID":
        return 1
    if mode == "BFS_GRID":
        return 2
    return 0


class NativeLidarEngine:
    """Managed lifecycle wrapper around the native C++20 `LidarEngine` handle."""

    MAX_STAGE_PTS = 2048
    MAX_TRACKS = 128
    MAX_EVENTS = 256
    MAX_UDP_BYTES = 32768

    def __init__(self):
        lib = _load_native_lib()
        if lib is None:
            raise RuntimeError("Native lidar_core.dll is unavailable")
        self._lib = lib
        self._handle = lib.lidar_engine_create()
        if not self._handle:
            raise RuntimeError("lidar_engine_create() returned NULL")

        # Reusable C buffers (zero per-call allocation on snapshot/UDP paths)
        self._stage_buf = (NativeStagePoint * self.MAX_STAGE_PTS)()
        self._track_buf = (NativeTrackSnapshot * self.MAX_TRACKS)()
        self._event_buf = (NativeEventSnapshot * self.MAX_EVENTS)()
        self._raw_buf = (NativeRawPoint * self.MAX_STAGE_PTS)()
        self._udp_buf = (ctypes.c_uint8 * self.MAX_UDP_BYTES)()
        self._track_count_c = ctypes.c_int32(0)
        self._point_count_c = ctypes.c_int32(0)
        self._event_count_c = ctypes.c_int32(0)
        self._tel = NativeEngineTelemetry()

        self._last_local_warp_sig: Any = None
        self._last_manual_grid_sig: Any = None

    def close(self):
        h = getattr(self, "_handle", None)
        lib = getattr(self, "_lib", None)
        if h and lib:
            try:
                lib.lidar_engine_stop_serial(h)
                lib.lidar_engine_stop_udp_loop(h)
                lib.lidar_engine_destroy(h)
            finally:
                self._handle = None

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass

    def reset_tracker(self):
        if self._handle:
            self._lib.lidar_engine_reset_tracker(self._handle)

    def start_serial(self, port_name: str, baudrate: int = 230400, send_start_cmd: bool = True) -> bool:
        if not self._handle:
            return False
        res = self._lib.lidar_engine_start_serial(
            self._handle,
            port_name.encode("ascii", errors="ignore"),
            int(baudrate),
            1 if send_start_cmd else 0,
        )
        return res == 1

    def stop_serial(self):
        if self._handle:
            self._lib.lidar_engine_stop_serial(self._handle)

    def start_udp_loop(self):
        if self._handle:
            self._lib.lidar_engine_start_udp_loop(self._handle)

    def stop_udp_loop(self):
        if self._handle:
            self._lib.lidar_engine_stop_udp_loop(self._handle)

    def send_test_udp(self) -> bool:
        if not self._handle:
            return False
        return self._lib.lidar_engine_send_test_udp(self._handle) == 1

    def set_background_model(self, bg_model: Any):
        if not self._handle:
            return
        if bg_model is None or not getattr(bg_model, "is_calibrated", False) or not getattr(bg_model, "bins", None):
            dummy_f = (ctypes.c_float * 1)(0.0)
            dummy_u = (ctypes.c_uint32 * 1)(0)
            self._lib.lidar_engine_set_background(self._handle, dummy_f, dummy_f, dummy_u, 0, 0.05, 0)
            return

        bins = bg_model.bins
        n = len(bins)
        meds = np.array([float(b.median_dist) for b in bins], dtype=np.float32)
        stds = np.array([float(b.std_dist) for b in bins], dtype=np.float32)
        hits = np.array([int(b.hit_count) for b in bins], dtype=np.uint32)
        meds = np.ascontiguousarray(meds)
        stds = np.ascontiguousarray(stds)
        hits = np.ascontiguousarray(hits)

        self._lib.lidar_engine_set_background(
            self._handle,
            meds.ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
            stds.ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
            hits.ctypes.data_as(ctypes.POINTER(ctypes.c_uint32)),
            int(n),
            float(getattr(bg_model, "default_tolerance_m", 0.05)),
            1,
        )

    def upload_warp_luts(
        self,
        local_warp: Any,
        manual_grid: Any,
        disp_w_mm: float,
        disp_h_mm: float,
    ) -> Tuple[bool, bool]:
        """Pre-bakes and uploads LocalGridWarp (lut_type=0) & ManualGridCorrector (lut_type=1) LUTs."""
        has_local = False
        if local_warp is not None and getattr(local_warp, "points", None):
            has_local = True
            sig = (len(local_warp.points), tuple((p.get("u"), p.get("v"), p.get("du"), p.get("dv")) for p in local_warp.points))
            if sig != self._last_local_warp_sig and hasattr(local_warp, "bake_lut"):
                du, dv = local_warp.bake_lut(128, 128, -0.05, 1.05, -0.05, 1.05)
                self._lib.lidar_engine_set_warp_lut(
                    self._handle, 0, 128, 128, -0.05, 1.05, -0.05, 1.05,
                    du.ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
                    dv.ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
                )
                self._last_local_warp_sig = sig

        has_manual = False
        if manual_grid is not None and getattr(manual_grid, "is_active_for_pipeline", lambda: False)():
            has_manual = True
            pts_sig = tuple(
                (float(getattr(p, "dx_mm", 0.0)), float(getattr(p, "dy_mm", 0.0)), bool(getattr(p, "captured", False)))
                for p in getattr(manual_grid, "points", [])
            )
            sig = (pts_sig, round(float(disp_w_mm), 1), round(float(disp_h_mm), 1))
            if sig != self._last_manual_grid_sig and hasattr(manual_grid, "bake_lut"):
                du, dv = manual_grid.bake_lut(disp_w_mm, disp_h_mm, 128, 128, -0.05, 1.05, -0.05, 1.05)
                self._lib.lidar_engine_set_warp_lut(
                    self._handle, 1, 128, 128, -0.05, 1.05, -0.05, 1.05,
                    du.ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
                    dv.ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
                )
                self._last_manual_grid_sig = sig

        return has_local, has_manual

    def sync_config(
        self,
        app_cfg: Any,
        sensor_master: Any = None,
        local_warp: Any = None,
        manual_grid: Any = None,
        is_calibrating: bool = False,
        drop_background: bool = True,
        measured_latency_ms: float = 0.0,
        force_full_360: bool = False,
    ):
        """Translates full Python AppConfig + warps into C++ NativeEngineConfig atomically."""
        if not self._handle:
            return

        flt = app_cfg.filtering
        sen = app_cfg.sensor
        cal = app_cfg.calibration
        dsp = app_cfg.display
        trk = app_cfg.tracker
        out = app_cfg.outputs

        disp_w_mm = max(10.0, float(dsp.get_width_in_mm()))
        disp_h_mm = max(10.0, float(dsp.get_height_in_mm()))
        has_local, has_manual = self.upload_warp_luts(local_warp, manual_grid, disp_w_mm, disp_h_mm)

        c = NativeEngineConfig()
        # Tier 1
        c.min_distance_m = float(flt.min_distance_m)
        c.max_distance_m = float(flt.max_distance_m)
        c.min_intensity = int(flt.min_intensity)
        c.near_noise_filter = 1 if getattr(flt, "near_noise_filter", True) else 0
        c.enable_angular_roi = 1 if getattr(flt, "enable_angular_roi", False) else 0
        c.enable_continuity_filter = 1 if getattr(flt, "enable_distance_continuity_filter", False) else 0
        c.drop_background = 1 if drop_background else 0
        c.angle_min_deg = float(getattr(flt, "angle_min_deg", 0.0))
        c.angle_max_deg = float(getattr(flt, "angle_max_deg", 360.0))
        c.max_distance_jump_m = float(getattr(flt, "max_distance_jump_m", 0.5))

        # Tier 2
        if sensor_master is not None:
            c.range_scale_factor = float(getattr(sensor_master, "range_scale_factor", 1.0))
            c.angle_offset_deg = float(getattr(sensor_master, "angle_offset_deg", 0.0))
        else:
            c.range_scale_factor = 1.0
            c.angle_offset_deg = 0.0
        scan_dir = str(getattr(sen, "scan_direction", "CLOCKWISE")).upper()
        c.ccw_reversed = 1 if scan_dir == "COUNTER_CLOCKWISE" else 0
        c.flip_x = 1 if getattr(sen, "flip_x", False) else 0
        c.flip_y = 1 if getattr(sen, "flip_y", False) else 0
        c.is_calibrating = 1 if is_calibrating else 0

        # Tier 3: identical 3D Tait-Bryan rotation to StagePipeline._precompute_transforms()
        yaw_deg = sen.sensor_yaw_deg if sen.sensor_yaw_deg != 0.0 else (
            sen.rotation_deg if sen.rotation_deg != 0.0 else getattr(cal, "rotation_deg", 0.0)
        )
        pitch_deg = getattr(sen, "sensor_pitch_deg", 0.0)
        roll_deg = getattr(sen, "sensor_roll_deg", 0.0)
        ry, rp, rr = math.radians(yaw_deg), math.radians(pitch_deg), math.radians(roll_deg)
        cy, sy = math.cos(ry), math.sin(ry)
        cp, sp = math.cos(rp), math.sin(rp)
        cr, sr = math.cos(rr), math.sin(rr)

        c.r00 = float(cy * cp)
        c.r01 = float(cy * sp * sr - sy * cr)
        c.r10 = float(sy * cp)
        c.r11 = float(sy * sp * sr + cy * cr)
        c.r20 = float(-sp)
        c.r21 = float(cp * sr)
        c.mount_x = float(sen.sensor_x_m + getattr(cal, "translation_x", 0.0))
        c.mount_y = float(sen.sensor_y_m + getattr(cal, "translation_y", 0.0))
        c.mount_z = float(getattr(sen, "sensor_z_m", getattr(sen, "distance_from_plane_m", 0.05)))

        # Zone + Homography
        c.zone_shape = 1 if str(cal.zone_shape).upper() == "CIRCLE" else 0
        c.rect_min_x = float(cal.rect_min_x)
        c.rect_max_x = float(cal.rect_max_x)
        c.rect_min_y = float(cal.rect_min_y)
        c.rect_max_y = float(cal.rect_max_y)
        c.circle_cx = float(cal.circle_center_x)
        c.circle_cy = float(cal.circle_center_y)
        c.circle_r = float(cal.circle_radius)

        hom = getattr(cal, "homography_matrix", None)
        has_h = bool(hom and len(hom) == 9 and any(abs(v) > 1e-6 for v in hom))
        c.has_homography = 1 if has_h else 0
        if has_h:
            for i in range(9):
                c.h[i] = float(hom[i])
        else:
            c.h[0] = c.h[4] = c.h[8] = 1.0

        c.has_local_warp_lut = 1 if has_local else 0
        c.has_manual_grid_lut = 1 if has_manual else 0

        # Display
        c.disp_w_mm = disp_w_mm
        c.disp_h_mm = disp_h_mm
        eff_tw, eff_th = dsp.get_effective_touch_res()
        eff_cw, eff_ch = dsp.get_effective_canvas_res()
        c.res_w = max(1, int(eff_tw))
        c.res_h = max(1, int(eff_th))
        c.canvas_w = max(1, int(eff_cw))
        c.canvas_h = max(1, int(eff_ch))
        c.touch_offset_x = int(getattr(dsp, "touch_offset_x", 0))
        c.touch_offset_y = int(getattr(dsp, "touch_offset_y", 0))
        c.sub_region_enabled = 1 if getattr(dsp, "sub_region_enabled", False) else 0
        c.cal_offset_x_mm = float(getattr(cal, "calibration_offset_x_mm", 0.0))
        c.cal_offset_y_mm = float(getattr(cal, "calibration_offset_y_mm", 0.0))

        # Clustering
        c.clustering_mode = _clustering_mode_to_int(trk)
        c.adaptive_clustering = 1 if getattr(trk, "adaptive_clustering_enabled", True) else 0
        c.far_single_point_enabled = 1 if getattr(trk, "far_single_point_enabled", False) else 0
        c.touch_anchor_mode = _anchor_mode_to_int(getattr(trk, "touch_anchor_mode", "WRIST_CENTROID"))
        c.cluster_distance_m = float(trk.cluster_distance_m)
        c.dbscan_epsilon_m = float(trk.dbscan_epsilon_m)
        c.dbscan_min_samples = int(trk.dbscan_min_samples)
        c.min_cluster_points = int(trk.min_cluster_points)
        c.max_cluster_radius_m = float(trk.max_cluster_radius_m)
        c.hand_merge_distance_m = float(trk.hand_cluster_merge_distance_m)
        c.max_hand_spread_m = float(trk.max_hand_spread_m)
        c.abd_lambda_deg = float(getattr(trk, "abd_lambda_deg", 12.0))
        c.abd_sigma_r_m = float(getattr(trk, "abd_sigma_r_m", 0.015))
        c.abd_max_gap_m = float(getattr(trk, "abd_max_gap_m", 0.35))
        c.use_trimmed_mean = 1 if trk.use_trimmed_mean else 0
        c.intensity_weighting = 1 if trk.intensity_weighting else 0

        # Filtering & Kinematics
        f_mode_str = getattr(trk, "filter_mode", "AUTO")
        c.filter_mode = _filter_mode_to_int(
            f_mode_str,
            bool(getattr(trk, "use_kalman_filter", False)),
            getattr(trk, "filter_type", "DEMA"),
        )
        c.kalman_adaptive_r = 1 if getattr(trk, "kalman_adaptive_r", True) else 0
        c.nis_adaptive_q = 1 if getattr(trk, "nis_adaptive_q", True) else 0
        c.adaptive_deadzone = 1 if getattr(trk, "adaptive_deadzone_enabled", True) else 0
        c.smoothing_factor = float(trk.smoothing_factor)
        c.kalman_process_noise = float(trk.kalman_process_noise)
        c.kalman_fast_process_noise = float(getattr(trk, "kalman_fast_process_noise", 22.0))
        c.kalman_meas_noise = float(trk.kalman_measurement_noise)
        c.one_euro_min_cutoff = float(getattr(trk, "one_euro_min_cutoff", 1.6))
        c.one_euro_beta = float(getattr(trk, "one_euro_beta", 0.06))
        c.one_euro_d_cutoff = float(getattr(trk, "one_euro_d_cutoff", 1.0))
        c.deadzone_base_m = float(trk.deadzone_base_m)
        c.deadzone_velocity_scale = float(trk.deadzone_velocity_scale)

        # Prediction & Compensation
        c.prediction_enabled = 1 if getattr(trk, "prediction_enabled", False) else 0
        c.latency_comp_enabled = 1 if getattr(trk, "enable_latency_compensation", False) else 0
        c.confidence_instant_confirm = 1 if getattr(trk, "confidence_instant_confirm", True) else 0
        c.prediction_horizon_ms = float(getattr(trk, "prediction_horizon_ms", 30.0))
        c.max_predict_disp_mm = float(getattr(trk, "max_predict_displacement_mm", 35.0))
        c.prediction_vel_deadband = float(getattr(trk, "prediction_velocity_deadband_mps", 0.06))
        c.measured_latency_ms = float(measured_latency_ms if measured_latency_ms > 0 else getattr(trk, "measured_latency_ms", 0.0))
        c.max_extrapolation_ms = float(getattr(trk, "max_extrapolation_ms", 90.0))
        c.kinematic_decay_rate = float(getattr(trk, "kinematic_decay_rate", 4.0))
        c.correction_blend_ms = float(getattr(trk, "correction_blend_ms", 16.0))

        # Track Association & Lifecycle
        c.association_max_dist_m = float(trk.association_max_distance_m)
        c.jump_threshold_m = float(trk.jump_threshold_m)
        c.confirmation_frames = int(trk.confirmation_frames)
        c.max_missed_frames = int(trk.max_missed_frames)
        c.lost_timeout_sec = float(trk.lost_timeout_sec)
        c.dwell_trigger_sec = float(trk.dwell_time_trigger_sec)

        # Streaming Sector Engine (full 360 automatically when background capture/calibration/recording needs full scan)
        c.streaming_sector_mode = 0 if force_full_360 else (1 if getattr(trk, "streaming_sector_mode", True) else 0)
        c.sector_flush_deg = float(getattr(trk, "sector_flush_deg", 28.0))

        # High-FPS Native UDP Output
        c.udp_enabled = 1 if out.udp_enabled else 0
        c.udp_format = 1 if str(getattr(out, "udp_format", "JSON")).upper() in ("BINARY", "LSTP") else 0
        c.udp_port = int(out.udp_port)
        c.udp_rate_hz = max(30, min(240, int(getattr(out, "udp_rate_hz", 120))))
        host_b = str(out.udp_host or "127.0.0.1").encode("ascii", errors="ignore")[:63]
        c.udp_host = host_b

        self._lib.lidar_engine_set_config(self._handle, ctypes.byref(c))

    def feed_serial_bytes(self, data: bytes, arrival_ns: int = 0) -> int:
        if not self._handle or not data:
            return 0
        arr = (ctypes.c_uint8 * len(data)).from_buffer_copy(data)
        return int(self._lib.lidar_engine_feed_serial_bytes(self._handle, arr, len(data), int(arrival_ns)))

    def process_raw_frame(
        self,
        raw_points: List[Any],
        speed_hz: float = 10.0,
        is_calibrating: bool = False,
        drop_background: bool = True,
    ) -> Tuple[List[NativeStagePoint], List[NativeTrackSnapshot], List[NativeEventSnapshot]]:
        n = min(len(raw_points), self.MAX_STAGE_PTS)
        for i in range(n):
            pt = raw_points[i]
            rp = self._raw_buf[i]
            rp.angle_deg = float(pt.angle)
            rp.distance_mm = int(pt.distance)
            rp.intensity = int(pt.intensity)
            rp.flags = 1
            rp.timestamp_ns = int(getattr(pt, "timestamp_ns", 0))

        self._track_count_c.value = 0
        self._event_count_c.value = 0
        sp_cnt = self._lib.lidar_engine_process_raw_frame(
            self._handle,
            self._raw_buf,
            n,
            float(speed_hz),
            1 if is_calibrating else 0,
            1 if drop_background else 0,
            self._stage_buf,
            self.MAX_STAGE_PTS,
            self._track_buf,
            self.MAX_TRACKS,
            ctypes.byref(self._track_count_c),
            self._event_buf,
            self.MAX_EVENTS,
            ctypes.byref(self._event_count_c),
        )
        pts = [self._stage_buf[i] for i in range(max(0, sp_cnt))]
        trks = [self._track_buf[i] for i in range(max(0, self._track_count_c.value))]
        evs = [self._event_buf[i] for i in range(max(0, self._event_count_c.value))]
        return pts, trks, evs

    def get_snapshot(
        self, max_tracks: int = 64, max_points: int = 1024
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
        """Non-blocking snapshot poll for low-overhead React Workstation UI & Diagnostics."""
        self._track_count_c.value = 0
        self._point_count_c.value = 0
        self._lib.lidar_engine_get_snapshot(
            self._handle,
            self._track_buf,
            min(max_tracks, self.MAX_TRACKS),
            ctypes.byref(self._track_count_c),
            self._stage_buf,
            min(max_points, self.MAX_STAGE_PTS),
            ctypes.byref(self._point_count_c),
            ctypes.byref(self._tel),
        )
        tracks_out: List[Dict[str, Any]] = []
        for i in range(self._track_count_c.value):
            t = self._track_buf[i]
            st_name = STATE_NAMES[t.state] if t.state < len(STATE_NAMES) else "ENDED"
            tracks_out.append({
                "id": int(t.id),
                "logical_id": int(t.logical_id),
                "state": st_name,
                "triggered": bool(t.triggered),
                "raw_x": round(t.raw_x, 4),
                "raw_y": round(t.raw_y, 4),
                "raw_norm_x": round(t.raw_norm_x, 4),
                "raw_norm_y": round(t.raw_norm_y, 4),
                "x": round(t.x, 4),
                "y": round(t.y, 4),
                "norm_x": round(t.norm_x, 4),
                "norm_y": round(t.norm_y, 4),
                "pred_x": round(t.pred_x, 4),
                "pred_y": round(t.pred_y, 4),
                "pred_norm_x": round(t.pred_norm_x, 4),
                "pred_norm_y": round(t.pred_norm_y, 4),
                "pre_manual_norm_x": round(t.pre_manual_norm_x, 4),
                "pre_manual_norm_y": round(t.pre_manual_norm_y, 4),
                "mm_x": round(t.mm_x, 1),
                "mm_y": round(t.mm_y, 1),
                "screen_x": int(t.screen_x),
                "screen_y": int(t.screen_y),
                "canvas_x": int(t.canvas_x),
                "canvas_y": int(t.canvas_y),
                "canvas_norm_x": round(t.canvas_norm_x, 4),
                "canvas_norm_y": round(t.canvas_norm_y, 4),
                "vx": round(t.vx, 3),
                "vy": round(t.vy, 3),
                "speed": round(t.speed, 3),
                "confidence": round(t.confidence, 2),
                "radius_m": round(t.radius_m, 3),
                "dwell_sec": round(t.dwell_sec, 2),
                "point_count": int(t.point_count),
                "age_frames": int(t.age_frames),
                "missed_frames": int(t.missed_frames),
                "uncertainty_mm": round(t.uncertainty_mm, 1),
            })

        pts_out: List[Dict[str, Any]] = []
        for i in range(self._point_count_c.value):
            p = self._stage_buf[i]
            pts_out.append({
                "x": round(p.stage_x, 3),
                "y": round(p.stage_y, 3),
                "norm_x": round(p.norm_x, 4),
                "norm_y": round(p.norm_y, 4),
                "intensity": int(p.intensity),
                "inside": bool(p.inside_zone),
                "is_bg": bool(p.is_background),
            })

        tel = self._tel
        fs = tel.filter_stats
        tel_out = {
            "bytes_received": int(tel.bytes_received),
            "packets_received": int(tel.packets_received),
            "packets_decoded": int(tel.packets_decoded),
            "crc_failures": int(tel.crc_failures),
            "discarded_bytes": int(tel.discarded_bytes),
            "invalid_samples": int(tel.invalid_samples),
            "completed_scans": int(tel.completed_scans),
            "sector_flushes": int(tel.sector_flushes),
            "udp_packets_sent": int(tel.udp_packets_sent),
            "udp_send_errors": int(tel.udp_send_errors),
            "reconnect_count": int(tel.reconnect_count),
            "is_serial_connected": bool(tel.is_serial_connected),
            "is_streaming": bool(tel.is_streaming),
            "sensor_hz": round(float(tel.sensor_hz), 2),
            "measured_udp_hz": round(float(tel.measured_udp_hz), 1),
            "processing_ms_last": round(float(tel.processing_us_last) * 0.001, 3),
            "processing_ms_p50": round(float(tel.processing_us_p50) * 0.001, 3),
            "processing_ms_p95": round(float(tel.processing_us_p95) * 0.001, 3),
            "frame_interval_ms_mean": round(float(tel.frame_interval_ms_mean), 2),
            "serial_to_udp_ms_last": round(float(tel.serial_to_udp_ms_last), 3),
            "last_point_count": int(tel.last_point_count),
            "last_cluster_count": int(tel.last_cluster_count),
            "active_track_count": int(tel.active_track_count),
            "last_udp_error": tel.last_udp_error.decode("utf-8", errors="ignore"),
            "filter_stats": {
                "raw_count": int(fs.raw_count),
                "rejected_invalid": int(fs.rejected_invalid),
                "rejected_distance": int(fs.rejected_distance),
                "rejected_intensity": int(fs.rejected_intensity),
                "rejected_near_noise": int(fs.rejected_near_noise),
                "rejected_angular_roi": int(fs.rejected_angular_roi),
                "rejected_continuity": int(fs.rejected_continuity),
                "rejected_background": int(fs.rejected_background),
                "rejected_outside_zone": int(fs.rejected_outside_zone),
                "valid_count": int(fs.valid_count),
            },
        }
        return tracks_out, pts_out, tel_out

    def build_udp_packet(self, fmt: int = 0) -> bytes:
        if not self._handle:
            return b""
        n = self._lib.lidar_engine_build_udp_packet(
            self._handle,
            int(fmt),
            self._udp_buf,
            self.MAX_UDP_BYTES,
        )
        if n <= 0:
            return b""
        return bytes(self._udp_buf[:n])

"""
LidarStage - Central Application Server & WebSocket/HTTP Bridge
Connects the real-time processing pipeline to the interactive UI.
Features a zero-dependency RFC 6455 WebSocket server, static HTTP file server,
calibration session state machine, profile manager, and Windows pointer control.
"""

import asyncio
import base64
import hashlib
import json
import math
import mimetypes
import os
import struct
import threading
import time
import urllib.parse
from dataclasses import asdict
import uuid
from typing import Set, Dict, Any, List, Optional, Tuple
import numpy as np

from backend.config import load_config, save_config, apply_preset, AppConfig, PRESETS, CONFIG_FILE_PATH
from backend.protocol import LdLidarPacketFramer, FrameAssembler, RawPoint, FrameEnvelope
from backend.transport import LidarTransport, SerialPortInfo
from backend.pipeline import StagePipeline, StagePoint
from backend.tracker import StageTracker, HandTracker, HandObservation, FrameInterpolator
from backend.outputs import OutputDispatcher
from backend.recording import SessionRecorder, ReplayEngine
from backend.calibration import CalibrationSession, ProfileManager, LocalGridWarp
from backend.pointer import PointerEngine, PointerConfig
from backend.display import enumerate_monitors, launch_target_window_on_monitor, move_target_window_to_monitor
from backend.sensor_master import SensorMasterCalibration
from backend.background import BackgroundModel
from backend.manual_grid import ManualGridSession, compute_base_calibration_fingerprint, compute_max_tolerable_error_mm
from backend.telemetry import TelemetryObserver
from backend.metrics_collector import BaselineMetrics
from backend.latency_compensator import LatencyCompensator

WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class LidarStageCore:
    def __init__(self, config_path: str = CONFIG_FILE_PATH):
        self.config_path = config_path
        self.port = 8080
        self.server_instance_id = uuid.uuid4().hex[:8]
        self.state_seq = 0
        self.config = load_config(self.config_path)

        # Thread locks: protect shared mutable state accessed from both
        # the LiDAR transport thread and the asyncio WebSocket handler thread.
        self._calib_lock = threading.RLock()   # Protects calibration_session
        self._sensor_lock = threading.RLock()  # Protects sensor_master writes

        self.calibration_session = CalibrationSession()
        self.framer = LdLidarPacketFramer()
        self.assembler = FrameAssembler(
            on_frame=self.on_lidar_frame,
            get_session_meta=lambda: (
                self.calibration_session.session_id,
                self.calibration_session.generation
            )
        )
        self.sensor_master = SensorMasterCalibration.load()

        # Smart merge: if sensor_master has been previously calibrated (calibrated_at != ""),
        # trust its values over config defaults — preserves calibration across restarts.
        # Only sync from config on first-ever run (calibrated_at == "").
        if not self.sensor_master.calibrated_at:
            # First run: initialize sensor_master from config
            if hasattr(self.config.sensor, "scan_direction") and self.config.sensor.scan_direction:
                self.sensor_master.scan_direction = self.config.sensor.scan_direction
            effective_flip_x = bool(getattr(self.config.sensor, "flip_x", False) or getattr(self.config.calibration, "flip_x", False))
            effective_flip_y = bool(getattr(self.config.sensor, "flip_y", False) or getattr(self.config.calibration, "flip_y", False))
            self.sensor_master.flip_x = effective_flip_x
            self.sensor_master.flip_y = effective_flip_y
        else:
            # Calibrated sensor_master already loaded — keep its values, sync back to config
            self.config.sensor.scan_direction = self.sensor_master.scan_direction
            self.config.sensor.flip_x = self.sensor_master.flip_x
            self.config.sensor.flip_y = self.sensor_master.flip_y
            self.config.calibration.flip_x = self.sensor_master.flip_x
            self.config.calibration.flip_y = self.sensor_master.flip_y

        if getattr(self.config.calibration, "background_model", None):
            try:
                self.background_model = BackgroundModel.from_dict(self.config.calibration.background_model)
                print("[Server] Restored calibrated background model from config.")
            except Exception as e:
                print(f"[Server] Failed to restore background model from config: {e}")
                self.background_model = BackgroundModel()
        else:
            self.background_model = BackgroundModel()
        self._was_bg_capturing = False
        init_local_warp = None
        if getattr(self.config.calibration, "local_warp", None):
            try:
                init_local_warp = LocalGridWarp.from_dict(self.config.calibration.local_warp)
            except Exception as e:
                print(f"[Server] Failed to load local_warp on init: {e}")

        # Manual Precision Grid Fine-Tuning Session
        base_fp = compute_base_calibration_fingerprint(
            self.config.calibration.homography_matrix,
            self.config.display.get_width_in_mm(),
            self.config.display.get_height_in_mm(),
            self.config.display.resolution_width,
            self.config.display.resolution_height
        )
        self.manual_grid_session = ManualGridSession(
            display_width_mm=self.config.display.get_width_in_mm(),
            display_height_mm=self.config.display.get_height_in_mm(),
            res_w=self.config.display.resolution_width,
            res_h=self.config.display.resolution_height,
            base_calibration_fingerprint=base_fp
        )

        self.pipeline = StagePipeline(
            self.config.calibration,
            self.config.filtering,
            self.config.sensor,
            self.config.display,
            sensor_master=self.sensor_master,
            background_model=self.background_model,
            local_warp=init_local_warp,
            manual_grid=self.manual_grid_session.corrector
        )
        self.tracker = StageTracker(self.config.tracker)
        self.hand_tracker = HandTracker(self.config.tracker)
        self.pointer_engine = PointerEngine(PointerConfig(
            screen_width=self.config.display.resolution_width,
            screen_height=self.config.display.resolution_height,
            pointer_enabled=self.config.outputs.mouse_enabled,
            click_enabled=self.config.outputs.mouse_click_on_dwell,
        ))
        self.outputs = OutputDispatcher(self.config.outputs, pointer_engine=self.pointer_engine, display_config=self.config.display)
        self._sync_pointer_to_display()
        self.recorder = SessionRecorder()
        self.replay = ReplayEngine(on_frame=self.on_lidar_frame)

        self.profile_manager = ProfileManager()

        self.transport = LidarTransport(self.config.serial, on_bytes_received=self.on_serial_bytes)

        # Diagnostics & Metrics
        self.frame_counter = 0
        self.fps = 0.0
        self.last_fps_time = time.time()
        self.latency_ms = 0.0
        self.recent_events: List[dict] = []
        self.active_source = "mock"  # "serial", "mock", "replay"
        self.telemetry = TelemetryObserver(capacity=2000)

        # Phase 0: Baseline metrics collection
        self.baseline_metrics = BaselineMetrics()
        self.baseline_collection_active = False
        self._last_frame_time = None
        
        # Phase 2: Latency measurement and compensation
        self.latency_compensator = LatencyCompensator(
            max_extrapolation_ms=150.0,
            min_speed_threshold=0.1,
            min_latency_for_compensation_ms=50.0
        )
        self._latency_samples = []

        # Latest state snapshot for broadcast
        self.last_state: Dict[str, Any] = {}
        self.state_lock = threading.Lock()
        self.interpolator = FrameInterpolator(target_fps=60.0)

        # Callbacks
        self.broadcast_callback = None

    def _sync_pointer_to_display(self):
        """Synchronizes pointer engine screen bounds and virtual desktop offsets to the selected monitor and active touch region."""
        try:
            disp = self.config.display
            tw, th = disp.get_effective_touch_res()
            self.pointer_engine.config.screen_width = tw
            self.pointer_engine.config.screen_height = th

            # Enumerate monitors to locate target monitor desktop coordinates
            monitors = enumerate_monitors()
            target_id = getattr(disp, "output_monitor_id", 0)
            target_mon = next((m for m in monitors if m.monitor_id == target_id), None)
            if not target_mon and monitors:
                target_mon = monitors[0]

            if target_mon:
                sub_off_x = getattr(disp, "touch_offset_x", 0) if getattr(disp, "sub_region_enabled", False) else 0
                sub_off_y = getattr(disp, "touch_offset_y", 0) if getattr(disp, "sub_region_enabled", False) else 0
                self.pointer_engine.config.desktop_offset_x = target_mon.left + sub_off_x
                self.pointer_engine.config.desktop_offset_y = target_mon.top + sub_off_y
            else:
                self.pointer_engine.config.desktop_offset_x = 0
                self.pointer_engine.config.desktop_offset_y = 0
        except Exception as e:
            logger.warning(f"Error syncing pointer to display: {e}")


    def start(self, source: Optional[str] = None):
        if source is None:
            # Auto-detect if physical COM ports exist and serial is available
            ports = SerialPortInfo.list_ports()
            has_real_port = any(p.get("port", "").upper().startswith("COM") for p in ports)
            if has_real_port and self.config.serial.port != "MOCK":
                source = "serial"
            else:
                source = "mock"
        self.set_source(source)

    def set_source(self, source: str, file_path: str = ""):
        self.transport.stop()
        self.replay.stop()
        self.active_source = source
        if source == "serial":
            self.transport.config = self.config.serial
            self.transport.start(mock_mode=False)
        elif source == "mock":
            self.transport.start(mock_mode=True)
        elif source == "replay":
            if file_path:
                self.replay.load_recording(file_path)
            self.replay.play()
        elif source == "disconnected":
            pass

        # Immediately refresh and broadcast state snapshot
        st = self.get_state_dict()
        with self.state_lock:
            self.last_state = st
        if self.broadcast_callback:
            self.broadcast_callback(st)

    # === Phase 0: Baseline Metrics Collection ===
    def start_baseline_collection(self):
        """Start collecting baseline metrics"""
        self.baseline_collection_active = True
        self.baseline_metrics = BaselineMetrics()
        self._last_frame_time = None
        print("📊 Baseline metrics collection started")
        print("   - Place a stationary object in front of sensor")
        print("   - Keep it still for 30+ seconds")
        print("   - Call stop_baseline_collection() when done")

    def stop_baseline_collection(self) -> Dict[str, Any]:
        """Stop and generate baseline report"""
        self.baseline_collection_active = False
        summary = self.baseline_metrics.get_summary()
        
        # Save report
        report_path = "h:/lidar new/baseline_metrics.json"
        self.baseline_metrics.save_report(report_path)
        
        print("\n" + "=" * 70)
        print("📊 BASELINE METRICS REPORT")
        print("=" * 70)
        print(f"\n✅ Jitter (Stationary):")
        print(f"   RMS:  {summary['jitter']['rms_mm']:.2f} mm")
        print(f"   P95:  {summary['jitter']['p95_mm']:.2f} mm")
        print(f"   Max:  {summary['jitter']['max_mm']:.2f} mm")
        print(f"   Samples: {summary['jitter']['samples']}")
        
        print(f"\n✅ Latency (End-to-End):")
        print(f"   Mean: {summary['latency']['mean_ms']:.2f} ms")
        print(f"   P50:  {summary['latency']['p50_ms']:.2f} ms")
        print(f"   P95:  {summary['latency']['p95_ms']:.2f} ms")
        print(f"   P99:  {summary['latency']['p99_ms']:.2f} ms")
        
        print(f"\n✅ Frame Rate:")
        print(f"   Effective Hz: {summary['frame_rate']['effective_hz']:.1f} Hz")
        print(f"   Mean Interval: {summary['frame_rate']['mean_interval_ms']:.2f} ms")
        print(f"   Std Dev: {summary['frame_rate']['std_interval_ms']:.2f} ms")
        
        print(f"\n✅ Calibration (Validation):")
        print(f"   RMS: {summary['calibration']['validation_rms_mm']:.2f} mm")
        print(f"   P95: {summary['calibration']['validation_p95_mm']:.2f} mm")
        print(f"   Max: {summary['calibration']['validation_max_mm']:.2f} mm")
        
        print(f"\n📁 Report saved to: {report_path}")
        print("=" * 70 + "\n")
        
        return summary

    def on_serial_bytes(self, chunk: bytes):
        if self.active_source != "replay":
            arrival_mono_ns = time.monotonic_ns()
            packets = self.framer.feed(chunk, arrival_time_ns=arrival_mono_ns)
            for pkt in packets:
                self.assembler.add_packet(pkt)

    def on_lidar_frame(self, frame_or_points: Any, speed_hz: float = 10.0):
        t0 = time.perf_counter()
        now = time.time()
        now_mono = time.monotonic()

        if isinstance(frame_or_points, FrameEnvelope):
            raw_points = frame_or_points.points
            speed_hz = frame_or_points.speed_hz
            arrival_mono = frame_or_points.arrival_mono
            frame_session_id = frame_or_points.session_id
            frame_generation = frame_or_points.generation
        else:
            raw_points = frame_or_points
            arrival_mono = now_mono
            frame_session_id = None
            frame_generation = 0

        # Frame arrival timestamp validation: reject stale (>400ms) or future timestamps
        frame_age = now_mono - arrival_mono
        if frame_age < -0.05 or frame_age > 0.40:
            return

        with self._calib_lock:
            is_cal = self.calibration_session.is_active and not self.calibration_session.is_completed
            cur_session_id = self.calibration_session.session_id
            cur_generation = self.calibration_session.generation

        # Generational isolation: If calibrating, drop in-flight frames before tracker mutation
        if is_cal:
            if frame_generation != cur_generation or (cur_session_id is not None and frame_session_id != cur_session_id):
                return

        # Record if active
        if self.recorder.is_recording:
            self.recorder.record_frame(raw_points, speed_hz)

        # 1. Pipeline: Cartesian transform, filtering, zone checking, homography projection
        t_pipe_start = time.perf_counter()
        stage_points = self.pipeline.process_frame(raw_points, is_calibrating=is_cal, arrival_mono=arrival_mono)
        t_pipe_end = time.perf_counter()

        # Auto-persist background model upon capture completion
        if getattr(self, "_was_bg_capturing", False) and not self.background_model.is_capturing and self.background_model.is_calibrated:
            self._was_bg_capturing = False
            self.config.calibration.background_model = self.background_model.to_dict()
            save_config(self.config, self.config_path)
            print("[Server] Background capture completed and persisted to config.")
        elif self.background_model.is_capturing:
            self._was_bg_capturing = True

        # 2. Tracking: Clustering & Track Association
        t_track_start = time.perf_counter()
        clusters = self.tracker.cluster_points(stage_points)
        tracks, events = self.tracker.update(clusters)
        t_track_end = time.perf_counter()

        # 3. Live Calibration Target Feeding via Precision HandTracker:
        hand_obs = None
        if is_cal:
            try:
                cal_cfg = self.config.calibration
                disp_w = max(0.1, self.config.display.get_width_in_meters())
                disp_h = max(0.1, self.config.display.get_height_in_meters())
                half_w = disp_w / 2.0 + 0.06
                half_h = disp_h / 2.0 + 0.06
                # Ensure the display surface + bezel is always fully accessible for calibration touches
                if cal_cfg.zone_shape == "RECTANGLE":
                    min_zx = min(cal_cfg.rect_min_x, cal_cfg.rect_max_x)
                    max_zx = max(cal_cfg.rect_min_x, cal_cfg.rect_max_x)
                    min_zy = min(cal_cfg.rect_min_y, cal_cfg.rect_max_y)
                    max_zy = max(cal_cfg.rect_min_y, cal_cfg.rect_max_y)
                    interaction_box = (
                        min_zx,
                        max_zx,
                        min_zy,
                        max_zy
                    )
                else:
                    cx = cal_cfg.circle_center_x
                    cy = cal_cfg.circle_center_y
                    r = max(0.01, cal_cfg.circle_radius)
                    interaction_box = (
                        cx - r,
                        cx + r,
                        cy - r,
                        cy + r
                    )

                target_hint = None
                min_pts_hint = None
                with self._calib_lock:
                    if self.calibration_session.points and 0 <= self.calibration_session.current_point_index < len(self.calibration_session.points):
                        cur_pt = self.calibration_session.points[self.calibration_session.current_point_index]
                        min_zx = min(cal_cfg.rect_min_x, cal_cfg.rect_max_x)
                        max_zy = max(cal_cfg.rect_min_y, cal_cfg.rect_max_y)
                        zone_w = max(0.01, abs(cal_cfg.rect_max_x - cal_cfg.rect_min_x))
                        zone_h = max(0.01, abs(cal_cfg.rect_max_y - cal_cfg.rect_min_y))
                        hint_x = min_zx + cur_pt.norm_x * zone_w
                        hint_y = max_zy - cur_pt.norm_y * zone_h
                        target_hint = (hint_x, hint_y)
                        min_pts_hint = getattr(cur_pt, "adaptive_min_pts", None)

                hand_obs = self.hand_tracker.process_hand(
                    stage_points,
                    target_hint=target_hint,
                    interaction_box=interaction_box,
                    session_id=cur_session_id,
                    generation=cur_generation,
                    zone_revision=getattr(self.config.calibration, "zone_revision", 1),
                    min_points_override=min_pts_hint
                )

                with self._calib_lock:
                    res = self.calibration_session.feed_hand_observation(hand_obs)
                    if self.calibration_session.auto_capture_enabled and res.get("is_stable") and res.get("can_capture"):
                        self.calibration_session.capture_current_point()
            except Exception as e:
                print(f"[Calibration Error in on_lidar_frame]: {e}")
        else:
            self.hand_tracker.reset()

        # Feed touch observation to manual precision grid session if active
        if not is_cal and hasattr(self, "manual_grid_session") and tracks:
            cand_touches = [t for t in tracks if t.state in ("CONFIRMING", "ACTIVE")]
            if cand_touches:
                active_pt = self.manual_grid_session.get_active_point()
                disp_w_m = max(0.1, self.pipeline.disp_w_m)
                disp_h_m = max(0.1, self.pipeline.disp_h_m)
                max_cand_dist_m = compute_max_tolerable_error_mm(
                    self.pipeline.disp_w_mm, self.pipeline.disp_h_mm,
                    self.manual_grid_session.COLS, self.manual_grid_session.ROWS
                ) * 0.001

                # If auto_select_nearest is enabled, detect if user touched near any target point
                if getattr(self.manual_grid_session, "auto_select_nearest", False):
                    best_cand_pt = None
                    min_cand_dist = 1e9
                    best_cand_t = None
                    for pt in self.manual_grid_session.working_points:
                        for t in cand_touches:
                            dist = math.hypot(
                                (t.pre_manual_norm_x - pt.target_norm_x) * disp_w_m,
                                (t.pre_manual_norm_y - pt.target_norm_y) * disp_h_m
                            )
                            if dist < min_cand_dist:
                                min_cand_dist = dist
                                best_cand_pt = pt
                                best_cand_t = t
                    if best_cand_pt and min_cand_dist <= max_cand_dist_m and best_cand_t:
                        if active_pt and best_cand_pt.id != active_pt.id:
                            self.manual_grid_session.select_point(best_cand_pt.id)
                            active_pt = best_cand_pt
                        self.manual_grid_session.feed_touch(best_cand_t.pre_manual_norm_x, best_cand_t.pre_manual_norm_y)
                elif active_pt:
                    best_t = min(cand_touches, key=lambda t: math.hypot(
                        (t.pre_manual_norm_x - active_pt.target_norm_x) * disp_w_m,
                        (t.pre_manual_norm_y - active_pt.target_norm_y) * disp_h_m
                    ))
                    dist_to_target = math.hypot(
                        (best_t.pre_manual_norm_x - active_pt.target_norm_x) * disp_w_m,
                        (best_t.pre_manual_norm_y - active_pt.target_norm_y) * disp_h_m
                    )
                    if dist_to_target <= max_cand_dist_m:
                        self.manual_grid_session.feed_touch(best_t.pre_manual_norm_x, best_t.pre_manual_norm_y)

        # 4. Output Dispatch (OSC, UDP, Pointer Engine)
        diag_dict = self.framer.diagnostics.to_dict()
        self.outputs.dispatch_frame(tracks, events, diag_dict)
        t_dispatch = time.perf_counter()

        # Calculate Latency & FPS
        t_proc = (time.perf_counter() - t0) * 1000.0
        self.latency_ms = round(t_proc, 2)
        self.frame_counter += 1
        
        # Phase 2: Measure end-to-end latency for compensation
        self._latency_samples.append(t_proc)
        if len(self._latency_samples) > 100:
            # Calculate rolling average every 100 frames
            avg_latency = sum(self._latency_samples[-100:]) / 100.0
            self.config.tracker.measured_latency_ms = avg_latency
            
            # Auto-enable compensation if latency >50ms and not already enabled
            if avg_latency > 50.0 and not self.config.tracker.enable_latency_compensation:
                print(f"⚠️  High latency detected ({avg_latency:.1f}ms). Consider enabling latency_compensation.")

        # Phase 0: Record baseline metrics if active
        if self.baseline_collection_active:
            # Frame interval
            if self._last_frame_time is not None:
                interval_ms = (now - self._last_frame_time) * 1000.0
                self.baseline_metrics.add_frame_interval(interval_ms)
            self._last_frame_time = now
            
            # Stationary positions (if only one stable track)
            stable_tracks = [t for t in tracks if t.state == "ACTIVE" and t.dwell_time_sec > 0.5]
            if len(stable_tracks) == 1:
                t = stable_tracks[0]
                self.baseline_metrics.add_stationary_sample(t.x, t.y, now)

        # Phase 0 Ultra-lean zero-allocation telemetry recording
        self.telemetry.record_frame(
            frame_seq=self.frame_counter,
            frame_arrival_mono=arrival_mono,
            pipeline_start_mono=t_pipe_start,
            pipeline_end_mono=t_pipe_end,
            tracker_start_mono=t_track_start,
            tracker_end_mono=t_track_end,
            output_dispatch_mono=t_dispatch,
            point_count=len(stage_points),
            cluster_count=len(clusters),
            active_track_count=len([t for t in tracks if t.state in ("CONFIRMING", "ACTIVE")]),
            sensor_speed_dps=int(round(speed_hz * 360.0))
        )

        if now - self.last_fps_time >= 1.0:
            self.fps = round(self.frame_counter / (now - self.last_fps_time), 1)
            self.frame_counter = 0
            self.last_fps_time = now

        # Add to recent events
        if events:
            for ev in events:
                ev["time"] = round(now, 2)
                self.recent_events.append(ev)
            if len(self.recent_events) > 30:
                self.recent_events = self.recent_events[-30:]

        # Downsample points for efficient web transmission (~300 points max),
        # prioritizing inside-zone points so touches are dense and responsive
        inside_pts = [p for p in stage_points if p.inside_zone]
        outside_pts = [p for p in stage_points if not p.inside_zone]
        in_stride = max(1, len(inside_pts) // 200)
        out_stride = max(1, len(outside_pts) // 120)

        display_points = [
            [round(p.x, 2), round(p.y, 2), p.intensity, 1]
            for i, p in enumerate(inside_pts) if i % in_stride == 0
        ] + [
            [round(p.x, 2), round(p.y, 2), p.intensity, 0]
            for i, p in enumerate(outside_pts) if i % out_stride == 0
        ]

        with self.state_lock:
            self.state_seq += 1
            curr_seq = self.state_seq

        # Assemble full state snapshot
        state = {
            "type": "state",
            "server_instance_id": self.server_instance_id,
            "seq": curr_seq,
            "time": round(now, 3),
            "fps": self.fps,
            "latency_ms": self.latency_ms,
            "speed_hz": round(speed_hz, 1),
            "source": self.active_source,
            "connected": self.transport.is_connected or self.active_source == "mock",
            "is_serial_connected": self.transport.is_connected,
            "is_streaming": self.transport.is_streaming,
            "port": self.transport.connected_port or ("Virtual Mock" if self.active_source == "mock" else "Disconnected"),
            "configured_port": self.config.serial.port,
            "baudrate": self.config.serial.baudrate,
            "reconnect_count": self.transport.reconnect_count,
            "display": asdict(self.config.display),
            "sensor": asdict(self.config.sensor),
            "zone": {
                "shape": self.config.calibration.zone_shape,
                "revision": getattr(self.config.calibration, "zone_revision", 1),
                "rect": [self.config.calibration.rect_min_x, self.config.calibration.rect_max_x,
                         self.config.calibration.rect_min_y, self.config.calibration.rect_max_y],
                "circle": [self.config.calibration.circle_center_x, self.config.calibration.circle_center_y,
                           self.config.calibration.circle_radius],
                "rotation": self.config.calibration.rotation_deg,
                "scale": [self.config.calibration.scale_x, self.config.calibration.scale_y],
                "flip": [self.config.calibration.flip_x, self.config.calibration.flip_y],
                "homography": self.config.calibration.homography_matrix,
                "calibration_quality": self.config.calibration.calibration_quality,
                "profile_name": self.config.calibration.calibration_profile_name
            },
            "calibration_session": self.calibration_session.to_state_dict(),
            "manual_grid": self.manual_grid_session.to_dict(),
            "hand_observation": hand_obs.to_dict() if hand_obs else None,
            "raw_cluster_centroid": list(hand_obs.centroid) if (hand_obs and hand_obs.centroid) else None,
            "pointer": self.pointer_engine.get_state_dict(),
            "points": display_points,
            "point_count": len(stage_points),
            "tracks": [t.to_dict() for t in tracks],
            "touches": [
                {
                    "id": t.id,
                    "norm_x": round(t.norm_x, 4),
                    "norm_y": round(t.norm_y, 4),
                    "pred_norm_x": round(t.pred_norm_x, 4),
                    "pred_norm_y": round(t.pred_norm_y, 4),
                    "mm_x": round(t.mm_x, 1),
                    "mm_y": round(t.mm_y, 1),
                    "state": t.state,
                    "confidence": round(t.confidence, 2)
                }
                for t in tracks if t.state in ("CONFIRMING", "ACTIVE")
            ],
            "background": {
                "is_calibrated": self.background_model.is_calibrated,
                "is_capturing": self.background_model.is_capturing,
                "progress": round(self.background_model.capture_progress, 2),
                "sensor_state_hash": getattr(self.background_model, "sensor_state_hash", None),
                "is_valid": getattr(self.background_model, "is_valid", True)
            },
            "filter_stats": getattr(self.pipeline, "last_filter_stats", {}),
            "diagnostics": {
                **self.framer.diagnostics.to_dict(),
                "osc_sent": self.outputs.osc_messages_sent,
                "udp_sent": self.outputs.udp_packets_sent,
                "mouse_moves": self.outputs.mouse_moves_count,
                "mouse_dry_run": self.pointer_engine._is_dry_run(),
                "dry_run": self.pointer_engine._is_dry_run(),
                "reconnects": self.transport.reconnect_count,
                "osc_error": self.outputs.last_osc_error,
                "udp_error": self.outputs.last_udp_error,
            },
            "telemetry": self.telemetry.get_summary(),
            "recording": {
                "is_recording": self.recorder.is_recording,
                "filename": self.recorder.current_filename,
                "frames": self.recorder.frame_count
            },
            "replay": self.replay.get_state()
        }

        with self.state_lock:
            self.last_state = state

        # Feed frame into interpolator for smooth high frame-rate broadcast
        self.interpolator.push_frame({
            t.id: (t.x, t.y, t.norm_x, t.norm_y) for t in tracks
        })

        if self.broadcast_callback:
            self.broadcast_callback(state)

    def get_state_dict(self) -> Dict[str, Any]:
        """Returns complete state snapshot, guaranteed valid at all times even before first scan."""
        with self.state_lock:
            if self.last_state:
                st = dict(self.last_state)
                st["connected"] = self.transport.is_connected or self.active_source == "mock"
                st["is_serial_connected"] = self.transport.is_connected
                st["is_streaming"] = self.transport.is_streaming
                st["source"] = self.active_source
                st["port"] = self.transport.connected_port or ("Virtual Mock" if self.active_source == "mock" else "Disconnected")
                return st

        with self.state_lock:
            self.state_seq += 1
            curr_seq = self.state_seq

        return {
            "type": "state",
            "server_instance_id": self.server_instance_id,
            "seq": curr_seq,
            "time": round(time.time(), 3),
            "fps": self.fps,
            "latency_ms": self.latency_ms,
            "speed_hz": round(self.framer.diagnostics.last_speed_hz, 1),
            "source": self.active_source,
            "connected": self.transport.is_connected or self.active_source == "mock",
            "is_serial_connected": self.transport.is_connected,
            "is_streaming": self.transport.is_streaming,
            "port": self.transport.connected_port or ("Virtual Mock" if self.active_source == "mock" else "Disconnected"),
            "configured_port": self.config.serial.port,
            "baudrate": self.config.serial.baudrate,
            "reconnect_count": self.transport.reconnect_count,
            "display": asdict(self.config.display),
            "sensor": asdict(self.config.sensor),
            "zone": {
                "shape": self.config.calibration.zone_shape,
                "revision": getattr(self.config.calibration, "zone_revision", 1),
                "rect": [self.config.calibration.rect_min_x, self.config.calibration.rect_max_x,
                         self.config.calibration.rect_min_y, self.config.calibration.rect_max_y],
                "circle": [self.config.calibration.circle_center_x, self.config.calibration.circle_center_y,
                           self.config.calibration.circle_radius],
                "rotation": self.config.calibration.rotation_deg,
                "scale": [self.config.calibration.scale_x, self.config.calibration.scale_y],
                "flip": [self.config.calibration.flip_x, self.config.calibration.flip_y],
                "homography": self.config.calibration.homography_matrix,
                "calibration_quality": self.config.calibration.calibration_quality,
                "profile_name": self.config.calibration.calibration_profile_name
            },
            "calibration_session": self.calibration_session.to_state_dict(),
            "manual_grid": self.manual_grid_session.to_dict(),
            "hand_observation": None,
            "raw_cluster_centroid": None,
            "pointer": self.pointer_engine.get_state_dict(),
            "points": [],
            "point_count": 0,
            "tracks": [],
            "touches": [],
            "background": {
                "is_calibrated": self.background_model.is_calibrated,
                "is_capturing": self.background_model.is_capturing,
                "progress": round(self.background_model.capture_progress, 2),
                "sensor_state_hash": getattr(self.background_model, "sensor_state_hash", None),
                "is_valid": getattr(self.background_model, "is_valid", True)
            },
            "events": self.recent_events[-10:],
            "diagnostics": {
                **self.framer.diagnostics.to_dict(),
                "osc_sent": self.outputs.osc_messages_sent,
                "udp_sent": self.outputs.udp_packets_sent,
                "mouse_moves": self.outputs.mouse_moves_count,
                "osc_error": self.outputs.last_osc_error,
                "udp_error": self.outputs.last_udp_error,
            },
            "recording": {
                "is_recording": self.recorder.is_recording,
                "filename": self.recorder.current_filename,
                "frames": self.recorder.frame_count
            },
            "replay": self.replay.get_state()
        }

    def get_interpolated_state(self) -> Optional[Dict[str, Any]]:
        """Returns the latest state snapshot with temporally interpolated track positions."""
        state = self.get_state_dict()
        interpolated = self.interpolator.get_interpolated()
        if "tracks" in state and interpolated:
            updated_tracks = []
            disp_w = self.config.display.get_width_in_mm()
            disp_h = self.config.display.get_height_in_mm()
            for trk in state["tracks"]:
                tid = trk.get("id")
                if tid in interpolated:
                    vals = interpolated[tid]
                    t_copy = dict(trk)
                    t_copy["x"] = round(vals[0], 3)
                    t_copy["y"] = round(vals[1], 3)
                    t_copy["norm_x"] = round(vals[2], 4)
                    t_copy["norm_y"] = round(vals[3], 4)
                    t_copy["mm_x"] = round(vals[2] * disp_w, 1)
                    t_copy["mm_y"] = round(vals[3] * disp_h, 1)
                    updated_tracks.append(t_copy)
                else:
                    updated_tracks.append(trk)
            state["tracks"] = updated_tracks

            if "touches" in state and state["touches"]:
                updated_touches = []
                for tch in state["touches"]:
                    tid = tch.get("id")
                    if tid in interpolated:
                        vals = interpolated[tid]
                        tch_copy = dict(tch)
                        tch_copy["norm_x"] = round(vals[2], 4)
                        tch_copy["norm_y"] = round(vals[3], 4)
                        tch_copy["mm_x"] = round(vals[2] * disp_w, 1)
                        tch_copy["mm_y"] = round(vals[3] * disp_h, 1)
                        updated_touches.append(tch_copy)
                    else:
                        updated_touches.append(tch)
                state["touches"] = updated_touches

            state["time"] = round(time.time(), 3)
        return state

    def handle_command(self, cmd: dict) -> dict:
        action = cmd.get("action")

        if action == "get_config":
            return {
                "status": "ok",
                "config": self.config.to_dict(),
                "presets": list(PRESETS.keys()),
                "monitors": [m.to_dict() for m in enumerate_monitors()],
                "profiles": self.profile_manager.list_profiles()
            }

        elif action == "set_preset":
            name = cmd.get("name", "Exhibition")
            apply_preset(self.config, name)
            if hasattr(self.config.sensor, "scan_direction") and self.config.sensor.scan_direction:
                self.sensor_master.scan_direction = self.config.sensor.scan_direction
            effective_flip_x = bool(getattr(self.config.sensor, "flip_x", False))
            effective_flip_y = bool(getattr(self.config.sensor, "flip_y", False))
            self.sensor_master.flip_x = effective_flip_x
            self.sensor_master.flip_y = effective_flip_y
            self.pipeline.update_configs(
                self.config.calibration,
                self.config.filtering,
                self.config.sensor,
                self.config.display,
                sensor_master=self.sensor_master,
                background_model=self.background_model
            )
            self.tracker.update_config(self.config.tracker)
            self.hand_tracker.update_config(self.config.tracker)
            self.outputs.update_config(self.config.outputs, display_config=self.config.display)
            save_config(self.config, self.config_path)
            with self.state_lock:
                if self.last_state:
                    self.last_state["display"] = asdict(self.config.display)
                    self.last_state["sensor"] = asdict(self.config.sensor)
                    if "zone" in self.last_state:
                        self.last_state["zone"]["flip"] = [effective_flip_x, effective_flip_y]
                        self.last_state["zone"]["revision"] = getattr(self.config.calibration, "zone_revision", 1)
            return {"status": "ok", "config": self.config.to_dict()}

        elif action == "update_config":
            new_data = cmd.get("config", {})
            try:
                candidate = AppConfig.from_dict(new_data)
            except Exception as e:
                return {"status": "error", "message": f"Invalid configuration format: {e}"}

            # Normalize and validate zone bounds on candidate before disk save & commit
            stage_w = candidate.display.get_width_in_meters()
            stage_h = candidate.display.get_height_in_meters()
            try:
                is_valid, warnings = candidate.calibration.normalize_and_validate_zone(stage_w, stage_h)
            except ValueError as e:
                return {"status": "error", "message": str(e)}

            # Attempt atomic disk persistence FIRST
            saved = save_config(candidate, self.config_path)
            if not saved:
                # Disk persistence failed — leave memory & pipeline untouched (rollback)
                return {"status": "error", "message": "Failed to persist configuration to disk"}

            # DISK WRITE SUCCEEDED: Commit candidate to memory & pipeline
            old_serial = (self.config.serial.port, self.config.serial.baudrate)
            self.config = candidate

            # Synchronize sensor_master with sensor placement and calibration config
            if hasattr(self.config.sensor, "scan_direction") and self.config.sensor.scan_direction:
                self.sensor_master.scan_direction = self.config.sensor.scan_direction
            effective_flip_x = bool(getattr(self.config.sensor, "flip_x", False))
            effective_flip_y = bool(getattr(self.config.sensor, "flip_y", False))
            self.sensor_master.flip_x = effective_flip_x
            self.sensor_master.flip_y = effective_flip_y
            self.config.calibration.flip_x = effective_flip_x
            self.config.calibration.flip_y = effective_flip_y
            self.config.sensor.flip_x = effective_flip_x
            self.config.sensor.flip_y = effective_flip_y
            try:
                self.sensor_master.save()
            except Exception as e:
                print(f"[Warning] Failed to save sensor_master: {e}")

            self.manual_grid_session.update_base_setup(
                homography=self.config.calibration.homography_matrix,
                disp_w_mm=self.config.display.get_width_in_mm(),
                disp_h_mm=self.config.display.get_height_in_mm(),
                res_w=self.config.display.resolution_width,
                res_h=self.config.display.resolution_height
            )
            self.pipeline.update_configs(
                self.config.calibration,
                self.config.filtering,
                self.config.sensor,
                self.config.display,
                sensor_master=self.sensor_master,
                background_model=self.background_model,
                manual_grid=self.manual_grid_session.corrector
            )
            self.tracker.update_config(self.config.tracker)
            self.hand_tracker.update_config(self.config.tracker)
            self.outputs.update_config(self.config.outputs, display_config=self.config.display)
            self.transport.config = self.config.serial
            # Sync pointer engine screen dimensions and desktop offsets
            self._sync_pointer_to_display()

            # Update live cached state snapshot immediately
            with self.state_lock:
                if self.last_state:
                    self.last_state["display"] = asdict(self.config.display)
                    self.last_state["sensor"] = asdict(self.config.sensor)
                    if "zone" in self.last_state:
                        self.last_state["zone"]["flip"] = [effective_flip_x, effective_flip_y]
                        self.last_state["zone"]["revision"] = getattr(self.config.calibration, "zone_revision", 1)
                    self.last_state["configured_port"] = self.config.serial.port
                    self.last_state["baudrate"] = self.config.serial.baudrate

            # Auto-reconnect if serial configuration changed
            new_serial = (self.config.serial.port, self.config.serial.baudrate)
            if self.active_source == "serial" and new_serial != old_serial:
                self.set_source("serial")

            return {"status": "ok", "config": self.config.to_dict(), "warnings": warnings}

        elif action == "list_ports":
            ports = SerialPortInfo.list_ports()
            return {"status": "ok", "ports": ports}

        elif action == "connect_serial":
            port = cmd.get("port")
            baud = cmd.get("baudrate")
            if port:
                self.config.serial.port = str(port)
            if baud:
                self.config.serial.baudrate = int(baud)
            self.transport.config = self.config.serial
            save_config(self.config, self.config_path)
            self.set_source("serial")
            return {
                "status": "ok",
                "source": "serial",
                "port": self.config.serial.port,
                "baudrate": self.config.serial.baudrate,
                "is_connected": self.transport.is_connected,
                "config": self.config.to_dict(),
                "state": self.get_state_dict(),
            }

        elif action == "disconnect_serial":
            self.set_source("disconnected")
            return {"status": "ok", "source": "disconnected", "state": self.get_state_dict()}

        elif action == "list_monitors":
            monitors = [m.to_dict() for m in enumerate_monitors()]
            return {"status": "ok", "monitors": monitors}

        elif action == "launch_target_window":
            mon_id = cmd.get("monitor_id")
            custom_url = cmd.get("url")
            if mon_id is None:
                mon_id = getattr(self.config.display, "output_monitor_id", 0)
            monitors = enumerate_monitors()
            target_mon = next((m for m in monitors if m.monitor_id == mon_id), None) or (monitors[0] if monitors else None)
            if target_mon:
                ok = launch_target_window_on_monitor(
                    target_mon, 
                    port=getattr(self, "port", 8080),
                    custom_url=custom_url
                )
                return {
                    "status": "ok" if ok else "error",
                    "launched": ok,
                    "monitor": target_mon.to_dict(),
                    "message": f"Target window deployed to {target_mon.name} ({target_mon.width}x{target_mon.height})"
                }
            return {"status": "error", "message": "No monitor found to launch target window"}

        elif action == "move_target_window":
            mon_id = cmd.get("monitor_id")
            if mon_id is None:
                mon_id = getattr(self.config.display, "output_monitor_id", 0)
            monitors = enumerate_monitors()
            target_mon = next((m for m in monitors if m.monitor_id == mon_id), None) or (monitors[0] if monitors else None)
            if target_mon:
                moved = move_target_window_to_monitor(target_mon)
                return {
                    "status": "ok" if moved else "not_found",
                    "moved": moved,
                    "monitor": target_mon.to_dict(),
                    "message": f"Window moved to {target_mon.name}" if moved else "No existing output window found to reposition"
                }
            return {"status": "error", "message": "No monitor found to move target window"}

        elif action == "set_source":
            src = cmd.get("source", "mock")
            file_path = cmd.get("file_path", "")
            if src == "serial":
                port = cmd.get("port")
                baud = cmd.get("baudrate")
                if port:
                    self.config.serial.port = str(port)
                if baud:
                    self.config.serial.baudrate = int(baud)
                self.transport.config = self.config.serial
                save_config(self.config, self.config_path)
            self.set_source(src, file_path)
            return {"status": "ok", "source": src, "config": self.config.to_dict(), "state": self.get_state_dict()}

        # --------------------------------------------------------------------
        # Calibration Session Commands
        # --------------------------------------------------------------------
        elif action == "cal_start":
            mode = cmd.get("mode", "4_POINT")
            res_w = int(cmd.get("res_width", self.config.display.resolution_width))
            res_h = int(cmd.get("res_height", self.config.display.resolution_height))
            width_mm = float(cmd.get("display_width_mm", self.config.display.get_width_in_mm()))
            height_mm = float(cmd.get("display_height_mm", self.config.display.get_height_in_mm()))
            tolerances = cmd.get("tolerances", None)

            if "monitor_id" in cmd:
                self.config.display.output_monitor_id = int(cmd["monitor_id"])
            if "monitor_name" in cmd:
                self.config.display.output_monitor_name = str(cmd["monitor_name"])

            # Pointer safety: disable pointer while calibrating!
            self.pointer_engine.release_all()

            # Atomically reset trackers so no old track IDs or hand history leak
            self.hand_tracker.reset()
            self.tracker.reset()

            with self._calib_lock:
                self.calibration_session.start(
                    mode=mode,
                    res_width=res_w,
                    res_height=res_h,
                    display_width_mm=width_mm,
                    display_height_mm=height_mm,
                    tolerances=tolerances
                )
                session_dict = self.calibration_session.to_state_dict()
            return {"status": "ok", "session": session_dict}

        elif action == "cal_feed_point":
            mx = cmd.get("sensor_x", None)
            my = cmd.get("sensor_y", None)
            with self._calib_lock:
                # If no manual coordinate was sent, and session has no candidate, fallback to current hand or track
                if mx is None or my is None:
                    if not self.calibration_session.live_candidate and not self.calibration_session.stability.get_filtered_coordinate():
                        if self.hand_tracker.smoothed_position is not None:
                            mx = float(self.hand_tracker.smoothed_position[0])
                            my = float(self.hand_tracker.smoothed_position[1])
                        elif self.tracker.tracks:
                            active_trks = [t for t in self.tracker.tracks.values() if t.state in ("ACTIVE", "NEW", "CONFIRMING")]
                            if active_trks:
                                closest_trk = min(active_trks, key=lambda t: math.hypot(t.x, t.y))
                                mx = float(closest_trk.x)
                                my = float(closest_trk.y)

                ok = self.calibration_session.capture_current_point(manual_x=mx, manual_y=my)
                state_dict = self.calibration_session.to_state_dict()
                can_cap = self.calibration_session.can_capture
            msg = "Target captured successfully." if ok else (
                "Touch too close to previous target. Please touch the highlighted target corner."
                if not can_cap else "No stable touch detected. Touch the corner target and press SPACE."
            )
            return {"status": "ok" if ok else "error", "message": msg, "session": state_dict}

        elif action == "cal_toggle_auto_capture":
            enabled = bool(cmd.get("enabled", not self.calibration_session.auto_capture_enabled))
            with self._calib_lock:
                self.calibration_session.auto_capture_enabled = enabled
                session_dict = self.calibration_session.to_state_dict()
            return {"status": "ok", "auto_capture_enabled": enabled, "session": session_dict}

        elif action == "cal_retry_point":
            target_idx = cmd.get("index", None)
            with self._calib_lock:
                self.calibration_session.retry_point(target_index=target_idx)
                session_dict = self.calibration_session.to_state_dict()
            return {"status": "ok", "session": session_dict}

        elif action == "cal_cancel":
            self.pointer_engine.release_all()
            self.hand_tracker.reset()
            self.tracker.reset()
            with self._calib_lock:
                self.calibration_session.cancel()
                session_dict = self.calibration_session.to_state_dict()
            return {"status": "ok", "session": session_dict}

        elif action == "cal_compute":
            with self._calib_lock:
                metrics = self.calibration_session.compute_transformation()
                session_dict = self.calibration_session.to_state_dict()
            return {"status": "ok", "metrics": metrics.to_dict(), "session": session_dict}

        elif action == "cal_accept":
            with self._calib_lock:
                if not self.calibration_session.homography_matrix:
                    self.calibration_session.compute_transformation()

                if not self.calibration_session.homography_matrix:
                    return {"status": "error", "message": "Cannot accept calibration without valid transformation matrix."}

                self.config.calibration.homography_matrix = self.calibration_session.homography_matrix
                self.config.calibration.calibration_mode = self.calibration_session.mode
                self.config.calibration.calibration_quality = self.calibration_session.metrics.quality

                profile_name = cmd.get("profile_name", self.config.calibration.calibration_profile_name)
                self.config.calibration.calibration_profile_name = profile_name

                # Update geometry pipeline with homography and local warp
                if self.calibration_session.local_warp:
                    self.config.calibration.local_warp = self.calibration_session.local_warp.to_dict()
                    self.pipeline.local_warp = self.calibration_session.local_warp
                else:
                    self.config.calibration.local_warp = None
                    self.pipeline.local_warp = None

            # Persist background model in config alongside homography
            if self.background_model.is_calibrated:
                self.config.calibration.background_model = self.background_model.to_dict()

            self.pipeline.update_configs(
                self.config.calibration,
                self.config.filtering,
                self.config.sensor,
                self.config.display,
                sensor_master=self.sensor_master,
                background_model=self.background_model,
                local_warp=self.pipeline.local_warp
            )
            save_config(self.config, self.config_path)

            # Auto-save named profile with background model, local warp, and monitor metadata
            extra_meta = {
                "monitor_id": getattr(self.config.display, "output_monitor_id", 0),
                "monitor_name": getattr(self.config.display, "output_monitor_name", ""),
            }
            if self.background_model.is_calibrated:
                extra_meta["background"] = self.background_model.to_dict()

            self.profile_manager.save_profile(
                name=profile_name,
                session=self.calibration_session,
                sensor_placement=asdict(self.config.sensor),
                extra_metadata=extra_meta
            )

            # Phase 1a: Reset trackers and release pointers to guarantee no stale calibration touches leak into live tracking
            self.pointer_engine.release_all()
            self.hand_tracker.reset()
            self.tracker.reset()

            # Automatically invalidate and disable manual grid when base calibration changes
            self.manual_grid_session.update_base_setup(
                homography=self.calibration_session.homography_matrix,
                disp_w_mm=self.config.display.get_width_in_mm(),
                disp_h_mm=self.config.display.get_height_in_mm(),
                res_w=self.config.display.resolution_width,
                res_h=self.config.display.resolution_height
            )

            self.calibration_session.is_active = False
            return {
                "status": "ok",
                "config": self.config.to_dict(),
                "metrics": self.calibration_session.metrics.to_dict(),
                "profiles": self.profile_manager.list_profiles(),
                "manual_grid": self.manual_grid_session.to_dict()
            }

        # --------------------------------------------------------------------
        # Manual Precision Grid Fine-Tuning Commands (Manual Grid)
        # --------------------------------------------------------------------
        elif action == "manual_grid_get_state":
            return {"status": "ok", "manual_grid": self.manual_grid_session.to_dict()}

        elif action == "manual_grid_select_point":
            p_id = int(cmd.get("point_id", 1))
            self.manual_grid_session.select_point(p_id)
            return {"status": "ok", "manual_grid": self.manual_grid_session.to_dict()}

        elif action == "manual_grid_adjust_offset":
            p_id = cmd.get("point_id")
            dx = float(cmd.get("delta_x_mm", 0.0))
            dy = float(cmd.get("delta_y_mm", 0.0))
            self.manual_grid_session.adjust_offset(p_id, dx, dy)
            return {"status": "ok", "manual_grid": self.manual_grid_session.to_dict()}

        elif action == "manual_grid_set_offset":
            p_id = int(cmd.get("point_id", 1))
            dx = float(cmd.get("dx_mm", 0.0))
            dy = float(cmd.get("dy_mm", 0.0))
            self.manual_grid_session.set_offset(p_id, dx, dy)
            return {"status": "ok", "manual_grid": self.manual_grid_session.to_dict()}

        elif action == "manual_grid_capture_sample":
            p_id = cmd.get("point_id")
            auto_align = bool(cmd.get("auto_align", False))
            ok = self.manual_grid_session.capture_sample(p_id, auto_align=auto_align)
            return {"status": "ok" if ok else "error", "manual_grid": self.manual_grid_session.to_dict()}

        elif action == "manual_grid_smart_record":
            p_id = cmd.get("point_id")
            advance = bool(cmd.get("advance", False))
            ok = self.manual_grid_session.smart_record_point(p_id)
            if ok and advance:
                cur_id = self.manual_grid_session.active_point_id
                next_id = 1 if cur_id >= self.manual_grid_session.TOTAL_TARGETS else cur_id + 1
                self.manual_grid_session.select_point(next_id)
            return {"status": "ok" if ok else "error", "manual_grid": self.manual_grid_session.to_dict()}

        elif action == "manual_grid_auto_align":
            p_id = cmd.get("point_id")
            ok = self.manual_grid_session.auto_align_point(p_id)
            return {"status": "ok" if ok else "error", "manual_grid": self.manual_grid_session.to_dict()}

        elif action == "manual_grid_auto_align_all":
            count = self.manual_grid_session.auto_align_all()
            return {"status": "ok", "aligned_count": count, "manual_grid": self.manual_grid_session.to_dict()}

        elif action == "manual_grid_configure_smart":
            if "auto_record_on_stable" in cmd:
                self.manual_grid_session.auto_record_on_stable = bool(cmd["auto_record_on_stable"])
            if "auto_advance" in cmd:
                self.manual_grid_session.auto_advance = bool(cmd["auto_advance"])
            if "auto_select_nearest" in cmd:
                self.manual_grid_session.auto_select_nearest = bool(cmd["auto_select_nearest"])
            return {"status": "ok", "manual_grid": self.manual_grid_session.to_dict()}

        elif action == "manual_grid_reset_point":
            p_id = cmd.get("point_id")
            self.manual_grid_session.reset_point(p_id)
            return {"status": "ok", "manual_grid": self.manual_grid_session.to_dict()}

        elif action == "manual_grid_reset_all":
            self.manual_grid_session.reset_all()
            return {"status": "ok", "manual_grid": self.manual_grid_session.to_dict()}

        elif action == "manual_grid_toggle_live_test":
            enabled = cmd.get("enabled", None)
            res = self.manual_grid_session.toggle_live_test(enabled)
            return {"status": "ok", "live_test": res, "manual_grid": self.manual_grid_session.to_dict()}

        elif action == "manual_grid_toggle_bypass":
            res = self.manual_grid_session.toggle_bypass()
            return {"status": "ok", "is_bypassed": res, "manual_grid": self.manual_grid_session.to_dict()}

        elif action == "manual_grid_toggle_enable":
            enabled = cmd.get("enabled", None)
            res = self.manual_grid_session.toggle_enable(enabled)
            return {"status": "ok", "enabled": res, "manual_grid": self.manual_grid_session.to_dict()}

        elif action == "manual_grid_save":
            ok = self.manual_grid_session.save()
            return {"status": "ok" if ok else "error", "manual_grid": self.manual_grid_session.to_dict()}

        elif action == "manual_grid_cancel":
            self.manual_grid_session.cancel()
            return {"status": "ok", "manual_grid": self.manual_grid_session.to_dict()}

        elif action == "manual_grid_set_steps":
            fine = cmd.get("step_fine_mm")
            coarse = cmd.get("step_coarse_mm")
            if fine is not None:
                self.manual_grid_session.step_fine_mm = max(0.1, float(fine))
            if coarse is not None:
                self.manual_grid_session.step_coarse_mm = max(0.5, float(coarse))
            return {"status": "ok", "manual_grid": self.manual_grid_session.to_dict()}

        # --------------------------------------------------------------------
        # Background Subtraction & Dynamic Segmentation Commands
        # --------------------------------------------------------------------
        elif action == "bg_start_capture":
            duration = float(cmd.get("duration_sec", 3.0))
            from backend.background import compute_sensor_state_hash
            current_hash = compute_sensor_state_hash(self.sensor_master)
            self.background_model.start_capture(duration_sec=duration, sensor_state_hash=current_hash)
            self._was_bg_capturing = True
            return {"status": "ok", "capturing": True, "duration_sec": duration}

        elif action == "bg_clear":
            self.background_model.clear()
            self._was_bg_capturing = False
            self.config.calibration.background_model = None
            save_config(self.config, self.config_path)
            return {"status": "ok", "cleared": True}

        elif action == "bg_status":
            return {
                "status": "ok",
                "is_calibrated": self.background_model.is_calibrated,
                "is_capturing": self.background_model.is_capturing,
                "progress": round(self.background_model.capture_progress, 2)
            }

        # --------------------------------------------------------------------
        # Sensor Master Hardware Calibration Commands
        # --------------------------------------------------------------------
        elif action == "sensor_master_get":
            return {"status": "ok", "calibration": self.sensor_master.to_dict()}

        elif action == "sensor_master_set":
            cal_dict = cmd.get("calibration", {})
            with self._sensor_lock:
                if "range_scale_factor" in cal_dict:
                    self.sensor_master.range_scale_factor = float(cal_dict["range_scale_factor"])
                if "angle_offset_deg" in cal_dict:
                    self.sensor_master.angle_offset_deg = float(cal_dict["angle_offset_deg"])
                if "scan_direction" in cal_dict:
                    sd = str(cal_dict["scan_direction"])
                    self.sensor_master.scan_direction = sd
                    self.config.sensor.scan_direction = sd
                if "flip_x" in cal_dict:
                    fx = bool(cal_dict["flip_x"])
                    self.sensor_master.flip_x = fx
                    self.config.sensor.flip_x = fx
                    self.config.calibration.flip_x = fx
                if "flip_y" in cal_dict:
                    fy = bool(cal_dict["flip_y"])
                    self.sensor_master.flip_y = fy
                    self.config.sensor.flip_y = fy
                    self.config.calibration.flip_y = fy
            self.sensor_master.save()
            save_config(self.config, self.config_path)
            self.pipeline.update_configs(
                self.config.calibration,
                self.config.filtering,
                self.config.sensor,
                self.config.display,
                sensor_master=self.sensor_master,
                background_model=self.background_model
            )
            with self.state_lock:
                if self.last_state:
                    self.last_state["sensor"] = asdict(self.config.sensor)
                    if "zone" in self.last_state:
                        self.last_state["zone"]["flip"] = [self.sensor_master.flip_x, self.sensor_master.flip_y]
            return {"status": "ok", "calibration": self.sensor_master.to_dict()}

        # --------------------------------------------------------------------
        # Named Profile Commands
        # --------------------------------------------------------------------
        elif action == "profile_save":
            name = cmd.get("name", "Default Setup")
            extra_meta = {}
            if self.background_model.is_calibrated:
                extra_meta["background"] = self.background_model.to_dict()
            ok = self.profile_manager.save_profile(
                name=name,
                session=self.calibration_session,
                sensor_placement=asdict(self.config.sensor),
                extra_metadata=extra_meta
            )
            return {"status": "ok" if ok else "error", "profiles": self.profile_manager.list_profiles()}

        elif action == "profile_load":
            name = cmd.get("name")
            data, warnings = self.profile_manager.load_profile(
                name,
                current_display={
                    "res_width": self.config.display.resolution_width,
                    "res_height": self.config.display.resolution_height,
                    "width_mm": self.config.display.get_width_in_mm(),
                    "height_mm": self.config.display.get_height_in_mm(),
                },
                current_sensor=asdict(self.config.sensor)
            )
            if not data:
                return {"status": "error", "message": f"Profile '{name}' not found."}

            # Apply homography matrix and optional local warp
            cal_data = data.get("calibration", {})
            h_matrix = cal_data.get("homography_matrix")
            if h_matrix:
                self.config.calibration.homography_matrix = h_matrix
                self.config.calibration.calibration_mode = cal_data.get("mode", "4_POINT")
                self.config.calibration.calibration_quality = cal_data.get("metrics", {}).get("quality", "GOOD")
                self.config.calibration.calibration_profile_name = name
                self.config.calibration.profile_fingerprint = data.get("fingerprint", "")
                self.config.calibration.profile_status = "INVALIDATED" if any("mismatch" in w.lower() for w in warnings) else "VALID"

                local_warp_pts = cal_data.get("local_warp", [])
                if local_warp_pts:
                    self.config.calibration.local_warp = local_warp_pts
                    self.pipeline.local_warp = LocalGridWarp.from_dict(local_warp_pts)
                else:
                    self.config.calibration.local_warp = None
                    self.pipeline.local_warp = None

                # Restore background baseline if stored
                bg_data = data.get("metadata", {}).get("background")
                if bg_data:
                    self.background_model = BackgroundModel.from_dict(bg_data)
                    self.pipeline.background_model = self.background_model
                    self.config.calibration.background_model = bg_data
                else:
                    self.config.calibration.background_model = None

                self.manual_grid_session.update_base_setup(
                    homography=self.config.calibration.homography_matrix,
                    disp_w_mm=self.config.display.get_width_in_mm(),
                    disp_h_mm=self.config.display.get_height_in_mm(),
                    res_w=self.config.display.resolution_width,
                    res_h=self.config.display.resolution_height
                )

                self.pipeline.update_configs(
                    self.config.calibration,
                    self.config.filtering,
                    self.config.sensor,
                    self.config.display,
                    sensor_master=self.sensor_master,
                    background_model=self.background_model,
                    manual_grid=self.manual_grid_session.corrector
                )
                save_config(self.config, self.config_path)

            return {"status": "ok", "profile": data, "warnings": warnings, "config": self.config.to_dict(), "manual_grid": self.manual_grid_session.to_dict()}

        elif action == "profile_list":
            return {"status": "ok", "profiles": self.profile_manager.list_profiles()}

        elif action == "profile_delete":
            name = cmd.get("name", "")
            ok = self.profile_manager.delete_profile(name)
            return {"status": "ok" if ok else "error", "profiles": self.profile_manager.list_profiles()}

        # --------------------------------------------------------------------
        # Windows Pointer Mode & Emergency Stop Commands
        # --------------------------------------------------------------------
        elif action == "pointer_set_mode":
            cfg = self.pointer_engine.config
            if "pointer_enabled" in cmd:
                cfg.pointer_enabled = bool(cmd["pointer_enabled"])
                self.config.outputs.mouse_enabled = cfg.pointer_enabled
            if "click_enabled" in cmd:
                cfg.click_enabled = bool(cmd["click_enabled"])
                self.config.outputs.mouse_click_on_dwell = cfg.click_enabled
            if "safe_test_mode" in cmd:
                cfg.safe_test_mode = bool(cmd["safe_test_mode"])
                cfg.dry_run = cfg.safe_test_mode
                self.config.outputs.mouse_dry_run = cfg.safe_test_mode
            if "mouse_dry_run" in cmd or "dry_run" in cmd:
                dry = bool(cmd.get("mouse_dry_run", cmd.get("dry_run", False)))
                cfg.safe_test_mode = dry
                cfg.dry_run = dry
                self.config.outputs.mouse_dry_run = dry
            if "smoothing_factor" in cmd:
                cfg.smoothing_factor = float(cmd["smoothing_factor"])
                self.config.outputs.mouse_smoothing_factor = cfg.smoothing_factor
            if "pointer_speed" in cmd:
                cfg.pointer_speed = float(cmd["pointer_speed"])
                self.config.outputs.mouse_pointer_speed = cfg.pointer_speed
            if "dwell_duration_sec" in cmd:
                cfg.dwell_duration_sec = float(cmd["dwell_duration_sec"])
                self.config.outputs.mouse_dwell_duration_sec = cfg.dwell_duration_sec
            if "edge_dead_zone_px" in cmd:
                cfg.edge_dead_zone_px = int(cmd["edge_dead_zone_px"])
                self.config.outputs.mouse_edge_dead_zone_px = cfg.edge_dead_zone_px
            if "allow_edge_clicks" in cmd:
                cfg.allow_edge_clicks = bool(cmd["allow_edge_clicks"])

            self.outputs.config.mouse_enabled = cfg.pointer_enabled
            self.outputs.config.mouse_click_on_dwell = cfg.click_enabled
            self.outputs.config.mouse_pointer_speed = cfg.pointer_speed
            self.outputs.config.mouse_dry_run = cfg.safe_test_mode
            
            save_config(self.config, self.config_path)

            return {"status": "ok", "pointer": self.pointer_engine.get_state_dict()}

        elif action == "set_dry_run":
            dry = bool(cmd.get("enabled", True))
            self.pointer_engine.config.safe_test_mode = dry
            self.pointer_engine.config.dry_run = dry
            self.config.outputs.mouse_dry_run = dry
            self.outputs.config.mouse_dry_run = dry
            save_config(self.config, self.config_path)
            return {"status": "ok", "dry_run": dry}

        elif action == "set_prediction":
            pred = bool(cmd.get("enabled", True))
            self.config.tracker.prediction_enabled = pred
            self.tracker.config.prediction_enabled = pred
            self.pointer_engine.config.use_prediction = pred
            save_config(self.config, self.config_path)
            return {"status": "ok", "prediction_enabled": pred}

        elif action == "pointer_emergency_stop":
            reason = cmd.get("reason", "Operator Triggered Emergency Stop")
            self.pointer_engine.emergency_stop(reason=reason)
            self.outputs.config.mouse_enabled = False
            self.outputs.config.mouse_click_on_dwell = False
            return {"status": "ok", "pointer": self.pointer_engine.get_state_dict()}

        elif action == "pointer_reset_emergency":
            self.pointer_engine.reset_emergency_stop()
            return {"status": "ok", "pointer": self.pointer_engine.get_state_dict()}

        elif action == "pointer_get_logs":
            return {"status": "ok", "logs": [l.to_dict() for l in self.pointer_engine.event_logs]}

        # --------------------------------------------------------------------
        # Existing Output Tests & Replay Commands
        # --------------------------------------------------------------------
        elif action == "test_osc":
            ok = self.outputs.send_test_osc()
            return {"status": "ok" if ok else "error", "message": "OSC message dispatched" if ok else self.outputs.last_osc_error}

        elif action == "test_udp":
            ok = self.outputs.send_test_udp()
            return {"status": "ok" if ok else "error", "message": "UDP test packet sent" if ok else self.outputs.last_udp_error}

        elif action == "start_recording":
            prefix = cmd.get("prefix", "exhibition")
            fn = self.recorder.start(prefix)
            return {"status": "ok", "filename": fn}

        elif action == "stop_recording":
            res = self.recorder.stop()
            return {"status": "ok", "result": res}

        elif action == "list_recordings":
            recs = []
            if os.path.exists("recordings"):
                for f in os.listdir("recordings"):
                    if f.endswith(".ldf"):
                        path = os.path.join("recordings", f)
                        recs.append({"filename": f, "size": os.path.getsize(path), "path": path})
            return {"status": "ok", "recordings": recs}

        elif action == "replay_load":
            fn = cmd.get("filename", "")
            path = os.path.join("recordings", fn) if not os.path.isabs(fn) else fn
            ok = self.replay.load_recording(path)
            return {"status": "ok" if ok else "error", "filename": fn}

        elif action == "replay_play":
            self.set_source("replay")
            self.replay.play()
            return {"status": "ok"}

        elif action == "replay_pause":
            self.replay.pause()
            return {"status": "ok"}

        elif action == "replay_resume":
            self.replay.resume()
            return {"status": "ok"}

        elif action == "replay_stop":
            self.replay.stop()
            return {"status": "ok"}

        elif action == "replay_seek":
            pct = float(cmd.get("percent", 0.0))
            self.replay.seek_percent(pct)
            return {"status": "ok"}

        elif action == "replay_speed":
            speed = float(cmd.get("speed", 1.0))
            self.replay.set_speed(speed)
            return {"status": "ok"}

        elif action == "get_telemetry":
            return {"status": "ok", "telemetry": self.telemetry.get_summary()}

        elif action == "export_telemetry":
            fn = cmd.get("filename", f"telemetry_{int(time.time())}.json")
            rec_dir = os.path.join(os.path.dirname(self.config_path), "recordings")
            os.makedirs(rec_dir, exist_ok=True)
            path = os.path.join(rec_dir, fn) if not os.path.isabs(fn) else fn
            ok = self.telemetry.export_json(path)
            return {"status": "ok" if ok else "error", "path": path}

        elif action == "reset_telemetry":
            self.telemetry.reset()
            return {"status": "ok"}

        return {"status": "error", "message": f"Unknown action: {action}"}


class WebSocketClientHandler:
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, core: LidarStageCore):
        self.reader = reader
        self.writer = writer
        self.core = core
        self.is_connected = False

    async def handle_handshake(self, request_lines: List[str]) -> bool:
        headers = {}
        for line in request_lines[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                headers[k.strip().lower()] = v.strip()

        sec_key = headers.get("sec-websocket-key")
        if not sec_key:
            return False

        accept_val = base64.b64encode(hashlib.sha1((sec_key + WS_GUID).encode()).digest()).decode()
        response = (
            "HTTP/1.1 101 Switching Protocols\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Accept: {accept_val}\r\n\r\n"
        )
        self.writer.write(response.encode())
        await self.writer.drain()
        self.is_connected = True
        return True

    async def send_text(self, text: str):
        if not self.is_connected:
            return
        payload = text.encode("utf-8")
        n = len(payload)
        header = bytearray([0x81])  # FIN + text opcode

        if n <= 125:
            header.append(n)
        elif n <= 65535:
            header.append(126)
            header.extend(struct.pack("!H", n))
        else:
            header.append(127)
            header.extend(struct.pack("!Q", n))

        try:
            self.writer.write(header + payload)
            await self.writer.drain()
        except Exception:
            self.is_connected = False

    async def send_pong(self, payload: bytes):
        if not self.is_connected:
            return
        header = bytearray([0x8A])  # FIN + Pong opcode (0x0A)
        n = min(len(payload), 125)
        header.append(n)
        try:
            self.writer.write(header + payload[:n])
            await self.writer.drain()
        except Exception:
            self.is_connected = False

    async def send_ping(self, payload: bytes = b""):
        if not self.is_connected:
            return
        header = bytearray([0x89])  # FIN + Ping opcode (0x09)
        n = min(len(payload), 125)
        header.append(n)
        try:
            self.writer.write(header + payload[:n])
            await self.writer.drain()
        except Exception:
            self.is_connected = False

    async def read_frame(self) -> Optional[str]:
        while self.is_connected:
            try:
                data = await self.reader.readexactly(2)
            except Exception:
                self.is_connected = False
                return None

            opcode = data[0] & 0x0F
            if opcode == 0x08:  # Close
                try:
                    self.writer.write(bytearray([0x88, 0x00]))
                    await self.writer.drain()
                except Exception:
                    pass
                self.is_connected = False
                return None

            masked = bool(data[1] & 0x80)
            payload_len = data[1] & 0x7F

            if payload_len == 126:
                ext = await self.reader.readexactly(2)
                payload_len = struct.unpack("!H", ext)[0]
            elif payload_len == 127:
                ext = await self.reader.readexactly(8)
                payload_len = struct.unpack("!Q", ext)[0]

            mask = None
            if masked:
                mask = await self.reader.readexactly(4)

            payload = await self.reader.readexactly(payload_len)
            if masked:
                payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))

            if opcode == 0x09:  # Ping -> Reply with Pong
                await self.send_pong(payload)
                continue

            if opcode == 0x0A:  # Pong -> Keepalive Ack
                continue

            if opcode == 0x01:  # Text
                return payload.decode("utf-8")

            # Unhandled frame type: continue
            continue

        return None


class LidarStageServer:
    def __init__(self, core: LidarStageCore, host: str = "0.0.0.0", port: int = 8080, static_dir: str = "frontend/dist"):
        self.core = core
        self.core.port = port
        self.host = host
        self.port = port
        self.static_dir = static_dir
        self.clients: Set[WebSocketClientHandler] = set()
        self.loop = None
        self._server = None

    async def handle_connection(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        try:
            request_data = await reader.readuntil(b"\r\n\r\n")
            lines = request_data.decode("utf-8", errors="ignore").split("\r\n")
            req_line = lines[0]
            parts = req_line.split()
            if len(parts) < 2:
                writer.close()
                return
            method, path = parts[0], parts[1]

            # Check if WebSocket upgrade
            if "upgrade" in request_data.decode("utf-8", errors="ignore").lower() and "/ws" in path:
                ws_handler = WebSocketClientHandler(reader, writer, self.core)
                if await ws_handler.handle_handshake(lines):
                    self.clients.add(ws_handler)
                    # Send initial config immediately
                    await ws_handler.send_text(json.dumps({
                        "type": "init",
                        "config": self.core.config.to_dict(),
                        "presets": list(PRESETS.keys()),
                        "monitors": [m.to_dict() for m in enumerate_monitors()],
                        "profiles": self.core.profile_manager.list_profiles()
                    }))
                    # Send initial state immediately so client is never stuck in OFFLINE state
                    init_state = self.core.get_state_dict()
                    await ws_handler.send_text(json.dumps(init_state))

                    try:
                        while ws_handler.is_connected:
                            msg = await ws_handler.read_frame()
                            if msg is None:
                                break
                            try:
                                cmd = json.loads(msg)
                                res = self.core.handle_command(cmd)
                                res["action"] = cmd.get("action")
                                await ws_handler.send_text(json.dumps(res))
                            except Exception as e:
                                await ws_handler.send_text(json.dumps({"status": "error", "error": str(e)}))
                    finally:
                        self.clients.discard(ws_handler)
                        try:
                            writer.close()
                        except Exception:
                            pass
            else:
                # HTTP Static File Serving
                await self.serve_http(writer, path)
        except Exception:
            try:
                writer.close()
            except Exception:
                pass

    async def serve_http(self, writer: asyncio.StreamWriter, path: str):
        if path == "/" or path == "":
            path = "/index.html"

        # Sanitize and decode URL path to prevent directory traversal
        clean_url = urllib.parse.unquote(path.split("?")[0].split("#")[0])
        clean_rel = clean_url.lstrip("/\\")

        base_dir = os.path.abspath(self.static_dir)
        full_path = os.path.abspath(os.path.join(base_dir, clean_rel))

        # Path Traversal Check: enforce sandboxing strictly inside base_dir
        try:
            common = os.path.commonpath([base_dir, full_path])
            if common != base_dir:
                forbidden = b"HTTP/1.1 403 Forbidden\r\nContent-Length: 9\r\n\r\nForbidden"
                writer.write(forbidden)
                await writer.drain()
                writer.close()
                return
        except (ValueError, Exception):
            forbidden = b"HTTP/1.1 403 Forbidden\r\nContent-Length: 9\r\n\r\nForbidden"
            writer.write(forbidden)
            await writer.drain()
            writer.close()
            return

        if not os.path.exists(full_path) or os.path.isdir(full_path):
            full_path = os.path.join(base_dir, "index.html")

        if os.path.exists(full_path) and os.path.isfile(full_path):
            content_type, _ = mimetypes.guess_type(full_path)
            content_type = content_type or "application/octet-stream"
            with open(full_path, "rb") as f:
                content = f.read()

            header = (
                f"HTTP/1.1 200 OK\r\n"
                f"Content-Type: {content_type}\r\n"
                f"Content-Length: {len(content)}\r\n"
                f"Access-Control-Allow-Origin: *\r\n"
                f"Connection: close\r\n\r\n"
            )
            writer.write(header.encode() + content)
        else:
            not_found = b"HTTP/1.1 404 Not Found\r\nContent-Length: 13\r\n\r\n404 Not Found"
            writer.write(not_found)
        await writer.drain()
        writer.close()

    async def _broadcast_loop(self):
        """Asynchronous broadcast loop serving temporally interpolated tracks at 60 FPS."""
        interval = 1.0 / 60.0
        while True:
            try:
                await asyncio.sleep(interval)
                state = self.core.get_interpolated_state()
                if state:
                    # 1. Dispatch 60 FPS interpolated UDP stream
                    if self.core.outputs.config.udp_enabled:
                        self.core.outputs.dispatch_interpolated_state(state)

                    # 2. Dispatch WebSocket to connected web clients
                    if self.clients:
                        msg = json.dumps(state)
                        await self._async_broadcast(msg)
            except asyncio.CancelledError:
                break
            except Exception:
                pass

    def broadcast_state(self, state: dict):
        if getattr(self, "enable_interpolation_broadcast", True):
            # 30 FPS broadcast loop handles interpolated delivery
            return
        if not self.clients or self.loop is None:
            return
        msg = json.dumps(state)
        # Schedule sending to all connected websocket clients
        asyncio.run_coroutine_threadsafe(self._async_broadcast(msg), self.loop)

    async def _async_broadcast(self, msg: str):
        dead = []
        for client in list(self.clients):
            if client.is_connected:
                try:
                    await client.send_text(msg)
                except Exception:
                    dead.append(client)
            else:
                dead.append(client)
        for d in dead:
            self.clients.discard(d)

    def run(self):
        """Blocking event loop runner for the server."""
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        self.core.broadcast_callback = self.broadcast_state

        if getattr(self, "enable_interpolation_broadcast", True):
            self._broadcast_task = self.loop.create_task(self._broadcast_loop())

        # Bind server with SO_REUSEADDR and graceful retries for TIME_WAIT states
        for attempt in range(4):
            try:
                server_coro = asyncio.start_server(
                    self.handle_connection, self.host, self.port, reuse_address=True
                )
                self._server = self.loop.run_until_complete(server_coro)
                print(f"[Server] LidarStage server running at http://{self.host}:{self.port} (WebSocket at /ws)")
                break
            except OSError as err:
                if err.errno == 10048 and attempt < 3:
                    print(f"[Server] Port {self.port} in TIME_WAIT. Re-attempting bind in 1s ({attempt + 1}/4)...")
                    time.sleep(1.0)
                else:
                    raise err

        self.loop.run_forever()

    def start(self) -> threading.Thread:
        t = threading.Thread(target=self.run, name="LidarServerThread", daemon=True)
        t.start()
        return t

    def stop(self):
        if hasattr(self, "_broadcast_task") and self._broadcast_task and not self._broadcast_task.done():
            self.loop.call_soon_threadsafe(self._broadcast_task.cancel)
        if self._server:
            try:
                self._server.close()
            except Exception:
                pass
        if self.loop and self.loop.is_running():
            self.loop.call_soon_threadsafe(self.loop.stop)


if __name__ == "__main__":
    core = LidarStageCore()
    core.start()  # Auto-detects physical sensor e.g. COM3 or falls back to mock
    srv = LidarStageServer(core, host="0.0.0.0", port=8080)
    srv.start()
    try:
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        print("Shutting down LidarStage.")

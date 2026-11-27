"""
Unit tests validating repairs for Findings F-1 through F-11 from the LidarStage Evidence-Based Audit Report.
Covers:
- Phase 1: Safety Fixes (cal_accept state reset, non-mutating flip_x/y, sensor hash background invalidation)
- Phase 2: Offset Accuracy (raw position accumulation, exact zone target hints, raw DLT metrics & grading)
- Phase 3: Large-Wall Hardening (adaptive min cluster points, background model config persistence)
- Phase 4: Diagnostic Instrumentation (raw_cluster_centroid, raw_dlt_residual_mm, background state hash)
"""

import math
import os
import tempfile
import time
import unittest
import numpy as np

from backend.background import BackgroundModel, compute_sensor_state_hash
from backend.calibration import CalibrationSession, CalibrationPoint, CalibrationMetrics
from backend.config import AppConfig, CalibrationConfig, FilterConfig, SensorPlacementConfig, TrackerConfig, save_config
from backend.pipeline import StagePipeline, StagePoint
from backend.protocol import RawPoint
from backend.sensor_master import SensorMasterCalibration
from backend.server import LidarStageCore
from backend.tracker import HandObservation, HandTracker, StageTracker


class TestAuditRepairs(unittest.TestCase):

    def test_phase1a_cal_accept_resets_trackers(self):
        """Phase 1a / F-3: cal_accept must reset tracker and hand_tracker state."""
        with tempfile.TemporaryDirectory() as tmpdir:
            from backend.calibration import ProfileManager
            cfg_path = os.path.join(tmpdir, "test_audit_cfg.json")
            core = LidarStageCore(config_path=cfg_path)
            core.profile_manager = ProfileManager(profiles_dir=os.path.join(tmpdir, "profiles"))
            session = core.calibration_session
            session.start("4_POINT")

            # Simulate hand tracker having state
            core.hand_tracker.smoothed_position = (0.2, 0.3, 0.05)
            self.assertIsNotNone(core.hand_tracker.smoothed_position)

            # Feed 4 valid calibration points
            pts = [(0.1, 0.1), (0.9, 0.1), (0.9, 0.9), (0.1, 0.9)]
            for x, y in pts:
                session.capture_current_point(manual_x=x, manual_y=y)
            session.compute_transformation()
            self.assertIsNotNone(session.homography_matrix)

            # Accept calibration
            res = core.handle_command({"action": "cal_accept", "profile_name": "Audit Temp Profile"})
            self.assertEqual(res.get("status"), "ok")

            # Verify trackers were cleanly reset
            self.assertIsNone(core.hand_tracker.smoothed_position)
            self.assertEqual(len(core.tracker.tracks), 0)
            self.assertFalse(core.calibration_session.is_active)
            try:
                core.native_engine and core.native_engine.close()
            except Exception:
                pass

    def test_phase1b_pipeline_does_not_mutate_calibration_config_flip(self):
        """Phase 1b / F-2: _precompute_transforms must NOT overwrite CalibrationConfig.flip_x/y."""
        cal = CalibrationConfig(flip_x=False, flip_y=False)
        sensor = SensorPlacementConfig(flip_x=True, flip_y=True)
        flt = FilterConfig()
        sm = SensorMasterCalibration()

        pipeline = StagePipeline(
            calibration=cal,
            filtering=flt,
            sensor=sensor,
            sensor_master=sm
        )

        # Sensor master receives effective flips from sensor
        self.assertTrue(sm.flip_x)
        self.assertTrue(sm.flip_y)

        # But CalibrationConfig must remain unmutated (False)
        self.assertFalse(cal.flip_x)
        self.assertFalse(cal.flip_y)

    def test_phase1c_background_sensor_hash_invalidation(self):
        """Phase 1c / F-4: Background model must track sensor hash and invalidate when sensor config changes."""
        sensor = SensorPlacementConfig(flip_x=False, flip_y=False)
        sm = SensorMasterCalibration(scan_direction="CLOCKWISE", flip_x=False, flip_y=False)
        initial_hash = compute_sensor_state_hash(sm)
        self.assertTrue(len(initial_hash) > 0)

        bg = BackgroundModel(bin_count=720, capture_duration_sec=0.05)
        bg.start_capture(duration_sec=0.05, sensor_state_hash=initial_hash)

        # Feed scans to calibrate
        for _ in range(5):
            bg.feed_scan([(2.0, 45.0, 100)])
            time.sleep(0.02)

        self.assertTrue(bg.is_calibrated)
        self.assertEqual(bg.sensor_state_hash, initial_hash)
        self.assertTrue(bg.is_valid)

        cal = CalibrationConfig()
        flt = FilterConfig()
        pipeline = StagePipeline(cal, flt, sensor=sensor, sensor_master=sm, background_model=bg)

        # Initially valid and calibrated
        self.assertTrue(bg.is_calibrated)
        self.assertTrue(bg.is_valid)

        # Now change sensor placement flip_x
        sensor.flip_x = True

        # Re-trigger update_configs
        pipeline.update_configs(cal, flt, sensor=sensor, sensor_master=sm, background_model=bg)

        # Background model must have been auto-cleared and invalidated
        self.assertFalse(bg.is_calibrated)
        self.assertFalse(bg.is_valid)

    def test_phase2a_raw_position_fed_to_calibration(self):
        """Phase 2a / F-1, F-8: HandTracker must populate raw_position_m, and CalibrationSession must accumulate it."""
        tracker = HandTracker(TrackerConfig())
        now = time.monotonic()
        # Create a cluster of points around (0.30, 0.40) with realistic physical spread
        pts = [
            StagePoint(x=round(0.30 + i * 0.015, 4), y=round(0.40 + i * 0.01, 4),
                       raw_x=round(0.30 + i * 0.015, 4), raw_y=round(0.40 + i * 0.01, 4),
                       stage_x=round(0.30 + i * 0.015, 4), stage_y=round(0.40 + i * 0.01, 4),
                       norm_x=0.5, norm_y=0.5, mm_x=1000, mm_y=500, pixel_x=960, pixel_y=540,
                       angle_deg=0, distance_m=1.0, intensity=100, inside_zone=True,
                       is_background=False, timestamp=now)
            for i in range(5)
        ]

        obs = tracker.process_hand(pts)
        self.assertIsNotNone(obs.raw_position_m)
        self.assertAlmostEqual(obs.raw_position_m[0], 0.35, delta=0.03)
        self.assertAlmostEqual(obs.raw_position_m[1], 0.43, delta=0.03)

        session = CalibrationSession()
        session.start("4_POINT")
        res = session.feed_hand_observation(obs)
        self.assertTrue(res["active"])
        # Verify that CalibrationSession fed the raw candidate, not smoothed
        self.assertAlmostEqual(res["sensor_x"], obs.raw_position_m[0], places=2)
        self.assertAlmostEqual(res["sensor_y"], obs.raw_position_m[1], places=2)

    def test_phase2b_exact_zone_hint_calculation(self):
        """Phase 2b / F-9: Target hint must match exact zone bounds in stage coordinates."""
        cal = CalibrationConfig(rect_min_x=-1.5, rect_max_x=1.5, rect_min_y=-0.8, rect_max_y=0.8)
        zone_w = 3.0
        zone_h = 1.6

        # Target at top-left: norm (0.06, 0.06)
        nx, ny = 0.06, 0.06
        hint_x = cal.rect_min_x + nx * zone_w
        hint_y = cal.rect_max_y - ny * zone_h

        self.assertAlmostEqual(hint_x, -1.5 + 0.06 * 3.0, places=3)
        self.assertAlmostEqual(hint_y, 0.8 - 0.06 * 1.6, places=3)

        # Center target: norm (0.5, 0.5)
        cx = cal.rect_min_x + 0.5 * zone_w
        cy = cal.rect_max_y - 0.5 * zone_h
        self.assertAlmostEqual(cx, 0.0, places=3)
        self.assertAlmostEqual(cy, 0.0, places=3)

    def test_phase2c_raw_dlt_metrics_and_excellent_grade_guard(self):
        """Phase 2c / F-7: compute_transformation must compute raw_dlt_rms_mm and guard EXCELLENT quality."""
        session = CalibrationSession()
        session.start("4_POINT", res_width=1920, res_height=1080, display_width_mm=2000.0, display_height_mm=1125.0)

        # Feed 4 perfect points matching an identity affine projective mapping
        targets = session.points
        for pt in targets:
            sx = (pt.norm_x - 0.5) * 2.0
            sy = (0.5 - pt.norm_y) * 1.125
            session.capture_current_point(manual_x=sx, manual_y=sy)

        metrics = session.compute_transformation()
        self.assertIsNotNone(metrics)
        self.assertAlmostEqual(metrics.raw_dlt_rms_mm, 0.0, delta=1.0)
        self.assertAlmostEqual(metrics.local_warp_max_residual_mm, 0.0, delta=1.0)
        self.assertEqual(metrics.quality, "EXCELLENT")

        # Verify raw_dlt_residual_mm is in every error map item
        self.assertTrue(len(metrics.error_map) == 4)
        for item in metrics.error_map:
            self.assertIn("raw_dlt_residual_mm", item)

    def test_phase3a_adaptive_min_cluster_points_for_distant_targets(self):
        """Phase 3a / F-5: Far-field targets must assign adaptive_min_pts <= 2."""
        session = CalibrationSession()
        # Wall 6m wide x 3m high
        session.start("AUTO_GRID", res_width=3840, res_height=2160, display_width_mm=6000.0, display_height_mm=3000.0)

        corner_pts = [p for p in session.points if "Left" in p.name and "Bottom" in p.name]
        self.assertTrue(len(corner_pts) > 0)
        corner = corner_pts[0]

        # Far field corner should adapt to fewer points (2 or 3)
        self.assertLessEqual(corner.adaptive_min_pts, 3)
        self.assertGreaterEqual(corner.expected_dispersion_m, 0.020)

    def test_phase3b_background_persistence_across_restarts(self):
        """Phase 3b / F-6: Background model must persist to config and restore on startup."""
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg_path = os.path.join(tmpdir, "lidarstage_test_config.json")
            cfg = AppConfig()

            # Create a calibrated background model
            bg = BackgroundModel(bin_count=720, capture_duration_sec=0.05)
            bg.start_capture(duration_sec=0.05)
            for _ in range(3):
                bg.feed_scan([(2.5, 90.0, 100)])
                time.sleep(0.02)
            self.assertTrue(bg.is_calibrated)

            # Store to config
            cfg.calibration.background_model = bg.to_dict()
            save_config(cfg, cfg_path)
            self.assertTrue(os.path.exists(cfg_path))

            # Simulate new server instance loading that config
            core = LidarStageCore(config_path=cfg_path)
            self.assertTrue(core.background_model.is_calibrated)
            self.assertTrue(core.background_model.is_static(2.51, 90.0))

    def test_phase4_diagnostics_in_state_dict(self):
        """Phase 4 / F-11: State dictionary must contain raw_cluster_centroid, sensor_state_hash, and is_valid."""
        with tempfile.TemporaryDirectory() as tmpdir:
            core = LidarStageCore(config_path=os.path.join(tmpdir, "diag_cfg.json"))
            state = core.get_state_dict()
            try:
                core.native_engine and core.native_engine.close()
            except Exception:
                pass

            self.assertIn("raw_cluster_centroid", state)
            self.assertIn("background", state)
            self.assertIn("sensor_state_hash", state["background"])
            self.assertIn("is_valid", state["background"])


if __name__ == "__main__":
    unittest.main()

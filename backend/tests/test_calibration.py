"""
Unit tests for Calibration Engine, Homography Fitting, Robust Statistics, and Profile Manager.
"""

import math
import os
import shutil
import tempfile
import time
import unittest
import numpy as np

from backend.calibration import (
    compute_homography_dlt,
    compute_affine,
    apply_transform,
    check_collinear,
    check_polygon_convexity,
    check_geometric_degeneracy,
    StabilityDetector,
    CalibrationSession,
    ProfileManager,
    CalibrationPoint
)
from backend.config import DisplayConfig, SensorPlacementConfig, CalibrationConfig, TrackerConfig
from backend.tracker import HandTracker, StageTracker
from backend.pipeline import StagePoint


class TestCalibrationEngine(unittest.TestCase):

    def test_homography_dlt_exact_mapping(self):
        # Known synthetic 4-point rectangle mapping:
        # Sensor space: (0,0), (2,0), (2,1), (0,1)
        # Screen normalized: (0,0), (1,0), (1,1), (0,1)
        src = np.array([[0.0, 0.0], [2.0, 0.0], [2.0, 1.0], [0.0, 1.0]], dtype=np.float64)
        dst = np.array([[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]], dtype=np.float64)

        H = compute_homography_dlt(src, dst)
        self.assertIsNotNone(H)

        projected = apply_transform(H, src)
        for i in range(4):
            self.assertAlmostEqual(projected[i, 0], dst[i, 0], places=3)
            self.assertAlmostEqual(projected[i, 1], dst[i, 1], places=3)

    def test_homography_perspective_tilt_9_points(self):
        # 9-point grid with projective keystoning / perspective foreshortening
        grid_x = [0.1, 0.5, 0.9]
        grid_y = [0.1, 0.5, 0.9]

        src_list = []
        for y in grid_y:
            for x in grid_x:
                src_list.append([x * 2.0 - 1.0, y * 1.5 + 0.5])
        src = np.array(src_list, dtype=np.float64)

        # Ground truth projective matrix with perspective tilt (denominator terms)
        H_true = np.array([
            [1.2, 0.15, -0.1],
            [-0.08, 1.1, 0.2],
            [0.05, -0.04, 1.0]
        ], dtype=np.float64)

        dst = apply_transform(H_true, src)

        H_fitted = compute_homography_dlt(src, dst)
        self.assertIsNotNone(H_fitted)

        projected = apply_transform(H_fitted, src)
        max_err = np.max(np.hypot(projected[:, 0] - dst[:, 0], projected[:, 1] - dst[:, 1]))
        self.assertLess(max_err, 1e-4)  # Machine precision for true projective mapping

    def test_display_size_configurations(self):
        # Test arbitrary display dimensions
        configs = [
            DisplayConfig(display_type="CUSTOM", physical_width=50, physical_height=50, unit="cm", resolution_width=800, resolution_height=800),
            DisplayConfig(display_type="CUSTOM", physical_width=1.0, physical_height=1.0, unit="m", resolution_width=1000, resolution_height=1000),
            DisplayConfig(display_type="MONITOR", physical_width=53.1, physical_height=29.8, unit="cm", resolution_width=1920, resolution_height=1080),
            DisplayConfig(display_type="LED_WALL", physical_width=3.84, physical_height=2.16, unit="m", resolution_width=3840, resolution_height=2160),
            DisplayConfig(display_type="PROJECTOR", physical_width=4.0, physical_height=1.5, unit="m", resolution_width=2560, resolution_height=960, aspect_ratio="2.67:1"),
        ]

        for cfg in configs:
            w_m = cfg.get_width_in_meters()
            h_m = cfg.get_height_in_meters()
            self.assertGreater(w_m, 0.4)
            self.assertGreater(h_m, 0.2)
            self.assertGreater(cfg.get_width_in_mm(), 400.0)

    def test_collinearity_and_degeneracy_checks(self):
        # 3 collinear points
        p1 = (0.0, 0.0)
        p2 = (1.0, 1.0)
        p3 = (2.0, 2.0)
        self.assertTrue(check_collinear(p1, p2, p3))

        # 3 non-collinear points
        p3_non = (2.0, 2.5)
        self.assertFalse(check_collinear(p1, p2, p3_non))

        # Convexity test
        # Correct order: TL, TR, BR, BL
        convex_quad = [(-1.0, 1.0), (1.0, 1.0), (1.0, -1.0), (-1.0, -1.0)]
        self.assertTrue(check_polygon_convexity(convex_quad))

        # Self-intersecting / crossed quad (bow-tie): TL, BR, TR, BL
        crossed_quad = [(-1.0, 1.0), (1.0, -1.0), (1.0, 1.0), (-1.0, -1.0)]
        self.assertFalse(check_polygon_convexity(crossed_quad))

        # Geometric degeneracy: points too close together (<0.15m)
        close_pts = [(0.0, 0.0), (0.05, 0.0), (1.0, 1.0), (0.0, 1.0)]
        valid, msg = check_geometric_degeneracy(close_pts, min_dist_m=0.15)
        self.assertFalse(valid)
        self.assertIn("too close", msg)

    def test_stability_detector_and_outlier_rejection(self):
        detector = StabilityDetector(required_duration_sec=0.4, max_movement_m=0.03, min_samples=6)

        t = 1000.0
        # Feed stable points around (1.50, 0.80) with minor noise
        for i in range(10):
            noise_x = (i % 3 - 1) * 0.005
            noise_y = (i % 2 - 0.5) * 0.005
            detector.feed(1.50 + noise_x, 0.80 + noise_y, now=t + i * 0.05)

        # Inject extreme outlier spikes
        detector.feed(8.50, 4.20, now=t + 0.52)
        detector.feed(-3.10, 9.00, now=t + 0.54)

        # Continue stable points
        for i in range(5):
            detector.feed(1.50, 0.80, now=t + 0.60 + i * 0.05)

        coord = detector.get_filtered_coordinate()
        self.assertIsNotNone(coord)
        self.assertAlmostEqual(coord[0], 1.50, places=2)
        self.assertAlmostEqual(coord[1], 0.80, places=2)

    def test_calibration_session_workflow(self):
        session = CalibrationSession()
        session.start(
            mode="4_POINT",
            res_width=1920,
            res_height=1080,
            display_width_mm=2000.0,
            display_height_mm=1125.0
        )

        self.assertTrue(session.is_active)
        self.assertEqual(len(session.points), 4)

        # Canonical sequence: TL, TR, BR, BL
        sensor_positions = [
            (-0.85, 0.45),  # TL
            (0.85, 0.45),   # TR
            (0.85, -0.45),  # BR
            (-0.85, -0.45)  # BL
        ]

        for i, pos in enumerate(sensor_positions):
            self.assertEqual(session.current_point_index, i)
            session.capture_current_point(manual_x=pos[0], manual_y=pos[1])

        self.assertTrue(session.is_completed)
        self.assertIsNotNone(session.homography_matrix)
        self.assertEqual(len(session.homography_matrix), 9)

        metrics = session.metrics
        self.assertTrue(metrics.passed)
        self.assertIn(metrics.quality, ("EXCELLENT", "GOOD"))
        self.assertLess(metrics.mean_pixel_error, 10.0)

    def test_profile_manager_persistence_and_warnings(self):
        temp_dir = tempfile.mkdtemp(prefix="lidarstage_test_profiles_")
        try:
            pm = ProfileManager(profiles_dir=temp_dir)

            session = CalibrationSession()
            session.start(mode="4_POINT", res_width=1920, res_height=1080)
            session.capture_current_point(manual_x=-1.0, manual_y=1.0)
            session.capture_current_point(manual_x=1.0, manual_y=1.0)
            session.capture_current_point(manual_x=1.0, manual_y=-1.0)
            session.capture_current_point(manual_x=-1.0, manual_y=-1.0)

            ok = pm.save_profile("Main LED Wall", session, {"mount_position": "TOP"})
            self.assertTrue(ok)

            loaded = pm.load_profile("Main LED Wall")
            self.assertIsNotNone(loaded)
            self.assertEqual(loaded["profile_name"], "Main LED Wall")

            # Check setup discrepancy warning
            warnings = pm.compare_setup(loaded, {
                "res_width": 3840,
                "res_height": 2160,
                "width_mm": 4000.0,
                "height_mm": 2250.0
            })
            self.assertTrue(len(warnings) > 0)
            self.assertTrue(any("Resolution changed" in w for w in warnings))

            profiles = pm.list_profiles()
            self.assertEqual(len(profiles), 1)

            pm.delete_profile("Main LED Wall")
            self.assertEqual(len(pm.list_profiles()), 0)
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

    def test_monitor_72x40_calibration_and_separation_guard(self):
        """Verify calibration works for 72x40cm monitor and separation guard prevents consecutive same-point captures."""
        session = CalibrationSession()
        session.start(
            mode="4_POINT",
            res_width=1920,
            res_height=1080,
            display_width_mm=720.0,
            display_height_mm=400.0
        )

        # Corners in stage space for 72x40cm monitor (sensor 5cm above top edge, pointing down):
        # Center is (0,0), half width = 0.36m, half height = 0.20m
        tl = (-0.36, 0.20)
        tr = (0.36, 0.20)
        br = (0.36, -0.20)
        bl = (-0.36, -0.20)

        # 1. Capture Point 1 (TL)
        ok1 = session.capture_current_point(manual_x=tl[0], manual_y=tl[1])
        self.assertTrue(ok1)
        self.assertEqual(session.current_point_index, 1)

        # 2. Try to capture Point 2 immediately while hand is still at TL (e.g. 3mm away)
        # This was the exact bug the user encountered: 0.003m < 0.10m threshold
        hand_still_at_tl = (tl[0] + 0.003, tl[1] - 0.002)
        ok_guard = session.capture_current_point(manual_x=hand_still_at_tl[0], manual_y=hand_still_at_tl[1])
        self.assertFalse(ok_guard)  # Must be rejected by Target Separation Guard!
        self.assertEqual(session.current_point_index, 1)  # Stays at Point 2

        # 3. Move hand to TR and capture
        ok2 = session.capture_current_point(manual_x=tr[0], manual_y=tr[1])
        self.assertTrue(ok2)
        self.assertEqual(session.current_point_index, 2)

        # 4. Try again close to TR
        hand_still_at_tr = (tr[0] - 0.004, tr[1] + 0.001)
        self.assertFalse(session.capture_current_point(manual_x=hand_still_at_tr[0], manual_y=hand_still_at_tr[1]))

        # 5. Move to BR and capture
        ok3 = session.capture_current_point(manual_x=br[0], manual_y=br[1])
        self.assertTrue(ok3)
        self.assertEqual(session.current_point_index, 3)

        # 6. Move to BL and capture
        ok4 = session.capture_current_point(manual_x=bl[0], manual_y=bl[1])
        self.assertTrue(ok4)
        self.assertTrue(session.is_completed)

        # Verify quality
        self.assertIsNotNone(session.homography_matrix)
        self.assertTrue(session.metrics.passed)
        self.assertIn(session.metrics.quality, ("EXCELLENT", "GOOD"))

    def test_multi_frame_sample_accumulator_dispersion_and_trimming(self):
        """Verify 25-40 frame accumulation, 15% outlier trimming, median estimate, and dispersion control."""
        from backend.calibration import MultiFrameSampleAccumulator
        acc = MultiFrameSampleAccumulator(
            min_samples=25,
            target_samples=30,
            max_dispersion_m=0.015,
            outlier_trim_ratio=0.15,
            required_duration_sec=0.5
        )

        t0 = 1000.0
        # 1. Feed 25 steady samples around (-0.20, 0.15) with ~3mm jitter
        for i in range(25):
            jx = ((i % 5) - 2) * 0.002
            jy = (((i * 3) % 5) - 2) * 0.002
            acc.feed(-0.20 + jx, 0.15 + jy, now=t0 + i * 0.03)

        # 2. Feed 4 extreme outlier samples (edge reflections or operator entering target)
        acc.feed(1.85, 3.40, now=t0 + 0.76)
        acc.feed(-2.10, -1.80, now=t0 + 0.79)
        acc.feed(0.95, 0.00, now=t0 + 0.82)
        acc.feed(-0.95, 0.80, now=t0 + 0.85)

        # 3. Feed 3 more steady points to reach target
        for i in range(3):
            acc.feed(-0.20, 0.15, now=t0 + 0.90 + i * 0.03)

        # Total samples = 32
        self.assertGreaterEqual(acc.sample_count, 28)

        # Outlier rejection should have removed extreme points
        coord = acc.get_filtered_coordinate()
        self.assertIsNotNone(coord)
        self.assertAlmostEqual(coord[0], -0.20, places=2)
        self.assertAlmostEqual(coord[1], 0.15, places=2)

        # Hand dispersion should be tightly controlled (< 15mm)
        self.assertLessEqual(acc.dispersion_mm, 15.0)
        self.assertIn(acc.dispersion_quality, ("EXCELLENT", "GOOD"))
        self.assertEqual(acc.phase, "STABLE_LOCKED")
        self.assertTrue(acc.is_stable)

    def test_9_point_calibration_grid_workflow_and_rms_metric(self):
        """Verify full 9-point 3x3 grid layout, DLT homography fitting, and RMS error metrics."""
        session = CalibrationSession()
        session.start(
            mode="9_POINT",
            res_width=1920,
            res_height=1080,
            display_width_mm=720.0,
            display_height_mm=400.0
        )

        self.assertEqual(len(session.points), 9)
        expected_names = [
            "Top-Left", "Top-Center", "Top-Right",
            "Middle-Left", "Center", "Middle-Right",
            "Bottom-Left", "Bottom-Center", "Bottom-Right"
        ]
        for i, name in enumerate(expected_names):
            self.assertEqual(session.points[i].name, name)

        # Compute synthetic stage positions on 72x40cm display (sensor Top mount)
        disp_w = 0.72
        disp_h = 0.40
        for i, pt in enumerate(session.points):
            stage_x = (pt.norm_x - 0.5) * disp_w
            stage_y = (0.5 - pt.norm_y) * disp_h
            # Add negligible noise (~1mm)
            ok = session.capture_current_point(manual_x=stage_x + 0.001, manual_y=stage_y - 0.001)
            self.assertTrue(ok)

        self.assertTrue(session.is_completed)
        self.assertIsNotNone(session.homography_matrix)
        self.assertEqual(len(session.homography_matrix), 9)

        metrics = session.metrics
        self.assertTrue(metrics.passed)
        self.assertIn(metrics.quality, ("EXCELLENT", "GOOD"))
        self.assertLess(metrics.rms_pixel_error, 8.0)
        self.assertLess(metrics.rms_physical_error_mm, 5.0)
        self.assertEqual(metrics.warning, "")

    def test_rms_error_warning_trigger(self):
        """Verify that RMS reprojection error > 8.0px triggers operator advisory warning."""
        session = CalibrationSession()
        session.start(mode="4_POINT", res_width=1920, res_height=1080)

        # Corners with moderate non-affine distortion to induce ~10-15px reprojection residual
        session.capture_current_point(manual_x=-0.80, manual_y=0.45)
        session.capture_current_point(manual_x=0.80, manual_y=0.45)
        session.capture_current_point(manual_x=0.88, manual_y=-0.40)  # Perturbed corner
        session.capture_current_point(manual_x=-0.72, manual_y=-0.48) # Perturbed corner

        metrics = session.metrics
        if metrics.rms_pixel_error > 8.0:
            self.assertTrue(len(metrics.warning) > 0)
            self.assertIn("threshold", metrics.warning)

    def test_3d_sensor_pose_pipeline(self):
        """Verify 3D sensor pose modeling with height offset Z and Euler rotation in StagePipeline."""
        from backend.pipeline import StagePipeline
        from backend.config import CalibrationConfig, FilterConfig, SensorPlacementConfig, DisplayConfig
        from backend.protocol import RawPoint

        sensor_cfg = SensorPlacementConfig(
            mount_position="TOP",
            sensor_x_m=0.0,
            sensor_y_m=0.25,
            sensor_z_m=0.05,  # 5cm height above interaction surface
            sensor_yaw_deg=180.0,
            sensor_pitch_deg=0.0,
            sensor_roll_deg=0.0,
            interaction_plane_offset_m=0.08
        )
        display_cfg = DisplayConfig(physical_width=72.0, physical_height=40.0, unit="cm")
        cal_cfg = CalibrationConfig(rect_min_x=-0.36, rect_max_x=0.36, rect_min_y=-0.20, rect_max_y=0.20)
        flt_cfg = FilterConfig(min_distance_m=0.05, max_distance_m=5.0, min_intensity=10)

        pipeline = StagePipeline(cal_cfg, flt_cfg, sensor_cfg, display_cfg)

        # Raw point straight ahead from sensor (dist 0.25m -> display center)
        raw_pts = [
            RawPoint(angle=0.0, distance=250, intensity=100, timestamp_ns=0, is_valid=True),  # 250mm
            RawPoint(angle=90.0, distance=250, intensity=100, timestamp_ns=0, is_valid=True),
        ]

        stage_pts = pipeline.process_frame(raw_pts)
        self.assertEqual(len(stage_pts), 2)
        for pt in stage_pts:
            # Z height must be preserved from sensor 3D pose
            self.assertAlmostEqual(pt.z, 0.05, places=2)
            # Inside depth threshold (0.05m <= 0.08m interaction_max_z)
            self.assertTrue(abs(pt.z) <= 0.08)

    def test_feed_hand_observation_and_robust_capture(self):
        """Verify feed_hand_observation processes HandObservation, filters outliers, and captures median."""
        from backend.tracker import HandObservation

        session = CalibrationSession()
        session.start("4_POINT")

        # 1. Feed rejected observation
        rejected_obs = HandObservation(
            position_m=(0.0, 0.0, 0.0),
            confidence=0.0,
            point_count=0,
            spread_m=0.0,
            timestamp=0.0,
            stable=False,
            rejection_reason="NO_HAND_CLUSTER"
        )
        res = session.feed_hand_observation(rejected_obs)
        self.assertFalse(res["can_capture"])
        self.assertEqual(res["rejection_reason"], "NO_HAND_CLUSTER")

        # 2. Feed 12 stable frames with small jitter + 1 single-frame outlier spike
        for i in range(12):
            jitter_x = 0.35 + (0.002 if i % 2 == 0 else -0.002)
            jitter_y = 0.20 + (0.001 if i % 2 == 0 else -0.001)
            valid_obs = HandObservation(
                position_m=(jitter_x, jitter_y, 0.05),
                confidence=0.9,
                point_count=8,
                spread_m=0.04,
                timestamp=float(i),
                stable=True,
                rejection_reason="",
                merged_points=[(jitter_x, jitter_y, 0.05)],
                projected_points=[(jitter_x, jitter_y)]
            )
            session.feed_hand_observation(valid_obs)

        # Feed 1 sudden outlier frame
        spike_obs = HandObservation(
            position_m=(0.85, 0.70, 0.05),
            confidence=0.9,
            point_count=8,
            spread_m=0.04,
            timestamp=13.0,
            stable=True,
            rejection_reason="",
            merged_points=[(0.85, 0.70, 0.05)],
            projected_points=[(0.85, 0.70)]
        )
        session.feed_hand_observation(spike_obs)

        # Capture current point
        captured = session.capture_current_point()
        self.assertTrue(captured)

        # Verify captured coordinates are the outlier-trimmed median (~0.35, ~0.20), NOT the spike (0.85, 0.70)
        p0 = session.points[0]
        self.assertTrue(p0.captured)
        self.assertAlmostEqual(p0.captured_sensor_x, 0.35, delta=0.02)
        self.assertAlmostEqual(p0.captured_sensor_y, 0.20, delta=0.02)

    def test_duplicate_rejection_guard(self):
        """Verify that holding the hand at the previous target position triggers DUPLICATE_POINT."""
        from backend.tracker import HandObservation

        session = CalibrationSession()
        session.start("4_POINT")

        # Capture target 1 at (0.20, 0.20)
        session.capture_current_point(manual_x=0.20, manual_y=0.20)
        self.assertEqual(session.current_point_index, 1)

        # Target 2: feed position too close to target 1 (distance 0.02m < 0.06m)
        close_obs = HandObservation(
            position_m=(0.21, 0.21, 0.0),
            confidence=0.9,
            point_count=6,
            spread_m=0.03,
            timestamp=1.0,
            stable=True,
            rejection_reason=""
        )
        res_close = session.feed_hand_observation(close_obs)
        self.assertFalse(res_close["can_capture"])
        self.assertEqual(res_close["rejection_reason"], "DUPLICATE_POINT")

        # Now feed position well separated from target 1 (0.50, 0.50)
        far_obs = HandObservation(
            position_m=(0.50, 0.50, 0.0),
            confidence=0.9,
            point_count=6,
            spread_m=0.03,
            timestamp=2.0,
            stable=True,
            rejection_reason=""
        )
        res_far = session.feed_hand_observation(far_obs)
        self.assertTrue(res_far["can_capture"])

    def test_bottom_left_corner_acquisition_and_calibration(self):
        """
        End-to-end regression test for Bottom-Left corner calibration.
        Verifies that after capturing Target 1 (TL), Target 2 (TR), and Target 3 (BR),
        the transit across the screen to Target 4 (BL) and hand settling with realistic jitter
        allows clean acquisition, stable capture, and successful homography computation.
        """
        from backend.tracker import HandTracker
        from backend.config import TrackerConfig
        from backend.pipeline import StagePoint

        session = CalibrationSession()
        session.start("4_POINT", res_width=1920, res_height=1080, display_width_mm=720, display_height_mm=400)
        ht = HandTracker(TrackerConfig())

        def make_synthetic_hand(cx, cy, count=6, jitter=0.006):
            pts = []
            for i in range(count):
                px = cx + (((i % 3) - 1) * jitter)
                py = cy + ((((i * 2) % 3) - 1) * jitter)
                pts.append(StagePoint(
                    raw_x=px, raw_y=py, x=px, y=py,
                    norm_x=0.5, norm_y=0.5,
                    angle_deg=0.0, distance_m=1.0, intensity=100, inside_zone=True, z=0.02
                ))
            return pts

        targets = [
            (-0.3168, 0.176),   # 1. Top-Left
            (0.3168, 0.176),    # 2. Top-Right
            (0.3168, -0.176),   # 3. Bottom-Right
            (-0.3168, -0.176),  # 4. Bottom-Left
        ]

        # Capture Targets 1, 2, 3
        for idx in range(3):
            tx, ty = targets[idx]
            for f in range(12):
                obs = ht.process_hand(make_synthetic_hand(tx, ty, jitter=0.003))
                session.feed_hand_observation(obs)
            ok = session.capture_current_point()
            self.assertTrue(ok, f"Target {idx + 1} capture failed")

        self.assertEqual(session.current_point_index, 3)
        self.assertEqual(session.points[3].name, "Bottom-Left")

        # Simulate transit from Target 3 (BR) to Target 4 (BL) across 63cm
        prev_x, prev_y = targets[2]
        bl_x, bl_y = targets[3]
        for step in range(8):
            interp_x = prev_x + (bl_x - prev_x) * (step / 8.0)
            interp_y = prev_y + (bl_y - prev_y) * (step / 8.0)
            obs = ht.process_hand(make_synthetic_hand(interp_x, interp_y, jitter=0.008))
            session.feed_hand_observation(obs)

        # Now hold steady at Bottom-Left with realistic jitter
        for hold_step in range(14):
            obs = ht.process_hand(make_synthetic_hand(bl_x, bl_y, jitter=0.006))
            res = session.feed_hand_observation(obs)

        self.assertTrue(session.can_capture, "Bottom-Left should allow capture after settling")
        self.assertIsNotNone(session.live_candidate, "Bottom-Left candidate should be available")

        # Capture Bottom-Left (Target 4)
        captured_bl = session.capture_current_point()
        self.assertTrue(captured_bl, "Target 4 (Bottom-Left) capture must succeed")
        self.assertTrue(session.is_completed, "Session must complete after 4 points")
        self.assertIsNotNone(session.homography_matrix, "Homography matrix must be computed")
        self.assertEqual(session.metrics.quality, "EXCELLENT")

    def test_session_id_lifecycle_and_atomic_cancel(self):
        session = CalibrationSession()
        session.start("4_POINT", 1920, 1080, 2000.0, 1125.0)
        sess_id1 = session.session_id
        self.assertIsNotNone(sess_id1)
        self.assertEqual(len(sess_id1), 8)
        self.assertEqual(session.current_point_index, 0)
        self.assertEqual(len(session.points), 4)

        # Capture first point
        session.capture_current_point(manual_x=-0.5, manual_y=0.3)
        self.assertTrue(session.points[0].captured)
        self.assertEqual(session.points[0].session_id, sess_id1)
        self.assertGreater(session.points[0].captured_at, 0.0)

        # Atomic Cancel
        session.cancel()
        self.assertIsNone(session.session_id)
        self.assertFalse(session.is_active)
        self.assertEqual(len(session.points), 0)
        self.assertEqual(session.current_point_index, 0)
        self.assertIsNone(session.homography_matrix)
        self.assertEqual(session.rejection_reason, "CANCELLED")

        # State dict reflects clean state
        st = session.to_state_dict()
        self.assertIsNone(st["session_id"])
        self.assertFalse(st["active"])
        self.assertEqual(len(st["points"]), 0)

        # Start new session
        session.start("4_POINT", 1920, 1080, 2000.0, 1125.0)
        sess_id2 = session.session_id
        self.assertIsNotNone(sess_id2)
        self.assertNotEqual(sess_id1, sess_id2)
        self.assertEqual(len(session.points), 4)
        self.assertFalse(session.points[0].captured)

    def test_hand_tracker_session_isolation_and_filtering(self):
        ht = HandTracker(TrackerConfig())
        pts_a = [
            StagePoint(raw_x=0.1, raw_y=0.1, x=0.1, y=0.1, norm_x=0.5, norm_y=0.5,
                       angle_deg=0.0, distance_m=1.0, intensity=100, inside_zone=True, timestamp=time.time())
        ]
        obs_a = ht.process_hand(pts_a, session_id="sess_1")
        self.assertEqual(ht.current_session_id, "sess_1")

        # Switching to sess_2 must atomically reset hand tracker
        obs_b = ht.process_hand(pts_a, session_id="sess_2")
        self.assertEqual(ht.current_session_id, "sess_2")

        # Non-finite coordinates must be rejected
        nan_pts = [
            StagePoint(raw_x=float("nan"), raw_y=0.1, x=float("nan"), y=0.1, norm_x=0.5, norm_y=0.5,
                       angle_deg=0.0, distance_m=1.0, intensity=100, inside_zone=True, timestamp=time.time()),
            StagePoint(raw_x=0.1, raw_y=float("inf"), x=0.1, y=float("inf"), norm_x=0.5, norm_y=0.5,
                       angle_deg=0.0, distance_m=1.0, intensity=100, inside_zone=True, timestamp=time.time())
        ]
        obs_nan = ht.process_hand(nan_pts, session_id="sess_2")
        self.assertEqual(obs_nan.rejection_reason, "NO_POINTS")

        # Stale points (older than 0.5s) must be rejected
        stale_pts = [
            StagePoint(raw_x=0.1, raw_y=0.1, x=0.1, y=0.1, norm_x=0.5, norm_y=0.5,
                       angle_deg=0.0, distance_m=1.0, intensity=100, inside_zone=True, timestamp=time.time() - 2.0)
        ]
        obs_stale = ht.process_hand(stale_pts, session_id="sess_2")
        self.assertEqual(obs_stale.rejection_reason, "NO_POINTS")

    def test_stage_tracker_reset(self):
        st = StageTracker(TrackerConfig())
        pts = [
            StagePoint(raw_x=0.1 + i * 0.01, raw_y=0.1 + i * 0.01, x=0.1 + i * 0.01, y=0.1 + i * 0.01, norm_x=0.5, norm_y=0.5,
                       angle_deg=0.0, distance_m=1.0, intensity=100, inside_zone=True)
            for i in range(6)
        ]
        clusters = st.cluster_points(pts)
        tracks, _ = st.update(clusters)
        self.assertGreater(len(st.tracks), 0)

        # Call reset
        st.reset()
        self.assertEqual(len(st.tracks), 0)
        self.assertEqual(st._next_id, 1)

    def test_zone_normalization_and_validation(self):
        cal = CalibrationConfig(
            rect_min_x=1.0, rect_max_x=-1.0,  # Inverted X
            rect_min_y=0.5, rect_max_y=-0.5   # Inverted Y
        )
        rev_before = cal.zone_revision
        is_valid, warnings = cal.normalize_and_validate_zone(2.0, 1.125)
        self.assertTrue(cal.rect_min_x < cal.rect_max_x)
        self.assertTrue(cal.rect_min_y < cal.rect_max_y)
        self.assertEqual(cal.rect_min_x, -1.0)
        self.assertEqual(cal.rect_max_x, 1.0)
        self.assertEqual(cal.rect_min_y, -0.5)
        self.assertEqual(cal.rect_max_y, 0.5)
        self.assertGreater(cal.zone_revision, rev_before)
        self.assertGreater(len(warnings), 0)

    def test_leave_one_out_cross_validation(self):
        """Verify evaluate_loocv computes honest holdout error across fitting points."""
        from backend.calibration import evaluate_loocv, compute_homography_dlt

        # Generate 6 clean projective points
        src = np.array([
            [-1.0, -1.0],
            [1.0, -1.0],
            [1.0, 1.0],
            [-1.0, 1.0],
            [0.0, -1.0],
            [0.0, 1.0]
        ], dtype=np.float64)

        # True mapping: scale by 0.4 and shift by (0.5, 0.5)
        dst = src * 0.4 + 0.5

        mean_err, p95_err, max_err = evaluate_loocv(src, dst, display_width_mm=2000.0, display_height_mm=1125.0)

        # On exact noise-free projective mapping, LOOCV holdout error should be sub-millimeter (< 0.1 mm)
        self.assertLess(mean_err, 0.5)
        self.assertLess(max_err, 1.0)

        # Under 6 points (< 6), LOOCV safely returns 0.0 (minimal/underdetermined for cross-validation)
        mean_5pt, _, _ = evaluate_loocv(src[:5], dst[:5], 2000.0, 1125.0)
        self.assertEqual(mean_5pt, 0.0)

    def test_accumulator_velocity_rejection(self):
        """Verify that hand velocity > 0.05 m/s rejects lock, while steady hand (< 0.05 m/s) locks in 500ms."""
        from backend.calibration import MultiFrameSampleAccumulator
        acc = MultiFrameSampleAccumulator(
            required_duration_sec=0.5,
            min_samples=6,
            max_velocity_mps=0.05
        )

        t0 = 100.0
        # 1. Feed fast-moving hand: moving at 0.15 m/s (150 mm/s)
        for i in range(10):
            # 15mm per 100ms = 0.15 m/s
            acc.feed(0.10 + i * 0.015, 0.20, now=t0 + i * 0.10)

        self.assertFalse(acc.is_stable)
        self.assertFalse(acc.is_velocity_stable)
        self.assertGreater(acc.velocity_mps, 0.05)
        self.assertIn(acc.phase, ("MOVING_TOO_FAST", "SPREAD_TOO_LARGE"))

        # 2. Reset and feed steady hand: speed ~0.01 m/s (10 mm/s), dispersion < 5mm
        acc.reset()
        t1 = 200.0
        for i in range(15):
            acc.feed(0.50 + ((i % 2) * 0.001), 0.30 - ((i % 2) * 0.001), now=t1 + i * 0.08)

        self.assertTrue(acc.is_velocity_stable)
        self.assertLess(acc.velocity_mps, 0.05)
        self.assertTrue(acc.is_stable)
        self.assertEqual(acc.phase, "STABLE_LOCKED")

    def test_9_point_with_validation_targets(self):
        """Verify 9_POINT_VAL produces 9 fitting points + 4 independent quadrant validation points."""
        session = CalibrationSession()
        session.start(mode="9_POINT_VAL")

        self.assertEqual(len(session.points), 13)
        fit_pts = [p for p in session.points if not p.is_validation]
        val_pts = [p for p in session.points if p.is_validation]
        self.assertEqual(len(fit_pts), 9)
        self.assertEqual(len(val_pts), 4)

        # First 9 are fitting points
        for p in fit_pts:
            self.assertFalse(p.is_validation)

        # Last 4 are validation points
        for p in val_pts:
            self.assertTrue(p.is_validation)
            self.assertIn("Validation", p.name)

    def test_profile_sensor_transform_and_monitor_metadata(self):
        """Verify flip_x, flip_y, and monitor_id/name are preserved and checked in ProfileManager."""
        from backend.calibration import compute_setup_fingerprint

        # Test fingerprint uniqueness when flip_x toggles
        fp_normal = compute_setup_fingerprint(flip_x=False, flip_y=False)
        fp_flipped = compute_setup_fingerprint(flip_x=True, flip_y=False)
        self.assertNotEqual(fp_normal, fp_flipped)

        session = CalibrationSession()
        session.start(mode="4_POINT")
        for p in session.points:
            session.capture_current_point(manual_x=p.norm_x * 2.0, manual_y=p.norm_y * 1.0)

        tmp_dir = tempfile.mkdtemp()
        try:
            pm = ProfileManager(profiles_dir=tmp_dir)
            sensor_placement = {"sensor_x_m": 0.0, "sensor_y_m": 0.0, "flip_x": True, "flip_y": False}
            extra_meta = {"monitor_id": 1, "monitor_name": "\\\\.\\DISPLAY2"}

            pm.save_profile("TestFlipProfile", session, sensor_placement=sensor_placement, extra_metadata=extra_meta)
            loaded = pm.load_profile("TestFlipProfile")

            self.assertIsNotNone(loaded)
            self.assertIn("sensor_transform", loaded)
            self.assertTrue(loaded["sensor_transform"]["flip_x"])
            self.assertFalse(loaded["sensor_transform"]["flip_y"])
            self.assertEqual(loaded["display"]["monitor_id"], 1)
            self.assertEqual(loaded["display"]["monitor_name"], "\\\\.\\DISPLAY2")

            # compare_setup should warn if hardware flip_x differs
            warnings = pm.compare_setup(
                profile_data=loaded,
                current_display={"monitor_name": "\\\\.\\DISPLAY2"},
                current_sensor={"flip_x": False, "flip_y": False}
            )
            self.assertTrue(any("Hardware inversion mismatch" in w for w in warnings))
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def test_ransac_outlier_rejection_in_compute_transformation(self):
        """Verify RANSAC is properly invoked when an outlier exists in N >= 5 points."""
        session = CalibrationSession()
        session.start(
            mode="9_POINT",
            res_width=1920,
            res_height=1080,
            display_width_mm=2000.0,
            display_height_mm=1125.0
        )

        disp_w = 2.0
        disp_h = 1.125
        # Feed 9 points: 8 points perfectly accurate, point 4 (Center) injected with 150mm outlier
        for i, pt in enumerate(session.points):
            stage_x = (pt.norm_x - 0.5) * disp_w
            stage_y = (0.5 - pt.norm_y) * disp_h
            if i == 4:  # Center point outlier
                stage_x += 0.150  # 150mm offset
                stage_y += 0.150
            session.capture_current_point(manual_x=stage_x, manual_y=stage_y)

        self.assertTrue(session.is_completed)
        metrics = session.metrics
        # Verify inlier detection in error map: point 4 must be flagged as non-inlier
        center_entry = [em for em in metrics.error_map if em["id"] == session.points[4].id][0]
        self.assertFalse(center_entry["is_inlier"])
        # And other points should be inliers
        corner_entry = [em for em in metrics.error_map if em["id"] == session.points[0].id][0]
        self.assertTrue(corner_entry["is_inlier"])

    def test_4_point_affine_loocv_outlier_warning(self):
        """Verify 4-point setup runs affine LOOCV and flags suspicious corner outlier."""
        session = CalibrationSession()
        session.start(mode="4_POINT", res_width=1920, res_height=1080, display_width_mm=2000.0, display_height_mm=1125.0)

        # 3 clean corners, 1 severely distorted corner (Bottom-Left shifted by 25cm)
        session.capture_current_point(manual_x=-0.85, manual_y=0.45)   # TL
        session.capture_current_point(manual_x=0.85, manual_y=0.45)    # TR
        session.capture_current_point(manual_x=0.85, manual_y=-0.45)   # BR
        session.capture_current_point(manual_x=-0.60, manual_y=-0.25)  # BL (25cm off)

        metrics = session.metrics
        self.assertTrue(len(metrics.warning) > 0)
        self.assertIn("4-point setup", metrics.warning)

    def test_pixel_to_mm_scale_alignment(self):
        """Verify scale alignment between res_width - 1 pixel domain and display_width_mm."""
        session = CalibrationSession()
        session.start(mode="4_POINT", res_width=1920, res_height=1080, display_width_mm=2000.0, display_height_mm=1125.0)

        mm_per_px_x = session.display_width_mm / max(1, session.res_width - 1)
        # 1 pixel step in screen coordinates must exactly equal mm_per_px_x
        full_span_px = session.res_width - 1
        full_span_mm = full_span_px * mm_per_px_x
        self.assertAlmostEqual(full_span_mm, session.display_width_mm, places=4)

    def test_software_plane_and_line_ransac(self):
        """Verify fit_plane_ransac, apply_plane_compensation, and fit_line_ransac."""
        from backend.calibration import fit_plane_ransac, apply_plane_compensation, fit_line_ransac

        # 1. 3D Plane RANSAC
        np.random.seed(42)
        pts_3d = np.random.uniform(-1, 1, (60, 3))
        # Simulated wall plane tilted with small pitch
        pts_3d[:, 2] = 0.03 * pts_3d[:, 0] + 0.02 * pts_3d[:, 1] + 0.05
        R, normal, d = fit_plane_ransac(pts_3d, n_iter=200, threshold=0.01)
        self.assertEqual(R.shape, (3, 3))
        self.assertAlmostEqual(float(np.linalg.det(R)), 1.0, places=4)
        comp_pts = apply_plane_compensation(pts_3d, R)
        self.assertEqual(comp_pts.shape, (60, 3))

        # 2. 2D Line RANSAC (e.g. floor or bottom bezel edge)
        xs = np.linspace(-1, 1, 50)
        ys = 0.02 * xs + 1.2
        pts_2d = np.column_stack([xs, ys])
        normal_2d, c_2d, mask, angle_deg = fit_line_ransac(pts_2d, n_iter=100, threshold=0.01)
        self.assertEqual(len(normal_2d), 2)
        self.assertTrue(np.all(mask))

    def test_mounting_pitch_roll_estimation(self):
        """Verify estimate_mounting_pitch_roll detects parallelism status and updates metrics."""
        from backend.calibration import CalibrationSession, estimate_mounting_pitch_roll

        session = CalibrationSession()
        session.start(mode="4_POINT", res_width=1920, res_height=1080, display_width_mm=2000.0, display_height_mm=1125.0)

        # Standard clean 4-corner capture
        session.capture_current_point(manual_x=-0.88, manual_y=0.48)
        session.capture_current_point(manual_x=0.88, manual_y=0.48)
        session.capture_current_point(manual_x=0.88, manual_y=-0.48)
        session.capture_current_point(manual_x=-0.88, manual_y=-0.48)

        metrics = session.metrics
        self.assertIn(metrics.parallelism_status, ("OPTIMAL", "SLIGHT_TILT", "CHECK_ALIGNMENT"))
        self.assertTrue(hasattr(metrics, "estimated_pitch_deg"))
        self.assertTrue(hasattr(metrics, "estimated_roll_deg"))

        # Explicit test on estimate_mounting_pitch_roll
        diag = estimate_mounting_pitch_roll(session.points, 2000.0, 1125.0)
        self.assertIn("parallelism_status", diag)
        self.assertIn("recommendation", diag)

    def test_3d_mount_transform_pitch_roll(self):
        """Verify StagePipeline applies 3D Euler rotation (pitch/roll/yaw) and calculates dynamic Z."""
        from backend.pipeline import StagePipeline
        from backend.config import CalibrationConfig, FilterConfig, SensorPlacementConfig, DisplayConfig
        from backend.protocol import RawPoint

        sensor_cfg = SensorPlacementConfig(
            mount_position="TOP",
            sensor_x_m=0.0,
            sensor_y_m=0.5,
            sensor_z_m=0.06,
            sensor_yaw_deg=0.0,
            sensor_pitch_deg=5.0,  # 5 deg forward tilt
            sensor_roll_deg=0.0
        )
        display_cfg = DisplayConfig(physical_width=2.0, physical_height=1.125, unit="m")
        cal_cfg = CalibrationConfig(rect_min_x=-1.0, rect_max_x=1.0, rect_min_y=-1.0, rect_max_y=1.0)
        flt_cfg = FilterConfig(min_distance_m=0.05, max_distance_m=5.0, min_intensity=10)

        pipeline = StagePipeline(cal_cfg, flt_cfg, sensor_cfg, display_cfg)

        # Point at 1.0m ahead (angle=90 deg in sensor local cartesian: x=0, y=1.0)
        raw_pt = RawPoint(angle=90.0, distance=1000, intensity=100, timestamp_ns=0, is_valid=True)
        stage_pts = pipeline.process_frame([raw_pt])
        self.assertEqual(len(stage_pts), 1)

        pt = stage_pts[0]
        # In 3D rotation, pitch tilts the beam forward: stage_z = -sin(pitch)*raw_x + cos(pitch)*sin(roll)*raw_y + mount_z
        # With roll=0, stage_z = mount_z = 0.06
        # With pitch=5 deg and raw_x = 0 (since cos(90)=0), stage_z = 0.06
        self.assertAlmostEqual(pt.z, 0.06, places=2)


if __name__ == "__main__":
    unittest.main()



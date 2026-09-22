"""
Unit tests for AUTO_GRID, MultiFrame Sample Stability, RANSAC Homography, LocalGridWarp, and Setup Fingerprinting.
"""

import unittest
import numpy as np
import tempfile
import os
from backend.calibration import (
    CalibrationSession,
    MultiFrameSampleAccumulator,
    compute_homography_ransac,
    LocalGridWarp,
    compute_setup_fingerprint,
    ProfileManager
)
from backend.config import SensorPlacementConfig, DisplayConfig, CalibrationConfig


class TestAutoGridAndRansac(unittest.TestCase):

    def test_auto_grid_scaling(self):
        # 1. Medium screen (2m x 1.125m)
        session_med = CalibrationSession()
        session_med.start("AUTO_GRID", res_width=1920, res_height=1080, display_width_mm=2000, display_height_mm=1125)
        fit_pts_med = [p for p in session_med.points if not p.is_validation]
        val_pts_med = [p for p in session_med.points if p.is_validation]
        # cols = 3, rows = 3 -> 9 fitting, (3-1)*(3-1) = 4 validation
        self.assertEqual(len(fit_pts_med), 9)
        self.assertEqual(len(val_pts_med), 4)

        # 2. Large wall (6m x 4m)
        session_large = CalibrationSession()
        session_large.start("AUTO_GRID", res_width=3840, res_height=2160, display_width_mm=6000, display_height_mm=4000)
        fit_pts_large = [p for p in session_large.points if not p.is_validation]
        val_pts_large = [p for p in session_large.points if p.is_validation]
        # cols = 7, rows = 5 -> 35 fitting, (7-1)*(5-1) = 24 validation
        self.assertEqual(len(fit_pts_large), 35)
        self.assertEqual(len(val_pts_large), 24)

    def test_multiframe_dispersion_stability(self):
        acc = MultiFrameSampleAccumulator(min_samples=10, max_dispersion_m=0.015)
        t = 100.0

        # Feed 15 steady points centered at (1.0, 2.0) with jitter < 3mm
        for i in range(15):
            jitter_x = 0.002 * (1 if i % 2 == 0 else -1)
            jitter_y = 0.002 * (1 if i % 3 == 0 else -1)
            acc.feed(1.0 + jitter_x, 2.0 + jitter_y, now=t + i * 0.1)

        self.assertTrue(acc.is_stable)
        self.assertEqual(acc.dispersion_quality, "EXCELLENT")
        self.assertLessEqual(acc.dispersion_mm, 8.0)
        self.assertLessEqual(acc.mad_dispersion_mm, 6.0)

        coord = acc.get_filtered_coordinate()
        self.assertIsNotNone(coord)
        self.assertAlmostEqual(coord[0], 1.0, places=2)
        self.assertAlmostEqual(coord[1], 2.0, places=2)

        # Feed erratic shaky samples
        acc_noisy = MultiFrameSampleAccumulator(min_samples=10, max_dispersion_m=0.015)
        for i in range(12):
            noisy_x = 0.050 * (1 if i % 2 == 0 else -1)  # 50mm jitter
            noisy_y = 0.050 * (1 if i % 3 == 0 else -1)
            acc_noisy.feed(1.0 + noisy_x, 2.0 + noisy_y, now=t + i * 0.1)

        self.assertFalse(acc_noisy.is_stable)
        self.assertEqual(acc_noisy.dispersion_quality, "UNSTABLE")

    def test_ransac_homography_outlier_rejection(self):
        # Generate 8 synthetic grid points
        src_pts = np.array([
            [-1.0, -1.0], [0.0, -1.0], [1.0, -1.0],
            [-1.0,  0.0],              [1.0,  0.0],
            [-1.0,  1.0], [0.0,  1.0], [1.0,  1.0],
        ], dtype=np.float64)

        # True mapping: norm_x = (x + 1) / 2, norm_y = (y + 1) / 2
        dst_pts = (src_pts + 1.0) / 2.0

        # Inject 1 bad outlier point at index 4
        src_noisy = np.copy(src_pts)
        dst_noisy = np.copy(dst_pts)
        dst_noisy[4] = [0.9, 0.1]  # Outlier

        H, inlier_mask = compute_homography_ransac(src_noisy, dst_noisy, max_reproj_err=0.03)
        self.assertIsNotNone(H)
        # Outlier at index 4 should be rejected
        self.assertFalse(inlier_mask[4])
        # Inliers should be accepted
        self.assertTrue(inlier_mask[0])
        self.assertTrue(inlier_mask[1])

        # Test transformation with estimated H on an inlier
        pt_test = np.array([-1.0, -1.0, 1.0])
        proj = H @ pt_test
        proj /= proj[2]
        self.assertAlmostEqual(proj[0], 0.0, places=2)
        self.assertAlmostEqual(proj[1], 0.0, places=2)

    def test_local_grid_warp(self):
        # 2 control points with residual vectors
        # At (0.5, 0.5), shift by (+0.02, -0.01)
        # At (0.8, 0.8), shift by (0.0, 0.0)
        coords = [(0.5, 0.5), (0.8, 0.8)]
        residuals = [(0.02, -0.01), (0.0, 0.0)]

        warp = LocalGridWarp(coords, residuals, influence_radius=0.4)
        u_corr, v_corr = warp.apply(0.5, 0.5)

        self.assertAlmostEqual(u_corr, 0.52, places=3)
        self.assertAlmostEqual(v_corr, 0.49, places=3)

        # Far away point should experience zero warp shift
        u_far, v_far = warp.apply(0.05, 0.05)
        self.assertAlmostEqual(u_far, 0.05, places=3)
        self.assertAlmostEqual(v_far, 0.05, places=3)

    def test_profile_fingerprint_and_invalidation(self):
        sensor = SensorPlacementConfig(sensor_x_m=0.0, sensor_y_m=0.0, sensor_yaw_deg=0.0)
        display = DisplayConfig(width=2000, height=1125, resolution_width=1920, resolution_height=1080)

        fp1 = compute_setup_fingerprint(sensor, display)
        self.assertIsInstance(fp1, str)
        self.assertEqual(len(fp1), 16)

        # Same config -> same fingerprint
        fp2 = compute_setup_fingerprint(sensor, display)
        self.assertEqual(fp1, fp2)

        # Changed physical mount rotation -> different fingerprint
        sensor_moved = SensorPlacementConfig(sensor_x_m=0.0, sensor_y_m=0.0, sensor_yaw_deg=15.0)
        fp_moved = compute_setup_fingerprint(sensor_moved, display)
        self.assertNotEqual(fp1, fp_moved)

        # Profile manager validation test
        temp_dir = tempfile.TemporaryDirectory()
        cal = CalibrationConfig(
            homography_matrix=[1, 0, 0, 0, 1, 0, 0, 0, 1],
            calibration_quality="EXCELLENT",
            profile_fingerprint=fp1,
            profile_status="VALID"
        )
        pm = ProfileManager(profiles_dir=temp_dir.name)
        pm.save_profile("Test Venue", cal, sensor, display)

        # Load with exact matching hardware setup
        loaded_cal, status, msg = pm.load_profile("Test Venue", sensor, display)
        self.assertEqual(status, "VALID")

        # Load with altered hardware setup -> INVALIDATED
        loaded_cal_inv, status_inv, msg_inv = pm.load_profile("Test Venue", sensor_moved, display)
        self.assertEqual(status_inv, "INVALIDATED")

        temp_dir.cleanup()


if __name__ == "__main__":
    unittest.main()

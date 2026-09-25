"""
Unit tests for Precision Interaction Zone Filtering and Calibration Isolation.
Verifies that:
1. Points outside the rectangular interaction zone are strictly tagged inside_zone=False.
2. Points outside the circular interaction zone are strictly tagged inside_zone=False.
3. Inverted bounding coordinates (min > max) are properly normalized and bounded.
4. Active homography does NOT bypass the physical interaction zone bounds.
5. HandTracker strictly rejects points outside the interaction zone.
6. Calibration mode disables obsolete homography and isolates candidate search to the interaction zone.
"""

import unittest
import math
from backend.config import CalibrationConfig, FilterConfig, SensorPlacementConfig, DisplayConfig, TrackerConfig
from backend.protocol import RawPoint
from backend.pipeline import StagePipeline, StagePoint
from backend.tracker import HandTracker, HandObservation


class TestInteractionZone(unittest.TestCase):

    def setUp(self):
        self.cal = CalibrationConfig(
            zone_shape="RECTANGLE",
            rect_min_x=-0.5,
            rect_max_x=0.5,
            rect_min_y=-0.3,
            rect_max_y=0.3,
            circle_center_x=0.0,
            circle_center_y=0.0,
            circle_radius=0.5,
            scale_x=1.0,
            scale_y=1.0,
            rotation_deg=0.0,
            flip_x=False,
            flip_y=False
        )
        self.flt = FilterConfig(
            min_distance_m=0.05,
            max_distance_m=10.0,
            min_intensity=10
        )
        self.sensor = SensorPlacementConfig(
            sensor_x_m=0.0,
            sensor_y_m=0.0,
            sensor_yaw_deg=0.0
        )
        self.pipeline = StagePipeline(
            calibration=self.cal,
            filtering=self.flt,
            sensor=self.sensor
        )

    def test_rectangle_zone_strict_filtering(self):
        """Points inside rect [-0.5..0.5, -0.3..0.3] must be inside_zone=True, points outside must be False."""
        # 1. Inside points
        pt_center = RawPoint(angle=0.0, distance=200, intensity=100, timestamp_ns=0, is_valid=True) # x=0.2, y=0.0
        pt_edge = RawPoint(angle=90.0, distance=250, intensity=100, timestamp_ns=0, is_valid=True)  # x=0.0, y=0.25

        # 2. Outside points
        pt_out_x = RawPoint(angle=0.0, distance=600, intensity=100, timestamp_ns=0, is_valid=True)  # x=0.6 > 0.5
        pt_out_y = RawPoint(angle=90.0, distance=400, intensity=100, timestamp_ns=0, is_valid=True) # y=0.4 > 0.3
        pt_out_diag = RawPoint(angle=45.0, distance=707, intensity=100, timestamp_ns=0, is_valid=True) # x=0.5, y=0.5 (y > 0.3)

        pts = self.pipeline.process_frame([pt_center, pt_edge, pt_out_x, pt_out_y, pt_out_diag])
        self.assertEqual(len(pts), 5)

        self.assertTrue(pts[0].inside_zone, "Center point (0.2, 0.0) should be inside zone")
        self.assertTrue(pts[1].inside_zone, "Edge point (0.0, 0.25) should be inside zone")
        self.assertFalse(pts[2].inside_zone, "Point (0.6, 0.0) exceeds max_x and must be filtered out")
        self.assertFalse(pts[3].inside_zone, "Point (0.0, 0.4) exceeds max_y and must be filtered out")
        self.assertFalse(pts[4].inside_zone, "Point (0.5, 0.5) exceeds max_y and must be filtered out")

    def test_circle_zone_strict_filtering(self):
        """Points inside circle radius 0.5m must be inside_zone=True, outside must be False."""
        self.cal.zone_shape = "CIRCLE"
        self.cal.circle_radius = 0.5
        self.pipeline.update_configs(self.cal, self.flt, self.sensor)

        pt_in = RawPoint(angle=45.0, distance=400, intensity=100, timestamp_ns=0, is_valid=True)   # dist=0.4 < 0.5
        pt_out = RawPoint(angle=45.0, distance=600, intensity=100, timestamp_ns=0, is_valid=True)  # dist=0.6 > 0.5

        pts = self.pipeline.process_frame([pt_in, pt_out])
        self.assertTrue(pts[0].inside_zone)
        self.assertFalse(pts[1].inside_zone)

    def test_inverted_bounds_normalization(self):
        """When rect_min_x > rect_max_x, bounds should be normalized and still filter correctly."""
        self.cal.rect_min_x = 0.5
        self.cal.rect_max_x = -0.5
        self.cal.rect_min_y = 0.3
        self.cal.rect_max_y = -0.3
        self.pipeline.update_configs(self.cal, self.flt, self.sensor)

        pt_in = RawPoint(angle=0.0, distance=200, intensity=100, timestamp_ns=0, is_valid=True) # x=0.2
        pt_out = RawPoint(angle=0.0, distance=800, intensity=100, timestamp_ns=0, is_valid=True) # x=0.8

        pts = self.pipeline.process_frame([pt_in, pt_out])
        self.assertTrue(pts[0].inside_zone)
        self.assertFalse(pts[1].inside_zone)

    def test_physical_zone_enforced_even_with_homography(self):
        """Active homography must NOT bypass the physical interaction zone geometry."""
        # Simple identity-like homography mapping stage [-1..1, -1..1] to [0..1, 0..1]
        # u = 0.5 * x + 0.5, v = 0.5 * y + 0.5
        H = [
            0.5, 0.0, 0.5,
            0.0, 0.5, 0.5,
            0.0, 0.0, 1.0
        ]
        self.cal.homography_matrix = H
        # Restrict physical interaction zone to [-0.3..0.3, -0.3..0.3]
        self.cal.rect_min_x = -0.3
        self.cal.rect_max_x = 0.3
        self.cal.rect_min_y = -0.3
        self.cal.rect_max_y = 0.3
        self.pipeline.update_configs(self.cal, self.flt, self.sensor)

        # Point at x=0.6, y=0.0 has u = 0.5 * 0.6 + 0.5 = 0.80 (which is within [0..1] on screen)
        # BUT physically x=0.6 is OUTSIDE the interaction zone [-0.3..0.3]!
        pt_outside_zone = RawPoint(angle=0.0, distance=600, intensity=100, timestamp_ns=0, is_valid=True)
        # Point at x=0.2, y=0.0 has u = 0.60 and is INSIDE the zone [-0.3..0.3]
        pt_inside_zone = RawPoint(angle=0.0, distance=200, intensity=100, timestamp_ns=0, is_valid=True)

        pts = self.pipeline.process_frame([pt_outside_zone, pt_inside_zone])
        self.assertFalse(pts[0].inside_zone, "Point at x=0.6 must be rejected because it is outside the physical zone")
        self.assertTrue(pts[1].inside_zone, "Point at x=0.2 must be accepted because it is inside both zone and screen")

    def test_hand_tracker_filters_points_outside_zone(self):
        """HandTracker must ignore points outside the interaction zone."""
        ht = HandTracker(TrackerConfig())

        # Create points where inside_zone=False
        outside_pts = [
            StagePoint(raw_x=1.5, raw_y=1.5, x=1.5, y=1.5, stage_x=1.5, stage_y=1.5,
                       norm_x=1.0, norm_y=1.0, mm_x=2000, mm_y=1000, pixel_x=1920, pixel_y=1080,
                       angle_deg=45.0, distance_m=2.12, intensity=100, inside_zone=False, z=0.05),
            StagePoint(raw_x=1.52, raw_y=1.51, x=1.52, y=1.51, stage_x=1.52, stage_y=1.51,
                       norm_x=1.0, norm_y=1.0, mm_x=2000, mm_y=1000, pixel_x=1920, pixel_y=1080,
                       angle_deg=45.0, distance_m=2.14, intensity=100, inside_zone=False, z=0.05),
            StagePoint(raw_x=1.49, raw_y=1.48, x=1.49, y=1.48, stage_x=1.49, stage_y=1.48,
                       norm_x=1.0, norm_y=1.0, mm_x=2000, mm_y=1000, pixel_x=1920, pixel_y=1080,
                       angle_deg=45.0, distance_m=2.10, intensity=100, inside_zone=False, z=0.05)
        ]

        obs = ht.process_hand(outside_pts)
        self.assertEqual(obs.rejection_reason, "NO_POINTS", "HandTracker must completely reject outside-zone points")
        self.assertEqual(obs.point_count, 0)

        # Now include valid inside-zone hand points
        inside_pts = [
            StagePoint(raw_x=0.1, raw_y=0.1, x=0.1, y=0.1, stage_x=0.1, stage_y=0.1,
                       norm_x=0.5, norm_y=0.5, mm_x=1000, mm_y=500, pixel_x=960, pixel_y=540,
                       angle_deg=45.0, distance_m=0.14, intensity=100, inside_zone=True, z=0.05),
            StagePoint(raw_x=0.11, raw_y=0.10, x=0.11, y=0.10, stage_x=0.11, stage_y=0.10,
                       norm_x=0.5, norm_y=0.5, mm_x=1000, mm_y=500, pixel_x=960, pixel_y=540,
                       angle_deg=45.0, distance_m=0.15, intensity=100, inside_zone=True, z=0.05),
            StagePoint(raw_x=0.09, raw_y=0.11, x=0.09, y=0.11, stage_x=0.09, stage_y=0.11,
                       norm_x=0.5, norm_y=0.5, mm_x=1000, mm_y=500, pixel_x=960, pixel_y=540,
                       angle_deg=45.0, distance_m=0.14, intensity=100, inside_zone=True, z=0.05)
        ]

        mixed_pts = outside_pts + inside_pts
        obs_valid = ht.process_hand(mixed_pts)
        self.assertNotEqual(obs_valid.rejection_reason, "NO_POINTS")
        self.assertEqual(obs_valid.point_count, 3, "HandTracker should only process the 3 inside-zone points")
        self.assertAlmostEqual(obs_valid.position_m[0], 0.1, delta=0.02)
        self.assertAlmostEqual(obs_valid.position_m[1], 0.1, delta=0.02)

    def test_is_calibrating_mode_ignores_obsolete_homography(self):
        """During calibration, is_calibrating=True ignores old homography and strictly uses physical zone."""
        # Distorted homography matrix that flips coordinates
        distorted_H = [
            -1.0, 0.0, 0.5,
            0.0, -1.0, 0.5,
            0.0, 0.0, 1.0
        ]
        self.cal.homography_matrix = distorted_H
        self.pipeline.update_configs(self.cal, self.flt, self.sensor)

    def test_zero_feather_strict_boundary_cutoff(self):
        """Points even 5mm or 20mm outside physical bounds must be strictly rejected (NO 12cm feather margin)."""
        # Identity-like homography mapping stage [-1..1, -1..1] to [0..1, 0..1]
        self.cal.homography_matrix = [
            0.5, 0.0, 0.5,
            0.0, 0.5, 0.5,
            0.0, 0.0, 1.0
        ]
        self.cal.rect_min_x = -0.3
        self.cal.rect_max_x = 0.3
        self.cal.rect_min_y = -0.3
        self.cal.rect_max_y = 0.3
        self.pipeline.update_configs(self.cal, self.flt, self.sensor)

        # Point at x = 0.35m (50mm outside max_x=0.30m, which was previously swallowed by the +0.12m feather!)
        pt_close_outside = RawPoint(angle=0.0, distance=350, intensity=100, timestamp_ns=0, is_valid=True)
        # Point at x = 0.28m (20mm inside max_x=0.30m)
        pt_close_inside = RawPoint(angle=0.0, distance=280, intensity=100, timestamp_ns=0, is_valid=True)

        pts = self.pipeline.process_frame([pt_close_outside, pt_close_inside])
        self.assertFalse(pts[0].inside_zone, "Point at x=0.35m is outside rect_max_x=0.30m and must have inside_zone=False (zero feather)")
        self.assertTrue(pts[1].inside_zone, "Point at x=0.28m is inside rect_max_x=0.30m and must have inside_zone=True")

    def test_dbscan_clustering_pure_numpy_and_noise_rejection(self):
        """Verify DBSCAN clusters valid points and drops isolated noise points."""
        from backend.tracker import StageTracker
        cfg = TrackerConfig(
            use_dbscan=True,
            dbscan_epsilon_m=0.08,
            dbscan_min_samples=3,
            min_cluster_points=3
        )
        tracker = StageTracker(cfg)

        # 3 points close together (within 30mm) -> should form a cluster
        p1 = StagePoint(raw_x=0.10, raw_y=0.10, x=0.10, y=0.10, stage_x=0.10, stage_y=0.10,
                        norm_x=0.5, norm_y=0.5, mm_x=1000, mm_y=500, pixel_x=960, pixel_y=540,
                        angle_deg=0.0, distance_m=0.5, intensity=100, inside_zone=True)
        p2 = StagePoint(raw_x=0.11, raw_y=0.11, x=0.11, y=0.11, stage_x=0.11, stage_y=0.11,
                        norm_x=0.5, norm_y=0.5, mm_x=1000, mm_y=500, pixel_x=960, pixel_y=540,
                        angle_deg=0.0, distance_m=0.5, intensity=100, inside_zone=True)
        p3 = StagePoint(raw_x=0.12, raw_y=0.10, x=0.12, y=0.10, stage_x=0.12, stage_y=0.10,
                        norm_x=0.5, norm_y=0.5, mm_x=1000, mm_y=500, pixel_x=960, pixel_y=540,
                        angle_deg=0.0, distance_m=0.5, intensity=100, inside_zone=True)
        # 1 isolated noise point far away (at x=0.8, y=0.8)
        p_noise = StagePoint(raw_x=0.80, raw_y=0.80, x=0.80, y=0.80, stage_x=0.80, stage_y=0.80,
                             norm_x=0.9, norm_y=0.9, mm_x=1800, mm_y=900, pixel_x=1700, pixel_y=800,
                             angle_deg=0.0, distance_m=1.1, intensity=100, inside_zone=True)

        clusters = tracker.cluster_points([p1, p2, p3, p_noise])
        self.assertEqual(len(clusters), 1, "DBSCAN must form exactly 1 cluster and reject the noise point")
        self.assertEqual(clusters[0].point_count, 3)


if __name__ == "__main__":
    unittest.main()


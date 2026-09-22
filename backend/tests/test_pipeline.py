"""
Unit tests for Pipeline, Calibration, and Zone Filtering.
"""

import unittest
import math
from backend.config import CalibrationConfig, FilterConfig
from backend.protocol import RawPoint
from backend.pipeline import StagePipeline


class TestPipeline(unittest.TestCase):

    def setUp(self):
        self.cal = CalibrationConfig(
            zone_shape="RECTANGLE",
            rect_min_x=-2.0, rect_max_x=2.0,
            rect_min_y=-2.0, rect_max_y=2.0,
            rotation_deg=0.0,
            scale_x=1.0, scale_y=1.0,
            flip_x=False, flip_y=False
        )
        self.flt = FilterConfig(
            min_distance_m=0.2,
            max_distance_m=8.0,
            min_intensity=10
        )
        self.pipeline = StagePipeline(self.cal, self.flt)

    def test_polar_to_cartesian_and_zone(self):
        # 1. Point at 0 deg (positive X), distance 1.0m (1000mm)
        pt0 = RawPoint(angle=0.0, distance=1000, intensity=100, timestamp_ns=0, is_valid=True)
        # 2. Point at 90 deg (positive Y), distance 1.0m (1000mm)
        pt90 = RawPoint(angle=90.0, distance=1000, intensity=100, timestamp_ns=0, is_valid=True)
        # 3. Point outside zone at 0 deg, distance 5.0m (5000mm)
        pt_out = RawPoint(angle=0.0, distance=5000, intensity=100, timestamp_ns=0, is_valid=True)

        res = self.pipeline.process_frame([pt0, pt90, pt_out])
        self.assertEqual(len(res), 3)

        # pt0 -> x=1.0, y=0.0
        self.assertAlmostEqual(res[0].x, 1.0, places=2)
        self.assertAlmostEqual(res[0].y, 0.0, places=2)
        self.assertTrue(res[0].inside_zone)
        # In [-2..2], x=1.0 maps to (1.0 - (-2)) / 4 = 0.75
        self.assertAlmostEqual(res[0].norm_x, 0.75, places=2)
        self.assertAlmostEqual(res[0].norm_y, 0.50, places=2)

        # pt90 -> x=0.0, y=1.0
        self.assertAlmostEqual(res[1].x, 0.0, places=2)
        self.assertAlmostEqual(res[1].y, 1.0, places=2)
        self.assertTrue(res[1].inside_zone)

        # pt_out -> x=5.0, y=0.0 (outside [-2..2])
        self.assertFalse(res[2].inside_zone)

    def test_rotation_transform(self):
        self.cal.rotation_deg = 90.0
        self.pipeline.update_configs(self.cal, self.flt)

        # Point at 0 deg (x=1, y=0 in polar). Rotated 90 deg counter-clockwise -> x=0, y=1
        pt = RawPoint(angle=0.0, distance=1000, intensity=100, timestamp_ns=0, is_valid=True)
        res = self.pipeline.process_frame([pt])
        self.assertEqual(len(res), 1)
        self.assertAlmostEqual(res[0].x, 0.0, places=2)
        self.assertAlmostEqual(res[0].y, 1.0, places=2)

    def test_circular_zone(self):
        self.cal.zone_shape = "CIRCLE"
        self.cal.circle_radius = 2.0
        self.pipeline.update_configs(self.cal, self.flt)

        pt_in = RawPoint(angle=45.0, distance=1414, intensity=100, timestamp_ns=0, is_valid=True) # ~1.0, 1.0, dist = 1.414 < 2.0
        pt_out = RawPoint(angle=45.0, distance=2500, intensity=100, timestamp_ns=0, is_valid=True)

        res = self.pipeline.process_frame([pt_in, pt_out])
        self.assertTrue(res[0].inside_zone)
        self.assertFalse(res[1].inside_zone)

    def test_noise_filtering(self):
        # Point closer than 0.2m (150mm) should be dropped
        pt_close = RawPoint(angle=0.0, distance=150, intensity=100, timestamp_ns=0, is_valid=True)
        # Point farther than 8.0m (9000mm) should be dropped
        pt_far = RawPoint(angle=0.0, distance=9000, intensity=100, timestamp_ns=0, is_valid=True)
        # Point with low intensity (5 < 10) should be dropped
        pt_dim = RawPoint(angle=0.0, distance=1000, intensity=5, timestamp_ns=0, is_valid=True)
        # Valid point
        pt_valid = RawPoint(angle=0.0, distance=1000, intensity=80, timestamp_ns=0, is_valid=True)

        res = self.pipeline.process_frame([pt_close, pt_far, pt_dim, pt_valid])
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0].distance_m, 1.0)


if __name__ == "__main__":
    unittest.main()

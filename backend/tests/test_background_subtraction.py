"""
Unit tests for Dynamic Background Subtraction and Static Obstacle Rejection.
"""

import unittest
import time
from backend.background import BackgroundModel
from backend.protocol import RawPoint
from backend.config import CalibrationConfig, FilterConfig
from backend.pipeline import StagePipeline


class TestBackgroundSubtraction(unittest.TestCase):

    def test_bin_indexing_and_capture(self):
        bg = BackgroundModel(bin_count=720, capture_duration_sec=0.1, threshold_mm=50.0)
        self.assertEqual(bg.get_bin_index(0.0), 0)
        self.assertEqual(bg.get_bin_index(0.5), 1)
        self.assertEqual(bg.get_bin_index(359.75), 719)
        self.assertEqual(bg.get_bin_index(360.0), 0)

        bg.start_capture(duration_sec=0.1)
        self.assertTrue(bg.is_capturing)
        self.assertFalse(bg.is_calibrated)

        # Feed 5 scans with a wall at 2.0m at 90 deg
        for _ in range(5):
            scan = [(2.0, 90.0, 100)]
            bg.feed_scan(scan)
            time.sleep(0.025)

        # After 0.1s, capture should finish
        self.assertFalse(bg.is_capturing)
        self.assertTrue(bg.is_calibrated)
        self.assertGreater(bg.captured_bins_count, 0)

    def test_static_obstacle_rejection(self):
        bg = BackgroundModel(bin_count=720, capture_duration_sec=0.05, threshold_mm=50.0)
        bg.start_capture(duration_sec=0.05)

        # Wall at 3.0m at 45.0 degrees
        for _ in range(3):
            bg.feed_scan([(3.0, 45.0, 100)])
            time.sleep(0.02)

        # Point at 3.02m (20mm diff <= 50mm) -> Static background
        self.assertTrue(bg.is_static(3.02, 45.0))
        # Point at 2.98m (20mm diff <= 50mm) -> Static background
        self.assertTrue(bg.is_static(2.98, 45.0))

        # Hand in front of wall at 2.80m (200mm closer) -> Foreground (NOT static)
        self.assertFalse(bg.is_static(2.80, 45.0))
        # Point behind wall at 3.20m (200mm farther) -> NOT static
        self.assertFalse(bg.is_static(3.20, 45.0))
        # Unobserved angle (e.g. 180 deg) -> NOT static
        self.assertFalse(bg.is_static(2.0, 180.0))

    def test_pipeline_integration(self):
        bg = BackgroundModel(bin_count=720, capture_duration_sec=0.05, threshold_mm=50.0)
        bg.start_capture(duration_sec=0.05)
        for _ in range(3):
            bg.feed_scan([(2.0, 0.0, 100)])
            time.sleep(0.02)

        cal = CalibrationConfig(zone_shape="RECTANGLE", rect_min_x=-5.0, rect_max_x=5.0, rect_min_y=-5.0, rect_max_y=5.0)
        flt = FilterConfig(min_distance_m=0.1, max_distance_m=10.0, min_intensity=10)
        pipeline = StagePipeline(calibration=cal, filtering=flt, background_model=bg)

        # Background point (2.01m at 0 deg)
        pt_bg = RawPoint(angle=0.0, distance=2010, intensity=100, timestamp_ns=0, is_valid=True)
        # Foreground hand point (1.50m at 0 deg)
        pt_fg = RawPoint(angle=0.0, distance=1500, intensity=100, timestamp_ns=0, is_valid=True)

        # 1. Default drop_background=True: static background point is rejected
        res_default = pipeline.process_frame([pt_bg, pt_fg])
        self.assertEqual(len(res_default), 1)
        self.assertFalse(res_default[0].is_background)
        self.assertAlmostEqual(res_default[0].distance_m, 1.5, places=2)

        # 2. Explicit drop_background=False: background point is preserved and flagged
        res_kept = pipeline.process_frame([pt_bg, pt_fg], drop_background=False)
        self.assertEqual(len(res_kept), 2)
        self.assertTrue(res_kept[0].is_background)
        self.assertFalse(res_kept[1].is_background)

        # 3. is_calibrating=True: background point preserved for calibration touch detection
        res_cal = pipeline.process_frame([pt_bg, pt_fg], is_calibrating=True)
        self.assertEqual(len(res_cal), 2)
        self.assertTrue(res_cal[0].is_background)

    def test_serialization(self):
        bg = BackgroundModel(bin_count=720, threshold_mm=50.0)
        bg.start_capture(duration_sec=0.05)
        for _ in range(5):
            bg.feed_scan([(1.5, 30.0, 100)])
            time.sleep(0.02)

        data = bg.to_dict()
        self.assertTrue(data["is_calibrated"])

        restored = BackgroundModel.from_dict(data)
        self.assertTrue(restored.is_calibrated)
        self.assertTrue(restored.is_static(1.51, 30.0))


if __name__ == "__main__":
    unittest.main()

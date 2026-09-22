"""
Unit tests for the Pure 4-Tier Coordinate Pipeline & Multi-Scale Dimension calculations.
"""

import unittest
import math
from backend.config import CalibrationConfig, FilterConfig, SensorPlacementConfig, DisplayConfig
from backend.protocol import RawPoint
from backend.sensor_master import SensorMasterCalibration
from backend.pipeline import StagePipeline


class TestPurePipeline(unittest.TestCase):

    def test_single_yaw_mount_transform(self):
        # Sensor mounted at stage (0.5, 0.2) with yaw rotation 90 deg
        cal = CalibrationConfig(zone_shape="RECTANGLE", rect_min_x=-5.0, rect_max_x=5.0, rect_min_y=-5.0, rect_max_y=5.0)
        flt = FilterConfig(min_distance_m=0.1, max_distance_m=10.0, min_intensity=10)
        sensor = SensorPlacementConfig(sensor_x_m=0.5, sensor_y_m=0.2, sensor_yaw_deg=90.0)
        master = SensorMasterCalibration()

        pipeline = StagePipeline(
            calibration=cal,
            filtering=flt,
            sensor=sensor,
            sensor_master=master
        )

        # Raw point at 0 deg (x=1.0, y=0.0 in sensor frame)
        # Rotated 90 deg: (0.0, 1.0) -> + mount offset (0.5, 0.2) -> Stage (0.5, 1.2)
        pt = RawPoint(angle=0.0, distance=1000, intensity=100, timestamp_ns=0, is_valid=True)
        res = pipeline.process_frame([pt])

        self.assertEqual(len(res), 1)
        self.assertAlmostEqual(res[0].raw_x, 1.0, places=2)
        self.assertAlmostEqual(res[0].raw_y, 0.0, places=2)
        self.assertAlmostEqual(res[0].stage_x, 0.5, places=2)
        self.assertAlmostEqual(res[0].stage_y, 1.2, places=2)
        self.assertAlmostEqual(res[0].x, 0.5, places=2)
        self.assertAlmostEqual(res[0].y, 1.2, places=2)

    def test_multi_scale_displays(self):
        screens = [
            # (name, width_mm, height_mm, res_w, res_h)
            ("Small Screen 72x40cm", 720.0, 400.0, 1920, 1080),
            ("Medium Screen 2x1.125m", 2000.0, 1125.0, 1920, 1080),
            ("Large Wall 6x4m", 6000.0, 4000.0, 3840, 2160),
            ("Mega Wall 8x5m", 8000.0, 5000.0, 7680, 4320),
        ]

        for name, w_mm, h_mm, rw, rh in screens:
            disp = DisplayConfig(
                width=w_mm,
                height=h_mm,
                size_unit="MILLIMETERS",
                resolution_width=rw,
                resolution_height=rh
            )
            # Perfect normalized identity homography mapping Stage [-w/2..w/2, -h/2..h/2] to [0..1, 0..1]
            # normalized x = (stage_x + w_m/2) / w_m = stage_x / w_m + 0.5
            w_m = w_mm / 1000.0
            h_m = h_mm / 1000.0
            # Homography: u = (1/w_m) * x + 0.5, v = (1/h_m) * y + 0.5
            H = [
                1.0 / w_m, 0.0, 0.5,
                0.0, 1.0 / h_m, 0.5,
                0.0, 0.0, 1.0
            ]
            cal = CalibrationConfig(homography_matrix=H)
            flt = FilterConfig(min_distance_m=0.05, max_distance_m=20.0, min_intensity=10)
            sensor = SensorPlacementConfig(sensor_x_m=0.0, sensor_y_m=0.0, sensor_yaw_deg=0.0)

            pipeline = StagePipeline(
                calibration=cal,
                filtering=flt,
                sensor=sensor,
                display=disp
            )

            # Test center point (0.0, 0.0) -> norm (0.5, 0.5)
            # Physical mm: (w_mm * 0.5, h_mm * 0.5)
            # Pixels: ((rw-1)/2, (rh-1)/2)
            pt_center = RawPoint(angle=0.0, distance=0, intensity=100, timestamp_ns=0, is_valid=True)
            # Point at distance 0.2m (200mm) at 0 deg -> (0.2, 0.0) within screen bounds
            pt_right = RawPoint(angle=0.0, distance=200, intensity=100, timestamp_ns=0, is_valid=True)

            res = pipeline.process_frame([pt_right])
            self.assertEqual(len(res), 1)
            p = res[0]
            expected_u = (0.2 / w_m) + 0.5
            expected_v = 0.5
            expected_mm_x = round(expected_u * w_mm, 2)
            expected_mm_y = round(expected_v * h_mm, 2)
            expected_px_x = int(round(expected_u * (rw - 1)))
            expected_px_y = int(round(expected_v * (rh - 1)))

            self.assertAlmostEqual(p.norm_x, expected_u, places=3)
            self.assertAlmostEqual(p.norm_y, expected_v, places=3)
            self.assertAlmostEqual(p.mm_x, expected_mm_x, delta=1.0)
            self.assertAlmostEqual(p.mm_y, expected_mm_y, delta=1.0)
            self.assertEqual(p.pixel_x, expected_px_x)
            self.assertEqual(p.pixel_y, expected_px_y)

    def test_scan_direction_and_flips(self):
        cal = CalibrationConfig(zone_shape="RECTANGLE", rect_min_x=-5.0, rect_max_x=5.0, rect_min_y=-5.0, rect_max_y=5.0)
        flt = FilterConfig(min_distance_m=0.1, max_distance_m=10.0, min_intensity=10)

        # 1. Flip X active
        sensor_flip_x = SensorPlacementConfig(sensor_x_m=0.0, sensor_y_m=0.0, sensor_yaw_deg=0.0, flip_x=True)
        p_fx = StagePipeline(calibration=cal, filtering=flt, sensor=sensor_flip_x)
        # Point at 0 deg (x=1.0, y=0.0): with flip_x -> x=-1.0, y=0.0
        pt = RawPoint(angle=0.0, distance=1000, intensity=100, timestamp_ns=0, is_valid=True)
        res_fx = p_fx.process_frame([pt])
        self.assertAlmostEqual(res_fx[0].raw_x, -1.0, places=2)
        self.assertAlmostEqual(res_fx[0].stage_x, -1.0, places=2)

        # 2. Flip Y active
        sensor_flip_y = SensorPlacementConfig(sensor_x_m=0.0, sensor_y_m=0.0, sensor_yaw_deg=0.0, flip_y=True)
        p_fy = StagePipeline(calibration=cal, filtering=flt, sensor=sensor_flip_y)
        # Point at 90 deg (x=0.0, y=1.0): with flip_y -> x=0.0, y=-1.0
        pt90 = RawPoint(angle=90.0, distance=1000, intensity=100, timestamp_ns=0, is_valid=True)
        res_fy = p_fy.process_frame([pt90])
        self.assertAlmostEqual(res_fy[0].raw_y, -1.0, places=2)
        self.assertAlmostEqual(res_fy[0].stage_y, -1.0, places=2)

        # 3. Scan Direction CCW
        sensor_ccw = SensorPlacementConfig(sensor_x_m=0.0, sensor_y_m=0.0, sensor_yaw_deg=0.0, scan_direction="COUNTER_CLOCKWISE")
        p_ccw = StagePipeline(calibration=cal, filtering=flt, sensor=sensor_ccw)
        # Point at angle 30 deg: CCW reversed angle is (360 - 30) = 330 deg
        pt30 = RawPoint(angle=30.0, distance=1000, intensity=100, timestamp_ns=0, is_valid=True)
        res_ccw = p_ccw.process_frame([pt30])
        self.assertAlmostEqual(res_ccw[0].raw_x, math.cos(math.radians(330.0)), places=2)
        self.assertAlmostEqual(res_ccw[0].raw_y, math.sin(math.radians(330.0)), places=2)
        self.assertAlmostEqual(res_ccw[0].stage_x, math.cos(math.radians(330.0)), places=2)
        self.assertAlmostEqual(res_ccw[0].stage_y, math.sin(math.radians(330.0)), places=2)


if __name__ == "__main__":
    unittest.main()

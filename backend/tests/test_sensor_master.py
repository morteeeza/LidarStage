"""
Unit tests for SensorMaster intrinsic hardware calibration.
"""

import unittest
import os
import json
import tempfile
import math
from backend.sensor_master import SensorMasterCalibration


class TestSensorMaster(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.cal_file = os.path.join(self.temp_dir.name, "sensor_master_calibration.json")

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_default_calibration(self):
        cal = SensorMasterCalibration()
        self.assertEqual(cal.range_scale, 1.0)
        self.assertEqual(cal.angle_offset_deg, 0.0)
        self.assertFalse(cal.ccw_reversed)
        self.assertFalse(cal.flip_horizontal)

        dist_m, angle = cal.apply_polar(1000, 45.0)
        self.assertAlmostEqual(dist_m, 1.0, places=4)
        self.assertAlmostEqual(angle, 45.0, places=4)

        x, y = cal.to_cartesian(dist_m, angle)
        self.assertAlmostEqual(x, 1.0 * math.cos(math.radians(45.0)), places=4)
        self.assertAlmostEqual(y, 1.0 * math.sin(math.radians(45.0)), places=4)

    def test_polar_corrections(self):
        cal = SensorMasterCalibration(
            range_scale=1.02,
            angle_offset_deg=10.0,
            ccw_reversed=True,
            flip_horizontal=False
        )
        # Raw: 1000mm, 30 deg -> +10 offset = 40 deg -> CCW reversed: (360 - 40) = 320 deg
        dist_m, angle = cal.apply_polar(1000, 30.0)
        self.assertAlmostEqual(dist_m, 1.02, places=4)
        self.assertAlmostEqual(angle, 320.0, places=4)

    def test_flip_horizontal(self):
        cal = SensorMasterCalibration(flip_horizontal=True)
        dist_m, angle = cal.apply_polar(1000, 30.0)
        x, y = cal.to_cartesian(dist_m, angle)
        # Flip horizontal negates x
        expected_x = -1.0 * math.cos(math.radians(30.0))
        expected_y = 1.0 * math.sin(math.radians(30.0))
        self.assertAlmostEqual(x, expected_x, places=4)
        self.assertAlmostEqual(y, expected_y, places=4)

    def test_save_and_load_persistence(self):
        cal = SensorMasterCalibration(
            range_scale=0.995,
            angle_offset_deg=-2.5,
            ccw_reversed=True,
            flip_horizontal=True,
            notes="Master test unit"
        )
        cal.save(filepath=self.cal_file)
        self.assertTrue(os.path.exists(self.cal_file))

        loaded = SensorMasterCalibration.load(filepath=self.cal_file)
        self.assertAlmostEqual(loaded.range_scale, 0.995, places=4)
        self.assertAlmostEqual(loaded.angle_offset_deg, -2.5, places=4)
        self.assertTrue(loaded.ccw_reversed)
        self.assertTrue(loaded.flip_horizontal)
        self.assertEqual(loaded.notes, "Master test unit")


if __name__ == "__main__":
    unittest.main()

"""
Unit tests for Homography Domain Contract Invariance and UDP Output Transparency.
Verifies that:
1. Stage coordinates (Tier 3) are strictly invariant between is_calibrating=True and is_calibrating=False.
2. The domain fed to Homography during calibration matches live tracking with zero discrepancy.
3. UDP outputs emit fully explicit calibrated normalized [0..1], pixel, and millimeter coordinates
   alongside physical stage coordinates and backward-compatible aliases.
"""

import json
import math
import socket
import unittest
from backend.config import CalibrationConfig, FilterConfig, SensorPlacementConfig, DisplayConfig, OutputConfig
from backend.protocol import RawPoint
from backend.pipeline import StagePipeline
from backend.calibration import CalibrationSession
from backend.tracker import Track
from backend.outputs import OutputDispatcher


class TestHomographyContractAndUDP(unittest.TestCase):

    def setUp(self):
        self.sensor_cfg = SensorPlacementConfig(
            sensor_x_m=0.10,
            sensor_y_m=-0.05,
            sensor_yaw_deg=45.0,
            distance_from_plane_m=0.04
        )
        self.display_cfg = DisplayConfig(
            display_type="CUSTOM",
            physical_width=3.0,
            physical_height=1.5,
            unit="m",
            resolution_width=1920,
            resolution_height=1080
        )
        self.cal_cfg = CalibrationConfig(
            zone_shape="RECTANGLE",
            rect_min_x=-1.5,
            rect_max_x=1.5,
            rect_min_y=0.0,
            rect_max_y=1.5,
            scale_x=1.0,
            scale_y=1.0,
            flip_x=False,
            flip_y=False
        )
        self.filter_cfg = FilterConfig(
            min_distance_m=0.1,
            max_distance_m=6.0,
            min_intensity=10
        )
        self.pipeline = StagePipeline(
            self.cal_cfg,
            self.filter_cfg,
            sensor=self.sensor_cfg,
            display=self.display_cfg
        )

    def test_tier3_coordinate_invariance(self):
        """Verify that Stage coordinates (x, y) are identical whether is_calibrating is True or False."""
        test_raw_points = [
            RawPoint(angle=15.0, distance=1200, intensity=100, timestamp_ns=0, is_valid=True),
            RawPoint(angle=45.0, distance=1800, intensity=120, timestamp_ns=0, is_valid=True),
            RawPoint(angle=90.0, distance=2500, intensity=150, timestamp_ns=0, is_valid=True),
            RawPoint(angle=180.0, distance=1000, intensity=90, timestamp_ns=0, is_valid=True),
        ]

        pts_cal = self.pipeline.process_frame(test_raw_points, is_calibrating=True)
        pts_live = self.pipeline.process_frame(test_raw_points, is_calibrating=False)

        self.assertEqual(len(pts_cal), len(pts_live))
        for p_cal, p_live in zip(pts_cal, pts_live):
            self.assertEqual(p_cal.x, p_live.x, f"Stage X mismatch: {p_cal.x} != {p_live.x}")
            self.assertEqual(p_cal.y, p_live.y, f"Stage Y mismatch: {p_cal.y} != {p_live.y}")

    def test_homography_contract_end_to_end(self):
        """
        Verify that Homography matrix trained on points captured with is_calibrating=True
        precisely predicts the screen normalized position when evaluated in live tracking.
        """
        session = CalibrationSession()
        session.start(
            mode="4_POINT",
            res_width=self.display_cfg.resolution_width,
            res_height=self.display_cfg.resolution_height,
            display_width_mm=self.display_cfg.get_width_in_meters() * 1000.0,
            display_height_mm=self.display_cfg.get_height_in_meters() * 1000.0
        )

        # 4 distinct test points in stage coordinates (meters)
        stage_test_coords = [
            (-0.8, 0.3),  # Point 1
            (0.8, 0.3),   # Point 2
            (0.8, 1.2),   # Point 3
            (-0.8, 1.2),  # Point 4
        ]

        for i, (sx, sy) in enumerate(stage_test_coords):
            session.current_point_index = i
            # Feed coordinate as captured in calibration session
            session.capture_current_point(manual_x=sx, manual_y=sy)

        metrics = session.compute_transformation()
        self.assertTrue(metrics.passed, f"Homography failed: {metrics.failure_reason}")
        self.assertIsNotNone(session.homography_matrix)

        # Apply homography to calibration config & update pipeline
        self.cal_cfg.homography_matrix = session.homography_matrix
        self.pipeline.update_configs(
            self.cal_cfg,
            self.filter_cfg,
            self.sensor_cfg,
            self.display_cfg
        )
        self.assertTrue(self.pipeline.has_homography)

        # Convert stage coordinates back to raw polar to feed pipeline.process_frame
        # Reverse mount transform:
        # [raw_x, raw_y]^T = R(-yaw) * [stage_x - mount_x, stage_y - mount_y]^T
        rad_yaw = math.radians(self.sensor_cfg.sensor_yaw_deg)
        cos_y = math.cos(rad_yaw)
        sin_y = math.sin(rad_yaw)

        for i, (sx, sy) in enumerate(stage_test_coords):
            dx = sx - self.sensor_cfg.sensor_x_m
            dy = sy - self.sensor_cfg.sensor_y_m
            rx = dx * cos_y + dy * sin_y
            ry = -dx * sin_y + dy * cos_y

            dist_m = math.hypot(rx, ry)
            angle_deg = math.degrees(math.atan2(ry, rx)) % 360.0
            dist_mm = int(round(dist_m * 1000.0))

            raw_pt = RawPoint(angle=angle_deg, distance=dist_mm, intensity=100, timestamp_ns=0, is_valid=True)
            res = self.pipeline.process_frame([raw_pt], is_calibrating=False)

            self.assertEqual(len(res), 1)
            target = session.points[i]
            # Verify live transformed norm_x, norm_y matches calibration target
            self.assertAlmostEqual(res[0].norm_x, target.norm_x, delta=0.005,
                                   msg=f"Point {i} norm_x mismatch: {res[0].norm_x} vs {target.norm_x}")
            self.assertAlmostEqual(res[0].norm_y, target.norm_y, delta=0.005,
                                   msg=f"Point {i} norm_y mismatch: {res[0].norm_y} vs {target.norm_y}")

    def test_udp_output_transparency(self):
        """Verify UDP packet contains calibrated norm_x/y, screen_x/y, mm_x/y, and stage_x/y."""
        out_cfg = OutputConfig(
            udp_enabled=True,
            udp_host="127.0.0.1",
            udp_port=9012,
            osc_enabled=False,
            mouse_enabled=False
        )
        dispatcher = OutputDispatcher(out_cfg, display_config=self.display_cfg)

        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(("127.0.0.1", 9012))
        sock.settimeout(1.0)

        try:
            track = Track(
                id=7,
                x=0.456,
                y=0.789,
                norm_x=0.5,
                norm_y=0.25,
                mm_x=1500.0,
                mm_y=375.0,
                state="ACTIVE"
            )
            dispatcher.dispatch_frame([track], [], {})

            data, _ = sock.recvfrom(4096)
            payload = json.loads(data.decode("utf-8"))

            self.assertEqual(payload["type"], "touches")
            self.assertEqual(payload["track_count"], 1)
            self.assertNotIn("tracks", payload)
            t = payload["touches"][0]

            # 1. Calibrated normalized coordinates [0..1]
            self.assertEqual(t["norm_x"], 0.5)
            self.assertEqual(t["norm_y"], 0.25)

            # 2. Screen pixel coordinates (1920x1080 -> width-1=1919, height-1=1079)
            self.assertEqual(t["screen_x"], int(round(0.5 * 1919)))
            self.assertEqual(t["screen_y"], int(round(0.25 * 1079)))

            # 3. Physical display millimeters
            self.assertEqual(t["mm_x"], 1500.0)
            self.assertEqual(t["mm_y"], 375.0)

            # 4. Physical stage meters
            self.assertEqual(t["stage_x"], 0.456)
            self.assertEqual(t["stage_y"], 0.789)

            # 5. Backward compatibility
            self.assertEqual(t["x"], 0.456)
            self.assertEqual(t["y"], 0.789)

        finally:
            sock.close()
            dispatcher.close()

    def test_interpolated_udp_output_transparency(self):
        """Verify 60 FPS interpolated UDP packet also emits all explicit coordinate spaces."""
        out_cfg = OutputConfig(
            udp_enabled=True,
            udp_host="127.0.0.1",
            udp_port=9013,
            osc_enabled=False,
            mouse_enabled=False
        )
        dispatcher = OutputDispatcher(out_cfg, display_config=self.display_cfg)

        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(("127.0.0.1", 9013))
        sock.settimeout(1.0)

        try:
            state = {
                "time": 200.0,
                "fps": 60.0,
                "tracks": [
                    {
                        "id": 99,
                        "norm_x": 0.2,
                        "norm_y": 0.8,
                        "x": -0.5,
                        "y": 1.1,
                        "mm_x": 600.0,
                        "mm_y": 1200.0,
                        "vx": 0.0,
                        "vy": 0.0,
                        "speed": 0.0,
                        "state": "ACTIVE"
                    }
                ]
            }
            dispatcher.dispatch_interpolated_state(state)

            data, _ = sock.recvfrom(4096)
            payload = json.loads(data.decode("utf-8"))

            t = payload["touches"][0]
            self.assertEqual(t["norm_x"], 0.2)
            self.assertEqual(t["norm_y"], 0.8)
            self.assertEqual(t["screen_x"], int(round(0.2 * 1919)))
            self.assertEqual(t["screen_y"], int(round(0.8 * 1079)))
            self.assertEqual(t["mm_x"], 600.0)
            self.assertEqual(t["mm_y"], 1200.0)
            self.assertEqual(t["stage_x"], -0.5)
            self.assertEqual(t["stage_y"], 1.1)
            self.assertEqual(t["x"], -0.5)
            self.assertEqual(t["y"], 1.1)

        finally:
            sock.close()
            dispatcher.close()


if __name__ == "__main__":
    unittest.main()

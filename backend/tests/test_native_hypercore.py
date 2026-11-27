"""
End-to-End Verification Suite for C++20 HyperCore Engine, Adaptive ABD Mega-Wall
Multi-Hand Tracking, NIS Kalman + 1-Euro Kinematics, Sector Streaming, and LSTP Binary UDP.
"""

import ctypes
import math
import time
import unittest
import numpy as np

from backend.calibration import _refine_homography_lm, apply_transform, LocalGridWarp
from backend.config import AppConfig
from backend.manual_grid import ManualGridCorrector, _convex_hull_2d
from backend.native_engine import (
    NATIVE_AVAILABLE,
    NativeLidarEngine,
    LstpHeader,
    LstpTouch,
    decode_lstp_packet,
)
from backend.protocol import RawPoint, build_synthetic_packet


@unittest.skipUnless(NATIVE_AVAILABLE, "Native C++20 lidar_core.dll required")
class TestNativeHyperCore(unittest.TestCase):

    def test_lstp_struct_sizes(self):
        self.assertEqual(ctypes.sizeof(LstpHeader), 32)
        self.assertEqual(ctypes.sizeof(LstpTouch), 80)

    def test_pure_numpy_lm_and_convex_hull(self):
        H_true = np.array([[0.85, 0.12, 0.35], [-0.05, 1.15, 0.2], [0.08, -0.04, 1.0]])
        src = np.array([[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0], [0.5, 0.5], [0.25, 0.75]])
        dst = apply_transform(H_true, src)
        H_noisy = H_true.copy()
        H_noisy[0, 2] += 0.05
        H_noisy[1, 1] -= 0.06
        H_opt = _refine_homography_lm(H_noisy, src, dst)
        self.assertIsNotNone(H_opt)
        self.assertLess(float(np.max(np.abs(apply_transform(H_opt, src) - dst))), 1e-8)

        pts = np.array([[0.0, 0.0], [1.0, 0.0], [0.5, 0.5], [1.0, 1.0], [0.0, 1.0], [0.4, 0.2]])
        hull = _convex_hull_2d(pts)
        self.assertEqual(len(hull), 4)

    def test_giant_12m_led_wall_20_simultaneous_hands(self):
        """Verify ABD Polar Hybrid detects 20 simultaneous hands cleanly across a 12m wide wall."""
        cfg = AppConfig()
        cfg.display.physical_width = 12.0
        cfg.display.physical_height = 4.0
        cfg.display.resolution_width = 7680
        cfg.display.resolution_height = 2560
        cfg.sensor.sensor_x_m = 0.0
        cfg.sensor.sensor_y_m = 0.2
        cfg.sensor.sensor_yaw_deg = 0.0
        cfg.calibration.rect_min_x = -6.0
        cfg.calibration.rect_max_x = 6.0
        cfg.calibration.rect_min_y = 0.5
        cfg.calibration.rect_max_y = 12.5
        cfg.filtering.min_distance_m = 0.2
        cfg.filtering.max_distance_m = 14.0
        cfg.tracker.clustering_mode = "ABD_POLAR_HYBRID"
        cfg.tracker.far_single_point_enabled = True
        cfg.tracker.confidence_instant_confirm = True
        cfg.tracker.streaming_sector_mode = False
        cfg.tracker.min_cluster_points = 2

        eng = NativeLidarEngine()
        try:
            eng.sync_config(cfg, drop_background=False)
            # Generate 20 unoccluded hands fanned out in polar angle from 1.4m to 10.0m across a 12m wide wall
            hand_centers = []
            for i in range(20):
                theta_deg = 54.0 + i * 3.8  # 54 deg .. 126.2 deg keeps all 10m points inside [-6, 6]
                range_m = 1.4 + (i % 5) * 2.15  # 1.4m up to 10.0m range
                rad = math.radians(theta_deg)
                hand_centers.append((range_m * math.cos(rad), range_m * math.sin(rad) + 0.2))
            raw_pts = []
            for deg_idx in range(720):
                ang = deg_idx * 0.5
                rad = math.radians(ang)
                ca, sa = math.cos(rad), math.sin(rad)
                best_r = 13.2
                for hx, hy in hand_centers:
                    hy_loc = hy - 0.2
                    proj = hx * ca + hy_loc * sa
                    if proj > 0.2:
                        perp = abs(-hx * sa + hy_loc * ca)
                        if perp <= 0.055:
                            hit_r = proj - math.sqrt(max(0.0, 0.055 ** 2 - perp ** 2))
                            if hit_r < best_r:
                                best_r = hit_r
                if best_r < 12.8:
                    raw_pts.append(RawPoint(angle=ang, distance=int(best_r * 1000), intensity=200, is_valid=True))

            for _ in range(3):
                _, trks, _ = eng.process_raw_frame(raw_pts, speed_hz=10.0, drop_background=False)

            active_trks = [t for t in trks if t.state in (1, 2)]  # CONFIRMING or ACTIVE
            self.assertEqual(len(active_trks), 20, f"Expected 20 separate hands across 12m wall, got {len(active_trks)}")
        finally:
            eng.close()

    def test_fast_crossing_hands_zero_id_swap(self):
        """Verify two fast hands (3.0 m/s) crossing paths maintain stable distinct Track IDs."""
        cfg = AppConfig()
        cfg.calibration.rect_min_x = -4.0
        cfg.calibration.rect_max_x = 4.0
        cfg.calibration.rect_min_y = 0.5
        cfg.calibration.rect_max_y = 5.0
        cfg.filtering.max_distance_m = 8.0
        cfg.tracker.streaming_sector_mode = False
        cfg.tracker.filter_mode = "ADAPTIVE_KALMAN_ONE_EURO"
        cfg.tracker.nis_adaptive_q = True
        cfg.tracker.confidence_instant_confirm = True

        eng = NativeLidarEngine()
        try:
            eng.sync_config(cfg, drop_background=False)
            dt = 0.05  # 20 Hz step with real wall elapsed sleep for Kalman velocity estimation
            id_a, id_b = None, None
            for step in range(24):
                t_sec = step * dt
                # Hand A moves Left->Right at y=2.0m (+3.0 m/s); Hand B moves Right->Left at y=2.45m (-3.0 m/s)
                ax, ay = -1.8 + 3.0 * t_sec, 2.0
                bx, by = 1.8 - 3.0 * t_sec, 2.45
                raw_pts = []
                for deg_idx in range(720):
                    ang = deg_idx * 0.5
                    rad = math.radians(ang)
                    ca, sa = math.cos(rad), math.sin(rad)
                    for hx, hy in ((ax, ay), (bx, by)):
                        proj = hx * ca + hy * sa
                        if proj > 0.2:
                            perp = abs(-hx * sa + hy * ca)
                            if perp < 0.05:
                                r = proj - 0.03
                                raw_pts.append(RawPoint(angle=ang, distance=int(r * 1000), intensity=210, is_valid=True))
                _, trks, _ = eng.process_raw_frame(raw_pts, speed_hz=10.0, drop_background=False)
                active = [t for t in trks if t.state == 2]
                self.assertEqual(len(active), 2)
                t_a = min(active, key=lambda t: abs(t.y - ay))
                t_b = min(active, key=lambda t: abs(t.y - by))
                if id_a is None:
                    id_a, id_b = t_a.id, t_b.id
                else:
                    self.assertEqual(t_a.id, id_a, f"Hand A ID swapped at step {step}")
                    self.assertEqual(t_b.id, id_b, f"Hand B ID swapped at step {step}")
                time.sleep(dt)
        finally:
            eng.close()

    def test_streaming_sector_ingestion_and_lstp_roundtrip(self):
        """Feed live 47-byte packets into C++ sector framer and verify instant UDP LSTP + JSON output."""
        cfg = AppConfig()
        cfg.tracker.streaming_sector_mode = True
        cfg.tracker.sector_flush_deg = 25.0
        cfg.outputs.udp_format = "BINARY"
        eng = NativeLidarEngine()
        try:
            eng.sync_config(cfg, drop_background=False)
            # Feed packets spanning 0..120 degrees containing a synthetic object at angle 55 deg, dist 1.5m
            total_decoded = 0
            for pkt_idx in range(15):
                start_a = pkt_idx * 8.0
                dists = [1500 if (50.0 <= start_a + i * 0.7 <= 62.0) else 4500 for i in range(12)]
                raw = build_synthetic_packet(start_angle_deg=start_a, end_angle_deg=(start_a + 7.7) % 360.0, distances=dists)
                total_decoded += eng.feed_serial_bytes(raw, arrival_ns=time.perf_counter_ns())

            self.assertEqual(total_decoded, 15)
            _, _, tel = eng.get_snapshot()
            self.assertGreater(tel["sector_flushes"], 0)
            self.assertEqual(tel["crc_failures"], 0)

            pkt_bin = eng.build_udp_packet(1)
            dec = decode_lstp_packet(pkt_bin)
            self.assertEqual(dec["protocol"], "LSTP")
        finally:
            eng.close()


if __name__ == "__main__":
    unittest.main()

"""
Unit tests for Unified High-Speed Single-Port UDP Output Dispatcher (JSON and Binary LSTP v1).
"""

import json
import math
import socket
import time
import unittest
from backend.config import AppConfig, OutputConfig
from backend.tracker import FrameInterpolator, Track
from backend.outputs import OutputDispatcher
from backend.native_engine import NATIVE_AVAILABLE, NativeLidarEngine, decode_lstp_packet
from backend.protocol import RawPoint, build_synthetic_packet


class TestOutputs(unittest.TestCase):

    def setUp(self):
        self.cfg = OutputConfig(
            udp_enabled=True,
            udp_host="127.0.0.1",
            udp_port=9005,
            udp_format="JSON",
            udp_rate_hz=120,
            mouse_enabled=False,
        )
        self.dispatcher = OutputDispatcher(self.cfg)

    def tearDown(self):
        self.dispatcher.close()

    def test_udp_dispatch_json(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(("127.0.0.1", 9005))
        sock.settimeout(0.5)

        track = Track(id=1, x=0.5, y=-0.2, norm_x=0.6, norm_y=0.45, state="ACTIVE")
        events = [{"type": "touch_down", "track_id": 1, "x": 0.5, "y": -0.2}]

        self.dispatcher.dispatch_frame([track], events, {"last_speed_hz": 10.0})

        data, _ = sock.recvfrom(4096)
        sock.close()
        parsed = json.loads(data.decode("utf-8"))
        self.assertEqual(parsed["type"], "touches")
        self.assertEqual(parsed["track_count"], 1)
        self.assertNotIn("tracks", parsed)
        self.assertEqual(parsed["touches"][0]["id"], 1)

    def test_udp_dispatch_binary_lstp(self):
        cfg_bin = OutputConfig(
            udp_enabled=True,
            udp_host="127.0.0.1",
            udp_port=9006,
            udp_format="BINARY",
            udp_rate_hz=240,
            mouse_enabled=False,
        )
        disp_bin = OutputDispatcher(cfg_bin)
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(("127.0.0.1", 9006))
        sock.settimeout(0.5)

        try:
            track = Track(
                id=7, logical_id=2, x=1.2, y=0.4,
                norm_x=0.75, norm_y=0.25, mm_x=1500.0, mm_y=281.25,
                vx=2.1, vy=-0.5, speed=2.16, state="ACTIVE",
            )
            events = [{"type": "touch_down", "track_id": 7, "logical_id": 2}]
            disp_bin.dispatch_frame([track], events, {"last_speed_hz": 10.0})

            data, _ = sock.recvfrom(4096)
            dec = decode_lstp_packet(data)
            self.assertEqual(dec["protocol"], "LSTP")
            self.assertEqual(len(dec["touches"]), 1)
            t = dec["touches"][0]
            self.assertEqual(t["id"], 7)
            self.assertEqual(t["logical_id"], 2)
            self.assertEqual(t["event_type"], "touch_down")
            self.assertAlmostEqual(t["norm_x"], 0.75, places=4)
            self.assertAlmostEqual(t["speed"], 2.16, places=2)
        finally:
            sock.close()
            disp_bin.close()

    def test_interpolated_udp_dispatch(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(("127.0.0.1", 9005))
        sock.settimeout(0.5)

        state = {
            "time": 100.5,
            "fps": 120.0,
            "speed_hz": 10.0,
            "tracks": [
                {"id": 42, "norm_x": 0.35, "norm_y": 0.82, "x": 0.1, "y": 0.2, "vx": 0.01, "vy": -0.01, "speed": 0.014, "state": "ACTIVE"}
            ],
        }
        self.dispatcher.dispatch_interpolated_state(state)
        data, _ = sock.recvfrom(4096)
        sock.close()

        parsed = json.loads(data.decode("utf-8"))
        self.assertEqual(parsed["type"], "touches")
        self.assertEqual(parsed["fps"], 120.0)
        self.assertEqual(parsed["track_count"], 1)
        self.assertEqual(parsed["touches"][0]["id"], 42)
        self.assertEqual(parsed["touches"][0]["norm_x"], 0.35)

    def test_test_trigger_udp(self):
        udp_res = self.dispatcher.send_test_udp()
        self.assertTrue(udp_res)

    def test_dispatch_frame_excludes_new_and_lost_tracks(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(("127.0.0.1", 9007))
        sock.settimeout(0.5)
        cfg = OutputConfig(udp_enabled=True, udp_host="127.0.0.1", udp_port=9007, udp_format="JSON", mouse_enabled=False)
        disp = OutputDispatcher(cfg)
        try:
            new_trk = Track(id=1, x=0.1, y=0.2, norm_x=0.5, norm_y=0.5, state="NEW")
            lost_trk = Track(id=2, x=0.3, y=0.4, norm_x=0.6, norm_y=0.6, state="LOST")
            disp.dispatch_frame([new_trk, lost_trk], [], {"last_speed_hz": 10.0})
            data, _ = sock.recvfrom(4096)
            parsed = json.loads(data.decode("utf-8"))
            self.assertEqual(parsed["track_count"], 0)
            self.assertEqual(parsed["touches"], [])
        finally:
            sock.close()
            disp.close()

    def test_frame_interpolator_bounds_and_blend(self):
        interp = FrameInterpolator(target_fps=120.0, decay_rate=4.0, blend_ms=20.0)
        interp.push_frame({1: (0.0, 0.0, 0.90, 0.50)})
        time.sleep(0.05)
        # Moving quickly near right edge (norm_x=0.98), then decelerate/stop at 0.96
        interp.push_frame({1: (0.1, 0.0, 0.98, 0.50)})
        for _ in range(10):
            time.sleep(0.008)
            out = interp.get_interpolated()
            self.assertLessEqual(out[1][2], 1.0)
            self.assertGreaterEqual(out[1][2], 0.0)
        prev_nx = interp.get_interpolated()[1][2]
        interp.push_frame({1: (0.1, 0.0, 0.96, 0.50)})
        after_nx = interp.get_interpolated()[1][2]
        # Blend residual prevents instant sawtooth jump when target updates
        self.assertLess(abs(after_nx - prev_nx), 0.015)

    @unittest.skipUnless(NATIVE_AVAILABLE, "Native C++20 lidar_core.dll required")
    def test_native_udp_json_precision_and_no_stop_rebound(self):
        cfg = AppConfig()
        cfg.display.physical_width = 3.0
        cfg.display.physical_height = 2.0
        cfg.display.unit = "m"
        cfg.sensor.sensor_x_m = 0.0
        cfg.sensor.sensor_y_m = 0.0
        cfg.sensor.sensor_yaw_deg = 0.0
        cfg.calibration.rect_min_x = -1.5
        cfg.calibration.rect_max_x = 1.5
        cfg.calibration.rect_min_y = 0.3
        cfg.calibration.rect_max_y = 2.3
        cfg.tracker.streaming_sector_mode = False
        cfg.tracker.confidence_instant_confirm = True
        cfg.outputs.udp_format = "BINARY"

        eng = NativeLidarEngine()
        try:
            eng.sync_config(cfg, drop_background=False)
            self.assertEqual(eng.send_test_udp(), 1)

            def make_hand_pts(hx, hy):
                d_mm = int(round(math.hypot(hx, hy) * 1000))
                ang0 = math.degrees(math.atan2(hy, hx)) % 360.0
                return [RawPoint(angle=(ang0 + (k - 2) * 0.6) % 360.0, distance=d_mm, intensity=200) for k in range(5)]

            # Move right at ~1.5 m/s over 8 frames, then stop abruptly at x=0.35
            for step in range(8):
                hx = -0.70 + step * 0.15
                eng.process_raw_frame(make_hand_pts(hx, 1.2), speed_hz=10.0, drop_background=False)
                time.sleep(0.05)

            for _ in range(4):
                _, trks, _ = eng.process_raw_frame(make_hand_pts(0.35, 1.2), speed_hz=10.0, drop_background=False)
                active = [t for t in trks if t.state == 2]
                self.assertEqual(len(active), 1)
                # Must never rebound with strong negative velocity on sudden stop
                self.assertGreaterEqual(active[0].vx, -0.05)
                time.sleep(0.05)

            pkt_json = json.loads(eng.build_udp_packet(0).decode("utf-8"))
            self.assertEqual(pkt_json["type"], "touches")
            self.assertEqual(len(pkt_json["touches"]), 1)
            t0 = pkt_json["touches"][0]
            self.assertIn("norm_x", t0)
            self.assertGreaterEqual(t0["norm_x"], 0.0)
            self.assertLessEqual(t0["norm_x"], 1.0)
        finally:
            eng.close()


if __name__ == "__main__":
    unittest.main()

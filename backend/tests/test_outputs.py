"""
Unit tests for Unified High-Speed Single-Port UDP Output Dispatcher (JSON and Binary LSTP v1).
"""

import json
import socket
import unittest
from backend.config import OutputConfig
from backend.tracker import Track
from backend.outputs import OutputDispatcher
from backend.native_engine import decode_lstp_packet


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


if __name__ == "__main__":
    unittest.main()

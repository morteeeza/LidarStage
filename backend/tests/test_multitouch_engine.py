"""
Unit tests for Native Multi-Touch Engine, State Lifecycle, and OSC/UDP Streaming.
"""

import unittest
import time
import socket
import json
from backend.config import TrackerConfig, OutputConfig
from backend.tracker import StageTracker, Cluster
from backend.outputs import OutputDispatcher


class TestMultiTouchEngine(unittest.TestCase):

    def test_touch_lifecycle_state_machine(self):
        cfg = TrackerConfig(
            confirmation_frames=2,
            lost_timeout_sec=0.08,
            max_missed_frames=3,
            touch_anchor_mode="WRIST_CENTROID"
        )
        tracker = StageTracker(cfg)

        # 1. Frame 1: Cluster appears
        c1 = Cluster(x=0.5, y=0.5, norm_x=0.5, norm_y=0.5, point_count=10, radius=0.08, mm_x=1000.0, mm_y=500.0)
        tracks, events = tracker.update([c1])

        self.assertEqual(len(tracks), 1)
        self.assertEqual(tracks[0].state, "NEW")
        self.assertEqual(tracks[0].confirm_count, 1)
        # Should have "enter" but NOT "touch_down" yet (confirmation_frames = 2)
        event_types = [e["type"] for e in events]
        self.assertIn("enter", event_types)
        self.assertNotIn("touch_down", event_types)

        # 2. Frame 2: Confirmed -> touch_down
        tracks, events = tracker.update([c1])
        self.assertEqual(len(tracks), 1)
        self.assertEqual(tracks[0].state, "ACTIVE")
        self.assertEqual(tracks[0].confirm_count, 2)
        event_types = [e["type"] for e in events]
        self.assertIn("touch_down", event_types)
        down_evt = next(e for e in events if e["type"] == "touch_down")
        self.assertEqual(down_evt["mm_x"], 1000.0)
        self.assertEqual(down_evt["mm_y"], 500.0)

        # 3. Frame 3: Move -> touch_move
        c2 = Cluster(x=0.52, y=0.51, norm_x=0.52, norm_y=0.51, point_count=10, radius=0.08, mm_x=1040.0, mm_y=510.0)
        tracks, events = tracker.update([c2])
        self.assertEqual(len(tracks), 1)
        self.assertEqual(tracks[0].state, "ACTIVE")
        event_types = [e["type"] for e in events]
        self.assertIn("touch_move", event_types)
        move_evt = next(e for e in events if e["type"] == "touch_move")
        self.assertEqual(move_evt["mm_x"], 1040.0)
        self.assertEqual(move_evt["mm_y"], 510.0)

        # 4. Cluster disappears -> misses max_missed_frames frames -> transitions to LOST
        for _ in range(3):
            tracks, events = tracker.update([])
        self.assertEqual(len(tracks), 1)
        self.assertEqual(tracks[0].state, "LOST")
        event_types = [e["type"] for e in events]
        self.assertNotIn("touch_up", event_types)

        # 5. Wait for timeout -> ENDED & touch_up
        time.sleep(0.10)
        tracks, events = tracker.update([])
        self.assertEqual(len(tracks), 0)
        event_types = [e["type"] for e in events]
        self.assertIn("touch_up", event_types)
        self.assertIn("leave", event_types)

    def test_output_dispatcher_multitouch_udp(self):
        rx_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        rx_sock.settimeout(1.0)
        rx_sock.bind(("127.0.0.1", 59998))

        cfg = OutputConfig(
            udp_enabled=True,
            udp_ip="127.0.0.1",
            udp_port=59998,
            udp_format="JSON",
            udp_rate_hz=120,
        )
        dispatcher = OutputDispatcher(cfg)

        touches_data = [
            {
                "id": 7,
                "norm_x": 0.6,
                "norm_y": 0.4,
                "mm_x": 1200.0,
                "mm_y": 800.0,
                "pixel_x": 1152,
                "pixel_y": 432,
                "confidence": 0.95,
                "state": "ACTIVE",
            }
        ]
        dispatcher.send_udp_touches(touches_data, frame_id=42)

        data_udp, _ = rx_sock.recvfrom(4096)
        payload = json.loads(data_udp.decode("utf-8"))
        self.assertEqual(payload["type"], "touches")
        self.assertEqual(payload["frame_id"], 42)
        self.assertEqual(len(payload["touches"]), 1)
        self.assertEqual(payload["touches"][0]["id"], 7)
        self.assertEqual(payload["touches"][0]["mm_x"], 1200.0)

        rx_sock.close()
        dispatcher.close()


if __name__ == "__main__":
    unittest.main()

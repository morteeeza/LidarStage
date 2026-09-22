"""
Unit tests for Output Dispatcher (OSC and UDP).
"""

import socket
import threading
import time
import unittest
from backend.config import OutputConfig
from backend.tracker import Track
from backend.outputs import OutputDispatcher


class TestOutputs(unittest.TestCase):

    def setUp(self):
        self.cfg = OutputConfig(
            osc_enabled=True,
            osc_host="127.0.0.1",
            osc_port=8005,
            udp_enabled=True,
            udp_host="127.0.0.1",
            udp_port=9005,
            mouse_enabled=False
        )
        self.dispatcher = OutputDispatcher(self.cfg)

    def test_udp_dispatch(self):
        # Setup local UDP listener
        received_packets = []
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(("127.0.0.1", 9005))
        sock.settimeout(0.5)

        track = Track(id=1, x=0.5, y=-0.2, norm_x=0.6, norm_y=0.45)
        events = [{"type": "enter", "track_id": 1, "x": 0.5, "y": -0.2}]

        self.dispatcher.dispatch_frame([track], events, {})

        data, _ = sock.recvfrom(4096)
        sock.close()
        self.assertTrue(b"track_count" in data)
        self.assertTrue(b'"id":1' in data or b'"id": 1' in data)

    def test_test_triggers(self):
        # OSC test message
        osc_res = self.dispatcher.send_test_osc()
        self.assertTrue(osc_res)
        # UDP test packet
        udp_res = self.dispatcher.send_test_udp()
        self.assertTrue(udp_res)


if __name__ == "__main__":
    unittest.main()

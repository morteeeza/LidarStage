"""
Integration test verifying HTTP server, WebSocket client handshake,
state streaming, and command processing.
"""

import asyncio
import base64
import hashlib
import json
import os
import http.client
import struct
import tempfile
import time
import urllib.request
import unittest

from backend.calibration import ProfileManager
from backend.server import LidarStageCore, LidarStageServer, WS_GUID


class TestIntegration(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls._tmp_dir = tempfile.TemporaryDirectory()
        cls.core = LidarStageCore(config_path=os.path.join(cls._tmp_dir.name, "test_cfg.json"))
        cls.core.profile_manager = ProfileManager(profiles_dir=os.path.join(cls._tmp_dir.name, "profiles"))
        cls.core.start(source="mock")
        cls.server = LidarStageServer(cls.core, host="127.0.0.1", port=8089, static_dir="frontend/dist")
        cls.server.start()
        time.sleep(0.5)

    @classmethod
    def tearDownClass(cls):
        cls.core.transport.stop()
        cls.server.stop()
        try:
            cls.core.native_engine and cls.core.native_engine.close()
        except Exception:
            pass
        cls._tmp_dir.cleanup()

    def test_http_index_served(self):
        url = "http://127.0.0.1:8089/"
        req = urllib.request.urlopen(url, timeout=2.0)
        self.assertEqual(req.status, 200)
        html = req.read().decode("utf-8")
        self.assertTrue("<title>LidarStage" in html)

    def test_websocket_connection_and_state(self):
        async def run_ws():
            reader, writer = await asyncio.open_connection("127.0.0.1", 8089)

            # 1. Send WebSocket upgrade request
            sec_key = base64.b64encode(os.urandom(16)).decode()
            req = (
                f"GET /ws HTTP/1.1\r\n"
                f"Host: 127.0.0.1:8089\r\n"
                f"Upgrade: websocket\r\n"
                f"Connection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {sec_key}\r\n"
                f"Sec-WebSocket-Version: 13\r\n\r\n"
            )
            writer.write(req.encode())
            await writer.drain()

            # Read handshake response
            res = await reader.readuntil(b"\r\n\r\n")
            self.assertTrue(b"101 Switching Protocols" in res)

            # 2. Read initial init message
            hdr = await reader.readexactly(2)
            length = hdr[1] & 0x7F
            if length == 126:
                ext = await reader.readexactly(2)
                length = struct.unpack("!H", ext)[0]
            payload = await reader.readexactly(length)
            init_data = json.loads(payload.decode())
            self.assertEqual(init_data.get("type"), "init")

            # 3. Read at least one broadcasted state frame
            hdr2 = await reader.readexactly(2)
            length2 = hdr2[1] & 0x7F
            if length2 == 126:
                ext2 = await reader.readexactly(2)
                length2 = struct.unpack("!H", ext2)[0]
            payload2 = await reader.readexactly(length2)
            state_data = json.loads(payload2.decode())
            self.assertEqual(state_data.get("type"), "state")
            self.assertIn("points", state_data)
            self.assertIn("tracks", state_data)
            self.assertIn("zone", state_data)
            self.assertIn("calibration_session", state_data)
            self.assertIn("pointer", state_data)

            writer.close()
            await writer.wait_closed()

        asyncio.run(run_ws())

    def test_calibration_and_pointer_commands(self):
        # Test core command dispatcher directly
        # 1. Start calibration
        res_start = self.core.handle_command({
            "action": "cal_start",
            "mode": "4_POINT",
            "res_width": 1920,
            "res_height": 1080
        })
        self.assertEqual(res_start["status"], "ok")
        self.assertTrue(self.core.calibration_session.is_active)

        # 2. Feed 4 points
        for i, (sx, sy) in enumerate([(-1.0, 1.0), (1.0, 1.0), (1.0, -1.0), (-1.0, -1.0)]):
            res_feed = self.core.handle_command({
                "action": "cal_feed_point",
                "sensor_x": sx,
                "sensor_y": sy
            })
            self.assertEqual(res_feed["status"], "ok")

        self.assertTrue(self.core.calibration_session.is_completed)

        # 3. Accept calibration
        res_accept = self.core.handle_command({
            "action": "cal_accept",
            "profile_name": "Integration Test Profile"
        })
        self.assertEqual(res_accept["status"], "ok")
        self.assertIsNotNone(self.core.config.calibration.homography_matrix)

        # 4. Pointer commands
        res_ptr = self.core.handle_command({
            "action": "pointer_set_mode",
            "pointer_enabled": True,
            "click_enabled": True
        })
        self.assertEqual(res_ptr["status"], "ok")

        # 5. Emergency stop
        res_stop = self.core.handle_command({
            "action": "pointer_emergency_stop"
        })
        self.assertEqual(res_stop["status"], "ok")
        self.assertTrue(self.core.pointer_engine.config.emergency_stop_active)

        # 6. Reset emergency stop
        res_reset = self.core.handle_command({
            "action": "pointer_reset_emergency"
        })
        self.assertEqual(res_reset["status"], "ok")
        self.assertFalse(self.core.pointer_engine.config.emergency_stop_active)

        # 7. Serial port list & connect commands
        res_ports = self.core.handle_command({"action": "list_ports"})
        self.assertEqual(res_ports["status"], "ok")
        self.assertIsInstance(res_ports["ports"], list)

        res_conn = self.core.handle_command({
            "action": "connect_serial",
            "port": "COM3",
            "baudrate": 230400
        })
        self.assertEqual(res_conn["status"], "ok")
        self.assertEqual(res_conn["port"], "COM3")
        self.assertEqual(res_conn["baudrate"], 230400)

        res_disconn = self.core.handle_command({"action": "disconnect_serial"})
        self.assertEqual(res_disconn["status"], "ok")
        self.assertEqual(res_disconn["source"], "disconnected")
        self.core.set_source("mock")

    def test_path_traversal_blocked(self):
        """Security: Static HTTP server must forbid directory traversal outside static_dir."""
        conn = http.client.HTTPConnection("127.0.0.1", 8089)
        conn.request("GET", "/../../backend/config.py")
        res = conn.getresponse()
        self.assertEqual(res.status, 403)
        body = res.read().decode()
        self.assertIn("Forbidden", body)
        conn.close()

    def test_websocket_ping_pong(self):
        """RFC 6455 Ping frames (0x09) must elicit Pong frames (0x0A) with identical payload without disconnect."""
        async def run_ping():
            reader, writer = await asyncio.open_connection("127.0.0.1", 8089)

            # Handshake
            sec_key = base64.b64encode(os.urandom(16)).decode()
            req = (
                f"GET /ws HTTP/1.1\r\n"
                f"Host: 127.0.0.1:8089\r\n"
                f"Upgrade: websocket\r\n"
                f"Connection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {sec_key}\r\n"
                f"Sec-WebSocket-Version: 13\r\n\r\n"
            )
            writer.write(req.encode())
            await writer.drain()
            await reader.readuntil(b"\r\n\r\n")

            # Consume init message
            hdr = await reader.readexactly(2)
            length = hdr[1] & 0x7F
            if length == 126:
                ext = await reader.readexactly(2)
                length = struct.unpack("!H", ext)[0]
            await reader.readexactly(length)

            # Send a Ping frame (opcode 0x09) with masked payload "PING_123"
            payload = b"PING_123"
            mask = b"\x11\x22\x33\x44"
            masked_payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
            ping_frame = bytearray([0x89, 0x80 | len(payload)]) + mask + masked_payload
            writer.write(ping_frame)
            await writer.drain()

            # Read response frames until we receive Pong (opcode 0x0A)
            pong_received = False
            for _ in range(5):
                frame_hdr = await reader.readexactly(2)
                op = frame_hdr[0] & 0x0F
                plen = frame_hdr[1] & 0x7F
                if plen == 126:
                    ext = await reader.readexactly(2)
                    plen = struct.unpack("!H", ext)[0]
                elif plen == 127:
                    ext = await reader.readexactly(8)
                    plen = struct.unpack("!Q", ext)[0]
                pdata = await reader.readexactly(plen)
                if op == 0x0A:
                    self.assertEqual(pdata, b"PING_123")
                    pong_received = True
                    break

            self.assertTrue(pong_received, "Server did not return a Pong frame!")

            # Verify connection is still open by sending a command
            cmd_data = json.dumps({"action": "list_ports"}).encode("utf-8")
            mask2 = b"\x55\x66\x77\x88"
            masked_cmd = bytes(b ^ mask2[i % 4] for i, b in enumerate(cmd_data))
            cmd_frame = bytearray([0x81, 0x80 | len(cmd_data)]) + mask2 + masked_cmd
            writer.write(cmd_frame)
            await writer.drain()

            # Read until response to command
            got_cmd_resp = False
            for _ in range(5):
                cmd_resp_hdr = await reader.readexactly(2)
                c_op = cmd_resp_hdr[0] & 0x0F
                c_plen = cmd_resp_hdr[1] & 0x7F
                if c_plen == 126:
                    c_ext = await reader.readexactly(2)
                    c_plen = struct.unpack("!H", c_ext)[0]
                elif c_plen == 127:
                    c_ext = await reader.readexactly(8)
                    c_plen = struct.unpack("!Q", c_ext)[0]
                c_pdata = await reader.readexactly(c_plen)
                if c_op == 0x01:
                    resp_json = json.loads(c_pdata.decode())
                    if resp_json.get("action") == "list_ports":
                        self.assertEqual(resp_json.get("status"), "ok")
                        got_cmd_resp = True
                        break

            self.assertTrue(got_cmd_resp)

            writer.close()
            await writer.wait_closed()

        asyncio.run(run_ping())


if __name__ == "__main__":
    unittest.main()

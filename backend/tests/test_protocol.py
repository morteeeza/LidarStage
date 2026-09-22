"""
Unit tests for protocol framing, CRC8, wrap-around, and decoding.
"""

import unittest
from backend.protocol import (
    cal_crc8, LdLidarPacketFramer, FrameAssembler, build_synthetic_packet,
    PKG_HEADER, DATA_PKG_INFO, PACKET_SIZE
)

class TestProtocol(unittest.TestCase):

    def test_crc_calculation(self):
        # Test synthetic packet CRC integrity
        packet = build_synthetic_packet(start_angle_deg=0.0, end_angle_deg=10.0, speed_dps=3600)
        self.assertEqual(len(packet), PACKET_SIZE)
        self.assertEqual(packet[0], PKG_HEADER)
        self.assertEqual(packet[1], DATA_PKG_INFO)
        # CRC of first 46 bytes should match byte 46
        expected_crc = packet[46]
        self.assertEqual(cal_crc8(packet, 46), expected_crc)

    def test_packet_framer_single_packet(self):
        framer = LdLidarPacketFramer()
        packet_bytes = build_synthetic_packet(
            start_angle_deg=10.0,
            end_angle_deg=20.0,
            speed_dps=3600,
            distances=[1000 + i * 50 for i in range(12)],
            intensities=[150 + i for i in range(12)]
        )
        packets = framer.feed(packet_bytes)
        self.assertEqual(len(packets), 1)
        pkt = packets[0]
        self.assertAlmostEqual(pkt.start_angle, 10.0, places=2)
        self.assertAlmostEqual(pkt.end_angle, 20.0, places=2)
        self.assertEqual(len(pkt.points), 12)
        self.assertEqual(pkt.points[0].distance, 1000)
        self.assertEqual(pkt.points[11].distance, 1000 + 11 * 50)
        # Verify step = (20.0 - 10.0) / 11 = 0.90909°
        step = 10.0 / 11.0
        for i, pt in enumerate(pkt.points):
            self.assertAlmostEqual(pt.angle, 10.0 + i * step, places=2)

    def test_angle_wrap_around(self):
        framer = LdLidarPacketFramer()
        # Packet spanning 358° to 2° (4° difference across 0°)
        packet_bytes = build_synthetic_packet(
            start_angle_deg=358.0,
            end_angle_deg=2.0,
            speed_dps=3600
        )
        packets = framer.feed(packet_bytes)
        self.assertEqual(len(packets), 1)
        pkt = packets[0]
        self.assertAlmostEqual(pkt.start_angle, 358.0, places=2)
        self.assertAlmostEqual(pkt.end_angle, 2.0, places=2)
        # diff = (200 + 36000 - 35800) % 36000 = 400 (4.0°)
        # step = 4.0 / 11 = ~0.3636°
        first_pt = pkt.points[0]
        last_pt = pkt.points[11]
        self.assertAlmostEqual(first_pt.angle, 358.0, places=2)
        self.assertAlmostEqual(last_pt.angle, 2.0, places=2)
        # Middle point wraps past 360 to ~0
        for pt in pkt.points:
            self.assertTrue(0.0 <= pt.angle < 360.0)

    def test_corrupted_stream_recovery(self):
        framer = LdLidarPacketFramer()
        valid_packet = build_synthetic_packet(0.0, 5.0)
        # Corrupt data: garbage bytes before packet, and bit flip in CRC
        corrupt_packet = bytearray(valid_packet)
        corrupt_packet[46] ^= 0xFF  # Corrupt CRC

        noisy_stream = b"\x00\xFF\x12\x54\x99" + bytes(corrupt_packet) + b"\xDE\xAD" + valid_packet
        packets = framer.feed(noisy_stream)

        # Should recover and decode the valid packet
        self.assertEqual(len(packets), 1)
        self.assertGreater(framer.diagnostics.discarded_bytes, 0)
        self.assertEqual(framer.diagnostics.crc_failures, 1)
        self.assertEqual(framer.diagnostics.packets_decoded, 1)

    def test_frame_assembler_revolution(self):
        assembler = FrameAssembler()
        framer = LdLidarPacketFramer()

        # Simulate full 360 revolution with 36 packets (10 deg each)
        completed_frames = []
        for p in range(37):
            start = (p * 10.0) % 360.0
            end = ((p + 1) * 10.0) % 360.0
            raw = build_synthetic_packet(start, end)
            pkts = framer.feed(raw)
            for pkt in pkts:
                frame = assembler.add_packet(pkt)
                if frame:
                    completed_frames.append(frame)

        self.assertEqual(len(completed_frames), 1)
        self.assertGreaterEqual(len(completed_frames[0]), 360)


if __name__ == "__main__":
    unittest.main()

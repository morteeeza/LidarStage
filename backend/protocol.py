"""
LidarStage - Core Protocol Decoder
Direct implementation derived from official LDROBOT SDK (ldlidar_protocol.cpp & ldlidar_dataprocess.cpp).
Primary Reference: h:/lidar new/ldlidar_sdk-master

Compatible with: LD06, LD19, STL-19P, D500, STL_06P
"""

from dataclasses import dataclass, field
import struct
import time
from typing import List, Optional, Tuple, Callable

# Constants verified from ldlidar_protocol.h
PKG_HEADER = 0x54         # Packet header byte (84 in decimal)
DATA_PKG_INFO = 0x2C      # Point cloud data packet info byte (44 in decimal)
POINT_PER_PACK = 12       # 12 measurement points per packet
PACKET_SIZE = 47          # 1 + 1 + 2 + 2 + 12*3 + 2 + 2 + 1 = 47 bytes
HEALTH_PKG_INFO = 0xE0    # Health status packet
MANUFACT_PKG_INF = 0x0F   # Manufacturer info packet

# 256-byte CRC8 lookup table verified from src/ldlidar_protocol.cpp
CRC_TABLE = bytes([
    0x00, 0x4d, 0x9a, 0xd7, 0x79, 0x34, 0xe3, 0xae, 0xf2, 0xbf, 0x68, 0x25,
    0x8b, 0xc6, 0x11, 0x5c, 0xa9, 0xe4, 0x33, 0x7e, 0xd0, 0x9d, 0x4a, 0x07,
    0x5b, 0x16, 0xc1, 0x8c, 0x22, 0x6f, 0xb8, 0xf5, 0x1f, 0x52, 0x85, 0xc8,
    0x66, 0x2b, 0xfc, 0xb1, 0xed, 0xa0, 0x77, 0x3a, 0x94, 0xd9, 0x0e, 0x43,
    0xb6, 0xfb, 0x2c, 0x61, 0xcf, 0x82, 0x55, 0x18, 0x44, 0x09, 0xde, 0x93,
    0x3d, 0x70, 0xa7, 0xea, 0x3e, 0x73, 0xa4, 0xe9, 0x47, 0x0a, 0xdd, 0x90,
    0xcc, 0x81, 0x56, 0x1b, 0xb5, 0xf8, 0x2f, 0x62, 0x97, 0xda, 0x0d, 0x40,
    0xee, 0xa3, 0x74, 0x39, 0x65, 0x28, 0xff, 0xb2, 0x1c, 0x51, 0x86, 0xcb,
    0x21, 0x6c, 0xbb, 0xf6, 0x58, 0x15, 0xc2, 0x8f, 0xd3, 0x9e, 0x49, 0x04,
    0xaa, 0xe7, 0x30, 0x7d, 0x88, 0xc5, 0x12, 0x5f, 0xf1, 0xbc, 0x6b, 0x26,
    0x7a, 0x37, 0xe0, 0xad, 0x03, 0x4e, 0x99, 0xd4, 0x7c, 0x31, 0xe6, 0xab,
    0x05, 0x48, 0x9f, 0xd2, 0x8e, 0xc3, 0x14, 0x59, 0xf7, 0xba, 0x6d, 0x20,
    0xd5, 0x98, 0x4f, 0x02, 0xac, 0xe1, 0x36, 0x7b, 0x27, 0x6a, 0xbd, 0xf0,
    0x5e, 0x13, 0xc4, 0x89, 0x63, 0x2e, 0xf9, 0xb4, 0x1a, 0x57, 0x80, 0xcd,
    0x91, 0xdc, 0x0b, 0x46, 0xe8, 0xa5, 0x72, 0x3f, 0xca, 0x87, 0x50, 0x1d,
    0xb3, 0xfe, 0x29, 0x64, 0x38, 0x75, 0xa2, 0xef, 0x41, 0x0c, 0xdb, 0x96,
    0x42, 0x0f, 0xd8, 0x95, 0x3b, 0x76, 0xa1, 0xec, 0xb0, 0xfd, 0x2a, 0x67,
    0xc9, 0x84, 0x53, 0x1e, 0xeb, 0xa6, 0x71, 0x3c, 0x92, 0xdf, 0x08, 0x45,
    0x19, 0x54, 0x83, 0xce, 0x60, 0x2d, 0xfa, 0xb7, 0x5d, 0x10, 0xc7, 0x8a,
    0x24, 0x69, 0xbe, 0xf3, 0xaf, 0xe2, 0x35, 0x78, 0xd6, 0x9b, 0x4c, 0x01,
    0xf4, 0xb9, 0x6e, 0x23, 0x8d, 0xc0, 0x17, 0x5a, 0x06, 0x4b, 0x9c, 0xd1,
    0x7f, 0x32, 0xe5, 0xa8
])

def cal_crc8(data: bytes, length: Optional[int] = None) -> int:
    """
    Computes CRC8 over data up to length bytes using official LDROBOT table.
    Verified in src/ldlidar_protocol.cpp.
    """
    if length is None:
        length = len(data)
    crc = 0
    for i in range(length):
        crc = CRC_TABLE[(crc ^ data[i]) & 0xFF]
    return crc


@dataclass(slots=True)
class RawPoint:
    angle: float                 # Degrees [0.0, 360.0)
    distance: int                # Millimeters
    intensity: int               # 0 - 255
    timestamp_ns: int = 0        # Host monotonic timestamp in nanoseconds
    is_valid: bool = True        # True if distance > 0


@dataclass
class DecodedPacket:
    speed_dps: int               # Spin speed in deg/s (speed_dps / 360.0 = Hz)
    start_angle: float           # Degrees
    end_angle: float             # Degrees
    sensor_timestamp_ms: int     # 0..30000 ms
    points: List[RawPoint]       # 12 samples
    host_timestamp_ns: int       # Monotonic host clock


@dataclass
class ProtocolDiagnostics:
    bytes_received: int = 0
    packets_received: int = 0
    packets_decoded: int = 0
    invalid_packets: int = 0
    crc_failures: int = 0
    discarded_bytes: int = 0
    invalid_samples: int = 0
    dropped_packets: int = 0
    incomplete_scans: int = 0
    completed_scans: int = 0
    dropped_scans: int = 0
    reconnects: int = 0
    last_speed_hz: float = 0.0
    last_packet_time: float = 0.0

    @property
    def total_packets(self) -> int:
        return self.packets_received

    def to_dict(self) -> dict:
        return {
            "bytes_received": self.bytes_received,
            "packets_received": self.packets_received,
            "total_packets": self.packets_received,
            "packets_decoded": self.packets_decoded,
            "invalid_packets": self.invalid_packets,
            "crc_failures": self.crc_failures,
            "discarded_bytes": self.discarded_bytes,
            "invalid_samples": self.invalid_samples,
            "dropped_packets": self.dropped_packets,
            "incomplete_scans": self.incomplete_scans,
            "completed_scans": self.completed_scans,
            "dropped_scans": self.dropped_scans,
            "reconnects": self.reconnects,
            "last_speed_hz": round(self.last_speed_hz, 2),
            "last_packet_time": round(self.last_packet_time, 3),
        }


class LdLidarPacketFramer:
    """
    High-throughput stream framer and decoder.
    Maintains a rolling byte buffer, searches for 0x54 0x2C headers,
    verifies CRC8, and decodes 12-sample points using exact SDK math.
    """
    def __init__(self):
        self.buffer = bytearray()
        self.diagnostics = ProtocolDiagnostics()
        self.max_buffer_size = 65536  # Safety cap against memory exhaustion
        self._last_pkg_timestamp = 0

    def feed(self, data: bytes, arrival_time_ns: Optional[int] = None) -> List[DecodedPacket]:
        """
        Feed raw serial bytes and return any successfully framed and decoded packets.
        Uses single-pass cursor indexing to avoid O(N^2) bytearray slicing.
        """
        if arrival_time_ns is None:
            arrival_time_ns = time.perf_counter_ns()

        self.diagnostics.bytes_received += len(data)
        self.buffer.extend(data)

        # Cap buffer if runaway
        if len(self.buffer) > self.max_buffer_size:
            discard_len = len(self.buffer) - self.max_buffer_size
            del self.buffer[:discard_len]
            self.diagnostics.discarded_bytes += discard_len

        decoded_packets: List[DecodedPacket] = []
        cursor = 0
        buf_len = len(self.buffer)

        while (buf_len - cursor) >= PACKET_SIZE:
            # Look for 0x54 header
            if self.buffer[cursor] != PKG_HEADER:
                # Find next candidate 0x54
                next_header = self.buffer.find(bytes([PKG_HEADER]), cursor)
                if next_header == -1:
                    self.diagnostics.discarded_bytes += (buf_len - cursor)
                    cursor = buf_len
                    break
                else:
                    self.diagnostics.discarded_bytes += (next_header - cursor)
                    cursor = next_header
                    if (buf_len - cursor) < PACKET_SIZE:
                        break

            # Check secondary ver_len byte (0x2C)
            if self.buffer[cursor + 1] != DATA_PKG_INFO:
                # Discard the single invalid header byte and resume search
                self.diagnostics.discarded_bytes += 1
                cursor += 1
                continue

            # We have at least 47 bytes starting with 0x54 0x2C
            candidate = bytes(self.buffer[cursor : cursor + PACKET_SIZE])
            self.diagnostics.packets_received += 1

            # Validate CRC8 (first 46 bytes)
            expected_crc = candidate[46]
            computed_crc = cal_crc8(candidate, 46)

            if computed_crc != expected_crc:
                self.diagnostics.crc_failures += 1
                self.diagnostics.invalid_packets += 1
                # Slide forward by 1 byte to recover framing
                cursor += 1
                continue

            # Valid packet! Advance cursor by PACKET_SIZE
            cursor += PACKET_SIZE
            self.diagnostics.packets_decoded += 1

            packet = self._decode_packet(candidate, arrival_time_ns=arrival_time_ns)
            if packet:
                decoded_packets.append(packet)

        if cursor > 0:
            del self.buffer[:cursor]

        return decoded_packets

    def _decode_packet(self, raw_pkt: bytes, arrival_time_ns: Optional[int] = None) -> Optional[DecodedPacket]:
        """
        Decodes a verified 47-byte packet.
        Follows ldlidar_dataprocess.cpp angle interpolation and endianness.
        """
        now_ns = arrival_time_ns if arrival_time_ns is not None else time.perf_counter_ns()
        self.diagnostics.last_packet_time = time.time()

        # Unpack header fields:
        # 0: header (0x54)
        # 1: ver_len (0x2C)
        # 2..3: speed (uint16 LE)
        # 4..5: start_angle (uint16 LE)
        speed, start_angle_raw = struct.unpack_from("<HH", raw_pkt, 2)
        end_angle_raw, timestamp = struct.unpack_from("<HH", raw_pkt, 42)

        speed_hz = speed / 360.0
        self.diagnostics.last_speed_hz = speed_hz

        # Angular interpolation math directly verified from ldlidar_dataprocess.cpp:
        # uint32_t diff = ((uint32_t)datapkg.end_angle + 36000 - (uint32_t)datapkg.start_angle) % 36000;
        # float step = diff / (POINT_PER_PACK - 1) / 100.0;
        # float start = (double)datapkg.start_angle / 100.0;
        diff = (end_angle_raw + 36000 - start_angle_raw) % 36000
        step = (diff / 11.0) / 100.0
        start = start_angle_raw / 100.0
        end = end_angle_raw / 100.0

        points: List[RawPoint] = []
        offset = 6
        for i in range(POINT_PER_PACK):
            distance, intensity = struct.unpack_from("<HB", raw_pkt, offset)
            offset += 3

            angle = start + i * step
            if angle >= 360.0:
                angle -= 360.0

            is_valid = distance > 0
            if not is_valid:
                self.diagnostics.invalid_samples += 1

            points.append(RawPoint(
                angle=angle,
                distance=distance,
                intensity=intensity,
                timestamp_ns=now_ns,
                is_valid=is_valid
            ))

        return DecodedPacket(
            speed_dps=speed,
            start_angle=start,
            end_angle=end,
            sensor_timestamp_ms=timestamp,
            points=points,
            host_timestamp_ns=now_ns
        )


@dataclass
class FrameEnvelope:
    points: List[RawPoint]
    speed_hz: float
    arrival_mono: float
    session_id: Optional[str] = None
    generation: int = 0


class FrameAssembler:
    """
    Assembles raw packets into a coherent 360° laser scan revolution.
    Triggers when angle wraps from > 340° to < 20° (as in SDK AssemblePacket).
    Guarantees arrival_mono monotonic timestamp and discards partial scans across session transitions.
    """
    def __init__(
        self,
        on_frame: Optional[Callable[..., None]] = None,
        get_session_meta: Optional[Callable[[], Tuple[Optional[str], int]]] = None,
        diagnostics: Optional[ProtocolDiagnostics] = None,
        max_scan_age_sec: float = 0.40
    ):
        self.accumulated_points: List[RawPoint] = []
        self.last_angle: float = 0.0
        self.on_frame = on_frame
        self.get_session_meta = get_session_meta
        self.diagnostics = diagnostics
        self.max_scan_age_sec = max(0.1, float(max_scan_age_sec))
        self.scan_start_mono: float = time.perf_counter()
        self.current_speed_hz: float = 10.0
        self.scan_session_id: Optional[str] = None
        self.scan_generation: int = 0

    def reset_scan(self):
        """Discards in-flight partial scan on session or generation change."""
        if self.accumulated_points and self.diagnostics:
            self.diagnostics.incomplete_scans += 1
        self.accumulated_points.clear()
        self.last_angle = 0.0
        self.scan_session_id = None
        self.scan_generation = 0
        self.scan_start_mono = time.perf_counter()

    def add_packet(self, packet: DecodedPacket) -> Optional[List[RawPoint]]:
        self.current_speed_hz = packet.speed_dps / 360.0 if packet.speed_dps > 0 else 10.0
        completed_frame: Optional[List[RawPoint]] = None
        now_mono = time.perf_counter()

        # Check maximum scan age to prevent processing stale accumulated scans
        if self.accumulated_points and (now_mono - self.scan_start_mono) > self.max_scan_age_sec:
            if self.diagnostics:
                self.diagnostics.dropped_scans += 1
                self.diagnostics.incomplete_scans += 1
            self.accumulated_points.clear()
            self.scan_start_mono = now_mono

        if self.get_session_meta:
            curr_sid, curr_gen = self.get_session_meta()
            # If session or generation changed mid-scan, discard stale in-flight scan
            if self.accumulated_points and (self.scan_generation != curr_gen or self.scan_session_id != curr_sid):
                if self.diagnostics:
                    self.diagnostics.incomplete_scans += 1
                self.accumulated_points.clear()
                self.scan_session_id = curr_sid
                self.scan_generation = curr_gen
                self.scan_start_mono = now_mono
            elif not self.accumulated_points:
                self.scan_session_id = curr_sid
                self.scan_generation = curr_gen

        for pt in packet.points:
            # Validate angle and distance
            if pt.angle < 0.0 or pt.angle >= 360.0 or pt.distance > 15000:
                if self.diagnostics:
                    self.diagnostics.invalid_samples += 1
                continue

            if not self.accumulated_points:
                self.scan_start_mono = now_mono

            # Check 360° boundary transition: > 340 to < 20
            if pt.angle < 20.0 and self.last_angle > 340.0:
                if len(self.accumulated_points) >= 100:  # Minimum reasonable point count for full scan
                    arrival_mono = time.perf_counter()
                    completed_frame = list(self.accumulated_points)
                    if self.diagnostics:
                        self.diagnostics.completed_scans += 1
                    env = FrameEnvelope(
                        points=completed_frame,
                        speed_hz=self.current_speed_hz,
                        arrival_mono=arrival_mono,
                        session_id=self.scan_session_id,
                        generation=self.scan_generation
                    )
                    if self.on_frame:
                        try:
                            self.on_frame(env)
                        except TypeError:
                            self.on_frame(completed_frame, self.current_speed_hz)
                    self.accumulated_points.clear()
                    self.scan_start_mono = time.perf_counter()
                    if self.get_session_meta:
                        self.scan_session_id, self.scan_generation = self.get_session_meta()
            self.accumulated_points.append(pt)
            self.last_angle = pt.angle

        # Safety flush if too many points without wrap (e.g. stalled or high frequency)
        if len(self.accumulated_points) > 1200:
            if self.diagnostics:
                self.diagnostics.incomplete_scans += 1
            completed_frame = list(self.accumulated_points)
            self.accumulated_points.clear()
            self.scan_start_mono = time.perf_counter()

        return completed_frame


def build_synthetic_packet(start_angle_deg: float, end_angle_deg: float,
                           speed_dps: int = 3600, timestamp_ms: int = 1000,
                           distances: Optional[List[int]] = None,
                           intensities: Optional[List[int]] = None) -> bytes:
    """
    Constructs a physically accurate 47-byte packet with valid CRC8.
    Used for deterministic replay, testing, and offline visualization.
    """
    buf = bytearray(PACKET_SIZE)
    buf[0] = PKG_HEADER
    buf[1] = DATA_PKG_INFO
    speed = max(0, min(0xFFFF, int(speed_dps)))
    struct.pack_into("<H", buf, 2, speed)
    struct.pack_into("<H", buf, 4, int(round(start_angle_deg * 100)) % 36000)

    if distances is None:
        distances = [1500] * POINT_PER_PACK
    if intensities is None:
        intensities = [200] * POINT_PER_PACK

    offset = 6
    for i in range(POINT_PER_PACK):
        raw_dist = distances[i] if i < len(distances) else 0
        raw_inte = intensities[i] if i < len(intensities) else 0
        dist = max(0, min(0xFFFF, int(raw_dist)))
        inte = max(0, min(0xFF, int(raw_inte)))
        struct.pack_into("<HB", buf, offset, dist, inte)
        offset += 3

    struct.pack_into("<H", buf, 42, int(round(end_angle_deg * 100)) % 36000)
    struct.pack_into("<H", buf, 44, int(timestamp_ms) % 30000)

    # Compute CRC8 over first 46 bytes
    crc = cal_crc8(bytes(buf[:46]))
    buf[46] = crc
    return bytes(buf)

"""
LidarStage - Serial Transport & Watchdog
Handles physical serial port communication on Windows, auto-port discovery,
bounded backoff reconnection, watchdog health monitoring, and synthetic/replay feeds.
"""

from collections import deque
import ctypes
import math
import os
import threading
import time
from typing import Optional, List, Callable, Dict, Any

if os.name == "nt":
    try:
        ctypes.windll.winmm.timeBeginPeriod(1)
    except Exception:
        pass

try:
    import serial
    import serial.tools.list_ports
    SERIAL_AVAILABLE = True
except ImportError:
    SERIAL_AVAILABLE = False

from backend.config import SerialConfig
from backend.protocol import build_synthetic_packet, POINT_PER_PACK


class SerialPortInfo:
    @staticmethod
    def list_ports() -> List[Dict[str, str]]:
        if not SERIAL_AVAILABLE:
            return [{"port": "COM_MOCK", "description": "Virtual Mock Sensor", "hwid": "MOCK"}]
        ports = []
        for p in serial.tools.list_ports.comports():
            desc = p.description or ""
            hwid = p.hwid or ""
            ports.append({
                "port": p.device,
                "description": desc,
                "hwid": hwid
            })
        return ports


class RingBuffer:
    """Bounded thread-safe ring buffer for fast byte ingestion."""
    def __init__(self, capacity: int = 65536):
        self.capacity = capacity
        self.buffer = bytearray(capacity)
        self.head = 0
        self.tail = 0
        self.size = 0
        self.lock = threading.Lock()
        self.overflow_count = 0

    def write(self, data: bytes) -> int:
        with self.lock:
            n = len(data)
            if self.size + n > self.capacity:
                self.overflow_count += 1
                # Drop oldest to prevent stall
                excess = (self.size + n) - self.capacity
                self.head = (self.head + excess) % self.capacity
                self.size -= excess

            # Write data in 1 or 2 chunks
            first_chunk = min(n, self.capacity - self.tail)
            self.buffer[self.tail:self.tail + first_chunk] = data[:first_chunk]
            if first_chunk < n:
                second_chunk = n - first_chunk
                self.buffer[0:second_chunk] = data[first_chunk:]
            self.tail = (self.tail + n) % self.capacity
            self.size += n
            return n

    def read_all(self) -> bytes:
        with self.lock:
            if self.size == 0:
                return b""
            if self.tail > self.head:
                data = bytes(self.buffer[self.head:self.tail])
            else:
                data = bytes(self.buffer[self.head:self.capacity] + self.buffer[0:self.tail])
            self.head = 0
            self.tail = 0
            self.size = 0
            return data


class LidarTransport:
    """
    Manages transport lifecycle:
    - Physical Serial with auto-reconnect & watchdog
    - Mock Synthetic Feed (for offline dev/test)
    - Replay Feed
    """
    def __init__(self, config: SerialConfig, on_bytes_received: Callable[[bytes], None]):
        self.config = config
        self.on_bytes = on_bytes_received
        self.ring_buffer = RingBuffer(131072)

        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._watchdog_thread: Optional[threading.Thread] = None

        self._serial: Optional[Any] = None
        self.connected_port: Optional[str] = None
        self.is_connected = False
        self.is_streaming = False
        self.is_mock_mode = False
        self.reconnect_count = 0
        self.last_rx_time = 0.0

        # Synthetic simulation state
        self._mock_angle = 0.0
        self._mock_visitors = [
            {"x": -0.8, "y": 0.5, "vx": 0.015, "vy": 0.010, "radius": 0.3},
            {"x": 1.2, "y": -0.3, "vx": -0.012, "vy": 0.018, "radius": 0.35},
        ]

    def start(self, mock_mode: bool = False):
        if self._running:
            return
        self.is_mock_mode = mock_mode
        self._running = True

        if self.is_mock_mode or not SERIAL_AVAILABLE:
            self._thread = threading.Thread(target=self._mock_loop, name="LidarMockTransport", daemon=True)
            self._thread.start()
        else:
            self._thread = threading.Thread(target=self._serial_loop, name="LidarSerialTransport", daemon=True)
            self._thread.start()
            self._watchdog_thread = threading.Thread(target=self._watchdog_loop, name="LidarWatchdog", daemon=True)
            self._watchdog_thread.start()

    def stop(self):
        self._running = False
        self.is_connected = False
        self.is_streaming = False
        if self._serial:
            try:
                self._serial.close()
            except Exception:
                pass
            self._serial = None
        if self._thread and self._thread.is_alive() and threading.current_thread() != self._thread:
            try:
                self._thread.join(timeout=0.4)
            except Exception:
                pass
        self._thread = None
        if self._watchdog_thread and self._watchdog_thread.is_alive() and threading.current_thread() != self._watchdog_thread:
            try:
                self._watchdog_thread.join(timeout=0.4)
            except Exception:
                pass
        self._watchdog_thread = None

    def _find_target_port(self) -> Optional[str]:
        if self.config.port and self.config.port != "AUTO":
            return self.config.port

        # Auto-discovery heuristic
        available = SerialPortInfo.list_ports()
        for p in available:
            desc = p["description"].lower()
            hwid = p["hwid"].lower()
            # Common USB-UART bridge chips used by LiDARs (CP2102, CH340, FT232, PL2303, USB Serial)
            if any(k in desc or k in hwid for k in ["cp210", "ch340", "ftdi", "usb-serial", "serial port", "silicon labs"]):
                return p["port"]

        # If none matched heuristic, return first available COM port
        if available:
            return available[0]["port"]
        return None

    def _serial_loop(self):
        backoff = self.config.min_backoff_sec
        while self._running:
            port = self._find_target_port()
            if not port:
                if not getattr(self.config, "auto_reconnect", True):
                    self._running = False
                    break
                time.sleep(backoff)
                backoff = min(backoff * 1.5, self.config.max_backoff_sec)
                continue

            try:
                self.connected_port = port
                self._serial = serial.Serial(
                    port=port,
                    baudrate=self.config.baudrate,
                    bytesize=serial.EIGHTBITS,
                    parity=serial.PARITY_NONE,
                    stopbits=serial.STOPBITS_ONE,
                    timeout=self.config.timeout_sec
                )
                self.is_connected = True
                self.reconnect_count += 1
                backoff = self.config.min_backoff_sec
                self.last_rx_time = time.time()

                # Optional startup command (0xA0 = SET_START_LIDAR_SCAN)
                if self.config.send_start_command:
                    try:
                        # 0xA0 start command packet format: header(0x54) mode(0xA0) ...
                        cmd = bytes([0x54, 0xA0, 0x04, 0x00, 0x00, 0x00, 0x00, 0x00])
                        self._serial.write(cmd)
                    except Exception:
                        pass

                while self._running and self._serial and self._serial.is_open:
                    waiting = self._serial.in_waiting
                    if waiting > 0:
                        chunk = self._serial.read(waiting)
                        if chunk:
                            self.last_rx_time = time.time()
                            self.is_streaming = True
                            try:
                                self.on_bytes(chunk)
                            except Exception as cb_err:
                                print(f"[Transport] Error in on_bytes callback: {cb_err}")
                    else:
                        time.sleep(0.001)

            except Exception as e:
                self.is_connected = False
                self.is_streaming = False
                if self._serial:
                    try:
                        self._serial.close()
                    except Exception:
                        pass
                    self._serial = None
                if not getattr(self.config, "auto_reconnect", True):
                    self._running = False
                    break
                time.sleep(backoff)
                backoff = min(backoff * 1.5, self.config.max_backoff_sec)

    def _watchdog_loop(self):
        """Monitors serial heartbeat and triggers clean reconnect if data stalls."""
        while self._running:
            time.sleep(1.0)
            if self.is_connected and not self.is_mock_mode:
                idle_sec = time.time() - self.last_rx_time
                if idle_sec > 3.0:
                    # Sensor communication timed out
                    self.is_streaming = False
                    if self._serial:
                        try:
                            self._serial.close()
                        except Exception:
                            pass
                        self._serial = None

    def _mock_loop(self):
        """Generates authentic continuous 47-byte packets at ~10 Hz (4500 points/sec)."""
        self.is_connected = True
        self.is_streaming = True
        self.connected_port = "COM_SYNTHETIC"

        # Packet parameters for accurate ~10 Hz rotation on Windows timer resolution:
        # 375 packets/sec. Batch 6 packets per 16ms tick = 375 packets/sec
        batch_size = 6
        step_deg_per_packet = 360.0 / 375.0  # ~0.96 deg per packet
        tick_interval = 0.016

        while self._running:
            t_start = time.perf_counter()

            # Update moving visitors once per tick
            for v in self._mock_visitors:
                v["x"] += v["vx"]
                v["y"] += v["vy"]
                # Bounce within 2m interaction arena
                if abs(v["x"]) > 1.8:
                    v["vx"] = -v["vx"]
                if abs(v["y"]) > 1.8:
                    v["vy"] = -v["vy"]

            # Dispatch batch of packets
            for _ in range(batch_size):
                if not self._running:
                    break

                start_angle = self._mock_angle
                end_angle = (start_angle + step_deg_per_packet) % 360.0
                self._mock_angle = end_angle

                # Compute 12 points
                distances: List[int] = []
                intensities: List[int] = []
                for i in range(POINT_PER_PACK):
                    pt_angle = (start_angle + i * (step_deg_per_packet / 11.0)) % 360.0
                    rad = math.radians(pt_angle)
                    cos_a = math.cos(rad)
                    sin_a = math.sin(rad)

                    # Base arena wall distance (e.g. 3.5m circular wall with small jitter)
                    ray_dist = 3.5

                    # Check intersection with moving visitors
                    for v in self._mock_visitors:
                        proj = v["x"] * cos_a + v["y"] * sin_a
                        if proj > 0:
                            perp_dist_sq = (v["x"] - proj * cos_a)**2 + (v["y"] - proj * sin_a)**2
                            if perp_dist_sq < v["radius"]**2:
                                diff = max(0.0, v["radius"]**2 - perp_dist_sq)
                                hit_dist = proj - math.sqrt(diff)
                                if 0.05 < hit_dist < ray_dist:
                                    ray_dist = hit_dist

                    dist_mm = max(0, min(65535, int(ray_dist * 1000)))
                    # Occasional zero-distance / noise drop
                    if i == 5 and (int(start_angle) % 45 == 0):
                        dist_mm = 0
                        intensity = 0
                    else:
                        intensity = 180 + int(40 * math.sin(rad * 3))

                    distances.append(dist_mm)
                    intensities.append(intensity)

                raw_bytes = build_synthetic_packet(
                    start_angle_deg=start_angle,
                    end_angle_deg=end_angle,
                    speed_dps=3600,
                    timestamp_ms=int(time.time() * 1000) % 30000,
                    distances=distances,
                    intensities=intensities
                )

                self.last_rx_time = time.time()
                self.on_bytes(raw_bytes)

            elapsed = time.perf_counter() - t_start
            sleep_time = tick_interval - elapsed
            if sleep_time > 0:
                time.sleep(sleep_time)

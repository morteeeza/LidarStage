"""
LidarStage - Background Model & Dynamic Point Cloud Subtraction
Captures baseline static reflections (mounting brackets, cables, wall frame edges, floor)
over a clear stage interval and filters static points from real-time tracking.
"""

from dataclasses import dataclass, field
import math
import time
from typing import Dict, List, Optional, Tuple, Any
import numpy as np


def compute_sensor_state_hash(sensor_master: Any) -> str:
    """Computes a 16-hex fingerprint of sensor parameters affecting polar background mapping."""
    if sensor_master is None:
        return ""
    import hashlib
    sd = str(getattr(sensor_master, "scan_direction", "CLOCKWISE")).upper()
    ang = float(getattr(sensor_master, "angle_offset_deg", 0.0))
    fx = bool(getattr(sensor_master, "flip_x", False))
    fy = bool(getattr(sensor_master, "flip_y", False))
    rs = float(getattr(sensor_master, "range_scale_factor", 1.0))
    payload = f"{sd}_{ang:.4f}_{fx}_{fy}_{rs:.4f}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


@dataclass
class AngularBin:
    median_dist: float = 0.0
    std_dist: float = 0.0
    hit_count: int = 0
    raw_samples: List[float] = field(default_factory=list)


class BackgroundModel:
    """
    High-performance polar angular binning model for background subtraction.
    Divides the 360-degree scan plane into discrete angular bins (default: 720 bins = 0.5 deg resolution).
    Points matching the baseline distance within tolerance (e.g. 50mm) are flagged as static background.
    """
    def __init__(
        self,
        num_bins: int = 720,
        default_tolerance_m: float = 0.05,
        bin_count: Optional[int] = None,
        threshold_mm: Optional[float] = None,
        capture_duration_sec: Optional[float] = None
    ):
        if bin_count is not None:
            num_bins = bin_count
        if threshold_mm is not None:
            default_tolerance_m = threshold_mm * 0.001
        self.num_bins = max(360, num_bins)
        self.bin_resolution_deg = 360.0 / self.num_bins
        self.default_tolerance_m = default_tolerance_m

        self.bins: List[AngularBin] = [AngularBin() for _ in range(self.num_bins)]
        self._is_calibrated: bool = False
        self._is_capturing: bool = False
        self.sensor_state_hash: Optional[str] = None
        self.is_valid: bool = True
        self._pending_sensor_hash: Optional[str] = None
        self.capture_start_time: float = 0.0
        self._capture_start_perf: float = 0.0
        self.capture_duration_sec: float = capture_duration_sec if capture_duration_sec is not None else 3.0
        self.capture_frame_count: int = 0

    def _check_capture_timeout(self):
        if self._is_capturing and self._capture_start_perf > 0.0:
            if (time.perf_counter() - self._capture_start_perf) >= self.capture_duration_sec:
                if any(len(b.raw_samples) >= 3 for b in self.bins):
                    self._finalize_capture()

    @property
    def is_capturing(self) -> bool:
        self._check_capture_timeout()
        return self._is_capturing

    @is_capturing.setter
    def is_capturing(self, val: bool):
        self._is_capturing = bool(val)

    @property
    def is_calibrated(self) -> bool:
        self._check_capture_timeout()
        return self._is_calibrated

    @is_calibrated.setter
    def is_calibrated(self, val: bool):
        self._is_calibrated = bool(val)

    def get_bin_index(self, angle_deg: float) -> int:
        return int(math.floor((angle_deg % 360.0) / self.bin_resolution_deg)) % self.num_bins

    @property
    def captured_bins_count(self) -> int:
        return sum(1 for b in self.bins if b.hit_count > 0)

    def start_capture(self, duration_sec: Optional[float] = None, sensor_state_hash: Optional[str] = None):
        """Starts baseline capture for the specified duration (default: 3 seconds)."""
        if duration_sec is not None:
            self.capture_duration_sec = max(0.01, float(duration_sec))
        self.capture_start_time = time.time()
        self._capture_start_perf = time.perf_counter()
        self._is_capturing = True
        self._is_calibrated = False
        self.is_valid = True
        self._pending_sensor_hash = sensor_state_hash
        self.capture_frame_count = 0
        self.bins = [AngularBin() for _ in range(self.num_bins)]

    def feed_scan(self, points: List[Tuple[float, float, int]]):
        """
        Feeds a LiDAR scan frame during capture.
        Each point is (distance_m, angle_deg, intensity).
        """
        if not self._is_capturing:
            return

        now_perf = time.perf_counter()
        self.capture_frame_count += 1

        for dist_m, angle_deg, intensity in points:
            if dist_m <= 0.05:
                continue
            idx = int(math.floor((angle_deg % 360.0) / self.bin_resolution_deg)) % self.num_bins
            self.bins[idx].raw_samples.append(dist_m)

        if (now_perf - self._capture_start_perf) >= self.capture_duration_sec:
            self._finalize_capture()

    def _finalize_capture(self):
        """Computes baseline statistics (median, std, hit_count) for each angular bin."""
        for b in self.bins:
            if len(b.raw_samples) >= 3:
                b.median_dist = float(np.median(b.raw_samples))
                b.std_dist = float(np.std(b.raw_samples))
                b.hit_count = len(b.raw_samples)
            else:
                b.median_dist = 0.0
                b.std_dist = 0.0
                b.hit_count = len(b.raw_samples)
            b.raw_samples.clear()

        self._is_capturing = False
        self._is_calibrated = True
        self.is_valid = True
        if self._pending_sensor_hash:
            self.sensor_state_hash = self._pending_sensor_hash

    def is_static(
        self,
        dist_m: float,
        angle_deg: float,
        tolerance_m: Optional[float] = None
    ) -> bool:
        """
        Returns True if the point matches the static background within tolerance.
        Points that are static are filtered out from dynamic interactive tracking.
        """
        self._check_capture_timeout()
        if not self._is_calibrated or not self.is_valid or dist_m <= 0.0:
            return False

        tol = tolerance_m if tolerance_m is not None else self.default_tolerance_m
        idx = int(math.floor((angle_deg % 360.0) / self.bin_resolution_deg)) % self.num_bins
        b = self.bins[idx]

        if b.median_dist <= 0.05 or b.hit_count < 3:
            return False

        eff_tol = max(tol, b.std_dist * 2.5)
        return abs(dist_m - b.median_dist) <= eff_tol

    def clear(self):
        """Clears the baseline background model."""
        self.bins = [AngularBin() for _ in range(self.num_bins)]
        self._is_calibrated = False
        self._is_capturing = False
        self.capture_start_time = 0.0
        self._capture_start_perf = 0.0
        self.capture_frame_count = 0
        self.sensor_state_hash = None
        self.is_valid = True
        self._pending_sensor_hash = None

    @property
    def capture_progress(self) -> float:
        self._check_capture_timeout()
        if not self._is_capturing:
            return 1.0 if self._is_calibrated else 0.0
        elapsed = time.perf_counter() - self._capture_start_perf
        return min(1.0, max(0.0, elapsed / self.capture_duration_sec))

    def to_dict(self) -> Dict[str, Any]:
        """Serializes baseline model to dict for storage in venue wall_profile.json."""
        active_bins = {}
        for idx, b in enumerate(self.bins):
            if b.median_dist > 0.0:
                active_bins[str(idx)] = {
                    "m": round(b.median_dist, 4),
                    "s": round(b.std_dist, 4),
                    "n": b.hit_count
                }
        return {
            "num_bins": self.num_bins,
            "bin_res": round(self.bin_resolution_deg, 4),
            "is_calibrated": self.is_calibrated,
            "tolerance_m": self.default_tolerance_m,
            "sensor_state_hash": self.sensor_state_hash,
            "is_valid": self.is_valid,
            "active_bins": active_bins
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "BackgroundModel":
        num_bins = data.get("num_bins", 720)
        tol = data.get("tolerance_m", 0.05)
        model = cls(num_bins=num_bins, default_tolerance_m=tol)
        active_bins = data.get("active_bins", {})
        for idx_str, info in active_bins.items():
            idx = int(idx_str)
            if 0 <= idx < num_bins:
                model.bins[idx] = AngularBin(
                    median_dist=float(info.get("m", 0.0)),
                    std_dist=float(info.get("s", 0.0)),
                    hit_count=int(info.get("n", 0))
                )
        model.is_calibrated = data.get("is_calibrated", len(active_bins) > 0)
        model.sensor_state_hash = data.get("sensor_state_hash", None)
        model.is_valid = data.get("is_valid", True)
        return model

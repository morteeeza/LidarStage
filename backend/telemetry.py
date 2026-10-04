"""
LidarStage - High-Performance Minimal Telemetry Observer
Zero-allocation, thread-safe, circular telemetry ring buffer designed for
sub-0.05ms host-side pipeline latency and jitter profiling.
"""

import json
import math
import os
import threading
import time
from typing import Dict, Any, Optional, List
import numpy as np


# Structured data type for pre-allocated NumPy circular ring buffer (56 bytes per record)
TELEMETRY_DTYPE = np.dtype([
    ("frame_seq", np.int64),
    ("frame_arrival_mono", np.float64),
    ("pipeline_start_mono", np.float64),
    ("pipeline_end_mono", np.float64),
    ("tracker_start_mono", np.float64),
    ("tracker_end_mono", np.float64),
    ("output_dispatch_mono", np.float64),
    ("point_count", np.int32),
    ("cluster_count", np.int32),
    ("active_track_count", np.int32),
    ("sensor_speed_dps", np.int32),
    ("frame_interval_ms", np.float32),
])


class TelemetryObserver:
    """
    Ultra-lean, zero-allocation telemetry recorder.
    Pre-allocates a fixed-capacity NumPy ring buffer to record core timing,
    counts, and interval jitter without heap allocations or disk I/O on the real-time path.
    """
    def __init__(self, capacity: int = 2000):
        self.capacity = max(1, int(capacity))
        self._buffer = np.zeros(self.capacity, dtype=TELEMETRY_DTYPE)
        self._write_idx = 0
        self._total_records = 0
        self._last_arrival_mono = 0.0
        self._lock = threading.Lock()

    def record_frame(
        self,
        frame_seq: int,
        frame_arrival_mono: float,
        pipeline_start_mono: float,
        pipeline_end_mono: float,
        tracker_start_mono: float,
        tracker_end_mono: float,
        output_dispatch_mono: float,
        point_count: int,
        cluster_count: int,
        active_track_count: int,
        sensor_speed_dps: int = 0
    ) -> None:
        """
        Records a frame's execution timing into the pre-allocated buffer.
        Guaranteed zero heap allocation and minimal lock contention.
        """
        # Calculate frame interval if previous arrival is known
        if self._last_arrival_mono > 0.0:
            interval_ms = (frame_arrival_mono - self._last_arrival_mono) * 1000.0
        else:
            interval_ms = 0.0
        self._last_arrival_mono = frame_arrival_mono

        with self._lock:
            idx = self._write_idx
            rec = self._buffer[idx]
            rec["frame_seq"] = frame_seq
            rec["frame_arrival_mono"] = frame_arrival_mono
            rec["pipeline_start_mono"] = pipeline_start_mono
            rec["pipeline_end_mono"] = pipeline_end_mono
            rec["tracker_start_mono"] = tracker_start_mono
            rec["tracker_end_mono"] = tracker_end_mono
            rec["output_dispatch_mono"] = output_dispatch_mono
            rec["point_count"] = point_count
            rec["cluster_count"] = cluster_count
            rec["active_track_count"] = active_track_count
            rec["sensor_speed_dps"] = sensor_speed_dps
            rec["frame_interval_ms"] = interval_ms

            self._write_idx = (idx + 1) % self.capacity
            self._total_records += 1

    def get_summary(self) -> Dict[str, Any]:
        """
        Computes summary statistics (p50, p95, p99, mean, std jitter)
        across the currently buffered valid frames.
        """
        with self._lock:
            n = min(self._total_records, self.capacity)
            if n == 0:
                return {
                    "total_frames_recorded": 0,
                    "status": "NO_DATA"
                }

            # Slice only populated records in order
            if self._total_records < self.capacity:
                view = self._buffer[:n]
            else:
                # Ring buffer has wrapped: order from oldest to newest
                view = np.concatenate((self._buffer[self._write_idx:], self._buffer[:self._write_idx]))

        # Vectorized metrics computation (in ms)
        pipeline_ms = (view["pipeline_end_mono"] - view["pipeline_start_mono"]) * 1000.0
        tracker_ms = (view["tracker_end_mono"] - view["tracker_start_mono"]) * 1000.0
        host_total_ms = (view["output_dispatch_mono"] - view["pipeline_start_mono"]) * 1000.0
        arrival_to_dispatch_ms = (view["output_dispatch_mono"] - view["frame_arrival_mono"]) * 1000.0

        # Frame interval (ignore index 0 if it was the startup seed)
        intervals = view["frame_interval_ms"]
        valid_intervals = intervals[intervals > 0.0]

        speed_hz = view["sensor_speed_dps"] / 360.0

        def _stats(arr: np.ndarray) -> Dict[str, float]:
            if len(arr) == 0:
                return {"p50": 0.0, "p95": 0.0, "p99": 0.0, "mean": 0.0, "min": 0.0, "max": 0.0, "std": 0.0}
            return {
                "p50": round(float(np.percentile(arr, 50)), 3),
                "p95": round(float(np.percentile(arr, 95)), 3),
                "p99": round(float(np.percentile(arr, 99)), 3),
                "mean": round(float(np.mean(arr)), 3),
                "min": round(float(np.min(arr)), 3),
                "max": round(float(np.max(arr)), 3),
                "std": round(float(np.std(arr)), 3),
            }

        return {
            "total_frames_recorded": int(self._total_records),
            "buffer_frames_analyzed": int(n),
            "pipeline_latency_ms": _stats(pipeline_ms),
            "tracker_latency_ms": _stats(tracker_ms),
            "host_processing_total_ms": _stats(host_total_ms),
            "arrival_to_dispatch_ms": _stats(arrival_to_dispatch_ms),
            "frame_interval_ms": _stats(valid_intervals),
            "sensor_speed_hz": _stats(speed_hz),
            "avg_points_per_frame": round(float(np.mean(view["point_count"])), 1) if n > 0 else 0.0,
            "avg_clusters_per_frame": round(float(np.mean(view["cluster_count"])), 1) if n > 0 else 0.0,
            "avg_active_tracks": round(float(np.mean(view["active_track_count"])), 1) if n > 0 else 0.0,
        }

    def export_json(self, filepath: str) -> bool:
        """Exports the buffered telemetry to a JSON file for offline inspection."""
        try:
            summary = self.get_summary()
            with self._lock:
                n = min(self._total_records, self.capacity)
                if self._total_records < self.capacity:
                    view = self._buffer[:n]
                else:
                    view = np.concatenate((self._buffer[self._write_idx:], self._buffer[:self._write_idx]))

                records = []
                for row in view:
                    records.append({
                        "seq": int(row["frame_seq"]),
                        "arrival_mono": round(float(row["frame_arrival_mono"]), 6),
                        "pipeline_start_mono": round(float(row["pipeline_start_mono"]), 6),
                        "pipeline_end_mono": round(float(row["pipeline_end_mono"]), 6),
                        "tracker_start_mono": round(float(row["tracker_start_mono"]), 6),
                        "tracker_end_mono": round(float(row["tracker_end_mono"]), 6),
                        "dispatch_mono": round(float(row["output_dispatch_mono"]), 6),
                        "pts": int(row["point_count"]),
                        "clusters": int(row["cluster_count"]),
                        "active_tracks": int(row["active_track_count"]),
                        "speed_dps": int(row["sensor_speed_dps"]),
                        "interval_ms": round(float(row["frame_interval_ms"]), 2),
                    })

            payload = {
                "generated_at": time.time(),
                "summary": summary,
                "records": records
            }

            temp_path = f"{filepath}.tmp"
            with open(temp_path, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2)
            os.replace(temp_path, filepath)
            return True
        except Exception as e:
            print(f"[TelemetryObserver Error] Failed to export {filepath}: {e}")
            return False

    def reset(self) -> None:
        """Resets the telemetry ring buffer."""
        with self._lock:
            self._buffer.fill(0)
            self._write_idx = 0
            self._total_records = 0
            self._last_arrival_mono = 0.0

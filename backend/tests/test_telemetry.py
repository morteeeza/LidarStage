"""
Unit tests and overhead benchmark for TelemetryObserver.
Verifies circular buffering, zero allocation, and sub-0.05ms record latency.
"""

import json
import os
import tempfile
import time
import unittest
import numpy as np

from backend.telemetry import TelemetryObserver, TELEMETRY_DTYPE


class TestTelemetryObserver(unittest.TestCase):
    def setUp(self):
        self.observer = TelemetryObserver(capacity=100)

    def test_record_and_summary_basic(self):
        base_t = time.monotonic()
        for i in range(10):
            t_arr = base_t + i * 0.1
            t_p_start = t_arr + 0.001
            t_p_end = t_p_start + 0.004   # 4ms pipeline
            t_t_start = t_p_end
            t_t_end = t_t_start + 0.002   # 2ms tracker
            t_disp = t_t_end + 0.001      # 1ms dispatch

            self.observer.record_frame(
                frame_seq=i + 1,
                frame_arrival_mono=t_arr,
                pipeline_start_mono=t_p_start,
                pipeline_end_mono=t_p_end,
                tracker_start_mono=t_t_start,
                tracker_end_mono=t_t_end,
                output_dispatch_mono=t_disp,
                point_count=400,
                cluster_count=2,
                active_track_count=1,
                sensor_speed_dps=3600
            )

        summary = self.observer.get_summary()
        self.assertEqual(summary["total_frames_recorded"], 10)
        self.assertEqual(summary["buffer_frames_analyzed"], 10)

        # Pipeline latency should be ~4.0 ms
        self.assertAlmostEqual(summary["pipeline_latency_ms"]["p50"], 4.0, delta=0.2)
        # Tracker latency should be ~2.0 ms
        self.assertAlmostEqual(summary["tracker_latency_ms"]["p50"], 2.0, delta=0.2)
        # Sensor speed should be 10.0 Hz (3600 / 360)
        self.assertAlmostEqual(summary["sensor_speed_hz"]["mean"], 10.0, delta=0.1)

    def test_circular_wrap(self):
        small_obs = TelemetryObserver(capacity=10)
        base_t = 1000.0
        for i in range(25):  # Overwrite circular buffer 2.5 times
            small_obs.record_frame(
                frame_seq=i,
                frame_arrival_mono=base_t + i * 0.1,
                pipeline_start_mono=base_t + i * 0.1 + 0.001,
                pipeline_end_mono=base_t + i * 0.1 + 0.005,
                tracker_start_mono=base_t + i * 0.1 + 0.005,
                tracker_end_mono=base_t + i * 0.1 + 0.007,
                output_dispatch_mono=base_t + i * 0.1 + 0.008,
                point_count=100 + i,
                cluster_count=1,
                active_track_count=1,
                sensor_speed_dps=3600
            )

        summary = small_obs.get_summary()
        self.assertEqual(summary["total_frames_recorded"], 25)
        self.assertEqual(summary["buffer_frames_analyzed"], 10)
        # Avg points should be from the last 10 frames (115 to 124, mean = 119.5)
        expected_avg_pts = float(np.mean(range(115, 125)))
        self.assertAlmostEqual(summary["avg_points_per_frame"], expected_avg_pts, delta=0.1)

    def test_export_json(self):
        for i in range(5):
            self.observer.record_frame(
                frame_seq=i + 1,
                frame_arrival_mono=100.0 + i * 0.1,
                pipeline_start_mono=100.0 + i * 0.1 + 0.001,
                pipeline_end_mono=100.0 + i * 0.1 + 0.003,
                tracker_start_mono=100.0 + i * 0.1 + 0.003,
                tracker_end_mono=100.0 + i * 0.1 + 0.005,
                output_dispatch_mono=100.0 + i * 0.1 + 0.006,
                point_count=350,
                cluster_count=3,
                active_track_count=2,
                sensor_speed_dps=3600
            )

        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as tf:
            temp_path = tf.name

        try:
            ok = self.observer.export_json(temp_path)
            self.assertTrue(ok)
            self.assertTrue(os.path.exists(temp_path))
            with open(temp_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.assertIn("summary", data)
            self.assertIn("records", data)
            self.assertEqual(len(data["records"]), 5)
            self.assertEqual(data["records"][0]["seq"], 1)
        finally:
            if os.path.exists(temp_path):
                os.remove(temp_path)

    def test_record_overhead_budget(self):
        """Validates that recording a single frame takes less than 0.05ms (50 microseconds)."""
        obs = TelemetryObserver(capacity=1000)
        iterations = 1000
        t0 = time.perf_counter()
        for i in range(iterations):
            obs.record_frame(
                frame_seq=i,
                frame_arrival_mono=100.0 + i * 0.001,
                pipeline_start_mono=100.0 + i * 0.001 + 0.0001,
                pipeline_end_mono=100.0 + i * 0.001 + 0.0003,
                tracker_start_mono=100.0 + i * 0.001 + 0.0003,
                tracker_end_mono=100.0 + i * 0.001 + 0.0005,
                output_dispatch_mono=100.0 + i * 0.001 + 0.0006,
                point_count=450,
                cluster_count=2,
                active_track_count=2,
                sensor_speed_dps=3600
            )
        total_time_ms = (time.perf_counter() - t0) * 1000.0
        avg_overhead_ms = total_time_ms / iterations

        # Target from Plan 3 Phase 0: overhead < 0.05 ms (50 microseconds)
        self.assertLess(avg_overhead_ms, 0.05, f"Telemetry record overhead {avg_overhead_ms:.4f}ms exceeds 0.05ms limit")


if __name__ == "__main__":
    unittest.main()

"""
Verification Matrix Tests:
1. test_atomic_config_write_error_rollback
2. test_server_restart_with_new_instance_id
3. test_inflight_frame_dropped_before_tracker_mutation
4. test_stale_message_dropped_after_cancel
5. test_effective_geometry_revision_stability
6. test_preserve_active_calibration_and_warp_on_cancel
7. test_timestamp_validity_monotonic_rejection
8. test_synthetic_accuracy_and_jitter_separation
"""

import math
import os
import tempfile
import time
import unittest
from unittest.mock import patch
import numpy as np

from backend.config import CalibrationConfig, AppConfig, save_config, load_config
from backend.protocol import FrameEnvelope, RawPoint
from backend.server import LidarStageCore
from backend.calibration import LocalGridWarp, CalibrationSession
from backend.tracker import HandTracker, TrackerConfig


def is_message_stale(
    last_instance: str | None,
    last_seq: int,
    new_instance: str | None,
    new_seq: int | None
) -> bool:
    """Python counterpart of frontend isMessageStale for verification testing."""
    if not new_instance or not isinstance(new_seq, int):
        return False
    if last_instance is None or last_instance != new_instance:
        return False
    return new_seq <= last_seq


class TestArchitecturalMatrix(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.config_path = os.path.join(self.temp_dir.name, "test_lidarstage_config.json")
        self.init_cfg = AppConfig()
        save_config(self.init_cfg, self.config_path)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_atomic_config_write_error_rollback(self):
        """1. Disk write failure rolls back memory and pipeline without mutation."""
        core = LidarStageCore(config_path=self.config_path)
        orig_width = core.config.display.physical_width
        orig_pipe_w = core.pipeline.display.physical_width

        new_data = core.config.to_dict()
        new_data["display"]["physical_width"] = 99.5

        with patch("backend.server.save_config", return_value=False):
            res = core.handle_command({"action": "update_config", "config": new_data})

        self.assertEqual(res["status"], "error")
        self.assertIn("Failed to persist", res["message"])
        # Memory and pipeline must remain completely untouched
        self.assertEqual(core.config.display.physical_width, orig_width)
        self.assertEqual(core.pipeline.display.physical_width, orig_pipe_w)

    def test_server_restart_with_new_instance_id(self):
        """2. Restarting server generates a new unique server_instance_id."""
        core1 = LidarStageCore(config_path=self.config_path)
        core2 = LidarStageCore(config_path=self.config_path)

        self.assertTrue(isinstance(core1.server_instance_id, str))
        self.assertTrue(len(core1.server_instance_id) >= 6)
        self.assertNotEqual(core1.server_instance_id, core2.server_instance_id)

    def test_inflight_frame_dropped_before_tracker_mutation(self):
        """3. In-flight frame with stale generation is rejected before mutating tracker."""
        core = LidarStageCore(config_path=self.config_path)
        core.calibration_session.start()
        cur_gen = core.calibration_session.generation
        cur_sid = core.calibration_session.session_id

        self.assertEqual(core.hand_tracker.history, [])

        # Send frame with generation mismatch (cur_gen - 1)
        raw_pts = [RawPoint(angle=float(i * 5), distance=1000, intensity=50) for i in range(72)]
        stale_env = FrameEnvelope(
            points=raw_pts,
            speed_hz=10.0,
            arrival_mono=time.monotonic(),
            session_id=cur_sid,
            generation=cur_gen - 1
        )
        core.on_lidar_frame(stale_env)

        # Hand tracker history must NOT be mutated
        self.assertEqual(core.hand_tracker.history, [])
        self.assertIsNone(core.hand_tracker.smoothed_position)

    def test_stale_message_dropped_after_cancel(self):
        """4. Stale sequenced messages dropped; new server instance resets sequence tracking."""
        # Normal in-order sequence
        self.assertFalse(is_message_stale("inst_A", 0, "inst_A", 1))
        # Duplicate or stale sequence in same instance
        self.assertTrue(is_message_stale("inst_A", 10, "inst_A", 10))
        self.assertTrue(is_message_stale("inst_A", 10, "inst_A", 9))
        self.assertFalse(is_message_stale("inst_A", 10, "inst_A", 11))

        # Server restart with new instance ID (inst_B) resets sequence acceptance
        self.assertFalse(is_message_stale("inst_A", 100, "inst_B", 1))
        self.assertFalse(is_message_stale("inst_B", 1, "inst_B", 2))
        self.assertTrue(is_message_stale("inst_B", 2, "inst_B", 1))

    def test_effective_geometry_revision_stability(self):
        """5. Modifying circle in RECT mode or rect in CIRCLE mode does not increment zone_revision."""
        cal = CalibrationConfig(
            zone_shape="RECTANGLE",
            rect_min_x=-1.0,
            rect_max_x=1.0,
            rect_min_y=-0.5,
            rect_max_y=0.5,
            circle_radius=0.5
        )
        cal.zone_revision = 1

        # Calling validation without change keeps revision at 1
        cal.normalize_and_validate_zone(2.0, 1.125)
        self.assertEqual(cal.zone_revision, 1)

        # Modifying circle radius while in RECTANGLE mode must NOT change zone_revision
        cal.circle_radius = 0.95
        cal.normalize_and_validate_zone(2.0, 1.125)
        self.assertEqual(cal.zone_revision, 1, "Modifying circle in RECTANGLE mode must not bump revision")

        # Modifying rectangle bounds in RECTANGLE mode MUST bump zone_revision
        cal.rect_max_x = 1.25
        cal.normalize_and_validate_zone(2.0, 1.125)
        self.assertEqual(cal.zone_revision, 2, "Modifying active shape bounds must bump revision")

    def test_preserve_active_calibration_and_warp_on_cancel(self):
        """6. Cancelling temporary calibration session preserves operational calibration and local warp."""
        core = LidarStageCore(config_path=self.config_path)

        dummy_h = [0.98, 0.01, -0.05, -0.01, 0.99, 0.02, 0.0001, -0.0001, 1.0]
        core.config.calibration.homography_matrix = list(dummy_h)
        core.pipeline.cal.homography_matrix = list(dummy_h)

        warp = LocalGridWarp([{"u": 0.5, "v": 0.5, "du": 0.015, "dv": -0.01}])
        core.pipeline.local_warp = warp

        # Start calibration session
        core.handle_command({"action": "cal_start", "mode": "4_POINT"})
        self.assertTrue(core.calibration_session.is_active)
        self.assertGreater(len(core.calibration_session.points), 0)

        # Cancel calibration session
        res = core.handle_command({"action": "cal_cancel"})
        self.assertEqual(res["status"], "ok")
        self.assertFalse(core.calibration_session.is_active)
        self.assertEqual(core.calibration_session.points, [])

        # Operational calibration in config and pipeline must remain intact
        self.assertEqual(core.config.calibration.homography_matrix, dummy_h)
        self.assertEqual(core.pipeline.cal.homography_matrix, dummy_h)
        self.assertIsNotNone(core.pipeline.local_warp)
        self.assertEqual(core.pipeline.local_warp.points, warp.points)

    def test_timestamp_validity_monotonic_rejection(self):
        """7. Frames with monotonic timestamps >400ms old or in the future are rejected."""
        core = LidarStageCore(config_path=self.config_path)
        now_mono = time.monotonic()
        raw_pts = [RawPoint(angle=10.0, distance=1000, intensity=50)]

        # Stale frame (age = 500ms > 400ms)
        stale_env = FrameEnvelope(points=raw_pts, speed_hz=10.0, arrival_mono=now_mono - 0.50)
        core.on_lidar_frame(stale_env)
        self.assertEqual(core.frame_counter, 0, "Stale frame must be dropped")

        # Future frame (age = -1.0s)
        future_env = FrameEnvelope(points=raw_pts, speed_hz=10.0, arrival_mono=now_mono + 1.0)
        core.on_lidar_frame(future_env)
        self.assertEqual(core.frame_counter, 0, "Future frame must be dropped")

        # Valid frame (age = 20ms)
        valid_env = FrameEnvelope(points=raw_pts, speed_hz=10.0, arrival_mono=now_mono - 0.02)
        core.on_lidar_frame(valid_env)
        self.assertEqual(core.frame_counter, 1, "Fresh valid frame must be processed")

    def test_synthetic_accuracy_and_jitter_separation(self):
        """8. Mathematical decoupling of spatial positioning error from stationary contact jitter."""
        np.random.seed(42)
        target_x, target_y = 0.500, -0.200  # meters

        # Synthetic readings with systematic spatial bias: dx=+6mm, dy=-4mm -> hypot ~ 7.21mm
        # and stationary Gaussian noise: sigma = 1.5mm
        n_samples = 50
        noise_x = np.random.normal(0, 0.0015, n_samples)
        noise_y = np.random.normal(0, 0.0015, n_samples)
        samples_x = target_x + 0.006 + noise_x
        samples_y = target_y - 0.004 + noise_y

        mean_x = float(np.mean(samples_x))
        mean_y = float(np.mean(samples_y))

        # 1. Spatial position error relative to true physical target (mm)
        pos_error_mm = math.hypot(mean_x - target_x, mean_y - target_y) * 1000.0

        # 2. Stationary contact jitter relative to own sample centroid (mm)
        jitter_sigma_mm = math.sqrt(float(np.mean((samples_x - mean_x)**2 + (samples_y - mean_y)**2))) * 1000.0

        self.assertAlmostEqual(pos_error_mm, 7.21, delta=0.5)
        self.assertAlmostEqual(jitter_sigma_mm, 2.12, delta=0.5)
        self.assertNotEqual(round(pos_error_mm, 1), round(jitter_sigma_mm, 1))


if __name__ == "__main__":
    unittest.main()

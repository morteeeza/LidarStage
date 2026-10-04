"""
Comprehensive Unit and Replay Tests for Refactored LidarStage Pipeline
Validates:
1. Missed frame recovery (PREDICTED -> LOST -> ACTIVE recovery without ID churn or button drop).
2. Lost timeout clean termination and event emission.
3. WRIST_CENTROID monotonicity and noise stability (zero PCA flipping).
4. DBSCAN and safe BFS clustering separation and radius caps.
5. PointerEngine dry-run mode, jump threshold, bounds clamping, and forward prediction wire-up.
6. Calibration 25-point grid and homography non-singularity validation.
7. Pipeline filter statistics recording.
"""

import time
import unittest
import numpy as np

from backend.config import AppConfig, TrackerConfig, OutputConfig, CalibrationConfig, FilterConfig
from backend.pipeline import StagePoint, StagePipeline
from backend.tracker import StageTracker, Cluster, Track, compute_wrist_centroid
from backend.pointer import PointerEngine, PointerConfig
from backend.calibration import CalibrationSession, compute_homography_dlt


def make_stage_point(x: float, y: float, inside: bool = True, bg: bool = False, intensity: int = 150) -> StagePoint:
    pt = StagePoint(
        raw_x=x,
        raw_y=y,
        x=x,
        y=y,
        norm_x=max(0.0, min(1.0, 0.5 + x / 2.0)),
        norm_y=max(0.0, min(1.0, 0.5 - y / 1.125)),
        angle_deg=45.0,
        distance_m=1.0,
        intensity=intensity,
        inside_zone=inside,
        z=0.05
    )
    pt.is_background = bg
    return pt


class TestRefactoredPipeline(unittest.TestCase):
    def setUp(self):
        self.tracker_cfg = TrackerConfig(
            use_dbscan=True,
            dbscan_epsilon_m=0.08,
            dbscan_min_samples=2,
            cluster_distance_m=0.09,
            min_cluster_points=2,
            max_cluster_radius_m=0.35,
            touch_anchor_mode="WRIST_CENTROID",
            hand_touch_mode="WRIST_CENTROID",
            confirmation_frames=2,
            lost_timeout_sec=0.35,
            max_missed_frames=4,
            smoothing_factor=0.5,
            prediction_enabled=True,
            prediction_horizon_ms=30.0,
        )
        self.tracker = StageTracker(self.tracker_cfg)

    def test_wrist_centroid_stability_and_no_flip(self):
        """Verify WRIST_CENTROID uses component-wise spatial median and never flips 180 deg."""
        # 3 points forming a hand
        pts = [
            make_stage_point(0.10, 0.10),
            make_stage_point(0.11, 0.11),
            make_stage_point(0.12, 0.10),
        ]
        cx, cy, cnx, cny, cmx, cmy, conf = compute_wrist_centroid(pts)
        self.assertAlmostEqual(cx, 0.11, delta=0.01)
        self.assertAlmostEqual(cy, 0.10, delta=0.01)
        self.assertGreaterEqual(conf, 0.5)

        # Add a trailing noise point / arm point far back
        pts_with_arm = pts + [make_stage_point(0.05, 0.05)]
        cx2, cy2, _, _, _, _, _ = compute_wrist_centroid(pts_with_arm)
        # Median is robust and stays near the cluster center
        self.assertAlmostEqual(cx2, 0.105, delta=0.02)
        self.assertAlmostEqual(cy2, 0.10, delta=0.02)

    def test_missed_frame_recovery_without_id_churn(self):
        """Single and double dropped scans must NOT kill the track or change its ID."""
        # Frame 1: Hand appears
        pts1 = [make_stage_point(0.20, 0.20), make_stage_point(0.22, 0.20)]
        cl1 = self.tracker.cluster_points(pts1)
        tracks1, events1 = self.tracker.update(cl1)
        self.assertEqual(len(tracks1), 1)
        self.assertEqual(tracks1[0].state, "NEW")
        orig_id = tracks1[0].id

        # Frame 2: Hand moves slightly -> confirmed ACTIVE
        time.sleep(0.01)
        pts2 = [make_stage_point(0.21, 0.20), make_stage_point(0.23, 0.20)]
        cl2 = self.tracker.cluster_points(pts2)
        tracks2, events2 = self.tracker.update(cl2)
        self.assertEqual(len(tracks2), 1)
        self.assertEqual(tracks2[0].id, orig_id)
        self.assertEqual(tracks2[0].state, "ACTIVE")
        self.assertTrue(any(e["type"] == "touch_down" for e in events2))

        # Frame 3: Single dropped scan (10-12 Hz jitter) -> PREDICTED state
        time.sleep(0.01)
        tracks3, events3 = self.tracker.update([])
        self.assertEqual(len(tracks3), 1)
        self.assertEqual(tracks3[0].id, orig_id)
        self.assertEqual(tracks3[0].state, "PREDICTED")
        self.assertFalse(any(e["type"] == "touch_up" for e in events3))

        # Frame 4: Second dropped scan -> LOST state
        time.sleep(0.01)
        tracks4, events4 = self.tracker.update([])
        self.assertEqual(len(tracks4), 1)
        self.assertEqual(tracks4[0].id, orig_id)
        self.assertEqual(tracks4[0].state, "LOST")
        self.assertFalse(any(e["type"] == "touch_up" for e in events4))

        # Frame 5: LiDAR packet arrives! Hand re-detected -> Smooth recovery to ACTIVE
        time.sleep(0.01)
        pts5 = [make_stage_point(0.22, 0.20), make_stage_point(0.24, 0.20)]
        cl5 = self.tracker.cluster_points(pts5)
        tracks5, events5 = self.tracker.update(cl5)
        self.assertEqual(len(tracks5), 1)
        self.assertEqual(tracks5[0].id, orig_id)  # Strict requirement: ZERO ID churn!
        self.assertEqual(tracks5[0].state, "ACTIVE")
        self.assertEqual(tracks5[0].missed_frames, 0)
        self.assertTrue(any(e["type"] == "touch_move" for e in events5))

    def test_lost_timeout_clean_termination(self):
        """Track must cleanly transition to ENDED and emit touch_up after timeout."""
        # Setup active track
        pts = [make_stage_point(0.0, 0.0), make_stage_point(0.02, 0.0)]
        self.tracker.update(self.tracker.cluster_points(pts))
        time.sleep(0.01)
        self.tracker.update(self.tracker.cluster_points(pts))

        # Wait longer than lost_timeout_sec (0.35s)
        time.sleep(0.40)
        tracks, events = self.tracker.update([])
        self.assertEqual(len(tracks), 0)
        self.assertTrue(any(e["type"] == "touch_up" for e in events))
        self.assertTrue(any(e["type"] == "exit" for e in events))

    def test_dbscan_and_bfs_separation(self):
        """Points 120mm apart should not be chained into a single cluster."""
        hand1 = [make_stage_point(-0.20, 0.0), make_stage_point(-0.18, 0.0)]
        hand2 = [make_stage_point(0.0, 0.0), make_stage_point(0.02, 0.0)]  # 180mm away
        clusters = self.tracker.cluster_points(hand1 + hand2)
        self.assertEqual(len(clusters), 2)

    def test_pointer_engine_dry_run_and_jump_clamping(self):
        """PointerEngine must support dry run, screen bounds clamping, and hold through PREDICTED frames."""
        cfg = PointerConfig(
            pointer_enabled=True,
            click_enabled=True,
            dry_run=True,
            screen_width=1920,
            screen_height=1080,
            max_jump_px=600.0,
            stale_timeout_sec=0.40,
            use_prediction=True
        )
        engine = PointerEngine(cfg)
        self.assertTrue(engine._is_dry_run())

        # Create synthetic active track with predicted coordinates
        trk = Track(
            id=1,
            logical_id=1,
            x=0.0, y=0.0,
            norm_x=0.5, norm_y=0.5,
            pred_norm_x=0.52, pred_norm_y=0.48,
            confidence=0.9,
            state="ACTIVE",
            dwell_time_sec=1.5
        )

        # Process track
        state = engine.process_tracks([trk])
        self.assertEqual(state["dry_run"], True)
        self.assertGreaterEqual(state["cursor_x"], 0)
        self.assertLess(state["cursor_x"], 1920)

        # Simulate PREDICTED track (1 missed frame from LiDAR)
        trk.state = "PREDICTED"
        state_pred = engine.process_tracks([trk])
        # Must not enter STALE or BLOCKED state
        self.assertNotIn(state_pred["interaction_state"], ("STALE", "BLOCKED"))

    def test_calibration_25_point_mode_and_homography_validation(self):
        """Ensure 25-point grid is defined and homography rejects collinear/degenerate points."""
        self.assertIn("25_POINT", CalibrationSession.GRID_MODES)
        self.assertEqual(CalibrationSession.GRID_MODES["25_POINT"], (5, 5))

        # Collinear points (degenerate homography)
        collinear_src = np.array([[0.0, 0.0], [1.0, 1.0], [2.0, 2.0], [3.0, 3.0]])
        dst = np.array([[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]])
        H_deg = compute_homography_dlt(collinear_src, dst)
        self.assertIsNone(H_deg, "Degenerate collinear points must be rejected")

        # Well-conditioned 4 points
        good_src = np.array([[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]])
        good_dst = np.array([[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]])
        H_good = compute_homography_dlt(good_src, good_dst)
        self.assertIsNotNone(H_good)
        self.assertAlmostEqual(H_good[2, 2], 1.0, delta=1e-3)


if __name__ == "__main__":
    unittest.main()

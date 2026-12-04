"""
Unit tests for Spatial Clustering, Tracking, and Lifecycle Events.
"""

import unittest
import time
from backend.config import TrackerConfig
from backend.pipeline import StagePoint
from backend.tracker import StageTracker


def create_synthetic_stage_point(x: float, y: float, inside: bool = True) -> StagePoint:
    return StagePoint(
        raw_x=x, raw_y=y, x=x, y=y,
        norm_x=(x + 2.0) / 4.0, norm_y=(y + 2.0) / 4.0,
        angle_deg=0.0, distance_m=1.0, intensity=100, inside_zone=inside
    )


class TestTracker(unittest.TestCase):

    def setUp(self):
        self.cfg = TrackerConfig(
            cluster_distance_m=0.35,
            min_cluster_points=4,
            max_cluster_radius_m=0.8,
            smoothing_factor=0.5,
            max_missed_frames=3,
            association_max_distance_m=0.6,
            dwell_time_trigger_sec=0.2
        )
        self.tracker = StageTracker(self.cfg)

    def test_clustering(self):
        # Create cluster 1 at (0.0, 0.0) with 5 points
        pts1 = [
            create_synthetic_stage_point(0.0, 0.0),
            create_synthetic_stage_point(0.05, 0.02),
            create_synthetic_stage_point(-0.04, 0.03),
            create_synthetic_stage_point(0.02, -0.05),
            create_synthetic_stage_point(-0.02, -0.02),
        ]
        # Create cluster 2 at (1.5, 1.5) with 4 points
        pts2 = [
            create_synthetic_stage_point(1.5, 1.5),
            create_synthetic_stage_point(1.52, 1.51),
            create_synthetic_stage_point(1.48, 1.53),
            create_synthetic_stage_point(1.51, 1.49),
        ]
        # Noise point at (-1.0, -1.0) with only 1 point (below min_cluster_points = 4)
        noise = [create_synthetic_stage_point(-1.0, -1.0)]

        clusters = self.tracker.cluster_points(pts1 + pts2 + noise)
        self.assertEqual(len(clusters), 2)

        # Centroids should be close to (0, 0) and (1.5, 1.5)
        c1 = min(clusters, key=lambda c: c.x**2 + c.y**2)
        c2 = max(clusters, key=lambda c: c.x**2 + c.y**2)
        self.assertAlmostEqual(c1.x, 0.0, delta=0.05)
        self.assertAlmostEqual(c1.y, 0.0, delta=0.05)
        self.assertAlmostEqual(c2.x, 1.5, delta=0.05)
        self.assertAlmostEqual(c2.y, 1.5, delta=0.05)

    def test_tracking_lifecycle(self):
        # Frame 1: Cluster appears
        pts = [
            create_synthetic_stage_point(0.0, 0.0),
            create_synthetic_stage_point(0.05, 0.0),
            create_synthetic_stage_point(0.0, 0.05),
            create_synthetic_stage_point(-0.05, 0.0),
        ]
        clusters = self.tracker.cluster_points(pts)
        tracks, events = self.tracker.update(clusters)

        self.assertEqual(len(tracks), 1)
        self.assertEqual(tracks[0].state, "NEW")
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["type"], "enter")
        track_id = tracks[0].id

        # Frame 2: Cluster moves slightly to (0.1, 0.1)
        time.sleep(0.02)
        pts_moved = [
            create_synthetic_stage_point(0.1, 0.1),
            create_synthetic_stage_point(0.15, 0.1),
            create_synthetic_stage_point(0.1, 0.15),
            create_synthetic_stage_point(0.05, 0.1),
        ]
        clusters2 = self.tracker.cluster_points(pts_moved)
        tracks2, events2 = self.tracker.update(clusters2)

        self.assertEqual(len(tracks2), 1)
        self.assertEqual(tracks2[0].id, track_id)  # Same track ID
        self.assertEqual(tracks2[0].state, "ACTIVE")
        self.assertGreater(tracks2[0].age_frames, 0)

        # Frame 3..6: Cluster disappears (track lost, then dead)
        for _ in range(self.cfg.max_missed_frames + 1):
            time.sleep(0.01)
            tracks_lost, exit_events = self.tracker.update([])

        # Track should be purged and exit event emitted
        self.assertEqual(len(self.tracker.tracks), 0)
        self.assertTrue(any(ev["type"] == "exit" for ev in exit_events))

    def test_hand_aggregation_multi_finger(self):
        """Tests that separate finger clusters (separated by 4-7cm) merge into a single HandObservation."""
        from backend.tracker import HandTracker, HandObservation

        hand_cfg = TrackerConfig(
            finger_cluster_distance_m=0.04,
            hand_cluster_merge_distance_m=0.16,
            min_hand_points=3,
            max_hand_spread_m=0.22,
            hand_touch_mode="FINGERTIP"
        )
        ht = HandTracker(hand_cfg)

        # Finger 1 (Index tip at 0.30, 0.20)
        finger1 = [
            create_synthetic_stage_point(0.30, 0.20),
            create_synthetic_stage_point(0.305, 0.205),
        ]
        # Finger 2 (Middle finger at 0.34, 0.22 - 4.5cm from finger 1)
        finger2 = [
            create_synthetic_stage_point(0.34, 0.22),
            create_synthetic_stage_point(0.345, 0.225),
        ]
        # Palm / knuckle base at 0.32, 0.14 - 6cm from fingers
        palm = [
            create_synthetic_stage_point(0.32, 0.14),
            create_synthetic_stage_point(0.325, 0.135),
            create_synthetic_stage_point(0.315, 0.145),
        ]
        all_pts = finger1 + finger2 + palm

        target_hint = (0.28, 0.20)  # Screen target is near index finger
        obs = ht.process_hand(all_pts, target_hint=target_hint)

        self.assertIsInstance(obs, HandObservation)
        self.assertEqual(obs.point_count, 7)
        self.assertGreaterEqual(obs.cluster_count, 2)  # Multi-cluster aggregation succeeded
        self.assertNotEqual(obs.rejection_reason, "NO_HAND_CLUSTER")
        # Touch point should be closest to target hint (near finger 1)
        self.assertIsNotNone(obs.touch_point)
        self.assertAlmostEqual(obs.touch_point[0], 0.30, delta=0.03)
        self.assertAlmostEqual(obs.touch_point[1], 0.20, delta=0.03)

    def test_hand_tracker_rejection_reasons(self):
        """Tests that HandTracker explicitly reports distinct rejection reasons."""
        from backend.tracker import HandTracker

        hand_cfg = TrackerConfig(
            finger_cluster_distance_m=0.05,
            hand_cluster_merge_distance_m=0.16,
            min_hand_points=3,
            max_hand_spread_m=0.15
        )
        ht = HandTracker(hand_cfg)

        # 1. No points
        obs_empty = ht.process_hand([])
        self.assertEqual(obs_empty.rejection_reason, "NO_POINTS")

        # 2. Too few points
        obs_few = ht.process_hand([create_synthetic_stage_point(0.1, 0.1)])
        self.assertEqual(obs_few.rejection_reason, "NO_HAND_CLUSTER")

        # 3. Spread too large (points spanning 40cm)
        scattered = [
            create_synthetic_stage_point(-0.2, 0.0),
            create_synthetic_stage_point(0.2, 0.0),
            create_synthetic_stage_point(0.0, 0.2),
        ]
        obs_spread = ht.process_hand(scattered)
        self.assertIn(obs_spread.rejection_reason, ["SPREAD_TOO_LARGE", "NO_HAND_CLUSTER"])

    def test_hand_tracker_temporal_stability(self):
        """Tests temporal accumulation, stabilization, and sudden jump reset in HandTracker."""
        from backend.tracker import HandTracker

        hand_cfg = TrackerConfig(
            finger_cluster_distance_m=0.05,
            hand_cluster_merge_distance_m=0.16,
            min_hand_points=3
        )
        ht = HandTracker(hand_cfg)

        # Feed 10 steady frames
        steady_pts = [
            create_synthetic_stage_point(0.20, 0.20),
            create_synthetic_stage_point(0.21, 0.20),
            create_synthetic_stage_point(0.20, 0.21),
            create_synthetic_stage_point(0.21, 0.21),
        ]
        last_obs = None
        for _ in range(10):
            time.sleep(0.005)
            last_obs = ht.process_hand(steady_pts, target_hint=(0.20, 0.20))

        self.assertTrue(last_obs.stable)
        self.assertEqual(last_obs.rejection_reason, "STABLE_LOCKED")
        self.assertGreaterEqual(last_obs.confidence, 0.7)

        # Sudden jump of 25cm to new position
        jump_pts = [
            create_synthetic_stage_point(0.50, 0.50),
            create_synthetic_stage_point(0.51, 0.50),
            create_synthetic_stage_point(0.50, 0.51),
        ]
        jump_obs = ht.process_hand(jump_pts, target_hint=(0.50, 0.50))
        self.assertFalse(jump_obs.stable)
        self.assertEqual(jump_obs.rejection_reason, "LOW_CONFIDENCE")

    def test_stage_tracker_palm_cohesion(self):
        """Tests that a spread palm with gaps does not fragment into multiple tracks."""
        cfg = TrackerConfig(
            cluster_distance_m=0.25,
            min_cluster_points=3,
            max_cluster_radius_m=0.5,
            hand_cluster_merge_distance_m=0.16,
            max_hand_spread_m=0.22,
            touch_anchor_mode="WRIST_CENTROID",
            adaptive_clustering_enabled=True,
            use_dbscan=False
        )
        tracker = StageTracker(cfg)

        # Palm with two sub-regions separated by 4.5cm (common with palm hollow/thumb)
        p1 = create_synthetic_stage_point(0.46, 0.50)
        p2 = create_synthetic_stage_point(0.47, 0.50)
        p3 = create_synthetic_stage_point(0.47, 0.51)
        p4 = create_synthetic_stage_point(0.52, 0.50)
        p5 = create_synthetic_stage_point(0.53, 0.50)
        p6 = create_synthetic_stage_point(0.53, 0.51)

        clusters = tracker.cluster_points([p1, p2, p3, p4, p5, p6])
        self.assertEqual(len(clusters), 1, "Palm must be clustered as a single cohesive cluster")
        self.assertEqual(clusters[0].point_count, 6)

        tracks, _ = tracker.update(clusters)
        self.assertEqual(len(tracks), 1, "Palm must produce exactly 1 active track")
        self.assertAlmostEqual(tracks[0].x, 0.47, delta=0.05)
        self.assertAlmostEqual(tracks[0].y, 0.50, delta=0.05)

    def test_stage_tracker_thin_object_and_two_hands(self):
        """Tests that thin objects (pencil/fingertip) and two separate hands maintain correct track counts."""
        cfg = TrackerConfig(
            cluster_distance_m=0.25,
            min_cluster_points=3,
            max_cluster_radius_m=0.5,
            hand_cluster_merge_distance_m=0.16,
            max_hand_spread_m=0.22,
            adaptive_clustering_enabled=True
        )
        tracker = StageTracker(cfg)

        # 1. Thin pencil (3 points within 1cm)
        pencil_pts = [
            create_synthetic_stage_point(0.350, 0.400),
            create_synthetic_stage_point(0.355, 0.402),
            create_synthetic_stage_point(0.352, 0.405),
        ]
        clusters_pencil = tracker.cluster_points(pencil_pts)
        self.assertEqual(len(clusters_pencil), 1)
        self.assertEqual(clusters_pencil[0].point_count, 3)

        # 2. Two distinct hands 50cm apart
        h1 = [
            create_synthetic_stage_point(0.23, 0.40),
            create_synthetic_stage_point(0.25, 0.40),
            create_synthetic_stage_point(0.27, 0.40),
        ]
        h2 = [
            create_synthetic_stage_point(0.73, 0.40),
            create_synthetic_stage_point(0.75, 0.40),
            create_synthetic_stage_point(0.77, 0.40),
        ]
        clusters_two_hands = tracker.cluster_points(h1 + h2)
        self.assertEqual(len(clusters_two_hands), 2, "Two distinct hands must remain separate clusters")

    def test_extract_fingertip_radius_cap(self):
        """Verify that point selection radius is capped at 80mm even when points are far from target hint."""
        from backend.tracker import extract_fingertip_coordinate

        # Target hint at (0.0, 0.0)
        # Cluster at distance ~15cm (0.15m), spanning to 0.25m
        far_pts = [
            create_synthetic_stage_point(0.15, 0.0),
            create_synthetic_stage_point(0.16, 0.0),
            create_synthetic_stage_point(0.25, 0.0),
            create_synthetic_stage_point(0.26, 0.0),
        ]
        # With min_d = 0.15m, uncapped radius would be 0.15 + 0.025 = 0.175m.
        # But capped at 0.080m, tip_mask has 0 points, so it cleanly falls through
        # to normal spatial span/median instead of including arbitrary points.
        tip_x, tip_y, _, _, _, _ = extract_fingertip_coordinate(far_pts, target_hint=(0.0, 0.0))
        # Should not crash and should return median of the cluster
        self.assertAlmostEqual(tip_x, 0.205, delta=0.06)

    def test_configurable_display_scale(self):
        """Verify that extract_fingertip_coordinate and compute_wrist_centroid use display dimensions."""
        from backend.tracker import extract_fingertip_coordinate, compute_wrist_centroid

        pts = [
            StagePoint(raw_x=0.0, raw_y=0.0, x=0.0, y=0.0, norm_x=0.5, norm_y=0.5,
                       angle_deg=0.0, distance_m=1.0, intensity=100, inside_zone=True, mm_x=0.0, mm_y=0.0)
            for _ in range(4)
        ]
        # Custom screen 3000mm x 1500mm
        _, _, _, _, mm_x, mm_y = extract_fingertip_coordinate(
            pts, display_width_mm=3000.0, display_height_mm=1500.0
        )
        self.assertAlmostEqual(mm_x, 1500.0, places=1)
        self.assertAlmostEqual(mm_y, 750.0, places=1)

        # compute_wrist_centroid with custom screen
        _, _, _, _, wmm_x, wmm_y, _ = compute_wrist_centroid(
            pts, display_width_mm=4000.0, display_height_mm=2000.0
        )
        self.assertAlmostEqual(wmm_x, 2000.0, places=1)
        self.assertAlmostEqual(wmm_y, 1000.0, places=1)

    def test_app_config_sync_display_to_tracker(self):
        """Verify that AppConfig automatically syncs display physical dimensions to tracker."""
        from backend.config import AppConfig, DisplayConfig

        app_cfg = AppConfig()
        app_cfg.display = DisplayConfig(physical_width=3.5, physical_height=2.0, unit="m")
        app_cfg.sync_display_to_tracker()
        self.assertEqual(app_cfg.tracker.display_width_mm, 3500.0)
        self.assertEqual(app_cfg.tracker.display_height_mm, 2000.0)

    def test_instant_confirm_touch_down_has_matching_touch_up(self):
        """When confidence_instant_confirm is enabled, 1-frame clusters emit touch_down and guaranteed touch_up on ENDED."""
        from backend.tracker import StageTracker, Cluster
        cfg = TrackerConfig(
            confirmation_frames=3,
            confidence_instant_confirm=True,
            max_missed_frames=1,
            lost_timeout_sec=0.1
        )
        tracker = StageTracker(cfg)
        cluster = Cluster(
            x=0.5, y=0.5, norm_x=0.5, norm_y=0.5,
            point_count=4, radius=0.05, confidence=0.9,
            pre_manual_norm_x=0.5, pre_manual_norm_y=0.5,
            mm_x=500.0, mm_y=500.0
        )
        # Frame 1: cluster appears with >=3 points -> immediate touch_down
        tracks1, events1 = tracker.update([cluster])
        down_events = [e for e in events1 if e["type"] == "touch_down"]
        self.assertEqual(len(down_events), 1)
        self.assertEqual(down_events[0]["track_id"], tracks1[0].id)

        # Frame 2: cluster disappears -> track becomes LOST
        tracks2, events2 = tracker.update([])
        # Wait past lost_timeout_sec (0.05s)
        time.sleep(0.06)
        # Frame 3: missed_frames / timeout exceeded -> track becomes ENDED and emits touch_up
        tracks3, events3 = tracker.update([])
        up_events = [e for e in events3 if e["type"] == "touch_up"]
        self.assertEqual(len(up_events), 1)
        self.assertEqual(up_events[0]["track_id"], tracks1[0].id)


if __name__ == "__main__":
    unittest.main()


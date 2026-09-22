"""
Unit tests for Kuhn-Munkres (Hungarian) optimal assignment & Crossing Tracks Zero ID Swap.
"""

import unittest
import time
import numpy as np
from backend.tracker import kuhn_munkres, StageTracker, Cluster
from backend.config import TrackerConfig


class TestKuhnMunkres(unittest.TestCase):

    def test_square_matrix(self):
        # 3x3 cost matrix
        # Optimal assignment:
        # Row 0 -> Col 0 (cost 4)
        # Row 1 -> Col 1 (cost 3)
        # Row 2 -> Col 2 (cost 4)
        # Total cost: 4 + 3 + 4 = 11
        costs = np.array([
            [4, 10, 8],
            [9, 3, 7],
            [8, 6, 4]
        ], dtype=np.float64)

        matching = kuhn_munkres(costs)
        self.assertEqual(len(matching), 3)
        self.assertEqual(matching, [(0, 0), (1, 1), (2, 2)])

    def test_rectangular_matrix_more_rows(self):
        # 3 rows, 2 cols (3 tracks, 2 clusters)
        costs = np.array([
            [1.0, 5.0],
            [10.0, 2.0],
            [8.0, 8.0]
        ], dtype=np.float64)

        matching = kuhn_munkres(costs)
        self.assertEqual(len(matching), 2)
        # Row 0 -> Col 0 (1.0), Row 1 -> Col 1 (2.0)
        self.assertEqual(matching, [(0, 0), (1, 1)])

    def test_rectangular_matrix_more_cols(self):
        # 2 rows, 3 cols (2 tracks, 3 clusters)
        costs = np.array([
            [2.0, 10.0, 8.0],
            [6.0, 1.0, 9.0]
        ], dtype=np.float64)

        matching = kuhn_munkres(costs)
        self.assertEqual(len(matching), 2)
        self.assertEqual(matching, [(0, 0), (1, 1)])

    def test_crossing_hands_zero_id_swap(self):
        """
        Simulates two crossing hands moving towards each other, crossing at center,
        and continuing along their trajectories. Verifies zero ID swaps occurs.
        Track A: moving Left to Right (x: -0.6 -> +0.6, y=0.0)
        Track B: moving Right to Left (x: +0.6 -> -0.6, y=0.0)
        """
        cfg = TrackerConfig(
            cluster_distance_m=0.10,
            association_max_distance_m=0.40,
            smoothing_factor=0.3,
            confirmation_frames=1
        )
        tracker = StageTracker(cfg)

        steps = 15
        xs_a = np.linspace(-0.6, 0.6, steps)
        xs_b = np.linspace(0.6, -0.6, steps)

        track_a_id = None
        track_b_id = None

        for step in range(steps):
            xa = float(xs_a[step])
            xb = float(xs_b[step])

            c_a = Cluster(x=xa, y=0.04, norm_x=(xa + 1.0) / 2.0, norm_y=0.52, point_count=8, radius=0.08)
            c_b = Cluster(x=xb, y=-0.04, norm_x=(xb + 1.0) / 2.0, norm_y=0.48, point_count=8, radius=0.08)

            time.sleep(0.01)
            tracks, _ = tracker.update([c_a, c_b])

            if step == 0:
                self.assertEqual(len(tracks), 2)
                # Assign initial IDs
                t_left = min(tracks, key=lambda t: t.x)
                t_right = max(tracks, key=lambda t: t.x)
                track_a_id = t_left.id
                track_b_id = t_right.id
                self.assertNotEqual(track_a_id, track_b_id)

        # After all steps, track_a should be on the right (x > 0.4) with original ID
        # and track_b should be on the left (x < -0.4) with original ID
        final_track_a = tracker.tracks.get(track_a_id)
        final_track_b = tracker.tracks.get(track_b_id)

        self.assertIsNotNone(final_track_a)
        self.assertIsNotNone(final_track_b)

        self.assertGreater(final_track_a.x, 0.3)
        self.assertLess(final_track_b.x, -0.3)


if __name__ == "__main__":
    unittest.main()

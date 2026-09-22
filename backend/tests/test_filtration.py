"""
Unit tests for Advanced Filtration, High Frame-Rate Simulation, and Micro-Jitter Suppression:
- DEMAFilter (Double Exponential Moving Average lag reduction)
- TemporalMedianFilter (Impulse outlier spike rejection)
- adaptive_deadzone (Velocity-scaled micro-jitter deadzone)
- FrameInterpolator (High frame-rate temporal interpolation)
"""

import unittest
import time
from backend.tracker import DEMAFilter, TemporalMedianFilter, adaptive_deadzone, FrameInterpolator


class TestFiltration(unittest.TestCase):

    def test_dema_filter_lag_reduction(self):
        """DEMA filter should exhibit lower lag than standard EMA on a linear ramp."""
        alpha = 0.35
        dema = DEMAFilter(alpha=alpha)

        # Simulate linear motion: x(t) = t * 10
        # Compare DEMA against standard EMA: s = alpha * x + (1 - alpha) * s
        ema_val = 0.0
        dema_vals = []
        ema_vals = []
        ground_truth = []

        for step in range(20):
            x = float(step * 10)
            ground_truth.append(x)

            # EMA
            if step == 0:
                ema_val = x
            else:
                ema_val = alpha * x + (1.0 - alpha) * ema_val
            ema_vals.append(ema_val)

            # DEMA
            res = dema.update(x, x)
            dema_vals.append(res[0])

        # Over the ramp (steps 5..19), DEMA lag error |ground_truth - dema|
        # should be significantly lower than EMA lag error |ground_truth - ema|
        dema_lag_error = sum(abs(g - d) for g, d in zip(ground_truth[5:], dema_vals[5:]))
        ema_lag_error = sum(abs(g - e) for g, e in zip(ground_truth[5:], ema_vals[5:]))

        self.assertLess(dema_lag_error, ema_lag_error * 0.6)

    def test_dema_multi_dimensions_and_reset(self):
        dema = DEMAFilter(alpha=0.5)
        # 3D update
        out3d = dema.update(1.0, 2.0, 3.0)
        self.assertEqual(out3d, (1.0, 2.0, 3.0))

        out3d_2 = dema.update(2.0, 4.0, 6.0)
        self.assertEqual(len(out3d_2), 3)

        dema.reset()
        self.assertIsNone(dema.s1)
        self.assertIsNone(dema.s2)

    def test_temporal_median_filter_spike_rejection(self):
        """Temporal rolling median filter must completely reject single-frame outlier spikes."""
        med = TemporalMedianFilter(window=5)

        # Feed 4 steady values at 10.0
        for _ in range(4):
            med.update(10.0, 10.0)

        # Feed an extreme outlier spike (e.g. 500.0 from lidar stray reflection)
        res_spike = med.update(500.0, 500.0)

        # Median of [10, 10, 10, 10, 500] must remain 10.0!
        self.assertEqual(res_spike[0], 10.0)
        self.assertEqual(res_spike[1], 10.0)

        med.reset()
        res_after_reset = med.update(20.0, 30.0)
        self.assertEqual(res_after_reset, (20.0, 30.0))

    def test_adaptive_deadzone_stationary_vs_moving(self):
        """Deadzone is larger when stationary to eliminate micro-jitter; shrinks when moving."""
        base_pos = (1.0, 1.0)
        micro_jitter_pos = (1.002, 1.001)  # ~2.2mm deviation

        # Case 1: Stationary (velocity = 0, speed = 0)
        # With base_dead = 0.005, a 2.2mm jitter should be swallowed completely!
        filtered_pos = adaptive_deadzone(
            new_pos=micro_jitter_pos,
            last_pos=base_pos,
            base_dead=0.005,
            velocity_scale=0.5,
            velocity=(0.0, 0.0)
        )
        self.assertEqual(filtered_pos, base_pos)

        # Case 2: Fast movement (speed = 10.0 m/s)
        # Deadzone shrinks to 0.005 / (1 + 10 * 0.5) = 0.005 / 6.0 = ~0.83mm
        # The same 2.2mm movement should now be accepted!
        moving_pos = adaptive_deadzone(
            new_pos=micro_jitter_pos,
            last_pos=base_pos,
            base_dead=0.005,
            velocity_scale=0.5,
            velocity=(10.0, 0.0)
        )
        self.assertEqual(moving_pos, micro_jitter_pos)

    def test_frame_interpolator(self):
        """FrameInterpolator must interpolate smoothly between successive lidar frames."""
        interp = FrameInterpolator(target_fps=30.0)

        # Frame 0: Track 1 at (0.0, 0.0, 0.0, 0.0)
        interp.push_frame({1: (0.0, 0.0, 0.0, 0.0)})
        time.sleep(0.05)

        # Frame 1: Track 1 moves to (1.0, 2.0, 0.5, 0.8)
        interp.push_frame({1: (1.0, 2.0, 0.5, 0.8)})

        # Immediate interpolation right at/after Frame 1
        res = interp.get_interpolated()
        self.assertIn(1, res)
        # Intermediate/extrapolated values should be bounded and close to curr
        self.assertGreaterEqual(res[1][0], 0.0)
        self.assertGreaterEqual(res[1][1], 0.0)

        # Track addition & removal
        interp.push_frame({2: (5.0, 5.0, 0.9, 0.9)})
        res2 = interp.get_interpolated()
        self.assertIn(2, res2)
        self.assertEqual(res2[2], (5.0, 5.0, 0.9, 0.9))

        interp.reset()
        self.assertEqual(len(interp.get_interpolated()), 0)


if __name__ == "__main__":
    unittest.main()

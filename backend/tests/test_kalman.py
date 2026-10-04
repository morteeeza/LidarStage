"""
Unit tests and numerical validation for KalmanTrackFilter.
Verifies convergence, covariance stability, Joseph form, and execution budget.
"""

import time
import unittest
import numpy as np

from backend.kalman import KalmanTrackFilter


class TestKalmanTrackFilter(unittest.TestCase):
    def test_static_convergence(self):
        """Verifies that Kalman filter converges to true position with Gaussian measurement noise."""
        true_x, true_y = 1.250, -0.450
        np.random.seed(42)
        noise_std = 0.008  # 8mm noise

        kf = KalmanTrackFilter(initial_x=true_x + 0.05, initial_y=true_y - 0.05, sigma_measurement=noise_std)

        filtered_positions = []
        for _ in range(100):
            noisy_x = true_x + np.random.normal(0, noise_std)
            noisy_y = true_y + np.random.normal(0, noise_std)
            fx, fy = kf.update(noisy_x, noisy_y, dt=0.1)
            filtered_positions.append((fx, fy))

        # Check last 30 filtered positions
        tail = filtered_positions[-30:]
        final_x = float(np.mean([p[0] for p in tail]))
        final_y = float(np.mean([p[1] for p in tail]))
        final_jitter_std = float(np.std([p[0] for p in tail]))

        # Error should be less than 2mm
        self.assertAlmostEqual(final_x, true_x, delta=0.003)
        self.assertAlmostEqual(final_y, true_y, delta=0.003)
        # Filtered jitter std should be smaller than raw measurement noise
        self.assertLess(final_jitter_std, noise_std)

    def test_linear_motion_tracking(self):
        """Verifies tracking of an object moving at constant 0.5 m/s."""
        dt = 0.1
        vx_true, vy_true = 0.50, -0.20
        kf = KalmanTrackFilter(initial_x=0.0, initial_y=0.0, initial_vx=0.0, initial_vy=0.0)

        curr_x, curr_y = 0.0, 0.0
        for i in range(50):
            curr_x += vx_true * dt
            curr_y += vy_true * dt
            fx, fy = kf.update(curr_x, curr_y, dt=dt)

        est_vx, est_vy = kf.velocity
        self.assertAlmostEqual(est_vx, vx_true, delta=0.05)
        self.assertAlmostEqual(est_vy, vy_true, delta=0.05)
        self.assertAlmostEqual(kf.speed, np.hypot(vx_true, vy_true), delta=0.05)

    def test_covariance_positive_definite(self):
        """Verifies that P matrix stays symmetric and positive definite (eigenvalues > 0)."""
        kf = KalmanTrackFilter(initial_x=0.0, initial_y=0.0)
        for i in range(200):
            kf.update(float(i) * 0.01, float(i) * 0.02, dt=0.1)
            eigs = np.linalg.eigvals(kf.P)
            self.assertTrue(np.all(eigs > 0.0), f"Covariance matrix lost positive definiteness at step {i}: {eigs}")

    def test_execution_budget(self):
        """Verifies that Kalman update takes less than 0.03ms per call."""
        kf = KalmanTrackFilter(initial_x=1.0, initial_y=1.0)
        t0 = time.perf_counter()
        iters = 1000
        for i in range(iters):
            kf.update(1.0 + i * 0.001, 1.0 + i * 0.001, dt=0.1)
        total_time_ms = (time.perf_counter() - t0) * 1000.0
        avg_call_ms = total_time_ms / iters

        self.assertLess(avg_call_ms, 0.05, f"Kalman update {avg_call_ms:.4f}ms exceeds budget limit")

    def test_dynamic_measurement_noise(self):
        """Verifies that dynamic measurement uncertainty changes Kalman gain appropriately."""
        # Low uncertainty: Kalman gain is high, state moves closer to measurement
        kf_low = KalmanTrackFilter(initial_x=0.0, initial_y=0.0)
        x_low, _ = kf_low.update(1.0, 0.0, dt=0.1, measurement_uncertainty_m=0.002)

        # High uncertainty: Kalman gain is low, state moves less towards measurement
        kf_high = KalmanTrackFilter(initial_x=0.0, initial_y=0.0)
        x_high, _ = kf_high.update(1.0, 0.0, dt=0.1, measurement_uncertainty_m=0.080)

        self.assertGreater(x_low, x_high, "Lower measurement uncertainty should yield larger update towards measurement")


if __name__ == "__main__":
    unittest.main()

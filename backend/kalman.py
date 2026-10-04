"""
LidarStage - High-Performance 2D Constant-Velocity Linear Kalman Filter
Provides pure NumPy state estimation, velocity decoupling, and covariance tracking.
Designed to run in parallel shadow mode alongside DEMA for empirical A/B evaluation.
Optimized for sub-0.015ms execution per update cycle.
"""

from typing import Tuple, Optional
import numpy as np


class KalmanTrackFilter:
    """
    High-Performance 2D Constant-Velocity Linear Kalman State Estimator.
    State vector: [x, y, vx, vy]^T in stage-space meters and m/s.
    Measurement vector: [zx, zy]^T in stage-space meters.
    Utilizes analytic 2x2 matrix inversion and structured slice operations for minimal overhead.
    """
    def __init__(
        self,
        initial_x: float,
        initial_y: float,
        initial_vx: float = 0.0,
        initial_vy: float = 0.0,
        sigma_process_accel: float = 0.8,    # Process noise: expected random acceleration (m/s^2)
        sigma_measurement: float = 0.006,    # Measurement noise: sensor jitter std (6mm)
        initial_pos_var: float = 0.01,       # Initial position variance (m^2)
        initial_vel_var: float = 0.25        # Initial velocity variance ((m/s)^2)
    ):
        self.sigma_a = max(1e-4, float(sigma_process_accel))
        self.sigma_m = max(1e-4, float(sigma_measurement))

        # State vector: [x, y, vx, vy]^T
        self.x = np.array([float(initial_x), float(initial_y), float(initial_vx), float(initial_vy)], dtype=np.float64)

        # State covariance P (4x4)
        self.P = np.diag([initial_pos_var, initial_pos_var, initial_vel_var, initial_vel_var]).astype(np.float64)

        # Measurement noise covariance scalar
        self.r_val = float(self.sigma_m ** 2)

        # Pre-allocated arrays
        self._F = np.eye(4, dtype=np.float64)
        self._Q = np.zeros((4, 4), dtype=np.float64)
        self._I = np.eye(4, dtype=np.float64)
        self.initialized = True

    def predict(self, dt: float) -> np.ndarray:
        """Propagates state and covariance forward by dt seconds."""
        dt = max(1e-4, min(1.0, float(dt)))

        # Update F in-place
        self._F[0, 2] = dt
        self._F[1, 3] = dt

        # Discrete-time process noise covariance Q(dt) for continuous white-noise acceleration
        dt2 = dt * dt
        dt3 = dt2 * dt / 2.0
        dt4 = dt2 * dt2 / 4.0
        sa2 = self.sigma_a ** 2

        self._Q[0, 0] = dt4 * sa2
        self._Q[1, 1] = dt4 * sa2
        self._Q[0, 2] = dt3 * sa2
        self._Q[2, 0] = dt3 * sa2
        self._Q[1, 3] = dt3 * sa2
        self._Q[3, 1] = dt3 * sa2
        self._Q[2, 2] = dt2 * sa2
        self._Q[3, 3] = dt2 * sa2

        # State propagation: x = F * x
        self.x[0] += dt * self.x[2]
        self.x[1] += dt * self.x[3]

        # Covariance propagation: P = F * P * F^T + Q
        self.P = self._F @ self.P @ self._F.T + self._Q
        return self.x

    def update(
        self,
        meas_x: float,
        meas_y: float,
        dt: float = 0.1,
        measurement_uncertainty_m: Optional[float] = None
    ) -> Tuple[float, float]:
        """
        Executes Kalman predict and measurement update cycles.
        If measurement_uncertainty_m is provided, dynamically adapts measurement
        noise covariance R to reflect cluster dispersion and sensor noise.
        Returns filtered (x, y) coordinates.
        """
        self.predict(dt)

        if measurement_uncertainty_m is not None:
            # Bound dynamic measurement std between 1mm (0.001m) and 100mm (0.100m)
            sigma = max(1e-3, min(0.10, float(measurement_uncertainty_m)))
            r = float(sigma ** 2)
        else:
            r = self.r_val

        # Measurement residual y = z - H * x
        # Since H selects [x, y], H * x is [x[0], x[1]]
        y0 = float(meas_x) - self.x[0]
        y1 = float(meas_y) - self.x[1]

        # Innovation covariance S = H * P * H^T + R
        # H selects P[:2, :2]
        s00 = self.P[0, 0] + r
        s01 = self.P[0, 1]
        s10 = self.P[1, 0]
        s11 = self.P[1, 1] + r

        # Analytic 2x2 matrix inversion (much faster than np.linalg.inv)
        det = s00 * s11 - s01 * s10
        if abs(det) < 1e-12:
            inv_det = 1.0 / 1e-6
        else:
            inv_det = 1.0 / det

        sinv00 = s11 * inv_det
        sinv01 = -s01 * inv_det
        sinv10 = -s10 * inv_det
        sinv11 = s00 * inv_det

        # Kalman gain K = P * H^T * S^-1 (4x2 matrix)
        # P * H^T is the first 2 columns of P: P[:, :2]
        p_col0 = self.P[:, 0]
        p_col1 = self.P[:, 1]

        k_col0 = p_col0 * sinv00 + p_col1 * sinv10
        k_col1 = p_col0 * sinv01 + p_col1 * sinv11
        K = np.column_stack((k_col0, k_col1))

        # State update: x = x + K * y
        self.x[0] += k_col0[0] * y0 + k_col1[0] * y1
        self.x[1] += k_col0[1] * y0 + k_col1[1] * y1
        self.x[2] += k_col0[2] * y0 + k_col1[2] * y1
        self.x[3] += k_col0[3] * y0 + k_col1[3] * y1

        # Covariance update via Joseph form for numerical stability:
        # P = (I - K*H)*P*(I - K*H)^T + K*R*K^T
        # K*H is 4x4 with only first 2 columns non-zero
        IKH = self._I.copy()
        IKH[:, 0] -= k_col0
        IKH[:, 1] -= k_col1

        R_mat = np.array([[r, 0.0], [0.0, r]], dtype=np.float64)
        self.P = IKH @ self.P @ IKH.T + K @ R_mat @ K.T

        return float(self.x[0]), float(self.x[1])

    @property
    def position(self) -> Tuple[float, float]:
        return float(self.x[0]), float(self.x[1])

    @property
    def velocity(self) -> Tuple[float, float]:
        return float(self.x[2]), float(self.x[3])

    @property
    def speed(self) -> float:
        return float(np.hypot(self.x[2], self.x[3]))

    @property
    def position_uncertainty_mm(self) -> float:
        """Returns 1-sigma spatial uncertainty in millimeters."""
        return float(np.sqrt(max(0.0, self.P[0, 0] + self.P[1, 1])) * 1000.0)

    def reset(self, x: float = 0.0, y: float = 0.0):
        self.x.fill(0.0)
        self.x[0] = float(x)
        self.x[1] = float(y)
        self.P = np.diag([0.01, 0.01, 0.25, 0.25]).astype(np.float64)

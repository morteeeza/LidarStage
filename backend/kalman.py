"""
LidarStage - High-Performance 2D Constant-Velocity Linear Kalman Filter
Provides pure NumPy state estimation, velocity decoupling, and covariance tracking.
Designed to run in parallel shadow mode alongside DEMA for empirical A/B evaluation.
Optimized for sub-0.015ms execution per update cycle.
"""

from typing import Tuple, Optional
import math
import numpy as np


class OneEuroFilter1D:
    """Velocity-adaptive low-pass filter (Casiez et al., CHI 2012) for zero-lag fast motion."""
    def __init__(self, min_cutoff: float = 1.6, beta: float = 0.06, d_cutoff: float = 1.0):
        self.min_cutoff = max(0.05, float(min_cutoff))
        self.beta = max(0.0, float(beta))
        self.d_cutoff = max(0.05, float(d_cutoff))
        self.initialized = False
        self.x_prev = 0.0
        self.dx_prev = 0.0

    @staticmethod
    def _alpha(cutoff: float, dt: float) -> float:
        tau = 1.0 / (2.0 * math.pi * max(0.01, cutoff))
        return 1.0 / (1.0 + tau / max(1e-4, dt))

    def reset(self, val: float = 0.0):
        self.initialized = False
        self.x_prev = float(val)
        self.dx_prev = 0.0

    def update(self, x: float, dt: float = 0.1) -> float:
        x = float(x)
        if not self.initialized:
            self.initialized = True
            self.x_prev = x
            self.dx_prev = 0.0
            return x
        dt = max(1e-4, min(0.5, float(dt)))
        dx = (x - self.x_prev) / dt
        a_d = self._alpha(self.d_cutoff, dt)
        edx = a_d * dx + (1.0 - a_d) * self.dx_prev
        self.dx_prev = edx
        cutoff = self.min_cutoff + (self.beta * 100.0) * abs(edx)
        a_x = self._alpha(cutoff, dt)
        out = a_x * x + (1.0 - a_x) * self.x_prev
        self.x_prev = out
        return out


class KalmanTrackFilter:
    """
    High-Performance 2D Constant-Velocity Linear Kalman State Estimator
    with optional NIS-gated Adaptive Process Noise (Q) for sudden fast hand flicks.
    State vector: [x, y, vx, vy]^T in stage-space meters and m/s.
    """
    def __init__(
        self,
        initial_x: float,
        initial_y: float,
        initial_vx: float = 0.0,
        initial_vy: float = 0.0,
        sigma_process_accel: float = 0.8,
        sigma_measurement: float = 0.006,
        initial_pos_var: float = 0.01,
        initial_vel_var: float = 0.25,
        sigma_process_fast: float = 22.0,
        nis_adaptive_q: bool = True,
    ):
        self.sigma_a = max(1e-4, float(sigma_process_accel))
        self.sigma_a_fast = max(self.sigma_a, float(sigma_process_fast))
        self.nis_adaptive_q = bool(nis_adaptive_q)
        self.sigma_m = max(1e-4, float(sigma_measurement))

        self.x = np.array([float(initial_x), float(initial_y), float(initial_vx), float(initial_vy)], dtype=np.float64)
        self.P = np.diag([initial_pos_var, initial_pos_var, initial_vel_var, initial_vel_var]).astype(np.float64)
        self.r_val = float(self.sigma_m ** 2)

        self._F = np.eye(4, dtype=np.float64)
        self._Q = np.zeros((4, 4), dtype=np.float64)
        self._I = np.eye(4, dtype=np.float64)
        self.initialized = True

    def _predict_state_cov(self, dt: float, sigma_a: float) -> Tuple[np.ndarray, np.ndarray]:
        dt = max(1e-4, min(1.0, float(dt)))
        dt2 = dt * dt
        dt3 = dt2 * dt * 0.5
        dt4 = dt2 * dt2 * 0.25
        sa2 = sigma_a * sigma_a

        xp = self.x.copy()
        xp[0] += dt * xp[2]
        xp[1] += dt * xp[3]

        F = self._F
        F[0, 2] = dt
        F[1, 3] = dt

        Pp = F @ self.P @ F.T
        Pp[0, 0] += dt4 * sa2
        Pp[1, 1] += dt4 * sa2
        Pp[0, 2] += dt3 * sa2
        Pp[2, 0] += dt3 * sa2
        Pp[1, 3] += dt3 * sa2
        Pp[3, 1] += dt3 * sa2
        Pp[2, 2] += dt2 * sa2
        Pp[3, 3] += dt2 * sa2
        return xp, Pp

    def predict(self, dt: float) -> np.ndarray:
        """Propagates state and covariance forward by dt seconds."""
        self.x, self.P = self._predict_state_cov(dt, self.sigma_a)
        return self.x

    def update(
        self,
        meas_x: float,
        meas_y: float,
        dt: float = 0.1,
        measurement_uncertainty_m: Optional[float] = None
    ) -> Tuple[float, float]:
        """Executes Kalman predict + NIS-gated Adaptive Q + Joseph-form measurement update."""
        dt = max(1e-4, min(1.0, float(dt)))
        if measurement_uncertainty_m is not None:
            sigma = max(1e-3, min(0.10, float(measurement_uncertainty_m)))
            r = sigma * sigma
        else:
            r = self.r_val

        xp, Pp = self._predict_state_cov(dt, self.sigma_a)
        y0 = float(meas_x) - float(xp[0])
        y1 = float(meas_y) - float(xp[1])

        s00 = float(Pp[0, 0]) + r
        s01 = float(Pp[0, 1])
        s10 = float(Pp[1, 0])
        s11 = float(Pp[1, 1]) + r
        det = s00 * s11 - s01 * s10
        inv_det = 1e6 if abs(det) < 1e-12 else (1.0 / det)
        sinv00 = s11 * inv_det
        sinv01 = -s01 * inv_det
        sinv10 = -s10 * inv_det
        sinv11 = s00 * inv_det

        # NIS-gated dynamic acceleration covariance boost during rapid flicks / direction reversals
        if self.nis_adaptive_q and self.sigma_a_fast > self.sigma_a:
            nis = y0 * (sinv00 * y0 + sinv01 * y1) + y1 * (sinv10 * y0 + sinv11 * y1)
            if nis > 2.5:
                boosted_sa = min(self.sigma_a_fast, self.sigma_a * (1.0 + 1.8 * (nis - 2.5)))
                xp, Pp = self._predict_state_cov(dt, boosted_sa)
                s00 = float(Pp[0, 0]) + r
                s01 = float(Pp[0, 1])
                s10 = float(Pp[1, 0])
                s11 = float(Pp[1, 1]) + r
                det = s00 * s11 - s01 * s10
                inv_det = 1e6 if abs(det) < 1e-12 else (1.0 / det)
                sinv00 = s11 * inv_det
                sinv01 = -s01 * inv_det
                sinv10 = -s10 * inv_det
                sinv11 = s00 * inv_det

        p_col0 = Pp[:, 0]
        p_col1 = Pp[:, 1]
        k_col0 = p_col0 * sinv00 + p_col1 * sinv10
        k_col1 = p_col0 * sinv01 + p_col1 * sinv11
        K = np.column_stack((k_col0, k_col1))

        self.x = xp
        self.x[0] += k_col0[0] * y0 + k_col1[0] * y1
        self.x[1] += k_col0[1] * y0 + k_col1[1] * y1
        self.x[2] += k_col0[2] * y0 + k_col1[2] * y1
        self.x[3] += k_col0[3] * y0 + k_col1[3] * y1

        IKH = self._I.copy()
        IKH[:, 0] -= k_col0
        IKH[:, 1] -= k_col1
        self.P = IKH @ Pp @ IKH.T + (K * r) @ K.T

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

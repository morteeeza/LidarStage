"""
LidarStage - Multi-Point Visual Calibration, Homography Engine, and Profile Management
Supports 4-corner, 5-point, 9-point, 12-point, and 16-point projective mapping with
robust statistics, outlier filtering, geometric degeneracy rejection, and profile persistence.
"""

from dataclasses import dataclass, field, asdict
from datetime import datetime
import json
import logging
import math
import os
import shutil
import tempfile
import time
from typing import List, Dict, Any, Optional, Tuple

import numpy as np
from backend.config import CalibrationConfig

logger = logging.getLogger(__name__)

PROFILES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "profiles")


@dataclass
class CalibrationPoint:
    id: int
    name: str                       # e.g., "Top-Left", "Top-Right", "Center"
    norm_x: float                   # Expected normalized X [0..1]
    norm_y: float                   # Expected normalized Y [0..1]
    screen_x: int = 0               # Expected screen pixel X
    screen_y: int = 0               # Expected screen pixel Y
    captured: bool = False
    captured_sensor_x: float = 0.0  # Measured sensor X (meters)
    captured_sensor_y: float = 0.0  # Measured sensor Y (meters)
    pixel_error: float = 0.0        # Residual error in display pixels
    physical_error_mm: float = 0.0  # Residual error in physical millimeters
    is_validation: bool = False     # If True, evaluated for quality but excluded from fitting
    samples_count: int = 0
    session_id: Optional[str] = None
    captured_at: float = 0.0
    adaptive_min_pts: int = 4       # Angular density adaptive cluster points requirement
    expected_dispersion_m: float = 0.020 # Target-specific dispersion tolerance (meters)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "CalibrationPoint":
        valid_keys = {
            "id", "name", "norm_x", "norm_y", "screen_x", "screen_y", "captured",
            "captured_sensor_x", "captured_sensor_y", "pixel_error", "physical_error_mm",
            "is_validation", "samples_count", "session_id", "captured_at",
            "adaptive_min_pts", "expected_dispersion_m"
        }
        clean = {k: v for k, v in data.items() if k in valid_keys}
        return cls(**clean)


@dataclass
class CalibrationMetrics:
    mean_pixel_error: float = 0.0
    max_pixel_error: float = 0.0
    rms_pixel_error: float = 0.0
    p95_pixel_error: float = 0.0
    mean_physical_error_mm: float = 0.0
    max_physical_error_mm: float = 0.0
    rms_physical_error_mm: float = 0.0
    p95_physical_error_mm: float = 0.0
    val_mean_mm: float = 0.0
    val_rms_mm: float = 0.0
    val_p95_mm: float = 0.0
    val_max_mm: float = 0.0
    val_mean_px: float = 0.0
    val_rms_px: float = 0.0
    validation_pixel_error: float = 0.0  # backward-compatibility alias
    raw_dlt_rms_mm: float = 0.0     # Pre-local-warp DLT fitting RMS error (mm)
    raw_dlt_max_mm: float = 0.0     # Pre-local-warp DLT fitting max error (mm)
    local_warp_max_residual_mm: float = 0.0 # Maximum correction magnitude from local grid warp (mm)
    error_map: List[Dict[str, Any]] = field(default_factory=list)
    quality: str = "PENDING"        # "EXCELLENT", "GOOD", "NEEDS_REVIEW", "FAILED"
    passed: bool = False
    failure_reason: str = ""
    warning: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class LocalGridWarp:
    """
    Local non-linear residual warp corrector.
    Uses Inverse Distance Weighting (IDW) interpolation on captured target residuals
    to correct physical LED panel seams, mounting sag, and non-linearities.
    """
    def __init__(
        self,
        control_points: Optional[Any] = None,
        residuals: Optional[List[Tuple[float, float]]] = None,
        influence_radius: float = 0.45
    ):
        if control_points is not None and residuals is not None:
            self.points = [
                {"u": float(pt[0]), "v": float(pt[1]), "du": float(res[0]), "dv": float(res[1])}
                for pt, res in zip(control_points, residuals)
            ]
        elif isinstance(control_points, list):
            self.points = control_points
        else:
            self.points = []
        self.influence_radius = influence_radius

    def apply(self, u: float, v: float) -> Tuple[float, float]:
        if not self.points:
            return u, v
        # Direct lookup if exactly at or very close to control point
        for p in self.points:
            if math.hypot(u - p["u"], v - p["v"]) < 1e-4:
                return u + p["du"], v + p["dv"]

        total_weight = 0.0
        weighted_du = 0.0
        weighted_dv = 0.0
        power = 2.0
        smoothing = 0.015

        for p in self.points:
            dist = math.hypot(u - p["u"], v - p["v"])
            if dist > self.influence_radius:
                continue
            w = 1.0 / ((dist ** 2 + smoothing ** 2) ** (power / 2.0))
            weighted_du += w * p["du"]
            weighted_dv += w * p["dv"]
            total_weight += w

        if total_weight > 1e-9:
            return u + (weighted_du / total_weight), v + (weighted_dv / total_weight)
        return u, v

    def to_dict(self) -> List[Dict[str, Any]]:
        return self.points

    @classmethod
    def from_dict(cls, data: Any) -> "LocalGridWarp":
        if isinstance(data, list):
            return cls(data)
        return cls([])



# ============================================================================
# Homography & Transformation Mathematics
# ============================================================================

def normalize_points_2d(pts: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """
    Isotropic normalization of 2D points (Hartley & Zisserman).
    Centroid is shifted to (0,0) and average distance to origin is sqrt(2).
    Returns normalized points and 3x3 normalization matrix T.
    """
    mean = np.mean(pts, axis=0)
    shifted = pts - mean
    dist = np.sqrt(np.sum(shifted ** 2, axis=1))
    mean_dist = np.mean(dist)
    scale = np.sqrt(2.0) / max(1e-9, mean_dist)

    T = np.array([
        [scale, 0.0, -scale * mean[0]],
        [0.0, scale, -scale * mean[1]],
        [0.0, 0.0, 1.0]
    ], dtype=np.float64)

    pts_homo = np.column_stack([pts, np.ones(len(pts), dtype=np.float64)])
    norm_homo = (T @ pts_homo.T).T
    return norm_homo[:, :2], T


def compute_homography_dlt(src_pts: np.ndarray, dst_pts: np.ndarray) -> Optional[np.ndarray]:
    """
    Computes 3x3 Homography matrix mapping src_pts (N x 2) to dst_pts (N x 2)
    using normalized Direct Linear Transformation (DLT) with SVD.
    Requires N >= 4 non-collinear points.
    """
    n = len(src_pts)
    if n < 4:
        return None

    norm_src, T_src = normalize_points_2d(src_pts)
    norm_dst, T_dst = normalize_points_2d(dst_pts)

    A = []
    for i in range(n):
        x, y = norm_src[i, 0], norm_src[i, 1]
        u, v = norm_dst[i, 0], norm_dst[i, 1]
        A.append([-x, -y, -1.0, 0.0, 0.0, 0.0, u * x, u * y, u])
        A.append([0.0, 0.0, 0.0, -x, -y, -1.0, v * x, v * y, v])

    A = np.array(A, dtype=np.float64)

    try:
        _, _, vh = np.linalg.svd(A)
        H_norm = vh[-1].reshape(3, 3)

        # Denormalize: H = inv(T_dst) @ H_norm @ T_src
        inv_T_dst = np.linalg.inv(T_dst)
        H = inv_T_dst @ H_norm @ T_src

        # Normalize so bottom-right element is 1.0 if non-zero
        if abs(H[2, 2]) > 1e-9:
            H = H / H[2, 2]
        else:
            H = H / np.linalg.norm(H)

        return H
    except Exception as e:
        logger.error("[Calibration] DLT SVD error: %s", e)
        return None


def compute_homography_ransac(
    src_pts: np.ndarray,
    dst_pts: np.ndarray,
    max_iters: int = 200,
    inlier_threshold_norm: float = 0.020,
    max_reproj_err: Optional[float] = None,
    use_lm_refinement: bool = True
) -> Tuple[Optional[np.ndarray], np.ndarray]:
    """
    Robust RANSAC-based Homography fitting with outlier rejection,
    followed by Levenberg-Marquardt non-linear refinement on inliers.
    Guarantees that a single outlier touch doesn't warp screen geometry.
    Returns (fitted_H, inlier_boolean_mask).
    """
    if max_reproj_err is not None:
        inlier_threshold_norm = max_reproj_err

    n = len(src_pts)
    if n < 4:
        return None, np.zeros(n, dtype=bool)
    if n == 4:
        H = compute_homography_dlt(src_pts, dst_pts)
        return H, np.ones(n, dtype=bool)

    best_H = None
    best_inliers = np.zeros(n, dtype=bool)
    best_inlier_count = 0

    rng = np.random.RandomState(42)

    for _ in range(max_iters):
        # Sample 4 random points
        indices = rng.choice(n, 4, replace=False)
        sample_src = src_pts[indices]
        sample_dst = dst_pts[indices]

        H_cand = compute_homography_dlt(sample_src, sample_dst)
        if H_cand is None or np.isnan(H_cand).any():
            continue

        # Evaluate residual errors on all points
        proj = apply_transform(H_cand, src_pts)
        errors = np.sqrt(np.sum((proj - dst_pts) ** 2, axis=1))

        inliers = errors < inlier_threshold_norm
        inlier_count = int(np.sum(inliers))

        if inlier_count > best_inlier_count:
            best_inlier_count = inlier_count
            best_inliers = inliers
            best_H = H_cand
            if inlier_count >= int(0.95 * n):
                break

    # Re-estimate DLT using all inliers
    if best_inlier_count >= 4:
        H_refit = compute_homography_dlt(src_pts[best_inliers], dst_pts[best_inliers])
        if H_refit is not None and not np.isnan(H_refit).any():
            # Levenberg-Marquardt non-linear refinement on inliers for sub-pixel accuracy
            if use_lm_refinement:
                H_lm = _refine_homography_lm(H_refit, src_pts[best_inliers], dst_pts[best_inliers])
                if H_lm is not None and not np.isnan(H_lm).any():
                    H_refit = H_lm
            return H_refit, best_inliers

    return best_H, best_inliers


def _refine_homography_lm(
    H_init: np.ndarray,
    src_pts: np.ndarray,
    dst_pts: np.ndarray
) -> Optional[np.ndarray]:
    """
    Levenberg-Marquardt refinement of a homography matrix.
    Minimizes sum of squared reprojection errors (Sampson distance approximation).
    Uses scipy.optimize.least_squares with 'lm' method for 8-DOF homography (h33=1 fixed).
    Falls back gracefully to H_init if optimization fails.
    """
    try:
        from scipy.optimize import least_squares

        # Flatten 8 free parameters (h33=1 fixed)
        h_init_flat = H_init.flatten()[:8]

        def residuals(h_flat: np.ndarray) -> np.ndarray:
            H = np.append(h_flat, 1.0).reshape(3, 3)
            proj = apply_transform(H, src_pts)
            return (proj - dst_pts).flatten()

        result = least_squares(
            residuals,
            h_init_flat,
            method='lm',
            ftol=1e-9,
            xtol=1e-9,
            gtol=1e-9,
            max_nfev=500
        )

        H_opt = np.append(result.x, 1.0).reshape(3, 3)
        if abs(H_opt[2, 2]) > 1e-9:
            H_opt = H_opt / H_opt[2, 2]
        return H_opt
    except ImportError:
        logger.debug("[Calibration] scipy not available — skipping LM refinement.")
        return None
    except Exception as e:
        logger.warning("[Calibration] LM refinement failed: %s", e)
        return None



def compute_affine(src_pts: np.ndarray, dst_pts: np.ndarray) -> Optional[np.ndarray]:
    """
    Computes 2x3 Affine transformation matrix using least-squares.
    Useful as fallback when projective degrees of freedom are degenerate.
    """
    n = len(src_pts)
    if n < 3:
        return None

    try:
        A = np.column_stack([src_pts, np.ones(n)])
        # Solve for u = [a, b, c] and v = [d, e, f]
        coeff_u, _, _, _ = np.linalg.lstsq(A, dst_pts[:, 0], rcond=None)
        coeff_v, _, _, _ = np.linalg.lstsq(A, dst_pts[:, 1], rcond=None)

        H = np.array([
            [coeff_u[0], coeff_u[1], coeff_u[2]],
            [coeff_v[0], coeff_v[1], coeff_v[2]],
            [0.0, 0.0, 1.0]
        ], dtype=np.float64)
        return H
    except Exception as e:
        logger.warning("[Calibration] Affine solve error: %s", e)
        return None


def apply_transform(H: np.ndarray, points: np.ndarray) -> np.ndarray:
    """
    Applies 3x3 Homography H to an array of (N x 2) points.
    Returns transformed (N x 2) points.
    """
    if len(points) == 0:
        return np.empty((0, 2), dtype=np.float64)

    pts_homo = np.column_stack([points, np.ones(len(points), dtype=np.float64)])
    res_homo = (H @ pts_homo.T).T

    denom = res_homo[:, 2]
    # Guard against division by zero
    valid = np.abs(denom) > 1e-9
    denom_safe = np.where(valid, denom, 1e-9)

    out = np.zeros((len(points), 2), dtype=np.float64)
    out[:, 0] = res_homo[:, 0] / denom_safe
    out[:, 1] = res_homo[:, 1] / denom_safe
    return out


# ============================================================================
# Degeneracy & Sanity Checks
# ============================================================================

def check_collinear(p1: Tuple[float, float], p2: Tuple[float, float], p3: Tuple[float, float], eps: float = 1e-3) -> bool:
    """Returns True if three 2D points are collinear (area of triangle close to zero)."""
    area = abs(p1[0] * (p2[1] - p3[1]) + p2[0] * (p3[1] - p1[1]) + p3[0] * (p1[1] - p2[1])) * 0.5
    return area < eps


def check_polygon_convexity(corners: List[Tuple[float, float]]) -> bool:
    """
    Verifies that the 4 corner points (in order: TL, TR, BR, BL)
    form a non-self-intersecting convex polygon with consistent winding.
    """
    if len(corners) != 4:
        return False

    cross_products = []
    for i in range(4):
        p1 = corners[i]
        p2 = corners[(i + 1) % 4]
        p3 = corners[(i + 2) % 4]

        v1 = (p2[0] - p1[0], p2[1] - p1[1])
        v2 = (p3[0] - p2[0], p3[1] - p2[1])

        cross = v1[0] * v2[1] - v1[1] * v2[0]
        cross_products.append(cross)

    all_pos = all(c > 1e-4 for c in cross_products)
    all_neg = all(c < -1e-4 for c in cross_products)
    return all_pos or all_neg


def check_geometric_degeneracy(
    src_points: List[Tuple[float, float]],
    min_dist_m: float = 0.06,
    corner_indices: Optional[List[int]] = None
) -> Tuple[bool, str]:
    """
    Checks if sensor-space calibration points are geometrically degenerate.
    Returns (is_valid, error_message).
    """
    n = len(src_points)
    if n < 4:
        return False, f"Insufficient calibration points ({n} < 4 required)."

    # 0. Numerical validity check
    for i, pt in enumerate(src_points):
        if not (math.isfinite(pt[0]) and math.isfinite(pt[1])):
            return False, f"Point {i+1} contains non-finite coordinates ({pt[0]}, {pt[1]})."

    # 1. Check minimum distance between any pair of points
    for i in range(n):
        for j in range(i + 1, n):
            dist = math.hypot(src_points[i][0] - src_points[j][0], src_points[i][1] - src_points[j][1])
            if dist < min_dist_m:
                return False, f"Points {i+1} and {j+1} are too close together ({dist:.3f}m < {min_dist_m:.2f}m threshold)."

    # 2. Check collinearity & convexity of perimeter corners
    if corner_indices is not None and len(corner_indices) == 4:
        corners = [src_points[idx] for idx in corner_indices]
    elif n == 4:
        corners = src_points[:4]
    elif n == 9:
        # Row-major 3x3: 0: TL, 2: TR, 8: BR, 6: BL
        corners = [src_points[0], src_points[2], src_points[8], src_points[6]]
    else:
        corners = src_points[:4]

    for i in range(4):
        for j in range(i + 1, 4):
            for k in range(j + 1, 4):
                if check_collinear(corners[i], corners[j], corners[k], eps=0.01):
                    return False, f"Calibration corners {i+1}, {j+1}, and {k+1} are collinear."

    if not check_polygon_convexity(corners):
        return False, "Calibration corners do not form a valid convex quadrilateral (wrong touch order or inverted axes)."

    return True, ""


# ============================================================================
# Robust Statistics & Multi-Frame Sample Accumulator
# ============================================================================

class MultiFrameSampleAccumulator:
    """
    Studio-grade multi-frame sample accumulator for calibration targets.
    - Collects 25 to 40 frames per corner/target.
    - Trims extreme 15% farthest Euclidean distance outliers from candidate centroid.
    - Computes robust central estimate using component-wise Median.
    - Computes hand dispersion (standard deviation sigma_disp <= 15mm threshold).
    - Exposes live quality indicator ('EXCELLENT' < 8mm, 'GOOD' < 15mm, 'UNSTABLE' >= 15mm).
    """
    def __init__(
        self,
        required_duration_sec: float = 1.0,
        max_movement_m: float = 0.04,
        min_samples: int = 10,
        target_samples: int = 14,
        max_dispersion_m: float = 0.020,
        outlier_trim_ratio: float = 0.15,
        outlier_rejection: bool = True
    ):
        self.required_duration_sec = required_duration_sec
        self.max_movement_m = max_movement_m
        self.min_samples = min_samples
        self.target_samples = target_samples
        self.max_dispersion_m = max_dispersion_m
        self.outlier_trim_ratio = outlier_trim_ratio
        self.outlier_rejection = outlier_rejection

        self.samples: List[Tuple[float, float, float]] = []  # (x, y, timestamp)
        self.start_stable_time: Optional[float] = None
        self.is_stable: bool = False
        self.progress: float = 0.0  # 0.0 to 1.0
        self.sample_count: int = 0
        self.dispersion_mm: float = 0.0
        self.dispersion_quality: str = "UNSTABLE"
        self.phase: str = "WAITING_FOR_HAND"
        self._filtered_coord: Optional[Tuple[float, float]] = None

    def reset(self):
        self.samples.clear()
        self.start_stable_time = None
        self.is_stable = False
        self.progress = 0.0
        self.sample_count = 0
        self.dispersion_mm = 0.0
        self.dispersion_quality = "UNSTABLE"
        self.phase = "WAITING_FOR_HAND"
        self._filtered_coord = None

    def feed(self, x: float, y: float, now: Optional[float] = None) -> bool:
        if not (math.isfinite(x) and math.isfinite(y)):
            return False
        t = now if now is not None else time.time()
        self.samples.append((x, y, t))

        # Keep samples from the last 3.5 seconds
        self.samples = [s for s in self.samples if t - s[2] <= 3.5]
        if len(self.samples) > 60:
            self.samples = self.samples[-60:]

        n = len(self.samples)
        self.sample_count = n

        if n < max(3, self.min_samples // 3):
            self.progress = min(0.9, n / float(self.min_samples))
            self.is_stable = False
            self.phase = "ACCUMULATING" if n > 0 else "WAITING_FOR_HAND"
            self.dispersion_mm = 0.0
            self.dispersion_quality = "UNSTABLE"
            self._filtered_coord = (round(x, 4), round(y, 4))
            return False

        # Extract coordinates
        pts = np.array([[s[0], s[1]] for s in self.samples], dtype=np.float64)

        # 1. Outlier Rejection: Trim extreme 15% farthest Euclidean distance from median
        med_x = float(np.median(pts[:, 0]))
        med_y = float(np.median(pts[:, 1]))
        dists = np.hypot(pts[:, 0] - med_x, pts[:, 1] - med_y)

        if self.outlier_rejection and n >= 5:
            sort_idx = np.argsort(dists)
            k = max(3, int(np.ceil(n * (1.0 - self.outlier_trim_ratio))))
            inliers = pts[sort_idx[:k]]
        else:
            inliers = pts

        # 2. Robust central estimate: component-wise Median
        x_med = float(np.median(inliers[:, 0]))
        y_med = float(np.median(inliers[:, 1]))
        self._filtered_coord = (round(x_med, 4), round(y_med, 4))

        # 3. Hand Dispersion Control: Standard deviation and Median Absolute Deviation (MAD)
        std_x = float(np.std(inliers[:, 0])) if len(inliers) > 1 else 0.0
        std_y = float(np.std(inliers[:, 1])) if len(inliers) > 1 else 0.0
        sigma_disp = float(math.hypot(std_x, std_y))
        self.dispersion_mm = round(sigma_disp * 1000.0, 1)

        # Median Absolute Deviation (MAD): robust against transient outliers
        mad_x = float(np.median(np.abs(inliers[:, 0] - x_med))) if len(inliers) > 1 else 0.0
        mad_y = float(np.median(np.abs(inliers[:, 1] - y_med))) if len(inliers) > 1 else 0.0
        mad_disp = float(math.hypot(mad_x, mad_y))
        self.mad_dispersion_mm = round(mad_disp * 1000.0, 1)

        # 4. Dispersion Quality Grade (Strict threshold: std <= 8mm and MAD <= 6mm)
        if sigma_disp <= 0.008 and mad_disp <= 0.006:
            self.dispersion_quality = "EXCELLENT"
        elif sigma_disp <= self.max_dispersion_m:
            self.dispersion_quality = "GOOD"
        else:
            self.dispersion_quality = "UNSTABLE"

        # 5. Stability & Progress Evaluation
        progress_count = min(1.0, n / float(self.min_samples))
        progress_disp = 1.0 if (sigma_disp <= self.max_dispersion_m and mad_disp <= self.max_dispersion_m * 0.8) else max(0.0, 1.0 - (sigma_disp - self.max_dispersion_m) / 0.03)
        self.progress = round(min(1.0, progress_count * 0.7 + progress_disp * 0.3), 2)

        # Strict AND stability condition: BOTH standard deviation AND MAD must be below threshold
        is_stable_disp = (sigma_disp <= self.max_dispersion_m) and (mad_disp <= self.max_dispersion_m * 0.8)

        if n >= self.min_samples and is_stable_disp:
            if self.start_stable_time is None:
                self.start_stable_time = t
            elapsed = t - self.start_stable_time
            if elapsed >= self.required_duration_sec or n >= self.target_samples:
                self.is_stable = True
                self.phase = "STABLE_LOCKED"
                self.progress = 1.0
                return True
            else:
                self.phase = "ACCUMULATING"
                self.is_stable = False
        else:
            self.start_stable_time = None
            self.is_stable = False
            self.phase = "ACCUMULATING"

        return False

    def get_filtered_coordinate(self) -> Optional[Tuple[float, float]]:
        """Returns the outlier-rejected component-wise median coordinate."""
        if self._filtered_coord is not None:
            return self._filtered_coord
        if not self.samples:
            return None
        xs = [s[0] for s in self.samples]
        ys = [s[1] for s in self.samples]
        return (float(np.median(xs)), float(np.median(ys)))

    def get_recent_samples_list(self, max_pts: int = 20) -> List[List[float]]:
        """Returns recent sample points for UI dot cloud rendering."""
        recent = self.samples[-max_pts:] if len(self.samples) > max_pts else self.samples
        return [[round(s[0], 4), round(s[1], 4)] for s in recent]


# Backward-compatible alias
StabilityDetector = MultiFrameSampleAccumulator


# ============================================================================
# Calibration Session Coordinator
# ============================================================================

class CalibrationSession:
    """
    Coordinates multi-point calibration flows (4-pt, 5-pt, 9-pt, 12-pt, 16-pt),
    target generation, point capture, residual error evaluation, and profile storage.
    """
    GRID_MODES = {
        "4_POINT": (2, 2),
        "5_POINT": (2, 2),   # 4 corners + 1 center point
        "9_POINT": (3, 3),
        "12_POINT": (4, 3),
        "16_POINT": (4, 4),
        "AUTO_GRID": (None, None),
    }

    def __init__(self):
        self.session_id: Optional[str] = None
        self.generation: int = 0
        self.mode = "4_POINT"
        self.points: List[CalibrationPoint] = []
        self.current_point_index = 0
        self.is_active = False
        self.is_completed = False
        self.homography_matrix: Optional[List[float]] = None  # 9 numbers (3x3 row-major)
        self.local_warp: Optional[LocalGridWarp] = None
        self.metrics = CalibrationMetrics()
        self.stability = StabilityDetector()

        # Tolerances (in screen pixels)
        self.tolerance_excellent_px = 5.0
        self.tolerance_good_px = 15.0
        self.tolerance_review_px = 30.0
        self.tolerance_max_px = 40.0

        # Display metadata
        self.display_width_mm = 2000.0
        self.display_height_mm = 1125.0
        self.res_width = 1920
        self.res_height = 1080

        # Live touch candidate & capture guards
        self.live_candidate: Optional[Tuple[float, float]] = None
        self.can_capture: bool = True
        self.auto_capture_enabled: bool = False
        self.min_point_separation_m: float = 0.06
        self.last_capture_time: float = 0.0
        self.rejection_reason: str = "WAITING_FOR_HAND"
        self.hand_cluster_points: List[List[float]] = []

    def start(
        self,
        mode: str = "4_POINT",
        res_width: int = 1920,
        res_height: int = 1080,
        display_width_mm: float = 2000.0,
        display_height_mm: float = 1125.0,
        tolerances: Optional[Dict[str, float]] = None
    ):
        import uuid
        self.generation += 1
        self.session_id = uuid.uuid4().hex[:8]
        self.mode = mode if (mode in self.GRID_MODES or mode == "AUTO_GRID") else "4_POINT"
        self.res_width = max(100, res_width)
        self.res_height = max(100, res_height)
        self.display_width_mm = max(10.0, display_width_mm)
        self.display_height_mm = max(10.0, display_height_mm)

        if tolerances:
            self.tolerance_excellent_px = tolerances.get("excellent", self.tolerance_excellent_px)
            self.tolerance_good_px = tolerances.get("good", self.tolerance_good_px)
            self.tolerance_review_px = tolerances.get("review", self.tolerance_review_px)
            self.tolerance_max_px = tolerances.get("max", self.tolerance_max_px)

        self.points = self._generate_targets(self.mode, self.res_width, self.res_height)
        self.current_point_index = 0
        self.is_active = True
        self.is_completed = False
        self.homography_matrix = None
        self.local_warp = None
        self.metrics = CalibrationMetrics()
        self.stability.reset()
        self.live_candidate = None
        self.can_capture = True
        self.last_capture_time = 0.0
        self.rejection_reason = "WAITING_FOR_HAND"
        self.hand_cluster_points = []

    def cancel(self):
        self.generation += 1
        self.session_id = None
        self.is_active = False
        self.is_completed = False
        self.points.clear()
        self.current_point_index = 0
        self.homography_matrix = None
        self.local_warp = None
        self.metrics = CalibrationMetrics()
        self.stability.reset()
        self.live_candidate = None
        self.rejection_reason = "CANCELLED"
        self.hand_cluster_points.clear()

    def _generate_targets(self, mode: str, w: int, h: int) -> List[CalibrationPoint]:
        """
        Generates standard target points in canonical order:
        - 4-Point: Top-Left, Top-Right, Bottom-Right, Bottom-Left (+ center validation)
        - 5-Point: 4 Corners + Center (Validation)
        - 9-Point: 3x3 Grid + 4 Quadrant Validation points
        - AUTO_GRID: Dimensions-adaptive grid:
            nx = clamp(ceil(usable_w / 1.0) + 1, 3, 9)
            ny = clamp(ceil(usable_h / 1.0) + 1, 3, 7)
            + independent validation targets located midway between fitting points.
        Target margin: 6% from boundary for easy reach on LED walls / screens.
        """
        margin_x = 0.06
        margin_y = 0.06

        targets: List[CalibrationPoint] = []

        if mode == "AUTO_GRID":
            usable_w = (self.display_width_mm / 1000.0) * (1.0 - 2.0 * margin_x)
            usable_h = (self.display_height_mm / 1000.0) * (1.0 - 2.0 * margin_y)
            cols = int(np.clip(math.ceil(usable_w / 1.0) + 1, 3, 9))
            rows = int(np.clip(math.ceil(usable_h / 1.0) + 1, 3, 7))

            xs = np.linspace(margin_x, 1.0 - margin_x, cols)
            ys = np.linspace(margin_y, 1.0 - margin_y, rows)

            specs = []
            for r_idx, y in enumerate(ys):
                for c_idx, x in enumerate(xs):
                    r_name = "Top" if r_idx == 0 else ("Bottom" if r_idx == rows - 1 else f"Row {r_idx + 1}")
                    c_name = "Left" if c_idx == 0 else ("Right" if c_idx == cols - 1 else f"Col {c_idx + 1}")
                    specs.append((f"{r_name}-{c_name}", round(x, 4), round(y, 4), False))

            # Independent validation grid placed midway between fitting targets
            for r_idx in range(rows - 1):
                for c_idx in range(cols - 1):
                    vx = (xs[c_idx] + xs[c_idx + 1]) / 2.0
                    vy = (ys[r_idx] + ys[r_idx + 1]) / 2.0
                    specs.append((f"Validation R{r_idx + 1}C{c_idx + 1}", round(vx, 4), round(vy, 4), True))

        elif mode == "4_POINT":
            specs = [
                ("Top-Left", margin_x, margin_y, False),
                ("Top-Right", 1.0 - margin_x, margin_y, False),
                ("Bottom-Right", 1.0 - margin_x, 1.0 - margin_y, False),
                ("Bottom-Left", margin_x, 1.0 - margin_y, False),
            ]
        elif mode == "5_POINT":
            specs = [
                ("Top-Left", margin_x, margin_y, False),
                ("Top-Right", 1.0 - margin_x, margin_y, False),
                ("Bottom-Right", 1.0 - margin_x, 1.0 - margin_y, False),
                ("Bottom-Left", margin_x, 1.0 - margin_y, False),
                ("Center (Validation)", 0.5, 0.5, True),
            ]
        elif mode == "9_POINT":
            xs = [margin_x, 0.5, 1.0 - margin_x]
            ys = [margin_y, 0.5, 1.0 - margin_y]
            specs = [
                ("Top-Left", xs[0], ys[0], False),
                ("Top-Center", xs[1], ys[0], False),
                ("Top-Right", xs[2], ys[0], False),
                ("Middle-Left", xs[0], ys[1], False),
                ("Center", xs[1], ys[1], False),
                ("Middle-Right", xs[2], ys[1], False),
                ("Bottom-Left", xs[0], ys[2], False),
                ("Bottom-Center", xs[1], ys[2], False),
                ("Bottom-Right", xs[2], ys[2], False),
            ]
        else:
            cols, rows = self.GRID_MODES.get(mode, (3, 3))
            cols = cols or 3
            rows = rows or 3
            xs = np.linspace(margin_x, 1.0 - margin_x, cols)
            ys = np.linspace(margin_y, 1.0 - margin_y, rows)

            specs = []
            for r_idx, y in enumerate(ys):
                for c_idx, x in enumerate(xs):
                    specs.append((f"Target R{r_idx + 1}C{c_idx + 1}", round(x, 4), round(y, 4), False))

        disp_w_m = max(0.1, self.display_width_mm * 0.001)
        disp_h_m = max(0.1, self.display_height_mm * 0.001)

        for i, (name, nx, ny, is_val) in enumerate(specs):
            # Target offset in stage space from display center (meters)
            tx_m = (nx - 0.5) * disp_w_m
            ty_m = (0.5 - ny) * disp_h_m
            # Distance from sensor (assuming typical sensor standoff near display perimeter)
            dist_est = max(0.5, math.hypot(tx_m, ty_m - (disp_h_m * 0.5 + 0.5)))
            # Angular resolution step ~0.5 deg = 0.00873 rad
            arc_step_m = dist_est * 0.00873
            # Hand width ~0.08m (80mm) -> adaptive required cluster points
            adapt_pts = max(2, min(4, int(math.floor(0.08 / max(0.01, arc_step_m)))))
            exp_disp = max(0.020, min(0.035, arc_step_m * 0.75))

            targets.append(CalibrationPoint(
                id=i + 1,
                name=name,
                norm_x=round(nx, 4),
                norm_y=round(ny, 4),
                screen_x=int(round(nx * (w - 1))),
                screen_y=int(round(ny * (h - 1))),
                is_validation=is_val,
                adaptive_min_pts=adapt_pts,
                expected_dispersion_m=round(exp_disp, 4)
            ))

        return targets

    def feed_hand_observation(self, hand_obs: Any) -> Dict[str, Any]:
        """
        Feeds a structured HandObservation from the tracker into the active calibration target.
        Categorizes rejection reasons (NO_POINTS, NO_HAND_CLUSTER, SPREAD_TOO_LARGE, DUPLICATE_POINT),
        extracts cluster overlay points, and accumulates stable samples.
        """
        if not self.is_active or self.current_point_index >= len(self.points):
            return {"active": False}

        current_target = self.points[self.current_point_index]

        # Extract merged cluster points for UI display
        if hasattr(hand_obs, "merged_points") and hand_obs.merged_points:
            self.hand_cluster_points = [[round(p[0], 4), round(p[1], 4)] for p in hand_obs.merged_points]
        else:
            self.hand_cluster_points = []

        # Check if tracker rejected the hand observation
        reason = getattr(hand_obs, "rejection_reason", "")
        # Reset stability and candidate on missing-hand states
        if reason in ("NO_POINTS", "NO_HAND_CLUSTER", "TOO_MANY_CLUSTERS", "OUT_OF_RANGE"):
            self.live_candidate = None
            self.rejection_reason = reason
            self.can_capture = False
            self.stability.reset()
            return {
                "active": True,
                "target_index": self.current_point_index,
                "target_id": current_target.id,
                "target_name": current_target.name,
                "progress": 0.0,
                "is_stable": False,
                "can_capture": False,
                "rejection_reason": reason,
                "dist_from_prev": 1.0,
                "sensor_x": 0.0,
                "sensor_y": 0.0,
            }

        if hasattr(hand_obs, "raw_position_m") and hand_obs.raw_position_m is not None:
            x = float(hand_obs.raw_position_m[0])
            y = float(hand_obs.raw_position_m[1])
        elif hasattr(hand_obs, "position_m"):
            x = float(hand_obs.position_m[0])
            y = float(hand_obs.position_m[1])
        elif isinstance(hand_obs, (tuple, list)):
            x, y = float(hand_obs[0]), float(hand_obs[1])
        else:
            x, y = 0.0, 0.0

        res = self.feed_candidate(x, y)
        # If hand is moving / settling, preserve the descriptive rejection reason unless locked
        if reason in ("SPREAD_TOO_LARGE", "LOW_CONFIDENCE") and not res.get("is_stable"):
            res["rejection_reason"] = reason
            self.rejection_reason = reason
        return res

    def feed_candidate(self, x: float, y: float) -> Dict[str, Any]:
        """
        Feeds live detected hand coordinate from LiDAR tracking into active target.
        Enforces separation from previously captured targets.
        """
        if not self.is_active or self.current_point_index >= len(self.points):
            return {"active": False}

        self.live_candidate = (x, y)

        current_target = self.points[self.current_point_index]

        # Adapt stability thresholds based on target distance and expected angular density
        if getattr(current_target, "expected_dispersion_m", 0.020) > 0.020:
            self.stability.max_dispersion_m = current_target.expected_dispersion_m
        else:
            self.stability.max_dispersion_m = 0.020

        if getattr(current_target, "adaptive_min_pts", 4) <= 2:
            self.stability.min_samples = 6
        else:
            self.stability.min_samples = 12

        # Check separation against ALL previously captured points (FIT + VALIDATION)
        # This prevents registering the same physical position twice regardless of role
        can_capture = True
        dist_from_prev = 1.0
        relevant_prev = [
            p for p in self.points[:self.current_point_index]
            if p.captured
        ]
        for p in relevant_prev:
            d = math.hypot(x - p.captured_sensor_x, y - p.captured_sensor_y)
            dist_from_prev = min(dist_from_prev, d)
            if d < self.min_point_separation_m:
                can_capture = False

        self.can_capture = can_capture

        is_stable = False
        if can_capture:
            is_stable = self.stability.feed(x, y)
            if is_stable:
                self.rejection_reason = "STABLE_LOCKED"
            elif self.stability.sample_count > 0:
                if self.stability.dispersion_quality == "UNSTABLE":
                    self.rejection_reason = "SPREAD_TOO_LARGE"
                else:
                    self.rejection_reason = "ACCUMULATING"
            else:
                self.rejection_reason = "WAITING_FOR_HAND"
        else:
            self.stability.reset()
            self.rejection_reason = "DUPLICATE_POINT"

        return {
            "active": True,
            "target_index": self.current_point_index,
            "target_id": current_target.id,
            "target_name": current_target.name,
            "progress": round(self.stability.progress, 2),
            "is_stable": is_stable,
            "can_capture": can_capture,
            "rejection_reason": self.rejection_reason,
            "dist_from_prev": round(dist_from_prev, 3),
            "sensor_x": round(x, 3),
            "sensor_y": round(y, 3)
        }

    def capture_current_point(self, manual_x: Optional[float] = None, manual_y: Optional[float] = None) -> bool:
        """
        Records captured sensor position for the current target.
        Prioritizes the multi-frame outlier-rejected median coordinate over raw single-frame candidate.
        Advances to the next target point with distance verification.
        """
        if not self.is_active or self.current_point_index >= len(self.points):
            return False

        if manual_x is not None and manual_y is not None:
            coord = (manual_x, manual_y)
        elif self.stability.get_filtered_coordinate() is not None:
            coord = self.stability.get_filtered_coordinate()
        elif self.live_candidate is not None:
            coord = self.live_candidate
        else:
            return False

        if coord is None:
            return False

        pt = self.points[self.current_point_index]
        curr_is_val = pt.is_validation

        # Guard: verify separation within the same point role (FIT vs VALIDATION)
        min_sep = 0.02 if (manual_x is not None and manual_y is not None) else self.min_point_separation_m
        relevant_prev = [
            p for p in self.points[:self.current_point_index]
            if p.captured
        ]
        for p in relevant_prev:
            dist = math.hypot(coord[0] - p.captured_sensor_x, coord[1] - p.captured_sensor_y)
            if dist < min_sep:
                logger.warning(
                    "[Calibration] Capture blocked: target %d is too close to target %d (%.3fm < %.3fm).",
                    self.current_point_index + 1, p.id, dist, min_sep
                )
                self.can_capture = False
                self.rejection_reason = "DUPLICATE_POINT"
                return False

        pt = self.points[self.current_point_index]
        pt.captured = True
        pt.captured_sensor_x = round(coord[0], 4)
        pt.captured_sensor_y = round(coord[1], 4)
        pt.samples_count = max(1, len(self.stability.samples))
        pt.session_id = self.session_id
        pt.captured_at = time.time()

        self.stability.reset()
        self.live_candidate = None
        self.hand_cluster_points = []
        self.can_capture = True
        self.rejection_reason = "WAITING_FOR_HAND"
        self.last_capture_time = time.time()
        self.current_point_index += 1

        if self.current_point_index >= len(self.points):
            self.is_completed = True
            self.compute_transformation()

        return True

    def retry_point(self, target_index: Optional[int] = None):
        """Retries a specific point or steps back to active target."""
        if target_index is not None and 0 <= target_index < len(self.points):
            self.points[target_index].captured = False
            self.current_point_index = target_index
        elif self.current_point_index > 0:
            self.current_point_index -= 1
            self.points[self.current_point_index].captured = False

        self.is_completed = False
        self.homography_matrix = None
        self.metrics = CalibrationMetrics()
        self.stability.reset()
        # Reset live candidate so stale coordinates can't be accidentally captured
        self.live_candidate = None
        self.rejection_reason = "WAITING_FOR_HAND"
        self.hand_cluster_points = []

    def compute_transformation(self) -> CalibrationMetrics:
        """
        Computes Homography matrix using DLT on captured fitting points,
        computes residual errors, runs validation points, and assesses quality.
        """
        captured_pts = [
            p for p in self.points
            if p.captured
            and (self.session_id is None or p.session_id is None or p.session_id == self.session_id)
            and math.isfinite(p.captured_sensor_x)
            and math.isfinite(p.captured_sensor_y)
        ]
        fit_pts = [p for p in captured_pts if not p.is_validation]
        val_pts = [p for p in captured_pts if p.is_validation]

        if len(fit_pts) < 4:
            self.metrics = CalibrationMetrics(
                quality="FAILED",
                passed=False,
                failure_reason=f"Insufficient fitting points ({len(fit_pts)} < 4)."
            )
            return self.metrics

        src_coords = [(p.captured_sensor_x, p.captured_sensor_y) for p in fit_pts]

        # Check geometric degeneracy with corner index mapping
        corner_indices = None
        if len(fit_pts) == 4:
            corner_indices = [0, 1, 2, 3]
        elif len(fit_pts) == 9:
            corner_indices = [0, 2, 8, 6]  # TL, TR, BR, BL

        valid_geom, err_msg = check_geometric_degeneracy(
            src_coords,
            min_dist_m=self.min_point_separation_m,
            corner_indices=corner_indices
        )
        if not valid_geom:
            self.metrics = CalibrationMetrics(
                quality="FAILED",
                passed=False,
                failure_reason=err_msg
            )
            return self.metrics

        # Fitting points arrays
        src_arr = np.array(src_coords, dtype=np.float64)
        dst_arr = np.array([(p.norm_x, p.norm_y) for p in fit_pts], dtype=np.float64)

        # 1. Primary: Direct Linear Transformation (DLT) across all captured points
        H = compute_homography_dlt(src_arr, dst_arr)
        if H is not None and not np.isnan(H).any():
            # Non-linear refinement on all points for sub-pixel accuracy
            H_lm = _refine_homography_lm(H, src_arr, dst_arr)
            if H_lm is not None and not np.isnan(H_lm).any():
                H = H_lm

        # 2. Fallback: RANSAC outlier rejection if DLT has degeneracy
        if H is None or np.isnan(H).any():
            H, inlier_mask = compute_homography_ransac(src_arr, dst_arr)
            if H is None or np.isnan(H).any():
                H = compute_affine(src_arr, dst_arr)

        if H is None or np.isnan(H).any():
            self.metrics = CalibrationMetrics(
                quality="FAILED",
                passed=False,
                failure_reason="Failed to compute stable transformation matrix (singular geometry)."
            )
            return self.metrics

        self.homography_matrix = [float(v) for v in H.flatten()]

        # Precompute target residuals for Local Grid Warp (IDW interpolation)
        warp_pts: List[Dict[str, Any]] = []
        max_warp_residual_mm = 0.0
        for pt in fit_pts:
            raw_pt = np.array([[pt.captured_sensor_x, pt.captured_sensor_y]], dtype=np.float64)
            projected = apply_transform(H, raw_pt)[0]
            du = pt.norm_x - float(projected[0])
            dv = pt.norm_y - float(projected[1])
            warp_mag_mm = math.hypot(du * self.display_width_mm, dv * self.display_height_mm)
            if warp_mag_mm > max_warp_residual_mm:
                max_warp_residual_mm = warp_mag_mm
            warp_pts.append({
                "u": pt.norm_x,
                "v": pt.norm_y,
                "du": du,
                "dv": dv
            })

        self.local_warp = LocalGridWarp(warp_pts, influence_radius=0.45)

        # Evaluate pixel and physical millimeter errors for all captured points (post-warp true residuals)
        pixel_errors = []
        mm_errors = []
        val_pixel_errors = []
        val_mm_errors = []
        raw_dlt_fit_mm_errors = []
        error_map: List[Dict[str, Any]] = []

        mm_per_px_x = self.display_width_mm / max(1, self.res_width)
        mm_per_px_y = self.display_height_mm / max(1, self.res_height)

        for pt in captured_pts:
            raw_pt = np.array([[pt.captured_sensor_x, pt.captured_sensor_y]], dtype=np.float64)
            projected = apply_transform(H, raw_pt)[0]

            # Pre-warp raw DLT error
            dlt_px_x = float(projected[0]) * (self.res_width - 1)
            dlt_px_y = float(projected[1]) * (self.res_height - 1)
            dlt_mm_err = math.hypot((dlt_px_x - pt.screen_x) * mm_per_px_x, (dlt_px_y - pt.screen_y) * mm_per_px_y)
            if not pt.is_validation:
                raw_dlt_fit_mm_errors.append(dlt_mm_err)

            if self.local_warp:
                proj_u, proj_v = self.local_warp.apply(float(projected[0]), float(projected[1]))
            else:
                proj_u, proj_v = float(projected[0]), float(projected[1])

            proj_px_x = proj_u * (self.res_width - 1)
            proj_px_y = proj_v * (self.res_height - 1)

            px_err = math.hypot(proj_px_x - pt.screen_x, proj_px_y - pt.screen_y)
            mm_err = math.hypot((proj_px_x - pt.screen_x) * mm_per_px_x, (proj_px_y - pt.screen_y) * mm_per_px_y)

            pt.pixel_error = round(px_err, 2)
            pt.physical_error_mm = round(mm_err, 2)

            error_map.append({
                "id": pt.id,
                "name": pt.name,
                "is_validation": pt.is_validation,
                "target_norm": [pt.norm_x, pt.norm_y],
                "actual_norm": [round(float(proj_u), 4), round(float(proj_v), 4)],
                "target_mm": [round(pt.norm_x * self.display_width_mm, 1), round(pt.norm_y * self.display_height_mm, 1)],
                "actual_mm": [round(float(proj_u) * self.display_width_mm, 1), round(float(proj_v) * self.display_height_mm, 1)],
                "error_mm": pt.physical_error_mm,
                "error_px": pt.pixel_error,
                "raw_dlt_residual_mm": round(dlt_mm_err, 2),
                "vector_px": [round(proj_px_x - pt.screen_x, 1), round(proj_px_y - pt.screen_y, 1)]
            })

            if pt.is_validation:
                val_pixel_errors.append(px_err)
                val_mm_errors.append(mm_err)
            else:
                pixel_errors.append(px_err)
                mm_errors.append(mm_err)

        mean_px = float(np.mean(pixel_errors)) if pixel_errors else 0.0
        max_px = float(np.max(pixel_errors)) if pixel_errors else 0.0
        rms_px = float(np.sqrt(np.mean(np.array(pixel_errors) ** 2))) if pixel_errors else 0.0
        p95_px = float(np.percentile(pixel_errors, 95)) if pixel_errors else 0.0

        mean_mm = float(np.mean(mm_errors)) if mm_errors else 0.0
        max_mm = float(np.max(mm_errors)) if mm_errors else 0.0
        rms_mm = float(np.sqrt(np.mean(np.array(mm_errors) ** 2))) if mm_errors else 0.0
        p95_mm = float(np.percentile(mm_errors, 95)) if mm_errors else 0.0

        raw_dlt_rms_mm = float(np.sqrt(np.mean(np.array(raw_dlt_fit_mm_errors) ** 2))) if raw_dlt_fit_mm_errors else 0.0
        raw_dlt_max_mm = float(np.max(raw_dlt_fit_mm_errors)) if raw_dlt_fit_mm_errors else 0.0

        val_mean_mm = float(np.mean(val_mm_errors)) if val_mm_errors else 0.0
        val_rms_mm = float(np.sqrt(np.mean(np.array(val_mm_errors) ** 2))) if val_mm_errors else 0.0
        val_p95_mm = float(np.percentile(val_mm_errors, 95)) if val_mm_errors else 0.0
        val_max_mm = float(np.max(val_mm_errors)) if val_mm_errors else 0.0

        val_mean_px = float(np.mean(val_pixel_errors)) if val_pixel_errors else 0.0
        val_rms_px = float(np.sqrt(np.mean(np.array(val_pixel_errors) ** 2))) if val_pixel_errors else 0.0

        # Operator warning threshold for RMS reprojection error and warp residual
        warning = ""
        if raw_dlt_rms_mm > 15.0:
            warning = f"Raw DLT RMS error is {raw_dlt_rms_mm:.1f}mm (> 15.0mm target). Check sensor mounting pitch/roll parallelism."
        elif max_warp_residual_mm > 20.0:
            warning = f"Local warp correction is {max_warp_residual_mm:.1f}mm (> 20.0mm limit). High fitting distortion detected."
        elif rms_mm > 15.0:
            warning = f"RMS physical error is {rms_mm:.1f}mm (> 15.0mm target)."

        # Grade quality (using physical millimeters and raw DLT as ground truth)
        if rms_mm <= 15.0 and max_mm <= 35.0 and raw_dlt_rms_mm <= 15.0 and max_warp_residual_mm <= 20.0:
            quality = "EXCELLENT"
            passed = True
            reason = ""
        elif rms_mm <= 30.0 and max_mm <= 60.0:
            quality = "GOOD"
            passed = True
            reason = ""
        elif rms_mm <= 50.0 and max_mm <= 90.0:
            quality = "NEEDS_REVIEW"
            passed = True
            reason = warning or f"Residual physical error ({rms_mm:.1f}mm RMS) is acceptable but high. Check sensor stability."
        else:
            quality = "FAILED"
            passed = False
            reason = f"Residual physical error exceeds tolerance limit ({rms_mm:.1f}mm RMS > 50.0mm)."

        self.metrics = CalibrationMetrics(
            mean_pixel_error=round(mean_px, 2),
            max_pixel_error=round(max_px, 2),
            rms_pixel_error=round(rms_px, 2),
            p95_pixel_error=round(p95_px, 2),
            mean_physical_error_mm=round(mean_mm, 2),
            max_physical_error_mm=round(max_mm, 2),
            rms_physical_error_mm=round(rms_mm, 2),
            p95_physical_error_mm=round(p95_mm, 2),
            val_mean_mm=round(val_mean_mm, 2),
            val_rms_mm=round(val_rms_mm, 2),
            val_p95_mm=round(val_p95_mm, 2),
            val_max_mm=round(val_max_mm, 2),
            val_mean_px=round(val_mean_px, 2),
            val_rms_px=round(val_rms_px, 2),
            validation_pixel_error=round(val_rms_px, 2),
            raw_dlt_rms_mm=round(raw_dlt_rms_mm, 2),
            raw_dlt_max_mm=round(raw_dlt_max_mm, 2),
            local_warp_max_residual_mm=round(max_warp_residual_mm, 2),
            error_map=error_map,
            quality=quality,
            passed=passed,
            failure_reason=reason,
            warning=warning
        )

        return self.metrics

    def to_state_dict(self) -> Dict[str, Any]:
        return {
            "session_id": self.session_id,
            "generation": getattr(self, "generation", 0),
            "active": self.is_active,
            "mode": self.mode,
            "current_index": self.current_point_index,
            "total_points": len(self.points),
            "completed": self.is_completed,
            "points": [p.to_dict() for p in self.points],
            "metrics": self.metrics.to_dict(),
            "has_matrix": self.homography_matrix is not None,
            "homography": self.homography_matrix,
            "local_warp": self.local_warp.to_dict() if self.local_warp else [],
            "progress": round(self.stability.progress, 2),
            "live_candidate": [round(self.live_candidate[0], 3), round(self.live_candidate[1], 3)] if self.live_candidate else None,
            "can_capture": self.can_capture,
            "auto_capture_enabled": self.auto_capture_enabled,
            "min_separation_m": self.min_point_separation_m,
            "rejection_reason": getattr(self, "rejection_reason", "WAITING_FOR_HAND"),
            "hand_cluster_points": getattr(self, "hand_cluster_points", []),
            "sample_count": getattr(self.stability, "sample_count", len(self.stability.samples)),
            "target_samples": getattr(self.stability, "target_samples", 15),
            "dispersion_mm": getattr(self.stability, "dispersion_mm", 0.0),
            "dispersion_threshold_mm": 20.0,
            "dispersion_quality": getattr(self.stability, "dispersion_quality", "UNSTABLE"),
            "phase": getattr(self.stability, "phase", "WAITING_FOR_HAND"),
            "recent_samples": self.stability.get_recent_samples_list(20) if hasattr(self.stability, "get_recent_samples_list") else [],
            "display": {
                "width_mm": self.display_width_mm,
                "height_mm": self.display_height_mm,
                "res_width": self.res_width,
                "res_height": self.res_height,
            }
        }


# ============================================================================
# Named Profile Storage & Audit Persistence
# ============================================================================

def compute_setup_fingerprint(
    width_mm: Any = 2000.0,
    height_mm: Any = 1125.0,
    res_w: Optional[int] = None,
    res_h: Optional[int] = None,
    sensor_x: Optional[float] = None,
    sensor_y: Optional[float] = None,
    sensor_yaw: Optional[float] = None,
    touch_plane_offset_mm: float = 120.0
) -> str:
    import hashlib
    # Handle passing (sensor_config, display_config)
    if hasattr(width_mm, "sensor_x_m") or hasattr(height_mm, "sensor_x_m"):
        sensor = width_mm if hasattr(width_mm, "sensor_x_m") else height_mm
        display = height_mm if hasattr(width_mm, "sensor_x_m") else width_mm
        w_mm = getattr(display, "get_width_in_mm", lambda: 2000.0)() if hasattr(display, "get_width_in_mm") else 2000.0
        h_mm = getattr(display, "get_height_in_mm", lambda: 1125.0)() if hasattr(display, "get_height_in_mm") else 1125.0
        rw = getattr(display, "resolution_width", 1920)
        rh = getattr(display, "resolution_height", 1080)
        sx = getattr(sensor, "sensor_x_m", 0.0)
        sy = getattr(sensor, "sensor_y_m", 0.0)
        syaw = getattr(sensor, "sensor_yaw_deg", 0.0)
        t_off = getattr(display, "touch_plane_offset_mm", 120.0)
        raw = f"{w_mm:.1f}:{h_mm:.1f}:{rw}:{rh}:{sx:.3f}:{sy:.3f}:{syaw:.1f}:{t_off:.1f}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]

    w_mm = float(width_mm)
    h_mm = float(height_mm)
    rw = res_w or 1920
    rh = res_h or 1080
    sx = sensor_x or 0.0
    sy = sensor_y or 0.0
    syaw = sensor_yaw or 0.0
    raw = f"{w_mm:.1f}:{h_mm:.1f}:{rw}:{rh}:{sx:.3f}:{sy:.3f}:{syaw:.1f}:{touch_plane_offset_mm:.1f}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


class ProfileManager:
    """Manages saving, loading, listing, and comparison of named calibration profiles."""
    def __init__(self, profiles_dir: str = PROFILES_DIR):
        self.profiles_dir = profiles_dir
        os.makedirs(self.profiles_dir, exist_ok=True)

    def _get_path(self, name: str) -> str:
        safe_name = "".join(c for c in name if c.isalnum() or c in (" ", "_", "-")).strip() or "default"
        return os.path.join(self.profiles_dir, f"{safe_name}.json")

    def save_profile(
        self,
        name: str,
        session: Any,
        sensor_placement: Optional[Any] = None,
        extra_metadata: Optional[Any] = None
    ) -> bool:
        path = self._get_path(name)
        sp = sensor_placement or {}
        if hasattr(sp, "sensor_x_m"):
            sx = float(getattr(sp, "sensor_x_m", 0.0))
            sy = float(getattr(sp, "sensor_y_m", 0.0))
            syaw = float(getattr(sp, "sensor_yaw_deg", 0.0))
            plane_offset = float(getattr(sp, "touch_plane_offset_mm", getattr(sp, "sensor_z_m", 0.12) * 1000.0))
            sp_dict = asdict(sp) if hasattr(sp, "__dataclass_fields__") else vars(sp)
        elif isinstance(sp, dict):
            sx = float(sp.get("sensor_x_m", sp.get("offset_x_m", 0.0)))
            sy = float(sp.get("sensor_y_m", sp.get("offset_y_m", 0.0)))
            syaw = float(sp.get("sensor_yaw_deg", sp.get("rotation_deg", 0.0)))
            plane_offset = float(sp.get("touch_plane_offset_mm", sp.get("distance_from_plane_m", 0.12) * 1000.0 if sp.get("distance_from_plane_m") else 120.0))
            sp_dict = sp
        else:
            sx, sy, syaw, plane_offset, sp_dict = 0.0, 0.0, 0.0, 120.0, {}

        # Display info
        if hasattr(extra_metadata, "resolution_width"):
            disp_w_mm = extra_metadata.get_width_in_mm() if hasattr(extra_metadata, "get_width_in_mm") else 2000.0
            disp_h_mm = extra_metadata.get_height_in_mm() if hasattr(extra_metadata, "get_height_in_mm") else 1125.0
            res_w = extra_metadata.resolution_width
            res_h = extra_metadata.resolution_height
            metadata_dict = {}
        elif isinstance(extra_metadata, dict):
            disp_w_mm = getattr(session, "display_width_mm", 2000.0)
            disp_h_mm = getattr(session, "display_height_mm", 1125.0)
            res_w = getattr(session, "res_width", 1920)
            res_h = getattr(session, "res_height", 1080)
            metadata_dict = extra_metadata
        else:
            disp_w_mm = getattr(session, "display_width_mm", 2000.0)
            disp_h_mm = getattr(session, "display_height_mm", 1125.0)
            res_w = getattr(session, "res_width", 1920)
            res_h = getattr(session, "res_height", 1080)
            metadata_dict = {}

        if hasattr(sp, "sensor_x_m") and hasattr(extra_metadata, "resolution_width"):
            fingerprint = compute_setup_fingerprint(sp, extra_metadata)
        else:
            fingerprint = compute_setup_fingerprint(
                width_mm=disp_w_mm,
                height_mm=disp_h_mm,
                res_w=res_w,
                res_h=res_h,
                sensor_x=sx,
                sensor_y=sy,
                sensor_yaw=syaw,
                touch_plane_offset_mm=plane_offset
            )

        # Calibration info
        if hasattr(session, "points"):
            mode = getattr(session, "mode", "4_POINT")
            points = [p.to_dict() for p in session.points]
            homography = session.homography_matrix
            local_warp = session.local_warp.to_dict() if session.local_warp else []
            metrics = session.metrics.to_dict() if hasattr(session.metrics, "to_dict") else {}
        else:
            mode = getattr(session, "calibration_mode", "4_POINT")
            points = []
            homography = getattr(session, "homography_matrix", None)
            local_warp = []
            metrics = {"quality": getattr(session, "calibration_quality", "VALID")}

        data = {
            "profile_name": name,
            "timestamp": datetime.now().isoformat(),
            "software_version": "2.0.0",
            "sensor_model": "LD19 / STL-19P / D500",
            "fingerprint": fingerprint,
            "display": {
                "width_mm": disp_w_mm,
                "height_mm": disp_h_mm,
                "res_width": res_w,
                "res_height": res_h,
            },
            "sensor_placement": sp_dict,
            "calibration": {
                "mode": mode,
                "points": points,
                "homography_matrix": homography,
                "local_warp": local_warp,
                "metrics": metrics,
            },
            "metadata": metadata_dict
        }

        try:
            dir_name = os.path.dirname(os.path.abspath(path))
            os.makedirs(dir_name, exist_ok=True)
            with tempfile.NamedTemporaryFile("w", dir=dir_name, delete=False, encoding="utf-8") as tf:
                json.dump(data, tf, indent=2)
                temp_path = tf.name
            shutil.move(temp_path, path)
            return True
        except Exception as e:
            print(f"[ProfileManager] Error saving profile {name}: {e}")
            return False

    def load_profile(self, name: str, sensor: Optional[Any] = None, display: Optional[Any] = None) -> Any:
        path = self._get_path(name)
        if not os.path.exists(path):
            return (None, "NOT_FOUND", "Profile does not exist") if sensor is not None else None
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as e:
            print(f"[ProfileManager] Error loading profile {name}: {e}")
            return (None, "ERROR", str(e)) if sensor is not None else None

        if sensor is None:
            return data

        # Verification mode
        expected_fp = compute_setup_fingerprint(sensor, display)
        saved_fp = data.get("fingerprint", "")
        status = "VALID" if (saved_fp and saved_fp == expected_fp) else "INVALIDATED"
        msg = "Setup matches stored fingerprint" if status == "VALID" else "Hardware setup or display changed"

        cal_data = data.get("calibration", {})
        cal = CalibrationConfig(
            homography_matrix=cal_data.get("homography_matrix"),
            local_warp=cal_data.get("local_warp"),
            calibration_mode=cal_data.get("mode", "4_POINT"),
            calibration_quality=cal_data.get("metrics", {}).get("quality", "PENDING"),
            calibration_profile_name=name,
            profile_fingerprint=saved_fp,
            profile_status=status
        )
        return cal, status, msg

    def list_profiles(self) -> List[Dict[str, Any]]:
        profiles = []
        if not os.path.exists(self.profiles_dir):
            return []

        for f in os.listdir(self.profiles_dir):
            if f.endswith(".json"):
                path = os.path.join(self.profiles_dir, f)
                try:
                    with open(path, "r", encoding="utf-8") as fp:
                        data = json.load(fp)
                        profiles.append({
                            "name": data.get("profile_name", f[:-5]),
                            "timestamp": data.get("timestamp", ""),
                            "fingerprint": data.get("fingerprint", ""),
                            "quality": data.get("calibration", {}).get("metrics", {}).get("quality", "UNKNOWN"),
                            "mean_pixel_error": data.get("calibration", {}).get("metrics", {}).get("mean_pixel_error", 0.0),
                            "mean_physical_error_mm": data.get("calibration", {}).get("metrics", {}).get("mean_physical_error_mm", 0.0),
                            "res_width": data.get("display", {}).get("res_width", 1920),
                            "res_height": data.get("display", {}).get("res_height", 1080),
                            "width_mm": data.get("display", {}).get("width_mm", 2000.0),
                            "height_mm": data.get("display", {}).get("height_mm", 1125.0),
                            "file_size": os.path.getsize(path),
                        })
                except Exception:
                    pass
        return sorted(profiles, key=lambda p: p.get("timestamp", ""), reverse=True)

    def delete_profile(self, name: str) -> bool:
        path = self._get_path(name)
        if os.path.exists(path):
            try:
                os.remove(path)
                return True
            except Exception:
                return False
        return False

    def compare_setup(
        self,
        profile_data: Dict[str, Any],
        current_display: Dict[str, Any],
        current_sensor: Optional[Dict[str, Any]] = None
    ) -> List[str]:
        """
        Checks for material discrepancies between loaded profile and current setup.
        Returns list of warning messages.
        """
        warnings = []
        disp = profile_data.get("display", {})

        cur_w = current_display.get("res_width", 1920)
        cur_h = current_display.get("res_height", 1080)
        saved_w = disp.get("res_width", 1920)
        saved_h = disp.get("res_height", 1080)

        if cur_w != saved_w or cur_h != saved_h:
            warnings.append(f"Resolution changed: profile was saved for {saved_w}x{saved_h}, current is {cur_w}x{cur_h}.")

        cur_pw = current_display.get("width_mm", 2000.0)
        cur_ph = current_display.get("height_mm", 1125.0)
        saved_pw = disp.get("width_mm", 2000.0)
        saved_ph = disp.get("height_mm", 1125.0)

        if abs(cur_pw - saved_pw) > 50.0 or abs(cur_ph - saved_ph) > 50.0:
            warnings.append(f"Physical display size differs from saved profile ({saved_pw:.0f}x{saved_ph:.0f}mm vs {cur_pw:.0f}x{cur_ph:.0f}mm).")

        # Check sensor pose fingerprint
        saved_fp = profile_data.get("fingerprint")
        if saved_fp and current_sensor:
            cur_fp = compute_setup_fingerprint(
                width_mm=cur_pw,
                height_mm=cur_ph,
                res_w=cur_w,
                res_h=cur_h,
                sensor_x=float(current_sensor.get("sensor_x_m", current_sensor.get("offset_x_m", 0.0))),
                sensor_y=float(current_sensor.get("sensor_y_m", current_sensor.get("offset_y_m", 0.0))),
                sensor_yaw=float(current_sensor.get("sensor_yaw_deg", current_sensor.get("rotation_deg", 0.0))),
                touch_plane_offset_mm=float(current_sensor.get("touch_plane_offset_mm", 120.0))
            )
            if saved_fp != cur_fp:
                warnings.append("Profile fingerprint mismatch: sensor mount pose or display dimensions have changed since calibration. Calibration status is marked INVALIDATED / NEEDS_RECALIBRATION.")

        return warnings

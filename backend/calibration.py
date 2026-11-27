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
    captured_sensor_x: float = 0.0  # Measured Stage coordinate X (meters, legacy alias)
    captured_sensor_y: float = 0.0  # Measured Stage coordinate Y (meters, legacy alias)
    pixel_error: float = 0.0        # Residual error in display pixels
    physical_error_mm: float = 0.0  # Residual error in physical millimeters
    is_validation: bool = False     # If True, evaluated for quality but excluded from fitting
    samples_count: int = 0
    session_id: Optional[str] = None
    captured_at: float = 0.0
    adaptive_min_pts: int = 4       # Angular density adaptive cluster points requirement
    expected_dispersion_m: float = 0.020 # Target-specific dispersion tolerance (meters)
    captured_stage_x: float = 0.0   # Explicit physical Stage coordinate X (meters)
    captured_stage_y: float = 0.0   # Explicit physical Stage coordinate Y (meters)

    def __post_init__(self):
        # Guarantee strict synchronization between captured_stage_x/y and captured_sensor_x/y (Stage coordinates in meters)
        if self.captured_stage_x != 0.0 and self.captured_sensor_x == 0.0:
            self.captured_sensor_x = self.captured_stage_x
        elif self.captured_sensor_x != 0.0 and self.captured_stage_x == 0.0:
            self.captured_stage_x = self.captured_sensor_x

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["captured_stage_x"] = self.captured_sensor_x
        d["captured_stage_y"] = self.captured_sensor_y
        return d

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "CalibrationPoint":
        valid_keys = {
            "id", "name", "norm_x", "norm_y", "screen_x", "screen_y", "captured",
            "captured_sensor_x", "captured_sensor_y", "captured_stage_x", "captured_stage_y",
            "pixel_error", "physical_error_mm",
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
    loocv_mean_mm: float = 0.0      # Leave-One-Out Cross-Validation mean error (mm)
    loocv_p95_mm: float = 0.0       # Leave-One-Out Cross-Validation p95 error (mm)
    loocv_max_mm: float = 0.0       # Leave-One-Out Cross-Validation max error (mm)
    estimated_pitch_deg: float = 0.0 # Estimated sensor pitch tilt relative to display plane
    estimated_roll_deg: float = 0.0  # Estimated sensor roll tilt relative to display plane
    parallelism_status: str = "OPTIMAL" # "OPTIMAL", "SLIGHT_TILT", "CHECK_ALIGNMENT"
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
        du, dv = self._eval_offset(u, v)
        return u + du, v + dv

    def _eval_offset(self, u: float, v: float) -> Tuple[float, float]:
        if not self.points:
            return 0.0, 0.0
        for p in self.points:
            if math.hypot(u - p["u"], v - p["v"]) < 1e-4:
                return float(p["du"]), float(p["dv"])

        total_weight = 0.0
        weighted_du = 0.0
        weighted_dv = 0.0
        smoothing_sq = 0.015 ** 2
        r_max = self.influence_radius

        for p in self.points:
            dx = u - p["u"]
            dy = v - p["v"]
            dist_sq = dx * dx + dy * dy
            if dist_sq > r_max * r_max:
                continue
            w = 1.0 / (dist_sq + smoothing_sq)
            weighted_du += w * p["du"]
            weighted_dv += w * p["dv"]
            total_weight += w

        if total_weight > 1e-9:
            return weighted_du / total_weight, weighted_dv / total_weight
        return 0.0, 0.0

    def bake_lut(
        self,
        grid_w: int = 128,
        grid_h: int = 128,
        u_min: float = -0.05,
        u_max: float = 1.05,
        v_min: float = -0.05,
        v_max: float = 1.05,
    ) -> Tuple[np.ndarray, np.ndarray]:
        """Pre-bakes IDW residual offsets onto a uniform bilinear 2D LUT for zero-alloc C++ lookup."""
        du_grid = np.zeros((grid_h, grid_w), dtype=np.float32)
        dv_grid = np.zeros((grid_h, grid_w), dtype=np.float32)
        if not self.points:
            return du_grid.ravel(), dv_grid.ravel()

        us = np.linspace(u_min, u_max, grid_w, dtype=np.float64)
        vs = np.linspace(v_min, v_max, grid_h, dtype=np.float64)
        uu, vv = np.meshgrid(us, vs)  # shape (grid_h, grid_w)

        pts_u = np.array([p["u"] for p in self.points], dtype=np.float64)[:, None, None]
        pts_v = np.array([p["v"] for p in self.points], dtype=np.float64)[:, None, None]
        pts_du = np.array([p["du"] for p in self.points], dtype=np.float64)[:, None, None]
        pts_dv = np.array([p["dv"] for p in self.points], dtype=np.float64)[:, None, None]

        dx = uu[None, :, :] - pts_u
        dy = vv[None, :, :] - pts_v
        dist_sq = dx * dx + dy * dy
        mask = dist_sq <= (self.influence_radius ** 2)
        w = np.where(mask, 1.0 / (dist_sq + (0.015 ** 2)), 0.0)
        tot_w = np.sum(w, axis=0)
        safe_w = np.where(tot_w > 1e-9, tot_w, 1.0)
        du_grid = np.where(tot_w > 1e-9, np.sum(w * pts_du, axis=0) / safe_w, 0.0).astype(np.float32)
        dv_grid = np.where(tot_w > 1e-9, np.sum(w * pts_dv, axis=0) / safe_w, 0.0).astype(np.float32)

        return np.ascontiguousarray(du_grid.ravel()), np.ascontiguousarray(dv_grid.ravel())

    def to_dict(self) -> List[Dict[str, Any]]:
        return self.points

    @classmethod
    def from_dict(cls, data: Any) -> "LocalGridWarp":
        if isinstance(data, list):
            return cls(data)
        return cls([])



# ============================================================================
# Software Plane & Line Compensation (RANSAC & Wall Parallelism Diagnostics)
# ============================================================================

def fit_plane_ransac(
    points_xyz: np.ndarray,
    n_iter: int = 1000,
    threshold: float = 0.005
) -> Tuple[np.ndarray, np.ndarray, float]:
    """
    Fits a 3D plane using RANSAC on point cloud data (N, 3).
    Returns: (rotation_matrix_R, plane_normal, plane_offset_d)
    where R is the Rodrigues rotation matrix aligning the wall plane normal to the Z axis [0, 0, 1].
    """
    points = np.asarray(points_xyz, dtype=np.float64)
    if len(points) < 3:
        return np.eye(3), np.array([0.0, 0.0, 1.0]), 0.0

    best_inliers_count = 0
    best_normal = np.array([0.0, 0.0, 1.0])
    best_d = 0.0
    n = len(points)

    for _ in range(n_iter):
        idx = np.random.choice(n, 3, replace=False)
        sample = points[idx]
        v1 = sample[1] - sample[0]
        v2 = sample[2] - sample[0]
        normal = np.cross(v1, v2)
        norm_val = np.linalg.norm(normal)
        if norm_val < 1e-8:
            continue
        normal = normal / norm_val
        d = -float(np.dot(normal, sample[0]))

        dists = np.abs(np.dot(points, normal) + d)
        inliers = int(np.sum(dists < threshold))

        if inliers > best_inliers_count:
            best_inliers_count = inliers
            best_normal = normal
            best_d = d

    # Orient normal towards positive Z
    if best_normal[2] < 0:
        best_normal = -best_normal
        best_d = -best_d

    # Build rotation aligning wall normal to Z axis [0, 0, 1]
    z_axis = np.array([0.0, 0.0, 1.0])
    axis = np.cross(best_normal, z_axis)
    axis_norm = np.linalg.norm(axis)
    if axis_norm < 1e-8:
        R = np.eye(3)
    else:
        axis = axis / axis_norm
        angle = np.arccos(np.clip(float(np.dot(best_normal, z_axis)), -1.0, 1.0))
        K = np.array([
            [0.0, -axis[2], axis[1]],
            [axis[2], 0.0, -axis[0]],
            [-axis[1], axis[0], 0.0]
        ])
        R = np.eye(3) + math.sin(angle) * K + (1.0 - math.cos(angle)) * (K @ K)

    return R, best_normal, best_d


def apply_plane_compensation(points_xyz: np.ndarray, R: np.ndarray) -> np.ndarray:
    """Applies 3D rotation compensation matrix to align points with reference plane."""
    pts = np.asarray(points_xyz, dtype=np.float64)
    return (R @ pts.T).T


def fit_line_ransac(
    points_xy: np.ndarray,
    n_iter: int = 500,
    threshold: float = 0.010
) -> Tuple[np.ndarray, float, np.ndarray, float]:
    """
    Fits a 2D line using RANSAC on planar LiDAR scans of wall/floor reference edges.
    Returns: (normal_vector, c_offset, inlier_mask, tilt_angle_deg)
    """
    pts = np.asarray(points_xy, dtype=np.float64)
    if len(pts) < 2:
        return np.array([0.0, 1.0]), 0.0, np.ones(len(pts), dtype=bool), 0.0

    best_inliers = 0
    best_normal = np.array([0.0, 1.0])
    best_c = 0.0
    best_mask = np.zeros(len(pts), dtype=bool)
    n = len(pts)

    for _ in range(n_iter):
        idx = np.random.choice(n, 2, replace=False)
        p1, p2 = pts[idx[0]], pts[idx[1]]
        v = p2 - p1
        v_norm = np.linalg.norm(v)
        if v_norm < 1e-6:
            continue
        normal = np.array([-v[1], v[0]]) / v_norm
        c = -float(np.dot(normal, p1))

        dists = np.abs(np.dot(pts, normal) + c)
        mask = dists < threshold
        inliers = int(np.sum(mask))

        if inliers > best_inliers:
            best_inliers = inliers
            best_normal = normal
            best_c = c
            best_mask = mask

    angle_deg = math.degrees(math.atan2(best_normal[1], best_normal[0]))
    return best_normal, best_c, best_mask, angle_deg


def estimate_mounting_pitch_roll(
    captured_points: List[Any],
    display_width_mm: float,
    display_height_mm: float,
    homography_matrix: Optional[List[float]] = None
) -> Dict[str, Any]:
    """
    Analyzes calibration target distribution and residuals to estimate physical mounting
    pitch and roll parallelism of the sensor relative to the display plane.
    """
    pts = [p for p in captured_points if getattr(p, "captured", False)]
    if len(pts) < 4:
        return {
            "estimated_pitch_deg": 0.0,
            "estimated_roll_deg": 0.0,
            "parallelism_status": "OPTIMAL",
            "top_bottom_gradient_mm": 0.0,
            "left_right_gradient_mm": 0.0,
            "recommendation": "Parallelism within optimal operating tolerance."
        }

    top_pts = [p for p in pts if p.norm_y < 0.35]
    bot_pts = [p for p in pts if p.norm_y > 0.65]
    left_pts = [p for p in pts if p.norm_x < 0.35]
    right_pts = [p for p in pts if p.norm_x > 0.65]

    top_err = float(np.mean([p.physical_error_mm for p in top_pts])) if top_pts else 0.0
    bot_err = float(np.mean([p.physical_error_mm for p in bot_pts])) if bot_pts else 0.0
    left_err = float(np.mean([p.physical_error_mm for p in left_pts])) if left_pts else 0.0
    right_err = float(np.mean([p.physical_error_mm for p in right_pts])) if right_pts else 0.0

    tb_grad_mm = bot_err - top_err
    lr_grad_mm = right_err - left_err

    # Decompose homography projective perspective parameters if available
    h20 = 0.0
    h21 = 0.0
    if homography_matrix and len(homography_matrix) == 9:
        h22 = homography_matrix[8]
        if abs(h22) > 1e-6:
            h20 = homography_matrix[6] / h22
            h21 = homography_matrix[7] / h22

    # Estimated angular tilt:
    # Scale based on projective gradient across display dimensions
    h_m = max(0.1, display_height_mm * 0.001)
    w_m = max(0.1, display_width_mm * 0.001)
    pitch_deg = round(math.degrees(math.atan2(h21 * h_m + (tb_grad_mm * 0.001), h_m)), 2)
    roll_deg = round(math.degrees(math.atan2(h20 * w_m + (lr_grad_mm * 0.001), w_m)), 2)

    # Parallelism status
    max_grad = max(abs(tb_grad_mm), abs(lr_grad_mm))
    if max_grad <= 12.0 and abs(pitch_deg) <= 1.0 and abs(roll_deg) <= 1.0:
        status = "OPTIMAL"
        rec = "Parallelism is optimal (within +/-1.0 deg tolerance)."
    elif max_grad <= 25.0 and abs(pitch_deg) <= 2.5 and abs(roll_deg) <= 2.5:
        status = "SLIGHT_TILT"
        direction = "forward (closer at bottom)" if tb_grad_mm > 0 else "backward (farther at bottom)"
        rec = f"Slight pitch tilt detected ({pitch_deg:+.1f} deg, {direction}). Local grid warp successfully compensates in software."
    else:
        status = "CHECK_ALIGNMENT"
        direction = "forward" if tb_grad_mm > 0 else "backward"
        rec = f"Noticeable tilt detected ({pitch_deg:+.1f} deg pitch, {roll_deg:+.1f} deg roll). Recommend fine-tuning top mount bracket."

    return {
        "estimated_pitch_deg": pitch_deg,
        "estimated_roll_deg": roll_deg,
        "parallelism_status": status,
        "top_bottom_gradient_mm": round(tb_grad_mm, 2),
        "left_right_gradient_mm": round(lr_grad_mm, 2),
        "recommendation": rec
    }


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

        # Validate that H is well-conditioned and non-singular
        det = np.linalg.det(H)
        if abs(det) < 1e-12:
            logger.warning("[Calibration] Singular homography matrix detected (det=%.2e)", det)
            return None
        cond = np.linalg.cond(H)
        if cond > 1e8:
            logger.warning("[Calibration] Ill-conditioned homography matrix detected (cond=%.2e)", cond)
            return None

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
        if H is None:
            return None, np.zeros(n, dtype=bool)
        # Note: With N=4 points, 8-DOF homography is minimally determined (residuals are identically 0).
        # Projective RANSAC cannot statistically isolate outliers without N >= 5 points.
        # We perform an Affine Leave-One-Out Cross-Validation (LOOCV) check across 3-point triplets:
        cv_errors = []
        for i in range(4):
            src_3 = np.delete(src_pts, i, axis=0)
            dst_3 = np.delete(dst_pts, i, axis=0)
            A = compute_affine(src_3, dst_3)
            if A is not None:
                pred = apply_transform(A, src_pts[i:i+1])[0]
                err = float(np.linalg.norm(pred - dst_pts[i]))
                cv_errors.append(err)
            else:
                cv_errors.append(0.0)

        cv_arr = np.array(cv_errors)
        max_err = float(np.max(cv_arr))
        med_err = float(np.median(cv_arr))
        if max_err > 0.05 and med_err > 0.025:
            logger.warning(
                "[Calibration] 4-point LOOCV: high affine discrepancy (max=%.3f, median=%.3f). "
                "One or more corners may be outliers. Consider 5+ point calibration for robust outlier rejection.",
                max_err, med_err
            )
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
    Pure-NumPy Levenberg-Marquardt refinement of a planar homography matrix.
    Minimizes sum of squared geometric reprojection errors with analytic 2x8 Jacobian
    for 8-DOF homography (h33 = 1 fixed), requiring zero external SciPy dependencies.
    """
    try:
        src = np.asarray(src_pts, dtype=np.float64)
        dst = np.asarray(dst_pts, dtype=np.float64)
        n_pts = len(src)
        if n_pts < 4:
            return None

        H0 = np.asarray(H_init, dtype=np.float64).copy()
        if abs(H0[2, 2]) > 1e-9:
            H0 = H0 / H0[2, 2]
        p = H0.ravel()[:8].copy()

        u = src[:, 0]
        v = src[:, 1]
        dx_tgt = dst[:, 0]
        dy_tgt = dst[:, 1]

        def eval_res_and_cost(params: np.ndarray):
            X = params[0] * u + params[1] * v + params[2]
            Y = params[3] * u + params[4] * v + params[5]
            W = params[6] * u + params[7] * v + 1.0
            if np.any(np.abs(W) < 1e-9):
                return None, None, None, None, 1e18
            px = X / W
            py = Y / W
            rx = px - dx_tgt
            ry = py - dy_tgt
            r = np.empty(2 * n_pts, dtype=np.float64)
            r[0::2] = rx
            r[1::2] = ry
            return r, px, py, W, float(np.dot(r, r))

        r, px, py, W, cost = eval_res_and_cost(p)
        if r is None:
            return None

        lam = 1e-3
        for _ in range(60):
            inv_W = 1.0 / W
            J = np.zeros((2 * n_pts, 8), dtype=np.float64)
            # d(rx)/dp
            J[0::2, 0] = u * inv_W
            J[0::2, 1] = v * inv_W
            J[0::2, 2] = inv_W
            J[0::2, 6] = -u * px * inv_W
            J[0::2, 7] = -v * px * inv_W
            # d(ry)/dp
            J[1::2, 3] = u * inv_W
            J[1::2, 4] = v * inv_W
            J[1::2, 5] = inv_W
            J[1::2, 6] = -u * py * inv_W
            J[1::2, 7] = -v * py * inv_W

            JtJ = J.T @ J
            g = J.T @ r
            diag_scale = np.maximum(np.diag(JtJ), 1e-6)
            A = JtJ + lam * np.diag(diag_scale)
            try:
                delta = -np.linalg.solve(A, g)
            except np.linalg.LinAlgError:
                break

            if float(np.linalg.norm(delta)) < 1e-10:
                break

            p_new = p + delta
            r_new, px_new, py_new, W_new, cost_new = eval_res_and_cost(p_new)
            if r_new is not None and cost_new < cost:
                rel_imp = (cost - cost_new) / max(1e-12, cost)
                p, r, px, py, W, cost = p_new, r_new, px_new, py_new, W_new, cost_new
                lam = max(1e-9, lam * 0.3)
                if rel_imp < 1e-11:
                    break
            else:
                lam = min(1e6, lam * 5.0)

        H_opt = np.append(p, 1.0).reshape(3, 3)
        if abs(H_opt[2, 2]) > 1e-9:
            H_opt = H_opt / H_opt[2, 2]
        return H_opt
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


def evaluate_loocv(
    src_pts: np.ndarray,
    dst_pts: np.ndarray,
    display_width_mm: float,
    display_height_mm: float
) -> Tuple[float, float, float]:
    """
    Evaluates Leave-One-Out Cross-Validation (LOOCV) on fitting points.
    For each point i (when N >= 6):
      - Fits homography H^{(-i)} on remaining N-1 points using normalized DLT.
      - Projects left-out point src_pts[i] using H^{(-i)}.
      - Measures reprojection error against dst_pts[i] in physical millimeters.
    Returns (loocv_mean_mm, loocv_p95_mm, loocv_max_mm).
    For N < 6 (where N-1 would be <= 4 points, insufficiently overdetermined for 8-DOF projective mapping), returns (0.0, 0.0, 0.0).
    """
    n = len(src_pts)
    if n < 6:
        return 0.0, 0.0, 0.0

    loocv_errors_mm = []
    for i in range(n):
        src_sub = np.delete(src_pts, i, axis=0)
        dst_sub = np.delete(dst_pts, i, axis=0)

        H_sub = compute_homography_dlt(src_sub, dst_sub)
        if H_sub is None or np.isnan(H_sub).any():
            continue

        proj = apply_transform(H_sub, src_pts[i:i+1])[0]
        dx_mm = (proj[0] - dst_pts[i, 0]) * display_width_mm
        dy_mm = (proj[1] - dst_pts[i, 1]) * display_height_mm
        err_mm = math.hypot(dx_mm, dy_mm)
        loocv_errors_mm.append(err_mm)

    if not loocv_errors_mm:
        return 0.0, 0.0, 0.0

    mean_err = float(np.mean(loocv_errors_mm))
    p95_err = float(np.percentile(loocv_errors_mm, 95))
    max_err = float(np.max(loocv_errors_mm))
    return round(mean_err, 2), round(p95_err, 2), round(max_err, 2)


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
    - Collects samples across a rapid 400-600ms stabilization window (default 500ms).
    - Trims extreme 15% farthest Euclidean distance outliers from candidate centroid.
    - Computes robust central estimate using component-wise Median.
    - Enforces hand dispersion (standard deviation sigma_disp <= 20mm, MAD <= 16mm).
    - Enforces physical hand velocity (velocity <= 0.05 m/s or 50 mm/s) using real sample timestamps.
    - Exposes live quality indicator ('EXCELLENT' < 8mm, 'GOOD' < 15mm, 'UNSTABLE' >= 15mm).
    """
    def __init__(
        self,
        required_duration_sec: float = 0.5,
        max_movement_m: float = 0.04,
        min_samples: int = 6,
        target_samples: int = 12,
        max_dispersion_m: float = 0.020,
        max_velocity_mps: float = 0.05,
        outlier_trim_ratio: float = 0.15,
        outlier_rejection: bool = True
    ):
        self.required_duration_sec = required_duration_sec
        self.max_movement_m = max_movement_m
        self.min_samples = min_samples
        self.target_samples = target_samples
        self.max_dispersion_m = max_dispersion_m
        self.max_velocity_mps = max_velocity_mps
        self.outlier_trim_ratio = outlier_trim_ratio
        self.outlier_rejection = outlier_rejection

        self.samples: List[Tuple[float, float, float]] = []  # (x, y, timestamp)
        self.start_stable_time: Optional[float] = None
        self.is_stable: bool = False
        self.progress: float = 0.0  # 0.0 to 1.0
        self.sample_count: int = 0
        self.dispersion_mm: float = 0.0
        self.mad_dispersion_mm: float = 0.0
        self.dispersion_quality: str = "UNSTABLE"
        self.velocity_mps: float = 0.0
        self.is_velocity_stable: bool = True
        self.phase: str = "WAITING_FOR_HAND"
        self._filtered_coord: Optional[Tuple[float, float]] = None

    def reset(self):
        self.samples.clear()
        self.start_stable_time = None
        self.is_stable = False
        self.progress = 0.0
        self.sample_count = 0
        self.dispersion_mm = 0.0
        self.mad_dispersion_mm = 0.0
        self.dispersion_quality = "UNSTABLE"
        self.velocity_mps = 0.0
        self.is_velocity_stable = True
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
            self.velocity_mps = 0.0
            self.is_velocity_stable = True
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

        # 3. Hand Velocity Control: Smoothed inlier drift speed over chronological window
        drift_vel_mps = 0.0
        if len(inliers) >= 4 and len(self.samples) >= 4:
            inlier_tuples = {(round(p[0], 4), round(p[1], 4)) for p in inliers}
            chrono_inliers = [s for s in self.samples if (round(s[0], 4), round(s[1], 4)) in inlier_tuples]
            if len(chrono_inliers) >= 4:
                win_len = max(2, len(chrono_inliers) // 3)
                start_pts = chrono_inliers[:win_len]
                end_pts = chrono_inliers[-win_len:]

                t_start = float(np.mean([s[2] for s in start_pts]))
                t_end = float(np.mean([s[2] for s in end_pts]))
                dt_win = t_end - t_start

                if dt_win >= 0.04:  # At least 40ms span between window centroids
                    c_start_x = float(np.mean([s[0] for s in start_pts]))
                    c_start_y = float(np.mean([s[1] for s in start_pts]))
                    c_end_x = float(np.mean([s[0] for s in end_pts]))
                    c_end_y = float(np.mean([s[1] for s in end_pts]))

                    drift_dist = math.hypot(c_end_x - c_start_x, c_end_y - c_start_y)
                    drift_vel_mps = float(drift_dist / dt_win)

        self.velocity_mps = round(drift_vel_mps, 3)
        self.is_velocity_stable = (drift_vel_mps <= self.max_velocity_mps) if n >= 3 else True

        # 4. Hand Dispersion Control: Standard deviation and Median Absolute Deviation (MAD)
        std_x = float(np.std(inliers[:, 0])) if len(inliers) > 1 else 0.0
        std_y = float(np.std(inliers[:, 1])) if len(inliers) > 1 else 0.0
        sigma_disp = float(math.hypot(std_x, std_y))
        self.dispersion_mm = round(sigma_disp * 1000.0, 1)

        # Median Absolute Deviation (MAD): robust against transient outliers
        mad_x = float(np.median(np.abs(inliers[:, 0] - x_med))) if len(inliers) > 1 else 0.0
        mad_y = float(np.median(np.abs(inliers[:, 1] - y_med))) if len(inliers) > 1 else 0.0
        mad_disp = float(math.hypot(mad_x, mad_y))
        self.mad_dispersion_mm = round(mad_disp * 1000.0, 1)

        # 5. Dispersion Quality Grade (Strict threshold: std <= 8mm and MAD <= 6mm)
        if sigma_disp <= 0.008 and mad_disp <= 0.006:
            self.dispersion_quality = "EXCELLENT"
        elif sigma_disp <= self.max_dispersion_m:
            self.dispersion_quality = "GOOD"
        else:
            self.dispersion_quality = "UNSTABLE"

        # 6. Stability & Progress Evaluation
        progress_count = min(1.0, n / float(self.min_samples))
        progress_disp = 1.0 if (sigma_disp <= self.max_dispersion_m and mad_disp <= self.max_dispersion_m * 0.8) else max(0.0, 1.0 - (sigma_disp - self.max_dispersion_m) / 0.03)
        progress_vel = 1.0 if self.is_velocity_stable else max(0.0, 1.0 - (self.velocity_mps - self.max_velocity_mps) / 0.05)
        self.progress = round(min(1.0, progress_count * 0.5 + progress_disp * 0.3 + progress_vel * 0.2), 2)

        # Strict stability condition: Dispersion, MAD, AND Velocity must all be below thresholds
        is_stable_disp = (sigma_disp <= self.max_dispersion_m) and (mad_disp <= self.max_dispersion_m * 0.8)
        is_stable_vel = self.is_velocity_stable

        if n >= self.min_samples and is_stable_disp and is_stable_vel:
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
            if not is_stable_vel and n >= 3:
                self.phase = "MOVING_TOO_FAST"
            elif not is_stable_disp and n >= 3:
                self.phase = "SPREAD_TOO_LARGE"
            else:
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
        "9_POINT_VAL": (3, 3), # 9 grid points + 4 quadrant validation points
        "9_POINT_WITH_VALIDATION": (3, 3),
        "12_POINT": (4, 3),
        "16_POINT": (4, 4),
        "25_POINT": (5, 5),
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
        elif mode in ("9_POINT", "9_POINT_VAL", "9_POINT_WITH_VALIDATION"):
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
            if mode in ("9_POINT_VAL", "9_POINT_WITH_VALIDATION"):
                # 4 independent quadrant holdout validation targets midway between perimeter and center
                val_x1 = (xs[0] + xs[1]) / 2.0
                val_x2 = (xs[1] + xs[2]) / 2.0
                val_y1 = (ys[0] + ys[1]) / 2.0
                val_y2 = (ys[1] + ys[2]) / 2.0
                specs.extend([
                    ("Validation Top-Left Quadrant", round(val_x1, 4), round(val_y1, 4), True),
                    ("Validation Top-Right Quadrant", round(val_x2, 4), round(val_y1, 4), True),
                    ("Validation Bottom-Right Quadrant", round(val_x2, 4), round(val_y2, 4), True),
                    ("Validation Bottom-Left Quadrant", round(val_x1, 4), round(val_y2, 4), True),
                ])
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

        # Primary default: feed unsmoothed candidate (raw_position_m) so CalibrationStabilityDetector
        # can perform clean multi-frame outlier rejection and median filtering.
        if hasattr(hand_obs, "raw_position_m") and hand_obs.raw_position_m is not None and (hand_obs.raw_position_m[0] != 0.0 or hand_obs.raw_position_m[1] != 0.0):
            x = float(hand_obs.raw_position_m[0])
            y = float(hand_obs.raw_position_m[1])
        elif hasattr(hand_obs, "touch_point") and hand_obs.touch_point is not None and len(hand_obs.touch_point) >= 2 and (hand_obs.touch_point[0] != 0.0 or hand_obs.touch_point[1] != 0.0):
            x = float(hand_obs.touch_point[0])
            y = float(hand_obs.touch_point[1])
        elif hasattr(hand_obs, "position_m") and hand_obs.position_m is not None and (hand_obs.position_m[0] != 0.0 or hand_obs.position_m[1] != 0.0):
            x = float(hand_obs.position_m[0])
            y = float(hand_obs.position_m[1])
        elif hasattr(hand_obs, "centroid") and hand_obs.centroid is not None:
            x = float(hand_obs.centroid[0])
            y = float(hand_obs.centroid[1])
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
        pt.captured_stage_x = pt.captured_sensor_x
        pt.captured_stage_y = pt.captured_sensor_y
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
        elif len(fit_pts) > 4:
            # General row-major grid corner mapping: TL=0, TR=cols-1, BR=total-1, BL=total-cols
            cols = len(set(round(p.norm_x, 4) for p in fit_pts))
            if cols >= 2 and len(fit_pts) >= cols * 2:
                corner_indices = [0, cols - 1, len(fit_pts) - 1, len(fit_pts) - cols]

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

        # 1. Primary: Direct Linear Transformation (DLT) across all captured fitting points
        H = compute_homography_dlt(src_arr, dst_arr)
        inlier_mask = np.ones(len(fit_pts), dtype=bool)
        use_ransac = False

        if H is None or np.isnan(H).any():
            use_ransac = True
        elif len(fit_pts) >= 5:
            # Check reprojection residuals of the global DLT fit
            proj_all = apply_transform(H, src_arr)
            dx_mm = (proj_all[:, 0] - dst_arr[:, 0]) * self.display_width_mm
            dy_mm = (proj_all[:, 1] - dst_arr[:, 1]) * self.display_height_mm
            dlt_residuals_mm = np.hypot(dx_mm, dy_mm)
            # If any residual exceeds outlier threshold (~30mm) or mean exceeds ~15mm, trigger RANSAC
            if np.mean(dlt_residuals_mm) > 15.0 or np.max(dlt_residuals_mm) > 30.0:
                use_ransac = True

        # 2. Robust fitting: RANSAC outlier rejection if residuals exceed threshold or DLT degenerate
        if use_ransac and len(fit_pts) >= 5:
            thresh_norm = 25.0 / max(self.display_width_mm, self.display_height_mm)
            H_ransac, mask = compute_homography_ransac(
                src_arr, dst_arr,
                inlier_threshold_norm=max(0.015, thresh_norm),
                use_lm_refinement=True
            )
            if H_ransac is not None and not np.isnan(H_ransac).any() and np.sum(mask) >= 4:
                H = H_ransac
                inlier_mask = mask
                logger.info(
                    "[Calibration] RANSAC invoked: selected %d/%d inliers (rejected %d outliers)",
                    int(np.sum(mask)), len(fit_pts), len(fit_pts) - int(np.sum(mask))
                )

        if H is not None and not np.isnan(H).any():
            # Non-linear LM refinement on inliers for sub-pixel accuracy
            src_inliers = src_arr[inlier_mask]
            dst_inliers = dst_arr[inlier_mask]
            if len(src_inliers) >= 4:
                H_lm = _refine_homography_lm(H, src_inliers, dst_inliers)
                if H_lm is not None and not np.isnan(H_lm).any():
                    H = H_lm
        else:
            # Fallback to Affine if Homography completely failed
            H_cand, mask = compute_homography_ransac(src_arr, dst_arr)
            if H_cand is not None and not np.isnan(H_cand).any():
                H = H_cand
                inlier_mask = mask
            else:
                H = compute_affine(src_arr, dst_arr)

        if H is None or np.isnan(H).any():
            self.metrics = CalibrationMetrics(
                quality="FAILED",
                passed=False,
                failure_reason="Failed to compute stable transformation matrix (singular geometry)."
            )
            return self.metrics

        self.homography_matrix = [float(v) for v in H.flatten()]

        # Precompute target residuals for Local Grid Warp (IDW interpolation) on INLIERS only
        warp_pts: List[Dict[str, Any]] = []
        max_warp_residual_mm = 0.0
        for i, pt in enumerate(fit_pts):
            if not inlier_mask[i]:
                continue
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

        # Scale alignment: display_width_mm / max(1, res_width - 1) matches screen pixel coordinates
        mm_per_px_x = self.display_width_mm / max(1, self.res_width - 1)
        mm_per_px_y = self.display_height_mm / max(1, self.res_height - 1)

        # Evaluate pixel and physical millimeter errors for all captured points (post-warp true residuals)
        pixel_errors = []
        mm_errors = []
        val_pixel_errors = []
        val_mm_errors = []
        raw_dlt_fit_mm_errors = []
        error_map: List[Dict[str, Any]] = []

        fit_idx = 0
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

            is_inlier = True
            if not pt.is_validation:
                is_inlier = bool(inlier_mask[fit_idx]) if fit_idx < len(inlier_mask) else True
                fit_idx += 1

            error_map.append({
                "id": pt.id,
                "name": pt.name,
                "is_validation": pt.is_validation,
                "is_inlier": is_inlier,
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

        # 4-point Affine LOOCV geometry check
        affine_cv_warning = ""
        if len(fit_pts) == 4:
            cv_errors_mm = []
            for i in range(4):
                src_3 = np.delete(src_arr, i, axis=0)
                dst_3 = np.delete(dst_arr, i, axis=0)
                A = compute_affine(src_3, dst_3)
                if A is not None:
                    pred = apply_transform(A, src_arr[i:i+1])[0]
                    dx = (pred[0] - dst_arr[i, 0]) * self.display_width_mm
                    dy = (pred[1] - dst_arr[i, 1]) * self.display_height_mm
                    cv_errors_mm.append(math.hypot(dx, dy))
                else:
                    cv_errors_mm.append(0.0)
            if cv_errors_mm:
                max_cv = max(cv_errors_mm)
                med_cv = float(np.median(cv_errors_mm))
                if max_cv > 80.0 and med_cv > 40.0:
                    affine_cv_warning = f"4-point setup: possible corner outlier detected (affine CV deviation {max_cv:.1f}mm). Recommend 5+ points or recalibrating."

        # Determine honest evaluation error:
        # If independent validation targets exist (e.g., 9_POINT_VAL or 5_POINT), use holdout error.
        # Otherwise, use raw DLT reprojection error (since post-warp fitting residuals are optimistic).
        if val_mm_errors:
            eval_rms_mm = val_rms_mm
            eval_max_mm = val_max_mm
        else:
            eval_rms_mm = raw_dlt_rms_mm
            eval_max_mm = raw_dlt_max_mm

        # Operator warning threshold for RMS reprojection error and warp residual
        warning = affine_cv_warning
        if not warning:
            if val_mm_errors and val_rms_mm > 15.0:
                warning = f"Validation RMS error is {val_rms_mm:.1f}mm (> 15.0mm target)."
            elif raw_dlt_rms_mm > 15.0:
                warning = f"Raw DLT RMS error is {raw_dlt_rms_mm:.1f}mm (> 15.0mm target). Check sensor mounting pitch/roll parallelism."
            elif max_warp_residual_mm > 20.0:
                warning = f"Local warp correction is {max_warp_residual_mm:.1f}mm (> 20.0mm limit). High fitting distortion detected."
            elif rms_mm > 15.0:
                warning = f"RMS physical error is {rms_mm:.1f}mm (> 15.0mm target)."

        # Grade quality (using physical millimeters with validation / raw DLT as ground truth)
        if eval_rms_mm <= 15.0 and eval_max_mm <= 35.0 and max_warp_residual_mm <= 20.0:
            quality = "EXCELLENT"
            passed = True
            reason = ""
        elif eval_rms_mm <= 30.0 and eval_max_mm <= 60.0:
            quality = "GOOD"
            passed = True
            reason = ""
        elif eval_rms_mm <= 50.0 and eval_max_mm <= 90.0:
            quality = "NEEDS_REVIEW"
            passed = True
            reason = warning or f"Residual physical error ({eval_rms_mm:.1f}mm RMS) is acceptable but high. Check sensor stability."
        else:
            quality = "FAILED"
            passed = False
            reason = f"Residual physical error exceeds tolerance limit ({eval_rms_mm:.1f}mm RMS > 50.0mm)."

        # Evaluate Leave-One-Out Cross-Validation (LOOCV) for holdout error verification
        loocv_mean_mm, loocv_p95_mm, loocv_max_mm = evaluate_loocv(
            src_arr, dst_arr, self.display_width_mm, self.display_height_mm
        )

        tilt_diag = estimate_mounting_pitch_roll(
            captured_pts, self.display_width_mm, self.display_height_mm, self.homography_matrix
        )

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
            loocv_mean_mm=loocv_mean_mm,
            loocv_p95_mm=loocv_p95_mm,
            loocv_max_mm=loocv_max_mm,
            estimated_pitch_deg=tilt_diag.get("estimated_pitch_deg", 0.0),
            estimated_roll_deg=tilt_diag.get("estimated_roll_deg", 0.0),
            parallelism_status=tilt_diag.get("parallelism_status", "OPTIMAL"),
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
            "velocity_mps": getattr(self.stability, "velocity_mps", 0.0),
            "max_velocity_mps": getattr(self.stability, "max_velocity_mps", 0.05),
            "is_velocity_stable": getattr(self.stability, "is_velocity_stable", True),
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
# Named Profile Storage & Audit Persistence (delegated to backend.profile)
# ============================================================================
from backend.profile import (
    PROFILES_DIR,
    compute_setup_fingerprint,
    ProfileManager,
)

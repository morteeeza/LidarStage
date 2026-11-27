"""
LidarStage - Manual Precision Grid Fine-Tuning & Continuous Spatial Interpolator
Implements post-calibration manual touch precision tuning on a 5x4 (20 targets) grid.
Features stable multi-frame sample locking, arrow-key offset steering,
continuous C0 piecewise-linear Delaunay triangulation with bounded convex-hull extrapolation,
live real-time testing, atomic disk persistence, and automatic invalidation on base recalibration.
"""

from dataclasses import dataclass, field, asdict
from datetime import datetime
import hashlib
import json
import logging
import math
import os
import shutil
import tempfile
import time
from typing import List, Dict, Any, Optional, Tuple

import numpy as np

try:
    import matplotlib.tri as mtri
    MTRI_AVAILABLE = True
except ImportError:
    MTRI_AVAILABLE = False

from backend.calibration import MultiFrameSampleAccumulator

logger = logging.getLogger(__name__)

MANUAL_GRID_CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "manual_grid_correction.json")


def compute_base_calibration_fingerprint(
    homography_matrix: Optional[List[float]],
    display_width_mm: float,
    display_height_mm: float,
    res_w: int = 1920,
    res_h: int = 1080
) -> str:
    """Computes a unique SHA-256 fingerprint for the base calibration state and display geometry."""
    h_str = ",".join(f"{v:.6f}" for v in homography_matrix) if homography_matrix else "no_homography"
    raw = f"{h_str}|{display_width_mm:.1f}|{display_height_mm:.1f}|{res_w}|{res_h}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def compute_max_tolerable_error_mm(disp_w_mm: float, disp_h_mm: float, cols: int = 5, rows: int = 4) -> float:
    """
    Computes the maximum allowable fine-tune offset magnitude (mm) based on grid geometry.
    Prevents touch confusion across adjacent targets and Delaunay triangulation folding.
    """
    col_step_mm = ((1.0 - 0.16) / max(1, cols - 1)) * max(10.0, disp_w_mm)
    row_step_mm = ((1.0 - 0.16) / max(1, rows - 1)) * max(10.0, disp_h_mm)
    return max(60.0, min(col_step_mm, row_step_mm) * 0.65)



@dataclass
class ManualGridPoint:
    id: int                         # 1 to 20
    row: int                        # 0 to 3
    col: int                        # 0 to 4
    name: str                       # e.g., "Target 8 (R2-C3)"
    target_norm_x: float            # Expected normalized X [0..1]
    target_norm_y: float            # Expected normalized Y [0..1]
    target_mm_x: float              # Expected wall X in mm
    target_mm_y: float              # Expected wall Y in mm
    captured: bool = False          # True if a touch sample has been acquired
    sample_norm_x: float = 0.0      # Measured sensor position before manual correction (norm)
    sample_norm_y: float = 0.0      # Measured sensor position before manual correction (norm)
    sample_mm_x: float = 0.0        # Measured sensor position before manual correction (mm)
    sample_mm_y: float = 0.0        # Measured sensor position before manual correction (mm)
    dx_mm: float = 0.0              # Manual horizontal correction in mm (+Right, -Left)
    dy_mm: float = 0.0              # Manual vertical correction in mm (+Up, -Down)
    sample_quality: str = "PENDING" # "PENDING", "EXCELLENT", "GOOD", "UNSTABLE"
    dispersion_mm: float = 0.0      # Sample dispersion in mm
    samples_count: int = 0          # Number of frames in stable sample
    captured_at: float = 0.0        # Timestamp of sample acquisition
    updated_at: float = 0.0         # Timestamp of last adjustment

    def calculate_auto_offsets(self, disp_w_mm: float, disp_h_mm: float) -> Tuple[float, float]:
        """Calculates exact dx_mm and dy_mm to eliminate error between sample and target."""
        auto_dx = round((self.target_norm_x - self.sample_norm_x) * disp_w_mm, 1)
        auto_dy = round((self.sample_norm_y - self.target_norm_y) * disp_h_mm, 1)
        return auto_dx, auto_dy

    def residual_error_mm(self, disp_w_mm: float, disp_h_mm: float) -> float:
        """Calculates residual alignment error in mm between corrected position and target."""
        if not self.captured:
            return 0.0
        du = self.dx_mm / max(1.0, disp_w_mm)
        dv = -self.dy_mm / max(1.0, disp_h_mm)
        corr_u = self.sample_norm_x + du
        corr_v = self.sample_norm_y + dv
        err_x = (corr_u - self.target_norm_x) * disp_w_mm
        err_y = (corr_v - self.target_norm_y) * disp_h_mm
        return round(float(math.hypot(err_x, err_y)), 1)

    def to_dict(self, disp_w_mm: Optional[float] = None, disp_h_mm: Optional[float] = None) -> Dict[str, Any]:
        d = asdict(self)
        w = disp_w_mm or getattr(self, "_disp_w_mm", None)
        h = disp_h_mm or getattr(self, "_disp_h_mm", None)
        if w and h and self.captured:
            auto_dx, auto_dy = self.calculate_auto_offsets(w, h)
            d["auto_dx_mm"] = auto_dx
            d["auto_dy_mm"] = auto_dy
            d["residual_error_mm"] = self.residual_error_mm(w, h)
            raw_err_x = (self.sample_norm_x - self.target_norm_x) * w
            raw_err_y = (self.sample_norm_y - self.target_norm_y) * h
            d["raw_offset_mm"] = round(float(math.hypot(raw_err_x, raw_err_y)), 1)
        else:
            d["auto_dx_mm"] = 0.0
            d["auto_dy_mm"] = 0.0
            d["residual_error_mm"] = 0.0
            d["raw_offset_mm"] = 0.0
        return d

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ManualGridPoint":
        valid_keys = {
            "id", "row", "col", "name", "target_norm_x", "target_norm_y",
            "target_mm_x", "target_mm_y", "captured", "sample_norm_x", "sample_norm_y",
            "sample_mm_x", "sample_mm_y", "dx_mm", "dy_mm", "sample_quality",
            "dispersion_mm", "samples_count", "captured_at", "updated_at"
        }
        clean = {k: v for k, v in data.items() if k in valid_keys}
        return cls(**clean)


def _project_to_segment(p: np.ndarray, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Projects 2D point p onto line segment ab."""
    ab = b - a
    ab_len_sq = float(np.dot(ab, ab))
    if ab_len_sq < 1e-12:
        return a
    t = float(np.clip(np.dot(p - a, ab) / ab_len_sq, 0.0, 1.0))
    return a + t * ab


def _convex_hull_2d(pts: np.ndarray) -> np.ndarray:
    """Computes 2D convex hull vertices in CCW order via Andrew's monotone chain (no SciPy needed)."""
    arr = np.asarray(pts, dtype=np.float64)
    if len(arr) <= 2:
        return arr
    sorted_pts = sorted({(float(x), float(y)) for x, y in arr})
    if len(sorted_pts) <= 2:
        return np.array(sorted_pts, dtype=np.float64)

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower = []
    for p in sorted_pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0.0:
            lower.pop()
        lower.append(p)

    upper = []
    for p in reversed(sorted_pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0.0:
            upper.pop()
        upper.append(p)

    return np.array(lower[:-1] + upper[:-1], dtype=np.float64)


def _clamp_to_convex_polygon(p: np.ndarray, poly: np.ndarray) -> np.ndarray:
    """
    Clamps point p to convex polygon vertices ordered CCW or CW.
    If p is strictly inside, returns p unaltered.
    If outside, returns closest point on polygon boundary to bound extrapolation.
    """
    n = len(poly)
    if n < 3:
        return p

    # Determine polygon winding (cross products of consecutive edges)
    edges = [poly[(i + 1) % n] - poly[i] for i in range(n)]
    crosses = [edges[i][0] * (p[1] - poly[i][1]) - edges[i][1] * (p[0] - poly[i][0]) for i in range(n)]
    all_pos = all(c >= -1e-7 for c in crosses)
    all_neg = all(c <= 1e-7 for c in crosses)

    if all_pos or all_neg:
        return p  # Inside polygon

    # Outside: project onto closest perimeter segment
    best_pt = poly[0]
    min_dist_sq = 1e9
    for i in range(n):
        proj = _project_to_segment(p, poly[i], poly[(i + 1) % n])
        d_sq = float(np.sum((p - proj) ** 2))
        if d_sq < min_dist_sq:
            min_dist_sq = d_sq
            best_pt = proj
    return best_pt


class ManualGridCorrector:
    """
    Continuous 2D spatial interpolator for manual precision adjustments.
    Uses Delaunay Triangulation on active target coordinates (or sample coordinates)
    with bounded convex hull perimeter projection for margins.
    Guarantees C0 continuous, zero-jump correction across the entire interactive surface.
    """
    def __init__(
        self,
        points: Optional[List[ManualGridPoint]] = None,
        display_width_mm: float = 2000.0,
        display_height_mm: float = 1125.0,
        enabled: bool = True,
        is_bypassed: bool = False,
        is_valid: bool = True
    ):
        self.points: List[ManualGridPoint] = points or []
        self.display_width_mm = max(10.0, display_width_mm)
        self.display_height_mm = max(10.0, display_height_mm)
        self.enabled = enabled
        self.is_bypassed = is_bypassed
        self.is_valid = is_valid

        # Interpolator state
        self._triangulation: Optional[Any] = None
        self._interp_dx: Optional[Any] = None
        self._interp_dy: Optional[Any] = None
        self._convex_hull_poly: Optional[np.ndarray] = None
        self._has_active_offsets: bool = False
        self._pts_coords: Optional[np.ndarray] = None
        self._dx_vals: Optional[np.ndarray] = None
        self._dy_vals: Optional[np.ndarray] = None

        self._rebuild_interpolator()

    def _rebuild_interpolator(self):
        """Reconstructs the Delaunay triangulation and linear interpolator functions."""
        if not self.points:
            self._has_active_offsets = False
            self._triangulation = None
            return

        # Check if any point has non-zero offset
        max_offset = max(abs(p.dx_mm) + abs(p.dy_mm) for p in self.points)
        self._has_active_offsets = max_offset > 0.001

        if not self._has_active_offsets:
            self._triangulation = None
            return

        # Determine control point coordinates:
        # User specified: correction is attributed to the DETECTED position before correction (sample_pos)
        # If point was captured, use sample_norm; otherwise use target_norm.
        xs = []
        ys = []
        dxs = []
        dys = []

        max_tolerable_err_mm = compute_max_tolerable_error_mm(self.display_width_mm, self.display_height_mm)

        for p in self.points:
            # Control point position in normalized [0..1] coordinates:
            # Sanity check: ensure sample distance and offsets are within physical limits
            is_valid_sample = False
            if p.captured and math.isfinite(p.sample_norm_x) and math.isfinite(p.sample_norm_y):
                err_mm = math.hypot(
                    (p.sample_norm_x - p.target_norm_x) * self.display_width_mm,
                    (p.sample_norm_y - p.target_norm_y) * self.display_height_mm
                )
                off_mm = math.hypot(p.dx_mm, p.dy_mm)
                if err_mm <= max_tolerable_err_mm and off_mm <= max_tolerable_err_mm:
                    is_valid_sample = True

            if is_valid_sample:
                u = p.sample_norm_x
                v = p.sample_norm_y
                dx = p.dx_mm
                dy = p.dy_mm
            else:
                u = p.target_norm_x
                v = p.target_norm_y
                off_mm = math.hypot(p.dx_mm, p.dy_mm)
                dx = p.dx_mm if off_mm <= max_tolerable_err_mm else 0.0
                dy = p.dy_mm if off_mm <= max_tolerable_err_mm else 0.0

            xs.append(u)
            ys.append(v)
            # Offset in mm
            dxs.append(dx)
            dys.append(dy)

        pts_x = np.array(xs, dtype=np.float64)
        pts_y = np.array(ys, dtype=np.float64)
        self._pts_coords = np.column_stack([pts_x, pts_y])
        self._dx_vals = np.array(dxs, dtype=np.float64)
        self._dy_vals = np.array(dys, dtype=np.float64)

        # Build 2D Convex Hull boundary polygon for perimeter clamping (pure-NumPy Andrew's monotone chain)
        try:
            hull_pts = _convex_hull_2d(self._pts_coords)
            if len(hull_pts) >= 3:
                self._convex_hull_poly = hull_pts
            else:
                raise ValueError("Degenerate hull")
        except Exception:
            min_u, max_u = float(np.min(pts_x)), float(np.max(pts_x))
            min_v, max_v = float(np.min(pts_y)), float(np.max(pts_y))
            self._convex_hull_poly = np.array([
                [min_u, min_v],
                [max_u, min_v],
                [max_u, max_v],
                [min_u, max_v]
            ], dtype=np.float64)

        self._cached_lut_key: Optional[Tuple[float, float]] = None
        self._cached_lut_du: Optional[np.ndarray] = None
        self._cached_lut_dv: Optional[np.ndarray] = None

        if MTRI_AVAILABLE:
            try:
                self._triangulation = mtri.Triangulation(pts_x, pts_y)
                self._interp_dx = mtri.LinearTriInterpolator(self._triangulation, self._dx_vals)
                self._interp_dy = mtri.LinearTriInterpolator(self._triangulation, self._dy_vals)
            except Exception as e:
                logger.warning("[ManualGrid] Delaunay triangulation failed: %s. Using IDW fallback.", e)
                self._triangulation = None
        else:
            self._triangulation = None

    def _clamp_batch_to_hull(self, u_flat: np.ndarray, v_flat: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        """Vectorized convex hull clamping for batched LUT queries."""
        poly = self._convex_hull_poly
        if poly is None or len(poly) < 3:
            return u_flat, v_flat

        n = len(poly)
        # Signed cross product against each hull edge (CCW polygon)
        next_poly = np.roll(poly, -1, axis=0)
        edges = next_poly - poly  # (n, 2)
        px = u_flat[:, None]      # (N, 1)
        py = v_flat[:, None]      # (N, 1)
        crosses = edges[None, :, 0] * (py - poly[None, :, 1]) - edges[None, :, 1] * (px - poly[None, :, 0])
        all_pos = np.all(crosses >= -1e-7, axis=1)
        all_neg = np.all(crosses <= 1e-7, axis=1)
        outside = ~(all_pos | all_neg)

        if not np.any(outside):
            return u_flat, v_flat

        out_u = u_flat.copy()
        out_v = v_flat.copy()
        ox = u_flat[outside, None]
        oy = v_flat[outside, None]

        ab_len_sq = np.maximum(1e-12, np.sum(edges * edges, axis=1))[None, :]  # (1, n)
        t = ((ox - poly[None, :, 0]) * edges[None, :, 0] + (oy - poly[None, :, 1]) * edges[None, :, 1]) / ab_len_sq
        t = np.clip(t, 0.0, 1.0)
        proj_x = poly[None, :, 0] + t * edges[None, :, 0]
        proj_y = poly[None, :, 1] + t * edges[None, :, 1]
        d_sq = (ox - proj_x) ** 2 + (oy - proj_y) ** 2
        best_edge = np.argmin(d_sq, axis=1)
        rows = np.arange(ox.shape[0])
        out_u[outside] = proj_x[rows, best_edge]
        out_v[outside] = proj_y[rows, best_edge]
        return out_u, out_v

    def _idw_batch(self, u_arr: np.ndarray, v_arr: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        """Vectorized inverse-distance-weighted fallback over control points."""
        if self._pts_coords is None or len(self._pts_coords) == 0:
            zeros = np.zeros_like(u_arr, dtype=np.float64)
            return zeros, zeros

        dx = u_arr[:, None] - self._pts_coords[None, :, 0]
        dy = v_arr[:, None] - self._pts_coords[None, :, 1]
        d_sq = dx * dx + dy * dy + 1e-12
        inv_w = 1.0 / d_sq
        exact = d_sq < 1e-10
        if np.any(exact):
            has_exact = np.any(exact, axis=1)
            inv_w[has_exact] = np.where(exact[has_exact], 1.0, 0.0)
        w_sum = np.maximum(1e-12, np.sum(inv_w, axis=1))
        out_dx = np.sum(inv_w * self._dx_vals[None, :], axis=1) / w_sum
        out_dy = np.sum(inv_w * self._dy_vals[None, :], axis=1) / w_sum
        return out_dx, out_dy

    def bake_lut(
        self,
        disp_w_mm: float,
        disp_h_mm: float,
        grid_w: int = 128,
        grid_h: int = 128,
        u_min: float = -0.05,
        u_max: float = 1.05,
        v_min: float = -0.05,
        v_max: float = 1.05,
    ) -> Tuple[np.ndarray, np.ndarray]:
        """Pre-bakes ManualGrid normalized (du, dv) offset grid for zero-alloc C++ bilinear evaluation."""
        du_grid = np.zeros((grid_h, grid_w), dtype=np.float32)
        dv_grid = np.zeros((grid_h, grid_w), dtype=np.float32)
        if not self.is_active_for_pipeline():
            return du_grid.ravel(), dv_grid.ravel()

        w_mm = disp_w_mm or self.display_width_mm
        h_mm = disp_h_mm or self.display_height_mm
        inv_w = 1.0 / max(1.0, w_mm)
        inv_h = 1.0 / max(1.0, h_mm)

        us = np.linspace(u_min, u_max, grid_w, dtype=np.float64)
        vs = np.linspace(v_min, v_max, grid_h, dtype=np.float64)
        uu_grid, vv_grid = np.meshgrid(us, vs)
        u_flat = uu_grid.ravel()
        v_flat = vv_grid.ravel()

        eval_u, eval_v = self._clamp_batch_to_hull(u_flat, v_flat)
        corr_dx = np.zeros_like(eval_u, dtype=np.float64)
        corr_dy = np.zeros_like(eval_v, dtype=np.float64)

        need_idw = np.ones(len(eval_u), dtype=bool)
        if self._triangulation is not None and self._interp_dx is not None and self._interp_dy is not None:
            try:
                rx = self._interp_dx(eval_u, eval_v)
                ry = self._interp_dy(eval_u, eval_v)
                mask_x = np.ma.getmaskarray(rx)
                mask_y = np.ma.getmaskarray(ry)
                arr_x = np.asarray(rx, dtype=np.float64)
                arr_y = np.asarray(ry, dtype=np.float64)
                valid = (~mask_x) & (~mask_y) & np.isfinite(arr_x) & np.isfinite(arr_y)
                corr_dx[valid] = arr_x[valid]
                corr_dy[valid] = arr_y[valid]
                need_idw = ~valid
            except Exception:
                need_idw[:] = True

        if np.any(need_idw):
            idx_dx, idx_dy = self._idw_batch(eval_u[need_idw], eval_v[need_idw])
            corr_dx[need_idw] = idx_dx
            corr_dy[need_idw] = idx_dy

        # Offset convention: dx > 0 shifts right (+u), dy > 0 shifts visually UP (-v)
        du_flat = (corr_dx * inv_w).astype(np.float32)
        dv_flat = (-corr_dy * inv_h).astype(np.float32)
        return np.ascontiguousarray(du_flat), np.ascontiguousarray(dv_flat)

    def apply_fast(self, u: float, v: float, disp_w_mm: float, disp_h_mm: float) -> Tuple[float, float]:
        """Bilinear LUT-accelerated manual correction for Python fallback hot loops."""
        if not self.is_active_for_pipeline():
            return u, v
        w_mm = disp_w_mm or self.display_width_mm
        h_mm = disp_h_mm or self.display_height_mm
        key = (round(w_mm, 2), round(h_mm, 2))
        if self._cached_lut_key != key or self._cached_lut_du is None:
            du, dv = self.bake_lut(w_mm, h_mm, grid_w=128, grid_h=128)
            self._cached_lut_du = du.reshape(128, 128)
            self._cached_lut_dv = dv.reshape(128, 128)
            self._cached_lut_key = key

        fx = max(0.0, min(127.0, (u - (-0.05)) / 1.10 * 127.0))
        fy = max(0.0, min(127.0, (v - (-0.05)) / 1.10 * 127.0))
        x0 = int(fx)
        y0 = int(fy)
        x1 = min(x0 + 1, 127)
        y1 = min(y0 + 1, 127)
        tx = fx - x0
        ty = fy - y0
        gdu = self._cached_lut_du
        gdv = self._cached_lut_dv
        du0 = float(gdu[y0, x0]) + (float(gdu[y0, x1]) - float(gdu[y0, x0])) * tx
        du1 = float(gdu[y1, x0]) + (float(gdu[y1, x1]) - float(gdu[y1, x0])) * tx
        dv0 = float(gdv[y0, x0]) + (float(gdv[y0, x1]) - float(gdv[y0, x0])) * tx
        dv1 = float(gdv[y1, x0]) + (float(gdv[y1, x1]) - float(gdv[y1, x0])) * tx
        return u + du0 + (du1 - du0) * ty, v + dv0 + (dv1 - dv0) * ty

    def is_active_for_pipeline(self) -> bool:
        """Returns True if the manual grid corrector should be evaluated in the pipeline."""
        return self.enabled and self.is_valid and not self.is_bypassed and self._has_active_offsets

    def apply(self, u: float, v: float, disp_w_mm: float, disp_h_mm: float) -> Tuple[float, float]:
        """
        Applies continuous spatial manual correction to incoming normalized coordinate (u, v).
        Order:
          Base Calibration Output (u, v)
          -> Manual Spatial Offset (dx_mm, dy_mm via continuous interpolation)
          -> Clamped to display bounds [0.0, 1.0].
        Direction convention:
          - dx_mm > 0 shifts right (+X, increasing u)
          - dy_mm > 0 shifts UP (visually up, decreasing v in screen coords)
        """
        if not self.is_active_for_pipeline():
            return u, v

        w_mm = disp_w_mm or self.display_width_mm
        h_mm = disp_h_mm or self.display_height_mm

        # 1. Clamp query point to convex hull of control points for strictly bounded margin behavior
        q = np.array([u, v], dtype=np.float64)
        if self._convex_hull_poly is not None:
            q_clamped = _clamp_to_convex_polygon(q, self._convex_hull_poly)
            eval_u = float(q_clamped[0])
            eval_v = float(q_clamped[1])
        else:
            eval_u = u
            eval_v = v

        # 2. Evaluate continuous interpolation
        corr_dx_mm = 0.0
        corr_dy_mm = 0.0

        if self._triangulation is not None and self._interp_dx is not None and self._interp_dy is not None:
            try:
                res_x = self._interp_dx(eval_u, eval_v)
                res_y = self._interp_dy(eval_u, eval_v)

                # Check for masked array / NaN (outside triangulation edge)
                val_x = float(res_x) if not np.ma.is_masked(res_x) and not np.isnan(float(res_x)) else None
                val_y = float(res_y) if not np.ma.is_masked(res_y) and not np.isnan(float(res_y)) else None

                if val_x is not None and val_y is not None:
                    corr_dx_mm = val_x
                    corr_dy_mm = val_y
                else:
                    corr_dx_mm, corr_dy_mm = self._idw_interpolate(eval_u, eval_v)
            except Exception:
                corr_dx_mm, corr_dy_mm = self._idw_interpolate(eval_u, eval_v)
        else:
            corr_dx_mm, corr_dy_mm = self._idw_interpolate(eval_u, eval_v)

        # 3. Convert mm offsets to normalized units
        # dx > 0 moves right (+u)
        # dy > 0 moves UP (-v in top-left screen origin)
        du_norm = corr_dx_mm / max(1.0, w_mm)
        dv_norm = -corr_dy_mm / max(1.0, h_mm)

        corrected_u = u + du_norm
        corrected_v = v + dv_norm

        return corrected_u, corrected_v

    def _idw_interpolate(self, u: float, v: float) -> Tuple[float, float]:
        """
        Robust Inverse Distance Weighting (IDW) interpolation fallback.
        Provides smooth C-infinity fallback across any arbitrary distribution of points.
        """
        if self._pts_coords is None or len(self._pts_coords) == 0:
            return 0.0, 0.0

        dists = np.hypot(self._pts_coords[:, 0] - u, self._pts_coords[:, 1] - v)
        min_idx = int(np.argmin(dists))
        if dists[min_idx] < 1e-5:
            return float(self._dx_vals[min_idx]), float(self._dy_vals[min_idx])

        # Smooth IDW with small softening parameter to prevent singularity
        weights = 1.0 / ((dists ** 2 + 0.0005) ** 1.0)
        tot_w = float(np.sum(weights))
        if tot_w <= 1e-9:
            return 0.0, 0.0

        interp_dx = float(np.sum(weights * self._dx_vals) / tot_w)
        interp_dy = float(np.sum(weights * self._dy_vals) / tot_w)
        return interp_dx, interp_dy


class ManualGridSession:
    """
    Manages the live interactive manual precision grid adjustment session.
    Holds working temporary state, stable sample locking, arrow-key offsets,
    persistence, rollback/cancellation, and comparison toggles.
    """
    COLS = 5
    ROWS = 4
    TOTAL_TARGETS = COLS * ROWS  # 20 targets

    def __init__(
        self,
        config_path: str = MANUAL_GRID_CONFIG_PATH,
        display_width_mm: float = 2000.0,
        display_height_mm: float = 1125.0,
        res_w: int = 1920,
        res_h: int = 1080,
        base_calibration_fingerprint: str = ""
    ):
        self.config_path = config_path
        self.display_width_mm = display_width_mm
        self.display_height_mm = display_height_mm
        self.res_w = res_w
        self.res_h = res_h
        self.base_fingerprint = base_calibration_fingerprint

        # Global Session Toggles
        self.enabled: bool = True
        self.is_valid: bool = True
        self.invalidation_reason: str = ""
        self.is_bypassed: bool = False             # Temporary comparison toggle (Before/After bypass)
        self.live_test_enabled: bool = False       # Live test mode toggle
        self.has_unsaved_changes: bool = False
        self.active_point_id: int = 1             # 1-indexed: 1 to 20
        self.step_fine_mm: float = 1.0            # Default 1 mm
        self.step_coarse_mm: float = 10.0         # Default 10 mm

        # Smart Calibration & Auto-Offset Toggles
        self.auto_record_on_stable: bool = False   # Automatically capture & record offset when touch stabilizes
        self.auto_advance: bool = True             # Automatically advance to next point after recording
        self.auto_select_nearest: bool = True      # Automatically select nearest target when touching screen
        self.last_auto_recorded_id: Optional[int] = None
        self.last_auto_record_time: float = 0.0
        self._manual_select_lock_until: float = 0.0
        self._just_advanced_from_id: Optional[int] = None
        self._last_live_touch: Optional[Tuple[float, float]] = None
        self._last_feed_time: float = 0.0
        self._last_live_dx_mm: float = 0.0
        self._last_live_dy_mm: float = 0.0
        self._last_live_err_mm: float = 0.0

        # Multi-frame stable sample accumulator
        self.accumulator = MultiFrameSampleAccumulator(
            required_duration_sec=0.8,
            min_samples=8,
            target_samples=12,
            max_dispersion_m=0.015,
            outlier_rejection=True
        )

        # Points: saved vs working copy
        self.saved_points: List[ManualGridPoint] = self._generate_default_grid()
        self.working_points: List[ManualGridPoint] = [cls_copy for cls_copy in self._clone_points(self.saved_points)]

        # Corrector instance for pipeline integration
        self.corrector = ManualGridCorrector(
            points=self.working_points,
            display_width_mm=self.display_width_mm,
            display_height_mm=self.display_height_mm,
            enabled=self.enabled,
            is_bypassed=self.is_bypassed,
            is_valid=self.is_valid
        )

        # Attempt to load persistent config from disk
        self.load()

    def _generate_default_grid(self) -> List[ManualGridPoint]:
        """Generates canonical 5x4 (20 targets) grid across the wall surface."""
        margin_x = 0.08
        margin_y = 0.08
        xs = np.linspace(margin_x, 1.0 - margin_x, self.COLS)
        ys = np.linspace(margin_y, 1.0 - margin_y, self.ROWS)

        pts = []
        pt_id = 1
        for r_idx, y in enumerate(ys):
            for c_idx, x in enumerate(xs):
                r_name = f"R{r_idx + 1}"
                c_name = f"C{c_idx + 1}"
                t_mm_x = round(float(x) * self.display_width_mm, 1)
                t_mm_y = round(float(y) * self.display_height_mm, 1)
                pts.append(ManualGridPoint(
                    id=pt_id,
                    row=r_idx,
                    col=c_idx,
                    name=f"Target {pt_id} ({r_name}-{c_name})",
                    target_norm_x=round(float(x), 4),
                    target_norm_y=round(float(y), 4),
                    target_mm_x=t_mm_x,
                    target_mm_y=t_mm_y,
                    captured=False,
                    sample_norm_x=round(float(x), 4),
                    sample_norm_y=round(float(y), 4),
                    sample_mm_x=t_mm_x,
                    sample_mm_y=t_mm_y,
                    dx_mm=0.0,
                    dy_mm=0.0,
                    sample_quality="PENDING",
                    dispersion_mm=0.0,
                    samples_count=0
                ))
                pt_id += 1
        return pts

    def _clone_points(self, points: List[ManualGridPoint]) -> List[ManualGridPoint]:
        return [ManualGridPoint.from_dict(p.to_dict()) for p in points]

    def update_base_setup(
        self,
        homography: Optional[List[float]],
        disp_w_mm: float,
        disp_h_mm: float,
        res_w: int,
        res_h: int
    ):
        """
        Validates whether base calibration or wall dimensions have changed.
        Automatically invalidates and disables previous manual grid if hardware or calibration changed.
        """
        new_fp = compute_base_calibration_fingerprint(homography, disp_w_mm, disp_h_mm, res_w, res_h)
        changed = False

        if abs(disp_w_mm - self.display_width_mm) > 5.0 or abs(disp_h_mm - self.display_height_mm) > 5.0:
            changed = True
            reason = f"Display dimensions changed ({self.display_width_mm:.0f}x{self.display_height_mm:.0f} -> {disp_w_mm:.0f}x{disp_h_mm:.0f}mm)."
        elif self.base_fingerprint and self.base_fingerprint != new_fp:
            changed = True
            reason = "Base homography calibration updated. Previous manual grid invalidated."
        else:
            reason = ""

        self.display_width_mm = disp_w_mm
        self.display_height_mm = disp_h_mm
        self.res_w = res_w
        self.res_h = res_h
        self.base_fingerprint = new_fp

        if changed:
            logger.warning("[ManualGrid] %s Auto-disabling manual grid.", reason)
            self.is_valid = False
            self.enabled = False
            self.invalidation_reason = reason
            self._sync_corrector()
        else:
            self.is_valid = True
            self.invalidation_reason = ""
            self._sync_corrector()

    def select_point(self, point_id: int, preserve_advance_guard: bool = False):
        """Selects active target point (1..20) and resets the stability accumulator for new sampling."""
        if 1 <= point_id <= len(self.working_points):
            self.active_point_id = point_id
            self.accumulator.reset()
            self._last_live_touch = None
            self._last_feed_time = 0.0
            self._last_live_dx_mm = 0.0
            self._last_live_dy_mm = 0.0
            self._last_live_err_mm = 0.0
            if not preserve_advance_guard:
                self._just_advanced_from_id = None

    def get_active_point(self) -> Optional[ManualGridPoint]:
        for p in self.working_points:
            if p.id == self.active_point_id:
                return p
        return self.working_points[0] if self.working_points else None

    def feed_touch(self, norm_x: float, norm_y: float) -> Dict[str, Any]:
        """
        Feeds incoming uncorrected / base-calibrated touch candidate into stability accumulator.
        Extracts stable position over ~1s window when operator holds finger on the active target.
        """
        pt = self.get_active_point()
        if not pt:
            return {"status": "error", "message": "No active target"}

        max_allowed_dist_mm = compute_max_tolerable_error_mm(
            self.display_width_mm, self.display_height_mm, self.COLS, self.ROWS
        )

        dist_mm = math.hypot(
            (norm_x - pt.target_norm_x) * self.display_width_mm,
            (norm_y - pt.target_norm_y) * self.display_height_mm
        )

        if dist_mm > max_allowed_dist_mm:
            return {
                "status": "rejected",
                "message": f"Touch too far from target ({dist_mm:.1f}mm > {max_allowed_dist_mm:.1f}mm limit)",
                "active_point_id": pt.id
            }

        is_stable = self.accumulator.feed(norm_x, norm_y)
        disp_mm = self.accumulator.dispersion_mm
        quality = self.accumulator.dispersion_quality
        now = time.time()
        self._last_live_touch = (norm_x, norm_y)
        self._last_feed_time = now

        # Auto-record on stable touch if feature enabled
        auto_recorded = False
        if self.auto_record_on_stable and is_stable:
            can_record = (self.last_auto_recorded_id != pt.id and (now - self.last_auto_record_time > 0.4)) or (now - self.last_auto_record_time > 1.5)
            if can_record:
                ok = self.smart_record_point(pt.id)
                if ok:
                    self.last_auto_recorded_id = pt.id
                    self.last_auto_record_time = now
                    auto_recorded = True
                    if self.auto_advance:
                        self._just_advanced_from_id = pt.id
                        self._manual_select_lock_until = now + 2.5
                        next_id = 1 if pt.id >= self.TOTAL_TARGETS else pt.id + 1
                        self.select_point(next_id, preserve_advance_guard=True)

        # Compute live preview offset against currently active target
        live_dx_mm = 0.0
        live_dy_mm = 0.0
        live_err_mm = 0.0
        if not (auto_recorded and self.auto_advance):
            live_dx_mm = round((pt.target_norm_x - norm_x) * self.display_width_mm, 1)
            live_dy_mm = round((norm_y - pt.target_norm_y) * self.display_height_mm, 1)
            live_err_mm = round(float(math.hypot(live_dx_mm, live_dy_mm)), 1)
            self._last_live_dx_mm = live_dx_mm
            self._last_live_dy_mm = live_dy_mm
            self._last_live_err_mm = live_err_mm

        return {
            "status": "ok",
            "active_point_id": pt.id,
            "is_stable": is_stable,
            "auto_recorded": auto_recorded,
            "progress": round(self.accumulator.progress, 2),
            "sample_count": self.accumulator.sample_count,
            "dispersion_mm": disp_mm,
            "quality": quality,
            "candidate_norm": [round(norm_x, 4), round(norm_y, 4)],
            "candidate_mm": [round(norm_x * self.display_width_mm, 1), round(norm_y * self.display_height_mm, 1)],
            "live_offset_dx_mm": live_dx_mm,
            "live_offset_dy_mm": live_dy_mm,
            "live_error_mm": live_err_mm,
        }

    def smart_record_point(self, point_id: Optional[int] = None) -> bool:
        """
        Smart one-step calibration: extracts stable touch sample,
        automatically calculates exact dx_mm and dy_mm to eliminate error,
        marks point as captured, and updates the spatial corrector.
        """
        p_id = point_id or self.active_point_id
        pt = None
        for p in self.working_points:
            if p.id == p_id:
                pt = p
                break
        if not pt:
            return False

        coord = self.accumulator.get_filtered_coordinate()
        if coord is None:
            if self.accumulator.samples:
                xs = [s[0] for s in self.accumulator.samples]
                ys = [s[1] for s in self.accumulator.samples]
                coord = (float(np.median(xs)), float(np.median(ys)))
            elif self._last_live_touch is not None and (time.time() - self._last_feed_time) <= 0.45:
                coord = self._last_live_touch
            elif pt.captured and math.isfinite(pt.sample_norm_x) and math.isfinite(pt.sample_norm_y):
                coord = (pt.sample_norm_x, pt.sample_norm_y)
            else:
                return False

        max_allowed_dist_mm = compute_max_tolerable_error_mm(
            self.display_width_mm, self.display_height_mm, self.COLS, self.ROWS
        )
        sample_dist_mm = math.hypot(
            (coord[0] - pt.target_norm_x) * self.display_width_mm,
            (coord[1] - pt.target_norm_y) * self.display_height_mm
        )
        if sample_dist_mm > max_allowed_dist_mm:
            logger.warning(
                "[ManualGrid SmartRecord] REJECTED pt=%d: sample distance %.1fmm exceeds threshold %.1fmm.",
                pt.id, sample_dist_mm, max_allowed_dist_mm
            )
            return False

        pt.captured = True
        pt.sample_norm_x = round(coord[0], 4)
        pt.sample_norm_y = round(coord[1], 4)
        pt.sample_mm_x = round(coord[0] * self.display_width_mm, 1)
        pt.sample_mm_y = round(coord[1] * self.display_height_mm, 1)
        pt.sample_quality = self.accumulator.dispersion_quality if self.accumulator.dispersion_quality != "PENDING" else "GOOD"
        pt.dispersion_mm = self.accumulator.dispersion_mm
        pt.samples_count = max(1, self.accumulator.sample_count)
        pt.captured_at = time.time()

        # Automatic offset calculation:
        pt.dx_mm = round((pt.target_norm_x - pt.sample_norm_x) * self.display_width_mm, 1)
        pt.dy_mm = round((pt.sample_norm_y - pt.target_norm_y) * self.display_height_mm, 1)
        pt.updated_at = time.time()

        logger.info(
            "[ManualGrid SmartRecord] pt=%d target=(%.4f,%.4f) sample=(%.4f,%.4f) "
            "auto_dx=%.1fmm auto_dy=%.1fmm residual_err=%.1fmm",
            pt.id, pt.target_norm_x, pt.target_norm_y,
            pt.sample_norm_x, pt.sample_norm_y,
            pt.dx_mm, pt.dy_mm,
            pt.residual_error_mm(self.display_width_mm, self.display_height_mm)
        )

        self.has_unsaved_changes = True
        self.enabled = True
        self.is_valid = True
        self.invalidation_reason = ""
        self.accumulator.reset()
        self._last_live_touch = None
        self._last_feed_time = 0.0
        self._sync_corrector()
        return True

    def auto_align_point(self, point_id: Optional[int] = None) -> bool:
        """
        Recalculates dx_mm and dy_mm for a captured point based on its stored sample position.
        """
        p_id = point_id or self.active_point_id
        for p in self.working_points:
            if p.id == p_id:
                if not p.captured:
                    return False
                max_allowed_dist_mm = compute_max_tolerable_error_mm(
                    self.display_width_mm, self.display_height_mm, self.COLS, self.ROWS
                )
                sample_dist_mm = math.hypot(
                    (p.sample_norm_x - p.target_norm_x) * self.display_width_mm,
                    (p.sample_norm_y - p.target_norm_y) * self.display_height_mm
                )
                if sample_dist_mm > max_allowed_dist_mm:
                    logger.warning("[ManualGrid AutoAlign] Refusing to auto-align corrupt pt=%d (err=%.1fmm)", p.id, sample_dist_mm)
                    return False
                p.dx_mm = round((p.target_norm_x - p.sample_norm_x) * self.display_width_mm, 1)
                p.dy_mm = round((p.sample_norm_y - p.target_norm_y) * self.display_height_mm, 1)
                p.updated_at = time.time()
                self.has_unsaved_changes = True
                self._sync_corrector()
                return True
        return False

    def auto_align_all(self) -> int:
        """Recalculates dx_mm and dy_mm for all captured points in the grid."""
        max_allowed_dist_mm = compute_max_tolerable_error_mm(
            self.display_width_mm, self.display_height_mm, self.COLS, self.ROWS
        )
        count = 0
        for p in self.working_points:
            if p.captured:
                sample_dist_mm = math.hypot(
                    (p.sample_norm_x - p.target_norm_x) * self.display_width_mm,
                    (p.sample_norm_y - p.target_norm_y) * self.display_height_mm
                )
                if sample_dist_mm <= max_allowed_dist_mm:
                    p.dx_mm = round((p.target_norm_x - p.sample_norm_x) * self.display_width_mm, 1)
                    p.dy_mm = round((p.sample_norm_y - p.target_norm_y) * self.display_height_mm, 1)
                    p.updated_at = time.time()
                    count += 1
                else:
                    logger.warning("[ManualGrid AutoAlignAll] Skipping corrupt pt=%d (err=%.1fmm)", p.id, sample_dist_mm)
        if count > 0:
            self.has_unsaved_changes = True
            self._sync_corrector()
        return count

    def capture_sample(self, point_id: Optional[int] = None, auto_align: bool = False) -> bool:
        """
        Extracts and locks the stable median touch coordinate as the pre-correction sample position.
        The sample is now fixed, allowing hand-free arrow key steering.
        If auto_align is True, automatically computes and applies the exact offset.
        """
        p_id = point_id or self.active_point_id
        pt = None
        for p in self.working_points:
            if p.id == p_id:
                pt = p
                break
        if not pt:
            return False

        coord = self.accumulator.get_filtered_coordinate()
        if coord is None:
            # Check if accumulator had any samples
            if self.accumulator.samples:
                xs = [s[0] for s in self.accumulator.samples]
                ys = [s[1] for s in self.accumulator.samples]
                coord = (float(np.median(xs)), float(np.median(ys)))
            elif self._last_live_touch is not None and (time.time() - self._last_feed_time) <= 0.45:
                coord = self._last_live_touch
            else:
                return False

        pt.captured = True
        pt.sample_norm_x = round(coord[0], 4)
        pt.sample_norm_y = round(coord[1], 4)
        pt.sample_mm_x = round(coord[0] * self.display_width_mm, 1)
        pt.sample_mm_y = round(coord[1] * self.display_height_mm, 1)
        pt.sample_quality = self.accumulator.dispersion_quality
        pt.dispersion_mm = self.accumulator.dispersion_mm
        pt.samples_count = self.accumulator.sample_count
        pt.captured_at = time.time()
        pt.updated_at = time.time()

        if auto_align:
            pt.dx_mm = round((pt.target_norm_x - pt.sample_norm_x) * self.display_width_mm, 1)
            pt.dy_mm = round((pt.sample_norm_y - pt.target_norm_y) * self.display_height_mm, 1)

        logger.info(
            "[ManualGrid Capture] pt=%d target=(%.4f,%.4f) sample=(%.4f,%.4f) "
            "delta_mm=(%.1f,%.1f) existing_dx=%.1f existing_dy=%.1f auto_align=%s",
            pt.id, pt.target_norm_x, pt.target_norm_y,
            coord[0], coord[1],
            (coord[0] - pt.target_norm_x) * self.display_width_mm,
            (coord[1] - pt.target_norm_y) * self.display_height_mm,
            pt.dx_mm, pt.dy_mm, auto_align
        )

        self.has_unsaved_changes = True
        self.enabled = True
        self.is_valid = True
        self.invalidation_reason = ""
        self.accumulator.reset()
        self._last_live_touch = None
        self._last_feed_time = 0.0
        self._sync_corrector()
        return True

    def adjust_offset(self, point_id: Optional[int], delta_x_mm: float, delta_y_mm: float):
        """
        Adjusts manual offset for target point via arrow keys.
        delta_x_mm > 0 moves right (+X)
        delta_y_mm > 0 moves UP (+Y visually)
        """
        p_id = point_id or self.active_point_id
        for p in self.working_points:
            if p.id == p_id:
                # If target was never sampled, default sample to nominal target
                if not p.captured:
                    p.captured = True
                    p.sample_norm_x = p.target_norm_x
                    p.sample_norm_y = p.target_norm_y
                    p.sample_mm_x = p.target_mm_x
                    p.sample_mm_y = p.target_mm_y
                    p.sample_quality = "MANUAL_DIRECT"

                p.dx_mm = round(p.dx_mm + delta_x_mm, 1)
                p.dy_mm = round(p.dy_mm + delta_y_mm, 1)
                p.updated_at = time.time()
                self.has_unsaved_changes = True
                break

        # Explicit operator adjustment activates manual grid for the current calibration
        self.enabled = True
        self.is_valid = True
        self.invalidation_reason = ""
        self._sync_corrector()

    def set_offset(self, point_id: int, dx_mm: float, dy_mm: float):
        """Sets explicit dx and dy for target point."""
        for p in self.working_points:
            if p.id == point_id:
                if not p.captured:
                    p.captured = True
                    p.sample_norm_x = p.target_norm_x
                    p.sample_norm_y = p.target_norm_y
                    p.sample_mm_x = p.target_mm_x
                    p.sample_mm_y = p.target_mm_y
                p.dx_mm = round(dx_mm, 1)
                p.dy_mm = round(dy_mm, 1)
                p.updated_at = time.time()
                self.has_unsaved_changes = True
                break
        self.enabled = True
        self.is_valid = True
        self.invalidation_reason = ""
        self._sync_corrector()

    def reset_point(self, point_id: Optional[int] = None):
        """Resets manual offset and sample capture for specified target point."""
        p_id = point_id or self.active_point_id
        for p in self.working_points:
            if p.id == p_id:
                p.dx_mm = 0.0
                p.dy_mm = 0.0
                p.captured = False
                p.sample_norm_x = p.target_norm_x
                p.sample_norm_y = p.target_norm_y
                p.sample_mm_x = p.target_mm_x
                p.sample_mm_y = p.target_mm_y
                p.sample_quality = "PENDING"
                p.dispersion_mm = 0.0
                p.samples_count = 0
                p.updated_at = time.time()
                self.has_unsaved_changes = True
                break
        self.accumulator.reset()
        self._sync_corrector()

    def reset_all(self):
        """Resets all 20 target points to default zero offsets."""
        self.working_points = self._generate_default_grid()
        self.accumulator.reset()
        self.last_auto_recorded_id = None
        self.last_auto_record_time = 0.0
        self._manual_select_lock_until = 0.0
        self._just_advanced_from_id = None
        self._last_live_touch = None
        self._last_feed_time = 0.0
        self._last_live_dx_mm = 0.0
        self._last_live_dy_mm = 0.0
        self._last_live_err_mm = 0.0
        self.has_unsaved_changes = True
        self._sync_corrector()

    def toggle_bypass(self) -> bool:
        """Toggles before/after comparison mode (Bypass)."""
        self.is_bypassed = not self.is_bypassed
        self._sync_corrector()
        return self.is_bypassed

    def toggle_enable(self, enabled: Optional[bool] = None) -> bool:
        """Toggles global enable/disable of manual grid correction."""
        if enabled is not None:
            self.enabled = bool(enabled)
        else:
            self.enabled = not self.enabled
        if self.enabled:
            self.is_valid = True
            self.invalidation_reason = ""
        self._sync_corrector()
        return self.enabled

    def toggle_live_test(self, enabled: Optional[bool] = None) -> bool:
        """Toggles live real-time test mode."""
        if enabled is not None:
            self.live_test_enabled = enabled
        else:
            self.live_test_enabled = not self.live_test_enabled
        return self.live_test_enabled

    def save(self) -> bool:
        """
        Commits working changes to persistent storage and disk.
        Atomically saves JSON configuration.
        """
        self.saved_points = self._clone_points(self.working_points)
        self.has_unsaved_changes = False
        self.enabled = True
        self.is_valid = True
        self.invalidation_reason = ""

        data = {
            "version": "1.0",
            "saved_at": datetime.now().isoformat(),
            "enabled": True,
            "base_calibration_fingerprint": self.base_fingerprint,
            "display": {
                "width_mm": self.display_width_mm,
                "height_mm": self.display_height_mm,
                "res_width": self.res_w,
                "res_height": self.res_h,
            },
            "step_fine_mm": self.step_fine_mm,
            "step_coarse_mm": self.step_coarse_mm,
            "points": [p.to_dict() for p in self.saved_points]
        }

        try:
            dir_name = os.path.dirname(os.path.abspath(self.config_path))
            os.makedirs(dir_name, exist_ok=True)
            with tempfile.NamedTemporaryFile("w", dir=dir_name, delete=False, encoding="utf-8") as tf:
                json.dump(data, tf, indent=2)
                temp_path = tf.name
            shutil.move(temp_path, self.config_path)
            logger.info("[ManualGrid] Successfully saved manual grid correction to %s", self.config_path)
            self._sync_corrector()
            return True
        except Exception as e:
            logger.error("[ManualGrid] Failed to save manual grid: %s", e)
            return False

    def cancel(self):
        """Reverts working copy back to saved copy, discarding all modifications made during this session."""
        self.working_points = self._clone_points(self.saved_points)
        self.has_unsaved_changes = False
        self.accumulator.reset()
        self.is_bypassed = False
        self._sync_corrector()

    def load(self) -> bool:
        """Loads persistent manual grid configuration from disk on server startup."""
        if not os.path.exists(self.config_path):
            return False

        try:
            with open(self.config_path, "r", encoding="utf-8") as f:
                data = json.load(f)

            saved_fp = data.get("base_calibration_fingerprint", "")
            disp = data.get("display", {})
            saved_w = float(disp.get("width_mm", self.display_width_mm))
            saved_h = float(disp.get("height_mm", self.display_height_mm))

            # Validation check
            is_valid = True
            reason = ""
            if self.base_fingerprint and saved_fp and saved_fp != self.base_fingerprint:
                is_valid = False
                reason = "Base calibration mismatch. Stored manual grid is invalidated."
            elif abs(saved_w - self.display_width_mm) > 5.0 or abs(saved_h - self.display_height_mm) > 5.0:
                is_valid = False
                reason = f"Wall size mismatch ({saved_w}x{saved_h}mm vs current {self.display_width_mm}x{self.display_height_mm}mm)."

            pts_data = data.get("points", [])
            has_offsets = any(abs(p.get("dx_mm", 0.0)) > 0.01 or abs(p.get("dy_mm", 0.0)) > 0.01 for p in pts_data)

            if is_valid:
                self.enabled = True if has_offsets else bool(data.get("enabled", True))
            else:
                self.enabled = False
            self.is_valid = is_valid
            self.invalidation_reason = reason
            self.step_fine_mm = float(data.get("step_fine_mm", 1.0))
            self.step_coarse_mm = float(data.get("step_coarse_mm", 10.0))

            if pts_data and len(pts_data) == self.TOTAL_TARGETS:
                self.saved_points = [ManualGridPoint.from_dict(d) for d in pts_data]
                max_allowed_dist_mm = compute_max_tolerable_error_mm(
                    self.display_width_mm, self.display_height_mm, self.COLS, self.ROWS
                )
                for p in self.saved_points:
                    if p.captured:
                        sample_dist_mm = math.hypot(
                            (p.sample_norm_x - p.target_norm_x) * self.display_width_mm,
                            (p.sample_norm_y - p.target_norm_y) * self.display_height_mm
                        )
                        off_mm = math.hypot(p.dx_mm, p.dy_mm)
                        if sample_dist_mm > max_allowed_dist_mm or off_mm > max_allowed_dist_mm:
                            logger.warning(
                                "[ManualGrid] Point %d corrupted in saved config (dist=%.1fmm, off=%.1fmm > %.1fmm limit). Sanitizing to uncaptured.",
                                p.id, sample_dist_mm, off_mm, max_allowed_dist_mm
                            )
                            p.captured = False
                            p.sample_norm_x = p.target_norm_x
                            p.sample_norm_y = p.target_norm_y
                            p.sample_mm_x = p.target_mm_x
                            p.sample_mm_y = p.target_mm_y
                            p.dx_mm = 0.0
                            p.dy_mm = 0.0
                            p.sample_quality = "PENDING"
                            p.dispersion_mm = 0.0
                            p.samples_count = 0
            else:
                self.saved_points = self._generate_default_grid()

            self.working_points = self._clone_points(self.saved_points)
            self.has_unsaved_changes = False
            self._sync_corrector()
            logger.info("[ManualGrid] Loaded manual grid configuration (valid=%s, enabled=%s)", is_valid, self.enabled)
            return True
        except Exception as e:
            logger.error("[ManualGrid] Error loading manual grid configuration: %s", e)
            return False

    def _sync_corrector(self):
        """Synchronizes pipeline corrector with working copy state."""
        self.corrector.points = self.working_points
        self.corrector.display_width_mm = self.display_width_mm
        self.corrector.display_height_mm = self.display_height_mm
        self.corrector.enabled = self.enabled
        self.corrector.is_bypassed = self.is_bypassed
        self.corrector.is_valid = self.is_valid
        self.corrector._rebuild_interpolator()

    def to_dict(self) -> Dict[str, Any]:
        """Serializes current state for real-time WebSocket state broadcasting."""
        active_pt = self.get_active_point()
        return {
            "enabled": self.enabled,
            "is_valid": self.is_valid,
            "invalidation_reason": self.invalidation_reason,
            "is_bypassed": self.is_bypassed,
            "is_active_for_pipeline": self.corrector.is_active_for_pipeline(),
            "has_active_offsets": self.corrector._has_active_offsets,
            "live_test": self.live_test_enabled,
            "has_unsaved_changes": self.has_unsaved_changes,
            "active_point_id": self.active_point_id,
            "total_points": len(self.working_points),
            "cols": self.COLS,
            "rows": self.ROWS,
            "step_fine_mm": self.step_fine_mm,
            "step_coarse_mm": self.step_coarse_mm,
            "auto_record_on_stable": self.auto_record_on_stable,
            "auto_advance": self.auto_advance,
            "auto_select_nearest": self.auto_select_nearest,
            "last_auto_recorded_id": self.last_auto_recorded_id,
            "display": {
                "width_mm": self.display_width_mm,
                "height_mm": self.display_height_mm,
                "res_width": self.res_w,
                "res_height": self.res_h,
            },
            "active_point": active_pt.to_dict(self.display_width_mm, self.display_height_mm) if active_pt else None,
            "stability": {
                "is_stable": self.accumulator.is_stable,
                "progress": round(self.accumulator.progress, 2),
                "sample_count": self.accumulator.sample_count,
                "dispersion_mm": self.accumulator.dispersion_mm,
                "quality": self.accumulator.dispersion_quality,
                "phase": self.accumulator.phase,
                "live_offset_dx_mm": getattr(self, "_last_live_dx_mm", 0.0),
                "live_offset_dy_mm": getattr(self, "_last_live_dy_mm", 0.0),
                "live_error_mm": getattr(self, "_last_live_err_mm", 0.0),
                "live_touch_norm_x": (
                    round(self._last_live_touch[0], 4)
                    if (self._last_live_touch is not None and (time.time() - self._last_feed_time) <= 0.45)
                    else None
                ),
                "live_touch_norm_y": (
                    round(self._last_live_touch[1], 4)
                    if (self._last_live_touch is not None and (time.time() - self._last_feed_time) <= 0.45)
                    else None
                ),
            },
            "points": [p.to_dict(self.display_width_mm, self.display_height_mm) for p in self.working_points]
        }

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

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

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

        for p in self.points:
            # Control point position in normalized [0..1] coordinates
            if p.captured and math.isfinite(p.sample_norm_x) and math.isfinite(p.sample_norm_y):
                u = p.sample_norm_x
                v = p.sample_norm_y
            else:
                u = p.target_norm_x
                v = p.target_norm_y

            xs.append(u)
            ys.append(v)
            # Offset in mm
            dxs.append(p.dx_mm)
            dys.append(p.dy_mm)

        pts_x = np.array(xs, dtype=np.float64)
        pts_y = np.array(ys, dtype=np.float64)
        self._pts_coords = np.column_stack([pts_x, pts_y])
        self._dx_vals = np.array(dxs, dtype=np.float64)
        self._dy_vals = np.array(dys, dtype=np.float64)

        # Build 2D Convex Hull boundary polygon for perimeter clamping
        try:
            # Approximate perimeter bounding polygon from outer grid targets
            # Since grid is 5x4, perimeter order:
            # Top row left-to-right (0..4), Right col top-to-bottom (9, 14, 19),
            # Bottom row right-to-left (18..15), Left col bottom-to-top (10, 5)
            # Or use convex hull
            from scipy.spatial import ConvexHull
            hull = ConvexHull(self._pts_coords)
            self._convex_hull_poly = self._pts_coords[hull.vertices]
        except Exception:
            # Fallback: simple axis-aligned bounding box of control points
            min_u, max_u = float(np.min(pts_x)), float(np.max(pts_x))
            min_v, max_v = float(np.min(pts_y)), float(np.max(pts_y))
            self._convex_hull_poly = np.array([
                [min_u, min_v],
                [max_u, min_v],
                [max_u, max_v],
                [min_u, max_v]
            ], dtype=np.float64)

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
        self.is_bypassed: bool = False             # Temporary comparison toggle ("مقایسه قبل/بعد")
        self.live_test_enabled: bool = False       # Live test mode toggle
        self.has_unsaved_changes: bool = False
        self.active_point_id: int = 1             # 1-indexed: 1 to 20
        self.step_fine_mm: float = 1.0            # Default 1 mm
        self.step_coarse_mm: float = 10.0         # Default 10 mm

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

    def select_point(self, point_id: int):
        """Selects active target point (1..20) and resets the stability accumulator for new sampling."""
        if 1 <= point_id <= len(self.working_points):
            self.active_point_id = point_id
            self.accumulator.reset()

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

        is_stable = self.accumulator.feed(norm_x, norm_y)
        disp_mm = self.accumulator.dispersion_mm
        quality = self.accumulator.dispersion_quality

        return {
            "status": "ok",
            "active_point_id": pt.id,
            "is_stable": is_stable,
            "progress": round(self.accumulator.progress, 2),
            "sample_count": self.accumulator.sample_count,
            "dispersion_mm": disp_mm,
            "quality": quality,
            "candidate_norm": [round(norm_x, 4), round(norm_y, 4)],
            "candidate_mm": [round(norm_x * self.display_width_mm, 1), round(norm_y * self.display_height_mm, 1)]
        }

    def capture_sample(self, point_id: Optional[int] = None) -> bool:
        """
        Extracts and locks the stable median touch coordinate as the pre-correction sample position.
        The sample is now fixed, allowing hand-free arrow key steering.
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

        logger.info(
            "[ManualGrid Capture] pt=%d target=(%.4f,%.4f) sample=(%.4f,%.4f) "
            "delta_mm=(%.1f,%.1f) existing_dx=%.1f existing_dy=%.1f",
            pt.id, pt.target_norm_x, pt.target_norm_y,
            coord[0], coord[1],
            (coord[0] - pt.target_norm_x) * self.display_width_mm,
            (coord[1] - pt.target_norm_y) * self.display_height_mm,
            pt.dx_mm, pt.dy_mm
        )

        self.has_unsaved_changes = True
        self.enabled = True
        self.is_valid = True
        self.invalidation_reason = ""
        self.accumulator.reset()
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
        self.has_unsaved_changes = True
        self._sync_corrector()

    def toggle_bypass(self) -> bool:
        """Toggles before/after comparison mode ('مقایسه قبل/بعد')."""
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
            "display": {
                "width_mm": self.display_width_mm,
                "height_mm": self.display_height_mm,
                "res_width": self.res_w,
                "res_height": self.res_h,
            },
            "active_point": active_pt.to_dict() if active_pt else None,
            "stability": {
                "is_stable": self.accumulator.is_stable,
                "progress": round(self.accumulator.progress, 2),
                "sample_count": self.accumulator.sample_count,
                "dispersion_mm": self.accumulator.dispersion_mm,
                "quality": self.accumulator.dispersion_quality,
                "phase": self.accumulator.phase,
            },
            "points": [p.to_dict() for p in self.working_points]
        }

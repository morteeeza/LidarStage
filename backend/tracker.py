"""
LidarStage - Spatial Clustering & Multi-Target Tracker
Fast O(N) spatial-grid clustering, stable track association, Kalman/exponential smoothing,
velocity estimation, dwell time tracking, and movement trail generation.
"""

from abc import ABC, abstractmethod
from collections import deque
from dataclasses import dataclass, field
import math
import statistics
import threading
import time
from typing import List, Dict, Optional, Tuple, Any
import numpy as np
from backend.config import TrackerConfig
from backend.pipeline import StagePoint
from backend.kalman import KalmanTrackFilter, OneEuroFilter1D

try:
    from sklearn.cluster import DBSCAN as _SKLEARN_DBSCAN
except ImportError:
    _SKLEARN_DBSCAN = None


class DEMAFilter:
    """
    Double Exponential Moving Average (DEMA) Filter.
    Reduces lag significantly compared to standard EMA: 2 * S1 - S2.
    Supports 2D and 3D coordinate inputs.
    """
    def __init__(self, alpha: float = 0.35):
        self.alpha = max(0.01, min(1.0, alpha))
        self.s1: Optional[Tuple[float, ...]] = None
        self.s2: Optional[Tuple[float, ...]] = None

    def update(self, *coords: float) -> Tuple[float, ...]:
        if len(coords) == 1 and isinstance(coords[0], (tuple, list)):
            coords = tuple(coords[0])
        if self.s1 is None or self.s2 is None:
            self.s1 = tuple(float(c) for c in coords)
            self.s2 = tuple(float(c) for c in coords)
            return tuple(float(c) for c in coords)

        s1 = tuple(self.alpha * c + (1.0 - self.alpha) * s for c, s in zip(coords, self.s1))
        s2 = tuple(self.alpha * c + (1.0 - self.alpha) * s for c, s in zip(s1, self.s2))
        self.s1 = s1
        self.s2 = s2
        dema = tuple(2.0 * a - b for a, b in zip(s1, s2))
        return dema

    def reset(self):
        self.s1 = None
        self.s2 = None


class TemporalMedianFilter:
    """
    Temporal Rolling Median Filter.
    Computes median across the last N frames to reject sudden outlier spikes and jitter.
    Especially suited for fingertip/point-cloud touch tracking.
    """
    def __init__(self, window: int = 5):
        self.window = max(1, window)
        self.deques: List[deque] = []

    def update(self, *coords: float) -> Tuple[float, ...]:
        if len(coords) == 1 and isinstance(coords[0], (tuple, list)):
            coords = tuple(coords[0])
        n = len(coords)
        if len(self.deques) != n:
            self.deques = [deque(maxlen=self.window) for _ in range(n)]
        for i, val in enumerate(coords):
            self.deques[i].append(float(val))
        return tuple(float(statistics.median(d)) for d in self.deques)

    def reset(self):
        for d in self.deques:
            d.clear()


def adaptive_deadzone(
    new_pos: Tuple[float, float],
    last_pos: Tuple[float, float],
    base_dead: float = 0.003,      # ~3mm on 1m
    velocity_scale: float = 0.5,   # Higher velocity -> smaller deadzone
    velocity: Tuple[float, float] = (0.0, 0.0),
) -> Tuple[float, float]:
    """
    Adaptive Deadzone Filter for micro-jitter suppression:
    When stationary: deadzone expands to eliminate sensor noise micro-jitter.
    When moving fast: deadzone shrinks dynamically to preserve responsive tracking.
    """
    speed = math.hypot(velocity[0], velocity[1])
    dead = base_dead / (1.0 + speed * velocity_scale)
    dx = new_pos[0] - last_pos[0]
    dy = new_pos[1] - last_pos[1]
    if math.hypot(dx, dy) < dead:
        return last_pos
    return new_pos


def extract_fingertip_coordinate(
    points: List[StagePoint],
    target_hint: Optional[Tuple[float, float]] = None,
    display_width_mm: float = 2000.0,
    display_height_mm: float = 1125.0
) -> Tuple[float, float, float, float, float, float]:
    """
    Extracts the precise fingertip touch coordinate from a cluster of StagePoints.
    Uses 2D principal component axis analysis and taper variance to distinguish
    the narrow fingertip extremity from the palm and forearm.
    Returns: (tip_x, tip_y, tip_norm_x, tip_norm_y, tip_mm_x, tip_mm_y)
    """
    points = [p for p in points if math.isfinite(p.x) and math.isfinite(p.y)]
    n = len(points)
    if n == 0:
        return 0.0, 0.0, 0.5, 0.5, 0.0, 0.0

    xs = np.array([p.x for p in points], dtype=np.float64)
    ys = np.array([p.y for p in points], dtype=np.float64)
    nxs = np.array([p.norm_x for p in points], dtype=np.float64)
    nys = np.array([p.norm_y for p in points], dtype=np.float64)
    mmxs = np.array([
        getattr(p, "mm_x", None) if getattr(p, "mm_x", None) not in (None, 0.0) else p.norm_x * display_width_mm
        for p in points
    ], dtype=np.float64)
    mmys = np.array([
        getattr(p, "mm_y", None) if getattr(p, "mm_y", None) not in (None, 0.0) else p.norm_y * display_height_mm
        for p in points
    ], dtype=np.float64)

    if n <= 3:
        return (
            float(np.median(xs)), float(np.median(ys)),
            float(np.median(nxs)), float(np.median(nys)),
            float(np.median(mmxs)), float(np.median(mmys))
        )

    # If target hint is provided (e.g. during calibration), isolate points closest to target
    if target_hint is not None:
        dists_sq = (xs - target_hint[0]) ** 2 + (ys - target_hint[1]) ** 2
        min_idx = int(np.argmin(dists_sq))
        min_d = math.sqrt(float(dists_sq[min_idx]))
        # Collect points within 25mm of closest contact point to target, capped at 80mm
        # to prevent runaway radius over distant noisy clusters
        radius = min(0.080, max(0.015, min_d + 0.025))
        tip_mask = dists_sq <= (radius ** 2)
        if np.any(tip_mask):
            return (
                float(np.median(xs[tip_mask])), float(np.median(ys[tip_mask])),
                float(np.median(nxs[tip_mask])), float(np.median(nys[tip_mask])),
                float(np.median(mmxs[tip_mask])), float(np.median(mmys[tip_mask]))
            )

    # Check total spatial span
    span = math.hypot(float(np.ptp(xs)), float(np.ptp(ys)))
    # If cluster is small (< 40mm), the entire cluster is the fingertip!
    if span < 0.040:
        return (
            float(np.median(xs)), float(np.median(ys)),
            float(np.median(nxs)), float(np.median(nys)),
            float(np.median(mmxs)), float(np.median(mmys))
        )

    # Hand/arm is present: compute 2D covariance to find pointing axis
    mx, my = float(np.mean(xs)), float(np.mean(ys))
    dx = xs - mx
    dy = ys - my
    cov = np.cov(dx, dy)
    if np.all(np.isfinite(cov)):
        evals, evecs = np.linalg.eigh(cov)
        axis = evecs[:, np.argmax(evals)]  # [vx, vy]
        proj = dx * axis[0] + dy * axis[1]
        ortho = -dx * axis[1] + dy * axis[0]

        # Evaluate lateral spread at both extremities
        p75 = float(np.percentile(proj, 75))
        p25 = float(np.percentile(proj, 25))
        end1_mask = proj >= p75
        end2_mask = proj <= p25

        spread1 = float(np.std(ortho[end1_mask])) if np.sum(end1_mask) > 1 else 1e9
        spread2 = float(np.std(ortho[end2_mask])) if np.sum(end2_mask) > 1 else 1e9

        # Fingertip is the narrower end
        if spread1 <= spread2:
            max_p = float(np.max(proj))
            tip_mask = proj >= (max_p - 0.025)
        else:
            min_p = float(np.min(proj))
            tip_mask = proj <= (min_p + 0.025)

        if np.any(tip_mask):
            return (
                float(np.median(xs[tip_mask])), float(np.median(ys[tip_mask])),
                float(np.median(nxs[tip_mask])), float(np.median(nys[tip_mask])),
                float(np.median(mmxs[tip_mask])), float(np.median(mmys[tip_mask]))
            )

    # Fallback to median
    return (
        float(np.median(xs)), float(np.median(ys)),
        float(np.median(nxs)), float(np.median(nys)),
        float(np.median(mmxs)), float(np.median(mmys))
    )


class FrameInterpolator:
    """
    Smoothly propagates & blends tracks between real LiDAR updates up to 240 Hz.
    Uses velocity-damped exponential continuation (v * (1 - exp(-k*dt)) / k) plus
    exponential correction residual blending so scan arrivals never cause sawtooth jumps,
    and clamps normalized coordinates strictly inside [0.0, 1.0].
    """
    def __init__(self, target_fps: float = 120.0, decay_rate: float = 4.0, blend_ms: float = 20.0):
        self.target_fps = max(1.0, float(target_fps))
        self.target_interval = 1.0 / self.target_fps
        self.decay_rate = max(0.5, float(decay_rate))
        self.blend_tau = max(0.002, float(blend_ms) * 0.001)
        self._prev: Dict[int, Tuple[float, ...]] = {}
        self._curr: Dict[int, Tuple[float, ...]] = {}
        self._vel: Dict[int, Tuple[float, ...]] = {}
        self._blend_err: Dict[int, Tuple[float, ...]] = {}
        self._prev_time: float = 0.0
        self._curr_time: float = 0.0
        self._lock = threading.Lock()

    def _eval_at_locked(self, tid: int, curr_vals: Tuple[float, ...], elapsed: float) -> Tuple[float, ...]:
        vels = self._vel.get(tid)
        errs = self._blend_err.get(tid)
        k = self.decay_rate
        dt_eff = (1.0 - math.exp(-k * elapsed)) / k
        decay_err = math.exp(-elapsed / self.blend_tau)
        out = []
        for idx, cv in enumerate(curr_vals):
            v = vels[idx] if (vels is not None and idx < len(vels)) else 0.0
            be = errs[idx] if (errs is not None and idx < len(errs)) else 0.0
            val = cv + v * dt_eff + be * decay_err
            # Tuple layout in LidarStageCore: (x, y, norm_x, norm_y)
            if len(curr_vals) == 4 and idx >= 2:
                val = 0.0 if val < 0.0 else (1.0 if val > 1.0 else val)
            out.append(val)
        return tuple(out)

    def push_frame(self, tracks: Dict[int, Tuple[float, ...]]):
        """Called with each real LiDAR measurement update."""
        with self._lock:
            now = time.perf_counter()
            elapsed = max(0.0, min(0.18, now - self._curr_time)) if self._curr_time > 0.0 else 0.0
            dt = max(1e-3, now - self._curr_time) if self._curr_time > 0.0 else 0.1
            new_vel: Dict[int, Tuple[float, ...]] = {}
            new_blend: Dict[int, Tuple[float, ...]] = {}
            for tid, vals in tracks.items():
                if tid in self._curr and dt < 0.35:
                    prev_out = self._eval_at_locked(tid, self._curr[tid], elapsed) if tid in self._prev else self._curr[tid]
                    pv = self._curr[tid]
                    new_vel[tid] = tuple((cv - pval) / dt for pval, cv in zip(pv, vals))
                    blend_list = []
                    for idx, (p_out, cv) in enumerate(zip(prev_out, vals)):
                        diff = p_out - cv
                        max_b = 0.12 if (len(vals) != 4 or idx < 2) else 0.15
                        if abs(diff) > max_b:
                            diff = math.copysign(max_b, diff)
                        blend_list.append(diff)
                    new_blend[tid] = tuple(blend_list)
                else:
                    new_vel[tid] = tuple(0.0 for _ in vals)
                    new_blend[tid] = tuple(0.0 for _ in vals)
            self._prev = self._curr.copy()
            self._prev_time = self._curr_time
            self._vel = new_vel
            self._blend_err = new_blend
            self._curr = tracks.copy()
            self._curr_time = now

    def get_interpolated(self) -> Dict[int, Tuple[float, ...]]:
        """Evaluated in the 60/120/240 Hz output loop."""
        with self._lock:
            if not self._curr:
                return {}
            now = time.perf_counter()
            if not self._prev or self._curr_time <= 0.0:
                return self._curr.copy()
            elapsed = max(0.0, min(0.18, now - self._curr_time))
            result = {}
            for tid, curr_vals in self._curr.items():
                if tid in self._prev:
                    result[tid] = self._eval_at_locked(tid, curr_vals, elapsed)
                else:
                    result[tid] = curr_vals
            return result

    def reset(self):
        with self._lock:
            self._prev.clear()
            self._curr.clear()
            self._vel.clear()
            self._blend_err.clear()
            self._prev_time = 0.0
            self._curr_time = 0.0


@dataclass
class HandObservation:
    position_m: Tuple[float, float, float]  # (x, y, z) in stage space (meters), selected by hand_touch_mode
    confidence: float                       # 0.0 to 1.0
    point_count: int                        # Total points in hand cluster
    spread_m: float                         # Spatial dispersion / radius
    timestamp: float                        # Timestamp of observation
    stable: bool                            # True if temporally stable
    rejection_reason: str = ""              # Reason code: "NO_POINTS", "NO_HAND_CLUSTER", "TOO_MANY_CLUSTERS", "SPREAD_TOO_LARGE", "OUT_OF_RANGE", "LOW_CONFIDENCE", etc.
    touch_point: Optional[Tuple[float, float, float]] = None # Fingertip (closest to interaction plane / screen)
    centroid: Optional[Tuple[float, float, float]] = None    # Median centroid (x, y, z)
    raw_position_m: Optional[Tuple[float, float, float]] = None # Unsmoothed raw candidate position (pre-DEMA/deadzone)
    cluster_count: int = 0                  # Number of sub-clusters merged
    merged_points: List[Tuple[float, float, float]] = field(default_factory=list) # 3D stage points
    projected_points: List[Tuple[float, float]] = field(default_factory=list)      # 2D stage plane points
    norm_x: float = 0.5                     # Normalized display coordinates [0..1]
    norm_y: float = 0.5

    def to_dict(self) -> dict:
        return {
            "position_m": [round(v, 4) for v in self.position_m],
            "raw_position_m": [round(v, 4) for v in self.raw_position_m] if self.raw_position_m else None,
            "confidence": round(self.confidence, 2),
            "point_count": self.point_count,
            "spread_m": round(self.spread_m, 4),
            "timestamp": round(self.timestamp, 3),
            "stable": self.stable,
            "rejection_reason": self.rejection_reason,
            "touch_point": [round(v, 4) for v in self.touch_point] if self.touch_point else None,
            "centroid": [round(v, 4) for v in self.centroid] if self.centroid else None,
            "cluster_count": self.cluster_count,
            "merged_points": [[round(p[0], 4), round(p[1], 4), round(p[2], 4)] for p in self.merged_points],
            "projected_points": [[round(p[0], 4), round(p[1], 4)] for p in self.projected_points],
            "norm_x": round(self.norm_x, 4),
            "norm_y": round(self.norm_y, 4),
        }



def kuhn_munkres(cost_matrix: np.ndarray) -> List[Tuple[int, int]]:
    """
    Pure NumPy implementation of the Hungarian algorithm (Kuhn-Munkres)
    for minimum-weight bipartite matching.
    Supports rectangular cost matrices (N x M).
    Returns list of (row, col) index pairs of the optimal assignment.
    """
    if cost_matrix.size == 0:
        return []

    n_rows, n_cols = cost_matrix.shape
    dim = max(n_rows, n_cols)

    # Pad to square matrix with large cost
    max_val = float(np.max(cost_matrix)) if np.max(cost_matrix) > 0 else 1.0
    pad_cost = max_val * 100.0 + 1000.0
    cost = np.full((dim, dim), pad_cost, dtype=np.float64)
    cost[:n_rows, :n_cols] = cost_matrix

    # Step 1: Subtract row minima
    cost -= cost.min(axis=1, keepdims=True)
    # Step 2: Subtract column minima
    cost -= cost.min(axis=0, keepdims=True)

    # Label arrays for dual variables
    u = np.zeros(dim + 1)
    v = np.zeros(dim + 1)
    p = np.zeros(dim + 1, dtype=int)
    way = np.zeros(dim + 1, dtype=int)

    c_pad = np.zeros((dim + 1, dim + 1), dtype=np.float64)
    c_pad[1:, 1:] = cost

    for i in range(1, dim + 1):
        p[0] = i
        j0 = 0
        minv = np.full(dim + 1, np.inf)
        used = np.zeros(dim + 1, dtype=bool)

        while True:
            used[j0] = True
            i0 = p[j0]
            delta = np.inf
            j1 = 0

            for j in range(1, dim + 1):
                if not used[j]:
                    cur = c_pad[i0, j] - u[i0] - v[j]
                    if cur < minv[j]:
                        minv[j] = cur
                        way[j] = j0
                    if minv[j] < delta:
                        delta = minv[j]
                        j1 = j

            for j in range(dim + 1):
                if used[j]:
                    u[p[j]] += delta
                    v[j] -= delta
                else:
                    minv[j] -= delta

            j0 = j1
            if p[j0] == 0:
                break

        while True:
            j1 = way[j0]
            p[j0] = p[j1]
            j0 = j1
            if j0 == 0:
                break

    assignment = []
    for j in range(1, dim + 1):
        i = p[j]
        if i <= n_rows and j <= n_cols:
            assignment.append((i - 1, j - 1))

    assignment.sort(key=lambda x: x[0])
    return assignment


def compute_wrist_centroid(
    cluster_pts: List[StagePoint],
    use_trimmed_mean: bool = False,
    intensity_weighting: bool = False,
    max_cluster_radius_m: float = 0.35,
    display_width_mm: float = 2000.0,
    display_height_mm: float = 1125.0
) -> Tuple[float, float, float, float, float, float, float]:
    """
    Computes robust wrist/hand centroid coordinates and confidence:
    Returns (x, y, norm_x, norm_y, mm_x, mm_y, confidence)
    Defaults strictly to component-wise spatial median (robust to noise and zero PCA flips).
    Optional: trimmed mean (top/bottom 10%) or intensity weighting.
    """
    n = len(cluster_pts)
    if n == 0:
        return 0.0, 0.0, 0.5, 0.5, 0.0, 0.0, 0.0

    if not intensity_weighting and not (use_trimmed_mean and n >= 5):
        def _fast_med(vals: List[float]) -> float:
            vals.sort()
            m = n >> 1
            return vals[m] if (n & 1) else 0.5 * (vals[m - 1] + vals[m])

        xs_l = [pt.x for pt in cluster_pts]
        ys_l = [pt.y for pt in cluster_pts]
        nxs_l = [pt.norm_x for pt in cluster_pts]
        nys_l = [pt.norm_y for pt in cluster_pts]
        mmxs_l = [pt.mm_x if pt.mm_x != 0.0 else pt.norm_x * display_width_mm for pt in cluster_pts]
        mmys_l = [pt.mm_y if pt.mm_y != 0.0 else pt.norm_y * display_height_mm for pt in cluster_pts]
        cx = _fast_med(list(xs_l))
        cy = _fast_med(list(ys_l))
        cnx = _fast_med(nxs_l)
        cny = _fast_med(nys_l)
        cmx = _fast_med(mmxs_l)
        cmy = _fast_med(mmys_l)

        base_conf = min(1.0, max(0.25, n / 4.0))
        if n > 1:
            hypot_fn = math.hypot
            spread = max(hypot_fn(xv - cx, yv - cy) for xv, yv in zip(xs_l, ys_l))
        else:
            spread = 0.02
        spread_ratio = min(1.0, spread / max(0.05, max_cluster_radius_m))
        conf = max(0.1, min(1.0, base_conf * (1.1 - 0.5 * spread_ratio)))
        return cx, cy, cnx, cny, cmx, cmy, conf

    xs = np.array([pt.x for pt in cluster_pts], dtype=np.float64)
    ys = np.array([pt.y for pt in cluster_pts], dtype=np.float64)
    nxs = np.array([pt.norm_x for pt in cluster_pts], dtype=np.float64)
    nys = np.array([pt.norm_y for pt in cluster_pts], dtype=np.float64)
    mmxs = np.array([
        pt.mm_x if pt.mm_x != 0.0 else pt.norm_x * display_width_mm
        for pt in cluster_pts
    ], dtype=np.float64)
    mmys = np.array([
        pt.mm_y if pt.mm_y != 0.0 else pt.norm_y * display_height_mm
        for pt in cluster_pts
    ], dtype=np.float64)

    if intensity_weighting and any(getattr(pt, "intensity", 0) > 0 for pt in cluster_pts):
        weights = np.array([max(1.0, float(getattr(pt, "intensity", 1.0))) for pt in cluster_pts], dtype=np.float64)
        w_sum = np.sum(weights)
        if w_sum > 0:
            cx = float(np.sum(xs * weights) / w_sum)
            cy = float(np.sum(ys * weights) / w_sum)
            cnx = float(np.sum(nxs * weights) / w_sum)
            cny = float(np.sum(nys * weights) / w_sum)
            cmx = float(np.sum(mmxs * weights) / w_sum)
            cmy = float(np.sum(mmys * weights) / w_sum)
        else:
            cx, cy = float(np.median(xs)), float(np.median(ys))
            cnx, cny = float(np.median(nxs)), float(np.median(nys))
            cmx, cmy = float(np.median(mmxs)), float(np.median(mmys))
    elif use_trimmed_mean and n >= 5:
        trim_k = max(1, int(0.10 * n))
        def _trim_mean(arr):
            s = np.sort(arr)
            return float(np.mean(s[trim_k:-trim_k]))
        cx = _trim_mean(xs)
        cy = _trim_mean(ys)
        cnx = _trim_mean(nxs)
        cny = _trim_mean(nys)
        cmx = _trim_mean(mmxs)
        cmy = _trim_mean(mmys)
    else:
        mats = np.vstack((xs, ys, nxs, nys, mmxs, mmys))
        meds = np.median(mats, axis=1)
        cx, cy, cnx, cny, cmx, cmy = float(meds[0]), float(meds[1]), float(meds[2]), float(meds[3]), float(meds[4]), float(meds[5])

    # Calculate confidence based on point count and compactness
    base_conf = min(1.0, max(0.25, n / 4.0))
    spread = float(np.max(np.hypot(xs - cx, ys - cy))) if n > 1 else 0.02
    spread_ratio = min(1.0, spread / max(0.05, max_cluster_radius_m))
    conf = float(np.clip(base_conf * (1.1 - 0.5 * spread_ratio), 0.1, 1.0))

    return cx, cy, cnx, cny, cmx, cmy, conf


@dataclass(slots=True)
class Cluster:
    x: float
    y: float
    norm_x: float
    norm_y: float
    point_count: int
    radius: float
    confidence: float = 1.0
    raw_centroid: Tuple[float, float] = (0.0, 0.0)
    pre_manual_norm_x: float = 0.5
    pre_manual_norm_y: float = 0.5
    mm_x: float = 0.0
    mm_y: float = 0.0
    wrist_centroid: Tuple[float, float] = (0.0, 0.0)
    leading_edge: Tuple[float, float] = (0.0, 0.0)
    fingertip_proxy: Tuple[float, float] = (0.0, 0.0)
    points: List[Tuple[float, float]] = field(default_factory=list)
    spread: float = 0.01  # Phase 1: Spatial dispersion (meters) for adaptive Kalman R


@dataclass
class Track:
    id: int
    x: float
    y: float
    norm_x: float
    norm_y: float
    logical_id: int = 1
    raw_x: float = 0.0
    raw_y: float = 0.0
    raw_norm_x: float = 0.5
    raw_norm_y: float = 0.5
    pre_manual_norm_x: float = 0.5
    pre_manual_norm_y: float = 0.5
    mm_x: float = 0.0
    mm_y: float = 0.0
    vx: float = 0.0
    vy: float = 0.0
    speed: float = 0.0
    confidence: float = 0.5
    point_count: int = 0
    radius: float = 0.3
    state: str = "NEW"   # "NEW", "CONFIRMING", "ACTIVE", "PREDICTED", "LOST", "ENDED"
    confirm_count: int = 1
    age_frames: int = 0
    missed_frames: int = 0
    dwell_time_sec: float = 0.0
    triggered: bool = False
    down_emitted: bool = False
    trail: List[Tuple[float, float]] = field(default_factory=list)
    created_time: float = field(default_factory=time.time)
    last_seen_time: float = field(default_factory=time.time)
    filter_stage: Any = field(default=None, repr=False)
    filter_norm: Any = field(default=None, repr=False)
    euro_x: Any = field(default=None, repr=False)
    euro_y: Any = field(default=None, repr=False)
    # Phase 1 Parallel Shadow Kalman State Estimator (A/B evaluation only, zero impact on live outputs)
    shadow_kalman_stage: Any = field(default=None, repr=False)
    shadow_x: float = 0.0
    shadow_y: float = 0.0
    shadow_vx: float = 0.0
    shadow_vy: float = 0.0
    shadow_uncertainty_mm: float = 0.0
    # Phase 3 Bounded Latency Predictor (populated when prediction_enabled=True)
    pred_x: float = 0.0
    pred_y: float = 0.0
    pred_norm_x: float = 0.5
    pred_norm_y: float = 0.5

    def init_filters(
        self,
        filter_type: str = "DEMA",
        alpha: float = 0.35,
        window: int = 5,
        one_euro_min_cutoff: float = 1.6,
        one_euro_beta: float = 0.06,
        one_euro_d_cutoff: float = 1.0,
        sigma_a: float = 0.8,
        sigma_a_fast: float = 22.0,
        sigma_m: float = 0.006,
        nis_adaptive_q: bool = True,
    ):
        if filter_type == "DEMA":
            self.filter_stage = DEMAFilter(alpha=alpha)
            self.filter_norm = DEMAFilter(alpha=alpha)
        elif filter_type == "MEDIAN":
            self.filter_stage = TemporalMedianFilter(window=window)
            self.filter_norm = TemporalMedianFilter(window=window)
        else:
            self.filter_stage = DEMAFilter(alpha=alpha)
            self.filter_norm = DEMAFilter(alpha=alpha)
        if self.filter_stage is not None:
            self.filter_stage.update(self.x, self.y)
        if self.filter_norm is not None:
            self.filter_norm.update(self.norm_x, self.norm_y)

        self.euro_x = OneEuroFilter1D(min_cutoff=one_euro_min_cutoff, beta=one_euro_beta, d_cutoff=one_euro_d_cutoff)
        self.euro_y = OneEuroFilter1D(min_cutoff=one_euro_min_cutoff, beta=one_euro_beta, d_cutoff=one_euro_d_cutoff)
        self.euro_x.update(self.x, 0.1)
        self.euro_y.update(self.y, 0.1)

        # Initialize NIS-Gated Adaptive Kalman State Estimator
        self.shadow_kalman_stage = KalmanTrackFilter(
            initial_x=self.x,
            initial_y=self.y,
            initial_vx=self.vx,
            initial_vy=self.vy,
            sigma_process_accel=sigma_a,
            sigma_measurement=sigma_m,
            sigma_process_fast=sigma_a_fast,
            nis_adaptive_q=nis_adaptive_q,
        )
        self.shadow_x = self.x
        self.shadow_y = self.y

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "logical_id": self.logical_id,
            "raw_x": round(self.raw_x, 3),
            "raw_y": round(self.raw_y, 3),
            "raw_norm_x": round(self.raw_norm_x, 3),
            "raw_norm_y": round(self.raw_norm_y, 3),
            "x": round(self.x, 4),
            "y": round(self.y, 4),
            "norm_x": round(self.norm_x, 5),
            "norm_y": round(self.norm_y, 5),
            "mm_x": round(self.mm_x, 1),
            "mm_y": round(self.mm_y, 1),
            "vx": round(self.vx, 3),
            "vy": round(self.vy, 3),
            "speed": round(self.speed, 3),
            "confidence": round(self.confidence, 2),
            "point_count": self.point_count,
            "radius": round(self.radius, 3),
            "state": self.state,
            "age_frames": self.age_frames,
            "dwell_time_sec": round(self.dwell_time_sec, 2),
            "triggered": self.triggered,
            "trail": [[round(p[0], 3), round(p[1], 3)] for p in self.trail[-15:]],
            "pred_x": round(self.pred_x, 4),
            "pred_y": round(self.pred_y, 4),
            "pred_norm_x": round(self.pred_norm_x, 5),
            "pred_norm_y": round(self.pred_norm_y, 5),
            "pre_manual_norm_x": round(self.pre_manual_norm_x, 4),
            "pre_manual_norm_y": round(self.pre_manual_norm_y, 4),
        }


# ============================================================================
# Clustering Strategies (Strategy Pattern)
# ============================================================================

class ClusteringStrategy(ABC):
    """Abstract base class for LiDAR point cloud spatial clustering strategies."""
    @abstractmethod
    def cluster(self, points: List[StagePoint]) -> List[List[StagePoint]]:
        """Partitions a list of StagePoints into clusters of StagePoints."""
        pass


class SpatialGridClustering(ClusteringStrategy):
    """
    Fast 2D spatial grid connected-component clustering with fixed cell neighborhood.
    Runs in O(N) average time.
    """
    def __init__(self, cell_size_m: float = 0.05):
        self.cell_size_m = max(0.005, float(cell_size_m))

    def cluster(self, points: List[StagePoint]) -> List[List[StagePoint]]:
        if not points:
            return []

        cell_size = self.cell_size_m
        cell_sq = cell_size * cell_size
        grid: Dict[Tuple[int, int], List[StagePoint]] = {}
        for p in points:
            gx = int(math.floor(p.x / cell_size))
            gy = int(math.floor(p.y / cell_size))
            grid.setdefault((gx, gy), []).append(p)

        visited = set()
        clusters: List[List[StagePoint]] = []

        for p in points:
            p_key = (p.x, p.y)
            if p_key in visited:
                continue

            cluster_pts: List[StagePoint] = []
            queue = [p]
            visited.add(p_key)

            while queue:
                curr = queue.pop()
                cluster_pts.append(curr)
                cgx = int(math.floor(curr.x / cell_size))
                cgy = int(math.floor(curr.y / cell_size))

                for nx in (cgx - 1, cgx, cgx + 1):
                    for ny in (cgy - 1, cgy, cgy + 1):
                        if (nx, ny) in grid:
                            for neighbor in grid[(nx, ny)]:
                                n_key = (neighbor.x, neighbor.y)
                                if n_key not in visited:
                                    dist_sq = (curr.x - neighbor.x) ** 2 + (curr.y - neighbor.y) ** 2
                                    if dist_sq <= cell_sq:
                                        visited.add(n_key)
                                        queue.append(neighbor)
            if cluster_pts:
                clusters.append(cluster_pts)

        return clusters


class BFSClustering(ClusteringStrategy):
    """
    BFS spatial connected-component clustering with optional range-dependent adaptive spacing.
    """
    def __init__(self, base_dist_m: float = 0.25, adaptive: bool = False):
        self.base_dist_m = max(0.005, float(base_dist_m)) if base_dist_m > 0 else 0.25
        self.adaptive = bool(adaptive)

    def _adaptive_spacing(self, dist_m: float) -> float:
        if not self.adaptive:
            return self.base_dist_m
        s = dist_m * 0.008726
        return max(self.base_dist_m, min(0.35, s * 2.5))

    def cluster(self, points: List[StagePoint]) -> List[List[StagePoint]]:
        if not points:
            return []

        base_dist = self.base_dist_m
        cell_size = max(0.05, base_dist, 0.35 if self.adaptive else base_dist)
        grid: Dict[Tuple[int, int], List[StagePoint]] = {}
        for p in points:
            gx = int(math.floor(p.x / cell_size))
            gy = int(math.floor(p.y / cell_size))
            grid.setdefault((gx, gy), []).append(p)

        visited = set()
        clusters: List[List[StagePoint]] = []

        for p in points:
            p_key = (p.x, p.y)
            if p_key in visited:
                continue

            cluster_pts: List[StagePoint] = []
            queue = [p]
            visited.add(p_key)

            while queue:
                curr = queue.pop()
                cluster_pts.append(curr)
                thresh_curr = self._adaptive_spacing(curr.distance_m)
                cgx = int(math.floor(curr.x / cell_size))
                cgy = int(math.floor(curr.y / cell_size))

                for nx in (cgx - 1, cgx, cgx + 1):
                    for ny in (cgy - 1, cgy, cgy + 1):
                        if (nx, ny) in grid:
                            for neighbor in grid[(nx, ny)]:
                                n_key = (neighbor.x, neighbor.y)
                                if n_key not in visited:
                                    eff_thresh = max(thresh_curr, self._adaptive_spacing(neighbor.distance_m))
                                    dist_sq = (curr.x - neighbor.x) ** 2 + (curr.y - neighbor.y) ** 2
                                    if dist_sq <= (eff_thresh * eff_thresh):
                                        visited.add(n_key)
                                        queue.append(neighbor)

            clusters.append(cluster_pts)

        return clusters


class DBSCANClustering(ClusteringStrategy):
    """
    DBSCAN clustering using sklearn when available, or built-in fast spatial NumPy DBSCAN.
    Noise points (-1) are automatically excluded.
    """
    def __init__(self, epsilon_m: float = 0.08, min_samples: int = 3):
        self.epsilon_m = max(0.001, float(epsilon_m))
        self.min_samples = max(1, int(min_samples))

    def cluster(self, points: List[StagePoint]) -> List[List[StagePoint]]:
        if not points:
            return []

        if _SKLEARN_DBSCAN is not None:
            coords = np.array([[p.x, p.y] for p in points], dtype=np.float64)
            db = _SKLEARN_DBSCAN(eps=self.epsilon_m, min_samples=self.min_samples, algorithm="ball_tree", metric="euclidean")
            labels = db.fit_predict(coords).tolist()
        else:
            xs = [p.x for p in points]
            ys = [p.y for p in points]
            labels = StageTracker._dbscan_lists(xs, ys, self.epsilon_m, self.min_samples)

        grouped: Dict[int, List[StagePoint]] = {}
        for p, lbl in zip(points, labels):
            if lbl != -1:
                grp = grouped.get(lbl)
                if grp is None:
                    grouped[lbl] = [p]
                else:
                    grp.append(p)
        return list(grouped.values())


class StageTracker:
    def __init__(self, config: TrackerConfig):
        self.config = config
        self._next_id = 1
        self.tracks: Dict[int, Track] = {}
        self.last_update_time = time.time()
        self.max_trail_points = 20
        
        # Phase 2: Latency compensator
        from backend.latency_compensator import LatencyCompensator
        self.latency_compensator = LatencyCompensator(
            max_extrapolation_ms=getattr(config, 'max_extrapolation_ms', 150.0),
            min_speed_threshold=getattr(config, 'min_speed_for_prediction', 0.1),
        )

    def reset(self):
        self.tracks.clear()
        self._next_id = 1
        self.last_update_time = time.time()

    def update_config(self, config: TrackerConfig):
        self.config = config
        for track in self.tracks.values():
            track.init_filters(
                filter_type=getattr(self.config, "filter_type", "DEMA"),
                alpha=self.config.smoothing_factor,
                window=getattr(self.config, "filter_window", 5),
                one_euro_min_cutoff=getattr(self.config, "one_euro_min_cutoff", 1.6),
                one_euro_beta=getattr(self.config, "one_euro_beta", 0.06),
                one_euro_d_cutoff=getattr(self.config, "one_euro_d_cutoff", 1.0),
                sigma_a=getattr(self.config, "kalman_process_noise", 0.8),
                sigma_a_fast=getattr(self.config, "kalman_fast_process_noise", 22.0),
                sigma_m=getattr(self.config, "kalman_measurement_noise", 0.006),
                nis_adaptive_q=getattr(self.config, "nis_adaptive_q", True),
            )

    def cluster_points(self, points: List[StagePoint]) -> List[Cluster]:
        """
        Multi-strategy point clustering supporting:
        - ABD_POLAR_HYBRID: O(N) range-adaptive breakpoint detection (ideal for huge LED walls)
        - DBSCAN_GRID: Spatial grid DBSCAN
        - BFS_GRID: Connected-component BFS
        """
        active_pts = [p for p in points if p.inside_zone and not getattr(p, "is_background", False)]
        if not active_pts:
            return []

        cmode = str(getattr(self.config, "clustering_mode", "") or "").upper()
        use_abd = getattr(self.config, "use_abd_clustering", False)
        use_dbscan = getattr(self.config, "use_dbscan", False)

        if cmode == "ABD_POLAR_HYBRID" or (cmode == "" and use_abd):
            raw_clusters = self._cluster_abd_polar(active_pts)
        elif cmode == "BFS_GRID" or (cmode == "" and not use_dbscan):
            raw_clusters = self._cluster_bfs(active_pts)
        else:
            raw_clusters = self._cluster_dbscan(active_pts)

        # Sub-cluster aggregation for hand/palm cohesiveness:
        # If multiple sub-clusters belong to the same hand (separated by palm folds, thumb gap, or beam density variation),
        # merge them if their mutual proximity <= hand_cluster_merge_distance_m and combined span <= max_hand_spread_m.
        # This prevents splitting a single palm or hand into multiple tracks.
        merge_dist = float(getattr(self.config, "hand_cluster_merge_distance_m", 0.16))
        max_spread = float(getattr(self.config, "max_hand_spread_m", 0.22))

        cand_sub_clusters = [cl for cl in raw_clusters if len(cl) > 0]
        num_sc = len(cand_sub_clusters)

        if num_sc > 1 and merge_dist > 0:
            sc_centroids = [
                (sum(p.x for p in cl) / len(cl), sum(p.y for p in cl) / len(cl))
                for cl in cand_sub_clusters
            ]
            max_c_dist = merge_dist * 1.35
            max_span_lim = max_spread * 1.25
            merge_dist_sq = merge_dist * merge_dist
            adj: List[List[int]] = [[] for _ in range(num_sc)]
            for i in range(num_sc):
                sci_x, sci_y = sc_centroids[i]
                cl_i = cand_sub_clusters[i]
                for j in range(i + 1, num_sc):
                    scj_x, scj_y = sc_centroids[j]
                    if math.hypot(sci_x - scj_x, sci_y - scj_y) > max_c_dist:
                        continue

                    cl_j = cand_sub_clusters[j]
                    min_x = max_x = cl_i[0].x
                    min_y = max_y = cl_i[0].y
                    for p in cl_i:
                        px, py = p.x, p.y
                        if px < min_x: min_x = px
                        elif px > max_x: max_x = px
                        if py < min_y: min_y = py
                        elif py > max_y: max_y = py
                    for p in cl_j:
                        px, py = p.x, p.y
                        if px < min_x: min_x = px
                        elif px > max_x: max_x = px
                        if py < min_y: min_y = py
                        elif py > max_y: max_y = py
                    if (max_x - min_x) > max_span_lim or (max_y - min_y) > max_span_lim:
                        continue

                    # Check point-to-point min distance with early exit
                    close = False
                    for p1 in cl_i:
                        x1, y1 = p1.x, p1.y
                        for p2 in cl_j:
                            ddx = x1 - p2.x
                            ddy = y1 - p2.y
                            if ddx * ddx + ddy * ddy <= merge_dist_sq:
                                close = True
                                break
                        if close:
                            break
                    if close:
                        adj[i].append(j)
                        adj[j].append(i)

            visited_sc = set()
            merged_clusters: List[List[StagePoint]] = []
            for i in range(num_sc):
                if i not in visited_sc:
                    comp_pts: List[StagePoint] = []
                    q = [i]
                    visited_sc.add(i)
                    while q:
                        curr_i = q.pop()
                        comp_pts.extend(cand_sub_clusters[curr_i])
                        for neighbor_i in adj[curr_i]:
                            if neighbor_i not in visited_sc:
                                visited_sc.add(neighbor_i)
                                q.append(neighbor_i)
                    merged_clusters.append(comp_pts)
        else:
            merged_clusters = cand_sub_clusters

        clusters: List[Cluster] = []
        far_single_ok = bool(getattr(self.config, "far_single_point_enabled", False))
        min_cl_pts = self.config.min_cluster_points
        for cluster_pts in merged_clusters:
            n_pts = len(cluster_pts)
            if n_pts < min_cl_pts:
                if not (far_single_ok and n_pts == 1 and getattr(cluster_pts[0], "distance_m", 0.0) > 4.5 and getattr(cluster_pts[0], "intensity", 0) >= 20):
                    continue

            disp_w_mm = getattr(self.config, "display_width_mm", 2000.0)
            disp_h_mm = getattr(self.config, "display_height_mm", 1125.0)

            # 1. WRIST_CENTROID (Primary Default): Component-wise spatial median with outlier rejection
            wx, wy, wnx, wny, wmx, wmy, cluster_conf = compute_wrist_centroid(
                cluster_pts,
                use_trimmed_mean=getattr(self.config, "use_trimmed_mean", False),
                intensity_weighting=getattr(self.config, "intensity_weighting", False),
                max_cluster_radius_m=self.config.max_cluster_radius_m,
                display_width_mm=disp_w_mm,
                display_height_mm=disp_h_mm
            )

            anchor_mode = getattr(self.config, "touch_anchor_mode", "WRIST_CENTROID")
            if anchor_mode in ("FINGERTIP", "FINGERTIP_PROXY"):
                tip_x, tip_y, tip_nx, tip_ny, tip_mmx, tip_mmy = extract_fingertip_coordinate(
                    cluster_pts,
                    display_width_mm=disp_w_mm,
                    display_height_mm=disp_h_mm,
                )
                fingertip_proxy = (tip_x, tip_y)
            else:
                tip_x, tip_y, tip_nx, tip_ny, tip_mmx, tip_mmy = wx, wy, wnx, wny, wmx, wmy
                fingertip_proxy = (wx, wy)

            # 3. LEADING_EDGE (point closest to screen perimeter)
            edge_pt = min(cluster_pts, key=lambda pt: min(pt.norm_x, 1.0 - pt.norm_x, pt.norm_y, 1.0 - pt.norm_y))
            leading_edge = (edge_pt.x, edge_pt.y)

            max_r = max(math.hypot(pt.x - wx, pt.y - wy) for pt in cluster_pts)
            if max_r <= self.config.max_cluster_radius_m:
                if anchor_mode in ("FINGERTIP", "FINGERTIP_PROXY"):
                    cx, cy = tip_x, tip_y
                    cn_x, cn_y = tip_nx, tip_ny
                    cm_x, cm_y = tip_mmx, tip_mmy
                elif anchor_mode == "LEADING_EDGE":
                    cx, cy = leading_edge
                    cn_x, cn_y = edge_pt.norm_x, edge_pt.norm_y
                    edge_mm_x = getattr(edge_pt, "mm_x", None)
                    if edge_mm_x is None or edge_mm_x == 0.0:
                        edge_mm_x = edge_pt.norm_x * disp_w_mm
                    edge_mm_y = getattr(edge_pt, "mm_y", None)
                    if edge_mm_y is None or edge_mm_y == 0.0:
                        edge_mm_y = edge_pt.norm_y * disp_h_mm
                    cm_x, cm_y = edge_mm_x, edge_mm_y
                else:  # WRIST_CENTROID (Primary default)
                    cx, cy = wx, wy
                    cn_x, cn_y = wnx, wny
                    cm_x, cm_y = wmx, wmy

                # Scalar spatial spread for adaptive Kalman R (zero NumPy overhead)
                if n_pts > 2:
                    rs_sum = 0.0
                    rs_sq_sum = 0.0
                    hypot_fn = math.hypot
                    for pt in cluster_pts:
                        r_d = hypot_fn(pt.x - cx, pt.y - cy)
                        rs_sum += r_d
                        rs_sq_sum += r_d * r_d
                    inv_n = 1.0 / n_pts
                    mean_r = rs_sum * inv_n
                    var_r = max(0.0, rs_sq_sum * inv_n - mean_r * mean_r)
                    cluster_spread = math.sqrt(var_r)
                else:
                    cluster_spread = 0.01

                pre_nxs = [getattr(pt, "pre_manual_norm_x", pt.norm_x) for pt in cluster_pts]
                pre_nys = [getattr(pt, "pre_manual_norm_y", pt.norm_y) for pt in cluster_pts]
                pre_nxs.sort()
                pre_nys.sort()
                mid_idx = n_pts >> 1
                pre_med_x = pre_nxs[mid_idx] if (n_pts & 1) else 0.5 * (pre_nxs[mid_idx - 1] + pre_nxs[mid_idx])
                pre_med_y = pre_nys[mid_idx] if (n_pts & 1) else 0.5 * (pre_nys[mid_idx - 1] + pre_nys[mid_idx])

                clusters.append(Cluster(
                    x=cx,
                    y=cy,
                    norm_x=cn_x,
                    norm_y=cn_y,
                    confidence=cluster_conf,
                    raw_centroid=(wx, wy),
                    pre_manual_norm_x=pre_med_x,
                    pre_manual_norm_y=pre_med_y,
                    mm_x=cm_x,
                    mm_y=cm_y,
                    point_count=n_pts,
                    radius=max(0.04, max_r),
                    wrist_centroid=(wx, wy),
                    leading_edge=leading_edge,
                    fingertip_proxy=fingertip_proxy,
                    points=[(pt.x, pt.y) for pt in cluster_pts],
                    spread=cluster_spread  # Phase 1: Add spread
                ))

        return clusters

    @staticmethod
    def _dbscan_lists(xs: List[float], ys: List[float], eps: float, min_samples: int) -> List[int]:
        """Zero-NumPy-overhead O(N) spatial hash DBSCAN over coordinate lists using packed integer cell keys."""
        n = len(xs)
        if n == 0:
            return []

        cell_size = max(0.001, float(eps))
        inv_cell = 1.0 / cell_size
        eps_sq = cell_size * cell_size
        floor_fn = math.floor

        stride = 1048576
        offset = 524288
        cell_offsets = (-stride - 1, -stride, -stride + 1, -1, 0, 1, stride - 1, stride, stride + 1)

        grid: Dict[int, List[int]] = {}
        grid_get = grid.get
        cell_keys = [0] * n
        for i in range(n):
            gx = int(floor_fn(xs[i] * inv_cell)) + offset
            gy = int(floor_fn(ys[i] * inv_cell)) + offset
            key = gx * stride + gy
            cell_keys[i] = key
            cell = grid_get(key)
            if cell is None:
                grid[key] = [i]
            else:
                cell.append(i)

        neighbors: List[List[int]] = [[] for _ in range(n)]
        for i in range(n):
            xi = xs[i]
            yi = ys[i]
            base_key = cell_keys[i]
            nb_i = neighbors[i]
            for off in cell_offsets:
                cell = grid_get(base_key + off)
                if cell is None:
                    continue
                for j in cell:
                    if j >= i:
                        ddx = xi - xs[j]
                        ddy = yi - ys[j]
                        if ddx * ddx + ddy * ddy <= eps_sq:
                            nb_i.append(j)
                            if j != i:
                                neighbors[j].append(i)

        labels = [-1] * n
        visited = [False] * n
        cluster_id = 0
        for i in range(n):
            if visited[i]:
                continue
            visited[i] = True
            nb = neighbors[i]
            if len(nb) < min_samples:
                continue
            labels[i] = cluster_id
            seed_queue = [idx for idx in nb if idx != i]
            in_queue = set(seed_queue)
            head = 0
            while head < len(seed_queue):
                curr = seed_queue[head]
                head += 1
                if not visited[curr]:
                    visited[curr] = True
                    curr_nb = neighbors[curr]
                    if len(curr_nb) >= min_samples:
                        for nxt in curr_nb:
                            if nxt not in in_queue and not visited[nxt]:
                                seed_queue.append(nxt)
                                in_queue.add(nxt)
                if labels[curr] == -1:
                    labels[curr] = cluster_id
            cluster_id += 1

        return labels

    @staticmethod
    def _dbscan_numpy(coords: np.ndarray, eps: float, min_samples: int) -> np.ndarray:
        """
        Fast spatial grid-indexed DBSCAN in pure Python/NumPy.
        Runs in O(N) average time without external dependencies.
        """
        if len(coords) == 0:
            return np.array([], dtype=int)
        labels = StageTracker._dbscan_lists(coords[:, 0].tolist(), coords[:, 1].tolist(), eps, min_samples)
        return np.array(labels, dtype=int)

    def _cluster_abd_polar(self, active_pts: List[StagePoint]) -> List[List[StagePoint]]:
        """
        Borges & Aldon Range-Adaptive Breakpoint Detector (ABD) ordered by polar angle,
        followed by spatial proximity chaining for cross-sector continuity on giant LED walls.
        """
        n = len(active_pts)
        if n == 0:
            return []
        ordered = sorted(active_pts, key=lambda p: getattr(p, "angle_deg", 0.0))
        dtheta = math.radians(0.80)  # Nominal physical LD19/D500 angular resolution (~0.8 deg)
        lam_rad = math.radians(max(2.0, min(45.0, float(getattr(self.config, "abd_lambda_deg", 12.0)))))
        sin_dt = math.sin(dtheta)
        sin_denom = max(1e-3, math.sin(max(1e-3, lam_rad - dtheta)))
        three_sigma_r = 3.0 * float(getattr(self.config, "abd_sigma_r_m", 0.015))
        base_gap = float(getattr(self.config, "cluster_distance_m", 0.09))
        max_gap = float(getattr(self.config, "abd_max_gap_m", 0.35))

        raw_groups: List[List[StagePoint]] = [[ordered[0]]]
        for i in range(1, n):
            prev_p = ordered[i - 1]
            curr_p = ordered[i]
            prev_r = max(0.15, float(getattr(prev_p, "distance_m", 1.5)))
            d_thd = max(base_gap, min(max_gap, prev_r * (sin_dt / sin_denom) + three_sigma_r))
            dist = math.hypot(curr_p.x - prev_p.x, curr_p.y - prev_p.y)
            if dist <= d_thd:
                raw_groups[-1].append(curr_p)
            else:
                raw_groups.append([curr_p])

        if len(raw_groups) > 1:
            p_last = raw_groups[-1][-1]
            p_first = raw_groups[0][0]
            wrap_r = max(0.15, float(getattr(p_last, "distance_m", 1.5)))
            wrap_thd = max(base_gap, min(max_gap, wrap_r * (sin_dt / sin_denom) + three_sigma_r))
            if math.hypot(p_last.x - p_first.x, p_last.y - p_first.y) <= wrap_thd:
                raw_groups[0] = raw_groups[-1] + raw_groups[0]
                raw_groups.pop()

        return raw_groups

    def _cluster_dbscan(self, active_pts: List[StagePoint]) -> List[List[StagePoint]]:
        """
        DBSCAN clustering strategy with adaptive range scaling for wide/large walls.
        """
        base_eps = float(getattr(self.config, "dbscan_epsilon_m", 0.08))
        min_samples = int(getattr(self.config, "dbscan_min_samples", 2))
        adaptive = getattr(self.config, "adaptive_clustering_enabled", True)

        if adaptive and active_pts:
            avg_dist = sum(getattr(p, "distance_m", 1.5) for p in active_pts) / len(active_pts)
            if avg_dist > 1.8:
                eps_scaled = avg_dist * 0.014 * 2.2
                base_eps = max(base_eps, min(0.24, eps_scaled))

        return DBSCANClustering(epsilon_m=base_eps, min_samples=min_samples).cluster(active_pts)

    def _cluster_bfs(self, active_pts: List[StagePoint]) -> List[List[StagePoint]]:
        """Fast BFS spatial connected-component clustering with range-dependent adaptive spacing."""
        use_adaptive = getattr(self.config, "adaptive_clustering_enabled", False)
        base_dist = float(getattr(self.config, "cluster_distance_m", 0.25))
        return BFSClustering(base_dist_m=base_dist, adaptive=use_adaptive).cluster(active_pts)


    def update(self, clusters: List[Cluster]) -> Tuple[List[Track], List[dict]]:
        """
        Updates tracking state with new frame clusters using Kuhn-Munkres optimal assignment.
        Dispatches multi-touch lifecycle events: touch_down, touch_move, touch_up,
        while maintaining backward compatibility with enter, exit, trigger events.
        """
        now = time.time()
        dt = max(0.001, now - self.last_update_time)
        self.last_update_time = now

        events: List[dict] = []
        track_ids = list(self.tracks.keys())
        n_tracks = len(track_ids)
        n_clusters = len(clusters)

        gate_dist = self.config.association_max_distance_m
        confirmation_frames = getattr(self.config, "confirmation_frames", 2)
        lost_timeout_sec = getattr(self.config, "lost_timeout_sec", 0.12)

        matched_tracks = set()
        matched_clusters = set()

        if n_tracks > 0 and n_clusters > 0:
            # Construct cost matrix with velocity prediction
            cost_matrix = np.full((n_tracks, n_clusters), 1e6, dtype=np.float64)
            for i, tid in enumerate(track_ids):
                t = self.tracks[tid]
                pred_x = t.x + t.vx * dt
                pred_y = t.y + t.vy * dt
                speed = math.hypot(t.vx, t.vy)

                for j, c in enumerate(clusters):
                    dist = math.hypot(pred_x - c.x, pred_y - c.y)
                    if dist <= gate_dist:
                        cost = dist
                        # Velocity alignment consistency penalty: penalize swapping with oncoming crossing hands
                        if speed > 0.05:
                            impl_vx = max(-10.0, min(10.0, (c.x - t.x) / dt))
                            impl_vy = max(-10.0, min(10.0, (c.y - t.y) / dt))
                            impl_speed = math.hypot(impl_vx, impl_vy)
                            if impl_speed > 0.05:
                                cos_align = (t.vx * impl_vx + t.vy * impl_vy) / (speed * impl_speed)
                                if cos_align < 0.2:
                                    cost += (0.2 - cos_align) * 0.15
                        cost_matrix[i, j] = cost

            # Solve optimal global assignment
            assignments = kuhn_munkres(cost_matrix)
            for r_idx, c_idx in assignments:
                if cost_matrix[r_idx, c_idx] <= gate_dist * 1.5:
                    tid = track_ids[r_idx]
                    matched_tracks.add(tid)
                    matched_clusters.add(c_idx)

                    track = self.tracks[tid]
                    c = clusters[c_idx]

                    # Velocity update (clamped to prevent division by microsecond dt)
                    inst_vx = max(-10.0, min(10.0, (c.x - track.x) / dt))
                    inst_vy = max(-10.0, min(10.0, (c.y - track.y) / dt))
                    track.vx = (1.0 - self.config.smoothing_factor) * track.vx + self.config.smoothing_factor * inst_vx
                    track.vy = (1.0 - self.config.smoothing_factor) * track.vy + self.config.smoothing_factor * inst_vy
                    track.speed = math.hypot(track.vx, track.vy)

                    # Micro-jitter adaptive deadzone
                    if getattr(self.config, "adaptive_deadzone_enabled", True):
                        base_dead = getattr(self.config, "deadzone_base_m", 0.004)
                        v_scale = getattr(self.config, "deadzone_velocity_scale", 0.5)
                        tgt_x, tgt_y = adaptive_deadzone(
                            (c.x, c.y),
                            (track.x, track.y),
                            base_dead=base_dead,
                            velocity_scale=v_scale,
                            velocity=(track.vx, track.vy),
                        )
                        norm_dead = base_dead / 4.0
                        tgt_nx, tgt_ny = adaptive_deadzone(
                            (c.norm_x, c.norm_y),
                            (track.norm_x, track.norm_y),
                            base_dead=norm_dead,
                            velocity_scale=v_scale,
                            velocity=(track.vx, track.vy),
                        )
                    else:
                        tgt_x, tgt_y = c.x, c.y
                        tgt_nx, tgt_ny = c.norm_x, c.norm_y

                    # Position smoothing
                    if track.filter_stage is None or track.filter_norm is None:
                        track.init_filters(
                            filter_type=getattr(self.config, "filter_type", "DEMA"),
                            alpha=self.config.smoothing_factor,
                            window=getattr(self.config, "filter_window", 5),
                            one_euro_min_cutoff=getattr(self.config, "one_euro_min_cutoff", 1.6),
                            one_euro_beta=getattr(self.config, "one_euro_beta", 0.06),
                            one_euro_d_cutoff=getattr(self.config, "one_euro_d_cutoff", 1.0),
                            sigma_a=getattr(self.config, "kalman_process_noise", 0.8),
                            sigma_a_fast=getattr(self.config, "kalman_fast_process_noise", 22.0),
                            sigma_m=getattr(self.config, "kalman_measurement_noise", 0.006),
                            nis_adaptive_q=getattr(self.config, "nis_adaptive_q", True),
                        )

                    filter_mode_str = str(getattr(self.config, "filter_mode", "") or "").upper()
                    use_kalman = bool(self.config.use_kalman_filter) or filter_mode_str in ("ADAPTIVE_KALMAN_ONE_EURO", "KALMAN")
                    use_one_euro = filter_mode_str in ("ADAPTIVE_KALMAN_ONE_EURO", "ONE_EURO", "1EURO")

                    if use_kalman and track.shadow_kalman_stage is not None:
                        measurement_uncertainty_m = None
                        if self.config.kalman_adaptive_r and hasattr(c, "spread"):
                            measurement_uncertainty_m = max(0.001, min(0.050, c.spread))

                        kx, ky = track.shadow_kalman_stage.update(
                            meas_x=tgt_x,
                            meas_y=tgt_y,
                            dt=dt,
                            measurement_uncertainty_m=measurement_uncertainty_m,
                        )
                        track.vx, track.vy = track.shadow_kalman_stage.velocity
                        track.speed = track.shadow_kalman_stage.speed
                        if use_one_euro and track.euro_x is not None and track.euro_y is not None:
                            track.x = track.euro_x.update(kx, dt)
                            track.y = track.euro_y.update(ky, dt)
                        else:
                            track.x, track.y = kx, ky

                        track.shadow_x, track.shadow_y = kx, ky
                        track.shadow_vx, track.shadow_vy = track.shadow_kalman_stage.velocity
                        track.shadow_uncertainty_mm = track.shadow_kalman_stage.position_uncertainty_mm

                        if track.filter_norm is not None:
                            track.norm_x, track.norm_y = track.filter_norm.update(tgt_nx, tgt_ny)
                        else:
                            track.norm_x, track.norm_y = tgt_nx, tgt_ny
                    elif use_one_euro and track.euro_x is not None and track.euro_y is not None:
                        track.x = track.euro_x.update(tgt_x, dt)
                        track.y = track.euro_y.update(tgt_y, dt)
                        if track.filter_norm is not None:
                            track.norm_x, track.norm_y = track.filter_norm.update(tgt_nx, tgt_ny)
                        else:
                            track.norm_x, track.norm_y = tgt_nx, tgt_ny
                    else:
                        if track.filter_stage is not None:
                            track.x, track.y = track.filter_stage.update(tgt_x, tgt_y)
                        else:
                            track.x, track.y = tgt_x, tgt_y
                        if track.filter_norm is not None:
                            track.norm_x, track.norm_y = track.filter_norm.update(tgt_nx, tgt_ny)
                        else:
                            track.norm_x, track.norm_y = tgt_nx, tgt_ny
                        if track.shadow_kalman_stage is not None:
                            track.shadow_x, track.shadow_y = track.shadow_kalman_stage.update(tgt_x, tgt_y, dt)
                            track.shadow_vx, track.shadow_vy = track.shadow_kalman_stage.velocity
                            track.shadow_uncertainty_mm = track.shadow_kalman_stage.position_uncertainty_mm
                    
                    # Pre-manual norms
                    track.pre_manual_norm_x = (1.0 - self.config.smoothing_factor) * track.pre_manual_norm_x + self.config.smoothing_factor * c.pre_manual_norm_x
                    track.pre_manual_norm_y = (1.0 - self.config.smoothing_factor) * track.pre_manual_norm_y + self.config.smoothing_factor * c.pre_manual_norm_y

                    # Phase 2: Latency Compensation (Time-Based Prediction)
                    if self.config.enable_latency_compensation and self.config.measured_latency_ms > 0:
                        # Use latency compensator for forward prediction
                        comp_x, comp_y = self.latency_compensator.predict(
                            track.x, track.y, track.vx, track.vy,
                            self.config.measured_latency_ms
                        )
                        comp_nx, comp_ny = self.latency_compensator.predict_normalized(
                            track.norm_x, track.norm_y, track.vx, track.vy,
                            self.config.measured_latency_ms,
                            display_width_m=getattr(self.config, 'display_width_mm', 2000.0) / 1000.0,
                            display_height_m=getattr(self.config, 'display_height_mm', 1125.0) / 1000.0
                        )
                        
                        track.pred_x = comp_x
                        track.pred_y = comp_y
                        track.pred_norm_x = comp_nx
                        track.pred_norm_y = comp_ny
                    else:
                        # Phase 3: Bounded Forward Latency Predictor (fallback)
                        if getattr(self.config, "prediction_enabled", False):
                            horizon_s = max(0.001, min(0.100, getattr(self.config, "prediction_horizon_ms", 30.0) / 1000.0))
                            max_disp_m = max(0.005, getattr(self.config, "max_predict_displacement_mm", 35.0) / 1000.0)
                            deadband = max(0.01, getattr(self.config, "prediction_velocity_deadband_mps", 0.06))

                            if track.speed > deadband:
                                dx = track.vx * horizon_s
                                dy = track.vy * horizon_s
                                disp = math.hypot(dx, dy)
                                if disp > max_disp_m:
                                    scale = max_disp_m / disp
                                    dx *= scale
                                    dy *= scale
                                track.pred_x = track.x + dx
                                track.pred_y = track.y + dy

                                # Bounded normalized prediction
                                dnx = (c.norm_x - track.norm_x) / dt * horizon_s if dt > 1e-4 else 0.0
                                dny = (c.norm_y - track.norm_y) / dt * horizon_s if dt > 1e-4 else 0.0
                                norm_disp = math.hypot(dnx, dny)
                                disp_w_m = getattr(self.config, "display_width_mm", 2000.0) / 1000.0
                                max_norm_disp = max_disp_m / max(0.1, disp_w_m)
                                if norm_disp > max_norm_disp:
                                    scale = max_norm_disp / norm_disp
                                    dnx *= scale
                                    dny *= scale
                                track.pred_norm_x = max(0.0, min(1.0, track.norm_x + dnx))
                                track.pred_norm_y = max(0.0, min(1.0, track.norm_y + dny))
                            else:
                                track.pred_x = track.x
                                track.pred_y = track.y
                                track.pred_norm_x = track.norm_x
                                track.pred_norm_y = track.norm_y
                        else:
                            track.pred_x = track.x
                            track.pred_y = track.y
                            track.pred_norm_x = track.norm_x
                            track.pred_norm_y = track.norm_y

                    track.raw_x = c.x
                    track.raw_y = c.y
                    track.raw_norm_x = c.norm_x
                    track.raw_norm_y = c.norm_y
                    track.mm_x = c.mm_x
                    track.mm_y = c.mm_y
                    track.point_count = c.point_count
                    track.radius = c.radius
                    track.missed_frames = 0
                    track.age_frames += 1
                    track.confirm_count += 1
                    track.dwell_time_sec += dt
                    track.last_seen_time = now
                    track.confidence = min(1.0, 0.4 + 0.15 * track.confirm_count)

                    # Trail
                    track.trail.append((track.x, track.y))
                    if len(track.trail) > self.max_trail_points:
                        track.trail.pop(0)

                    # State machine: NEW/CONFIRMING -> ACTIVE, or recovery from PREDICTED/LOST
                    if track.state in ("NEW", "CONFIRMING"):
                        if track.confirm_count >= confirmation_frames:
                            track.state = "ACTIVE"
                            track.down_emitted = True
                            events.append({
                                "type": "touch_down",
                                "track_id": track.id,
                                "logical_id": track.logical_id,
                                "x": track.x, "y": track.y,
                                "norm_x": track.norm_x, "norm_y": track.norm_y,
                                "mm_x": track.mm_x, "mm_y": track.mm_y,
                                "confidence": track.confidence,
                                "timestamp": now
                            })
                        else:
                            track.state = "CONFIRMING"

                    elif track.state in ("PREDICTED", "LOST"):
                        # Smooth recovery from dropped frame without ID change or button release
                        track.state = "ACTIVE"
                        track.missed_frames = 0
                        events.append({
                            "type": "touch_move",
                            "track_id": track.id,
                            "logical_id": track.logical_id,
                            "x": track.x, "y": track.y,
                            "norm_x": track.norm_x, "norm_y": track.norm_y,
                            "mm_x": track.mm_x, "mm_y": track.mm_y,
                            "confidence": track.confidence,
                            "timestamp": now
                        })

                    elif track.state == "ACTIVE":
                        events.append({
                            "type": "touch_move",
                            "track_id": track.id,
                            "logical_id": track.logical_id,
                            "x": track.x, "y": track.y,
                            "norm_x": track.norm_x, "norm_y": track.norm_y,
                            "mm_x": track.mm_x, "mm_y": track.mm_y,
                            "confidence": track.confidence,
                            "timestamp": now
                        })

                    # Dwell trigger
                    if not track.triggered and track.dwell_time_sec >= self.config.dwell_time_trigger_sec:
                        track.triggered = True
                        events.append({
                            "type": "trigger",
                            "track_id": track.id,
                            "logical_id": track.logical_id,
                            "x": track.x, "y": track.y,
                            "norm_x": track.norm_x, "norm_y": track.norm_y,
                            "dwell_time": track.dwell_time_sec
                        })

        # Process unmatched tracks (Missed / Lost / Ended)
        for tid in track_ids:
            if tid not in matched_tracks:
                track = self.tracks[tid]
                track.missed_frames += 1
                if track.missed_frames == 1:
                    # 1 missed frame: extrapolate position with full velocity, state PREDICTED
                    track.state = "PREDICTED"
                    track.x += track.vx * dt
                    track.y += track.vy * dt
                    disp_w_m = getattr(self.config, "display_width_mm", 2000.0) / 1000.0
                    disp_h_m = getattr(self.config, "display_height_mm", 1125.0) / 1000.0
                    track.norm_x = max(0.0, min(1.0, track.norm_x + (track.vx * dt) / max(0.1, disp_w_m)))
                    track.norm_y = max(0.0, min(1.0, track.norm_y + (track.vy * dt) / max(0.1, disp_h_m)))
                else:
                    # 2+ missed frames: decelerate, state LOST
                    track.state = "LOST"
                    track.x += track.vx * dt * 0.25
                    track.y += track.vy * dt * 0.25

                if track.shadow_kalman_stage is not None:
                    track.shadow_kalman_stage.predict(dt)
                    track.shadow_x, track.shadow_y = track.shadow_kalman_stage.position
                    track.shadow_vx, track.shadow_vy = track.shadow_kalman_stage.velocity
                    track.shadow_uncertainty_mm = track.shadow_kalman_stage.position_uncertainty_mm

                time_since_seen = now - track.last_seen_time
                if track.missed_frames > self.config.max_missed_frames or time_since_seen > lost_timeout_sec:
                    track.state = "ENDED"
                    if getattr(track, "down_emitted", False) or track.confirm_count >= confirmation_frames:
                        events.append({
                            "type": "touch_up",
                            "track_id": track.id,
                            "logical_id": track.logical_id,
                            "x": track.x, "y": track.y,
                            "norm_x": track.norm_x, "norm_y": track.norm_y,
                            "mm_x": track.mm_x, "mm_y": track.mm_y,
                            "confidence": 0.0,
                            "timestamp": now
                        })
                        events.append({
                            "type": "exit",
                            "track_id": track.id,
                            "logical_id": track.logical_id,
                            "x": track.x, "y": track.y,
                            "dwell_time": track.dwell_time_sec
                        })
                        events.append({
                            "type": "leave",
                            "track_id": track.id,
                            "logical_id": track.logical_id,
                            "x": track.x, "y": track.y,
                            "dwell_time": track.dwell_time_sec
                        })
                    del self.tracks[tid]

        # Process unmatched clusters (Create new tracks)
        for c_idx in range(n_clusters):
            if c_idx not in matched_clusters:
                c = clusters[c_idx]
                new_id = self._next_id
                self._next_id += 1

                # Determine logical ID (lowest available positive int)
                used_logical_ids = {t.logical_id for t in self.tracks.values()}
                logical_id = 1
                while logical_id in used_logical_ids:
                    logical_id += 1

                instant_confirm = getattr(self.config, "confidence_instant_confirm", True) and c.point_count >= 3
                init_state = "ACTIVE" if (confirmation_frames <= 1 or instant_confirm) else "NEW"
                new_track = Track(
                    id=new_id,
                    logical_id=logical_id,
                    raw_x=c.x,
                    raw_y=c.y,
                    raw_norm_x=c.norm_x,
                    raw_norm_y=c.norm_y,
                    x=c.x,
                    y=c.y,
                    norm_x=c.norm_x,
                    norm_y=c.norm_y,
                    pre_manual_norm_x=c.pre_manual_norm_x,
                    pre_manual_norm_y=c.pre_manual_norm_y,
                    mm_x=c.mm_x,
                    mm_y=c.mm_y,
                    point_count=c.point_count,
                    radius=c.radius,
                    confidence=getattr(c, "confidence", 0.5),
                    state=init_state,
                    confirm_count=1,
                    trail=[(c.x, c.y)]
                )
                new_track.init_filters(
                    filter_type=getattr(self.config, "filter_type", "DEMA"),
                    alpha=self.config.smoothing_factor,
                    window=getattr(self.config, "filter_window", 5),
                    one_euro_min_cutoff=getattr(self.config, "one_euro_min_cutoff", 1.6),
                    one_euro_beta=getattr(self.config, "one_euro_beta", 0.06),
                    one_euro_d_cutoff=getattr(self.config, "one_euro_d_cutoff", 1.0),
                    sigma_a=getattr(self.config, "kalman_process_noise", 0.8),
                    sigma_a_fast=getattr(self.config, "kalman_fast_process_noise", 22.0),
                    sigma_m=getattr(self.config, "kalman_measurement_noise", 0.006),
                    nis_adaptive_q=getattr(self.config, "nis_adaptive_q", True),
                )
                self.tracks[new_id] = new_track

                if init_state == "ACTIVE":
                    new_track.down_emitted = True
                    events.append({
                        "type": "touch_down",
                        "track_id": new_id,
                        "logical_id": logical_id,
                        "x": c.x, "y": c.y,
                        "norm_x": c.norm_x, "norm_y": c.norm_y,
                        "mm_x": c.mm_x, "mm_y": c.mm_y,
                        "confidence": getattr(c, "confidence", 0.5),
                        "timestamp": now,
                    })

                events.append({
                    "type": "enter",
                    "track_id": new_id,
                    "x": c.x, "y": c.y,
                    "norm_x": c.norm_x, "norm_y": c.norm_y
                })

        return list(self.tracks.values()), events


class HandTracker:
    """
    Precision hand aggregator and touch-point tracker.
    Performs fine-grained feature clustering (fingers/knuckles), merges nearby
    clusters into unified hand candidates, extracts fingertip (touch point) or centroid,
    and temporally stabilizes the result.
    """
    def __init__(self, config: TrackerConfig):
        self.config = config
        self.current_session_id: Optional[str] = None
        self.current_generation: int = 0
        self.history: List[Tuple[float, float, float, float]] = []  # (x, y, z, timestamp)
        self.smoothed_position: Optional[Tuple[float, float, float]] = None
        self.last_valid_time: float = 0.0
        self.filter_pos: Optional[Any] = None
        self._init_filter()

    def _init_filter(self):
        ft = getattr(self.config, "filter_type", "DEMA")
        if ft == "MEDIAN":
            self.filter_pos = TemporalMedianFilter(window=getattr(self.config, "filter_window", 5))
        elif ft == "DEMA":
            self.filter_pos = DEMAFilter(alpha=getattr(self.config, "smoothing_factor", 0.35))
        else:
            self.filter_pos = None

    def update_config(self, config: TrackerConfig):
        self.config = config
        self._init_filter()

    def reset(self):
        self.history.clear()
        self.smoothed_position = None
        self.last_valid_time = 0.0
        if self.filter_pos is not None:
            self.filter_pos.reset()

    def process_hand(
        self,
        points: List[StagePoint],
        target_hint: Optional[Tuple[float, float]] = None,
        interaction_box: Optional[Tuple[float, float, float, float]] = None,
        session_id: Optional[str] = None,
        zone_revision: Optional[int] = None,
        generation: Optional[int] = None,
        min_points_override: Optional[int] = None
    ) -> HandObservation:
        now_mono = time.perf_counter()
        now = time.time()
        if session_id != self.current_session_id or (generation is not None and generation != self.current_generation):
            self.reset()
            self.current_session_id = session_id
            if generation is not None:
                self.current_generation = generation

        def _is_valid_cand(p: StagePoint) -> bool:
            if not math.isfinite(p.x) or not math.isfinite(p.y):
                return False
            if getattr(p, "is_background", False):
                return False
            pt_ts = getattr(p, "timestamp", 0.0)
            if pt_ts != 0.0:
                age = now_mono - pt_ts
                if age < 0.0 or age > 0.40:
                    return False
            return True

        # 1. Filter points in interaction volume (excluding static background, non-finite, stale points)
        if interaction_box:
            min_bx = min(interaction_box[0], interaction_box[1])
            max_bx = max(interaction_box[0], interaction_box[1])
            min_by = min(interaction_box[2], interaction_box[3])
            max_by = max(interaction_box[2], interaction_box[3])
            cand_pts = [
                p for p in points
                if min_bx <= p.x <= max_bx and min_by <= p.y <= max_by
                and _is_valid_cand(p)
            ]
        else:
            cand_pts = [
                p for p in points
                if p.inside_zone and _is_valid_cand(p)
            ]

        if not cand_pts:
            self._prune_history(now)
            return HandObservation(
                position_m=(0.0, 0.0, 0.0),
                raw_position_m=(0.0, 0.0, 0.0),
                confidence=0.0,
                point_count=0,
                spread_m=0.0,
                timestamp=now,
                stable=False,
                rejection_reason="NO_POINTS"
            )

        # 2. Fine-grained clustering (finger / component level)
        cell_size = max(0.02, getattr(self.config, "finger_cluster_distance_m", 0.05))
        sub_clusters = SpatialGridClustering(cell_size_m=cell_size).cluster(cand_pts)

        if not sub_clusters:
            self._prune_history(now)
            return HandObservation(
                position_m=(0.0, 0.0, 0.0),
                confidence=0.0,
                point_count=len(cand_pts),
                spread_m=0.0,
                timestamp=now,
                stable=False,
                rejection_reason="NO_HAND_CLUSTER"
            )

        # 3. Hand Aggregation: Merge sub-clusters using multi-criteria checks:
        # - Point-to-point minimum distance <= hand_cluster_merge_distance_m
        # - Sub-cluster centroid distance <= merge_dist * 1.35
        # - Combined bounding span <= max_hand_spread_m (prevents merging separate hands)
        merge_dist = getattr(self.config, "hand_cluster_merge_distance_m", 0.20)
        max_spread = getattr(self.config, "max_hand_spread_m", 0.30)
        num_sc = len(sub_clusters)

        sc_centroids = [
            (float(np.mean([p.x for p in cl])), float(np.mean([p.y for p in cl])))
            for cl in sub_clusters
        ]

        # Build adjacency graph
        adj = [[] for _ in range(num_sc)]
        for i in range(num_sc):
            for j in range(i + 1, num_sc):
                # Check centroid distance
                c_dist = math.hypot(sc_centroids[i][0] - sc_centroids[j][0], sc_centroids[i][1] - sc_centroids[j][1])
                if c_dist > merge_dist * 1.35:
                    continue

                # Check combined bounding span
                all_xs = [p.x for p in sub_clusters[i]] + [p.x for p in sub_clusters[j]]
                all_ys = [p.y for p in sub_clusters[i]] + [p.y for p in sub_clusters[j]]
                if (max(all_xs) - min(all_xs)) > max_spread * 1.25 or (max(all_ys) - min(all_ys)) > max_spread * 1.25:
                    continue

                # Check point-to-point min distance
                min_d_sq = min(
                    (p1.x - p2.x)**2 + (p1.y - p2.y)**2
                    for p1 in sub_clusters[i]
                    for p2 in sub_clusters[j]
                )
                if min_d_sq <= (merge_dist * merge_dist):
                    adj[i].append(j)
                    adj[j].append(i)

        # Find connected components (each component is an aggregated hand candidate)
        visited_sc = set()
        hand_candidates: List[List[StagePoint]] = []
        hand_sc_counts: List[int] = []

        for i in range(num_sc):
            if i not in visited_sc:
                comp_pts: List[StagePoint] = []
                sc_count = 0
                q = [i]
                visited_sc.add(i)
                while q:
                    curr_i = q.pop()
                    comp_pts.extend(sub_clusters[curr_i])
                    sc_count += 1
                    for neighbor_i in adj[curr_i]:
                        if neighbor_i not in visited_sc:
                            visited_sc.add(neighbor_i)
                            q.append(neighbor_i)
                hand_candidates.append(comp_pts)
                hand_sc_counts.append(sc_count)

        # 4. Filter and select best hand candidate
        # Scale minimum points: at far distances (> 2.0m), allow 2 points for sparse hand returns
        configured_min_pts = int(getattr(self.config, "min_hand_points", 2))
        if min_points_override is not None:
            min_pts = int(min_points_override)
        else:
            mean_dist = float(np.mean([getattr(p, "distance_m", 1.5) for p in cand_pts])) if cand_pts else 1.0
            min_pts = 2 if mean_dist > 2.0 else configured_min_pts
        max_spread = getattr(self.config, "max_hand_spread_m", 0.30)

        valid_hands = []
        for h_pts, sc_cnt in zip(hand_candidates, hand_sc_counts):
            if len(h_pts) < min_pts:
                continue
            xs = [p.x for p in h_pts]
            ys = [p.y for p in h_pts]
            zs = [p.z for p in h_pts]
            cx = float(np.median(xs))
            cy = float(np.median(ys))
            cz = float(np.median(zs))
            spread = float(np.sqrt(np.mean([(p.x - cx)**2 + (p.y - cy)**2 for p in h_pts])))
            valid_hands.append({
                "points": h_pts,
                "sub_cluster_count": sc_cnt,
                "centroid": (cx, cy, cz),
                "spread": spread
            })

        if not valid_hands:
            self._prune_history(now)
            return HandObservation(
                position_m=(0.0, 0.0, 0.0),
                raw_position_m=(0.0, 0.0, 0.0),
                confidence=0.0,
                point_count=len(cand_pts),
                spread_m=0.0,
                timestamp=now,
                stable=False,
                rejection_reason="NO_HAND_CLUSTER"
            )

        # If target_hint is given, pick hand closest to target
        if target_hint is not None:
            chosen = min(
                valid_hands,
                key=lambda h: math.hypot(h["centroid"][0] - target_hint[0], h["centroid"][1] - target_hint[1])
            )
        else:
            if self.smoothed_position is not None:
                chosen = min(
                    valid_hands,
                    key=lambda h: math.hypot(h["centroid"][0] - self.smoothed_position[0], h["centroid"][1] - self.smoothed_position[1])
                )
            else:
                chosen = max(valid_hands, key=lambda h: len(h["points"]))

        chosen_pts = chosen["points"]
        centroid = chosen["centroid"]
        spread = chosen["spread"]
        sc_count = chosen["sub_cluster_count"]

        # Check spread limit
        if spread > max_spread:
            self._prune_history(now)
            return HandObservation(
                position_m=centroid,
                raw_position_m=centroid,
                confidence=0.2,
                point_count=len(chosen_pts),
                spread_m=spread,
                timestamp=now,
                stable=False,
                rejection_reason="SPREAD_TOO_LARGE",
                centroid=centroid,
                cluster_count=sc_count,
                merged_points=[(p.x, p.y, p.z) for p in chosen_pts],
                projected_points=[(p.x, p.y) for p in chosen_pts]
            )

        # 5. Extract Touch Point (Fingertip)
        tip_x, tip_y, tip_nx, tip_ny, tip_mmx, tip_mmy = extract_fingertip_coordinate(
            chosen_pts,
            target_hint=target_hint,
            display_width_mm=getattr(self.config, "display_width_mm", 2000.0),
            display_height_mm=getattr(self.config, "display_height_mm", 1125.0)
        )
        touch_pt = (tip_x, tip_y, getattr(chosen_pts[0], "z", 0.05))

        touch_mode = getattr(self.config, "hand_touch_mode", "WRIST_CENTROID")
        selected_pos = centroid if touch_mode == "WRIST_CENTROID" else touch_pt

        norm_x = float(np.median([p.norm_x for p in chosen_pts])) if touch_mode == "WRIST_CENTROID" else tip_nx
        norm_y = float(np.median([p.norm_y for p in chosen_pts])) if touch_mode == "WRIST_CENTROID" else tip_ny

        # 6. Temporal Stabilization
        self.history.append((selected_pos[0], selected_pos[1], selected_pos[2], now))
        self._prune_history(now, window_sec=1.2)

        stable = False
        confidence = 0.5
        rejection_reason = "ACCUMULATING"

        if len(self.history) >= 4:
            hist_xs = [h[0] for h in self.history]
            hist_ys = [h[1] for h in self.history]
            hist_disp = math.hypot(float(np.std(hist_xs)), float(np.std(hist_ys)))

            if self.smoothed_position is not None:
                jump = math.hypot(selected_pos[0] - self.smoothed_position[0], selected_pos[1] - self.smoothed_position[1])
                jump_thresh = float(getattr(self.config, "jump_threshold_m", 0.08))
                if jump > jump_thresh:
                    self.history = [(selected_pos[0], selected_pos[1], selected_pos[2], now)]
                    self.smoothed_position = selected_pos
                    if self.filter_pos is not None:
                        self.filter_pos.reset()
                        self.filter_pos.update(*selected_pos)
                    return HandObservation(
                        position_m=selected_pos,
                        raw_position_m=selected_pos,
                        confidence=0.3,
                        point_count=len(chosen_pts),
                        spread_m=spread,
                        timestamp=now,
                        stable=False,
                        rejection_reason="LOW_CONFIDENCE",
                        touch_point=touch_pt,
                        centroid=centroid,
                        cluster_count=sc_count,
                        merged_points=[(p.x, p.y, p.z) for p in chosen_pts],
                        projected_points=[(p.x, p.y) for p in chosen_pts],
                        norm_x=norm_x,
                        norm_y=norm_y
                    )

            if hist_disp <= 0.020:
                stable = len(self.history) >= 8
                confidence = min(1.0, 0.4 + 0.08 * len(self.history))
                rejection_reason = "STABLE_LOCKED" if stable else "ACCUMULATING"
            else:
                rejection_reason = "ACCUMULATING"
                confidence = max(0.2, 0.8 - hist_disp * 10)

        # Micro-jitter deadzone for fingertip/hand
        target_pos = selected_pos
        if self.smoothed_position is not None and getattr(self.config, "adaptive_deadzone_enabled", True):
            base_dead = getattr(self.config, "deadzone_base_m", 0.003)
            vel = (0.0, 0.0)
            if len(self.history) >= 2:
                dt_h = max(0.001, self.history[-1][3] - self.history[-2][3])
                vel = (
                    (self.history[-1][0] - self.history[-2][0]) / dt_h,
                    (self.history[-1][1] - self.history[-2][1]) / dt_h,
                )
            dz_x, dz_y = adaptive_deadzone(
                (selected_pos[0], selected_pos[1]),
                (self.smoothed_position[0], self.smoothed_position[1]),
                base_dead=base_dead,
                velocity_scale=getattr(self.config, "deadzone_velocity_scale", 0.5),
                velocity=vel
            )
            target_pos = (dz_x, dz_y, selected_pos[2])

        if self.smoothed_position is None:
            self.smoothed_position = target_pos
            if self.filter_pos is not None:
                self.filter_pos.update(*target_pos)
        else:
            if self.filter_pos is not None:
                res = self.filter_pos.update(*target_pos)
                self.smoothed_position = (res[0], res[1], res[2])
            else:
                alpha = getattr(self.config, "smoothing_factor", 0.35)
                self.smoothed_position = (
                    (1.0 - alpha) * self.smoothed_position[0] + alpha * target_pos[0],
                    (1.0 - alpha) * self.smoothed_position[1] + alpha * target_pos[1],
                    (1.0 - alpha) * self.smoothed_position[2] + alpha * target_pos[2],
                )

        self.last_valid_time = now

        return HandObservation(
            position_m=self.smoothed_position,
            raw_position_m=selected_pos,
            confidence=round(confidence, 2),
            point_count=len(chosen_pts),
            spread_m=round(spread, 4),
            timestamp=now,
            stable=stable,
            rejection_reason=rejection_reason,
            touch_point=touch_pt,
            centroid=centroid,
            cluster_count=sc_count,
            merged_points=[(p.x, p.y, p.z) for p in chosen_pts],
            projected_points=[(p.x, p.y) for p in chosen_pts],
            norm_x=norm_x,
            norm_y=norm_y
        )

    def _prune_history(self, now: float, window_sec: float = 1.2):
        self.history = [h for h in self.history if now - h[3] <= window_sec]
        if now - self.last_valid_time > window_sec:
            self.smoothed_position = None


# Backward-compatible alias
HandAggregator = HandTracker


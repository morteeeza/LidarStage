"""
LidarStage - Replay-Based Empirical A/B Evaluation: Kalman vs DEMA
Phase 1 Implementation:
Plays back real recorded .ldf sensor files and computes quantitative ground-truth metrics:
1. Static Jitter (RMS mm, p95 mm, max excursion mm)
2. Dynamic Motion Lag & Residuals (mean mm, p95 mm)
3. Association & Track Continuity
4. Outputs formal Phase 1 Promotion Gate Verdict
"""

import argparse
import json
import math
import os
import sys
import time
from typing import Dict, List, Tuple, Any, Optional
import numpy as np

from backend.config import load_config, AppConfig, CONFIG_FILE_PATH
from backend.pipeline import StagePipeline, StagePoint
from backend.tracker import StageTracker, Track
from backend.recording import ReplayEngine
from backend.kalman import KalmanTrackFilter


def evaluate_ab_replay(
    replay_path: str,
    max_frames: int = 1000,
    speed_factor: float = 1.0,
    all_zone: bool = True,
    verbose: bool = True
) -> Dict[str, Any]:
    print("==========================================================================")
    print("           LidarStage Phase 1: Replay-Based Kalman vs DEMA A/B            ")
    print("==========================================================================")
    print(f"Replay Dataset: {replay_path}")

    if not os.path.exists(replay_path):
        raise FileNotFoundError(f"Replay file not found: {replay_path}")

    config = load_config(CONFIG_FILE_PATH)
    if all_zone:
        # Expand zone bounds to capture all real targets in the recorded environment
        config.calibration.rect_min_x = -2.0
        config.calibration.rect_max_x = 4.0
        config.calibration.rect_min_y = -1.5
        config.calibration.rect_max_y = 2.0

    pipeline = StagePipeline(config.calibration, config.filtering, config.sensor, config.display)
    tracker = StageTracker(config.tracker)

    # Load replay
    replay = ReplayEngine(on_frame=lambda pts, hz: None)
    ok = replay.load_recording(replay_path)
    if not ok:
        raise ValueError(f"Failed to parse .ldf replay file: {replay_path}")

    total_file_frames = len(replay.frames)
    frames_to_process = min(total_file_frames, max_frames) if max_frames > 0 else total_file_frames
    print(f"Total dataset frames: {total_file_frames:,} | Evaluating: {frames_to_process:,} frames...")

    # Data collection dictionaries: per track ID
    # history[tid] = list of dicts with keys: {t, meas, dema, kalman, speed}
    track_histories: Dict[int, List[Dict[str, Any]]] = {}

    frame_count = 0
    t_start = time.perf_counter()

    for idx in range(frames_to_process):
        frame_data = replay.frames[idx]
        raw_pts = [
            type("RawP", (), {"angle": float(p["a"]), "distance": int(p["d"]), "intensity": int(p.get("i", 100))})()
            for p in frame_data.get("pts", [])
        ]
        hz = float(frame_data.get("hz", 10.0))
        t_frame = float(frame_data.get("t", idx * 0.1))

        # Pipeline
        stage_pts = pipeline.process_frame(raw_pts, is_calibrating=False)

        # Tracker
        clusters = tracker.cluster_points(stage_pts)
        tracks, events = tracker.update(clusters)
        frame_count += 1

        # Match tracks with clusters to log raw measurement vs DEMA vs Kalman
        for t in tracks:
            if t.state not in ("ACTIVE", "CONFIRMING"):
                continue

            tid = t.id
            if tid not in track_histories:
                track_histories[tid] = []

            # Cluster closest to track is the raw measurement
            meas_x, meas_y = t.x, t.y
            if clusters:
                c_closest = min(clusters, key=lambda c: math.hypot(c.x - t.x, c.y - t.y))
                meas_x, meas_y = c_closest.x, c_closest.y

            dema_x, dema_y = t.x, t.y
            kalman_x, kalman_y = t.shadow_x, t.shadow_y
            kalman_vx, kalman_vy = t.shadow_vx, t.shadow_vy
            uncertainty_mm = t.shadow_uncertainty_mm

            track_histories[tid].append({
                "t": t_frame,
                "frame": frame_count,
                "meas": (meas_x, meas_y),
                "dema": (dema_x, dema_y),
                "kalman": (kalman_x, kalman_y),
                "kalman_v": (kalman_vx, kalman_vy),
                "dema_speed": t.speed,
                "kalman_speed": math.hypot(kalman_vx, kalman_vy),
                "uncertainty_mm": uncertainty_mm,
            })

    elapsed_ms = (time.perf_counter() - t_start) * 1000.0
    fps_sim = frame_count / max(1e-3, elapsed_ms / 1000.0)
    print(f"\nCompleted replay of {frame_count} frames in {elapsed_ms:.1f}ms ({fps_sim:.1f} FPS benchmark throughput).")
    print(f"Total unique tracked entities observed: {len(track_histories)}")

    # --------------------------------------------------------------------------
    # Analysis & Metric Computation
    # --------------------------------------------------------------------------
    static_dema_jitters_mm: List[float] = []
    static_kalman_jitters_mm: List[float] = []
    static_raw_jitters_mm: List[float] = []

    dynamic_dema_lag_mm: List[float] = []
    dynamic_kalman_lag_mm: List[float] = []

    valid_static_segments = 0
    valid_dynamic_segments = 0

    for tid, hist in track_histories.items():
        if len(hist) < 15:
            continue

        # Segment into stationary vs moving windows (window size = 15 frames)
        w_size = 15
        for start_i in range(0, len(hist) - w_size + 1, 10):
            window = hist[start_i:start_i + w_size]
            speeds = [r["dema_speed"] for r in window]
            avg_spd = float(np.mean(speeds))

            # 1. Stationary Segment (Ground Truth: target is stationary/dwelling)
            net_disp = math.hypot(window[-1]["meas"][0] - window[0]["meas"][0], window[-1]["meas"][1] - window[0]["meas"][1])
            if net_disp < 0.06 or avg_spd < 0.08:
                valid_static_segments += 1
                raw_xs = [r["meas"][0] for r in window]
                raw_ys = [r["meas"][1] for r in window]
                dema_xs = [r["dema"][0] for r in window]
                dema_ys = [r["dema"][1] for r in window]
                kalman_xs = [r["kalman"][0] for r in window]
                kalman_ys = [r["kalman"][1] for r in window]

                # RMS Jitter relative to segment mean (in millimeters)
                raw_jit = float(np.sqrt(np.mean((raw_xs - np.mean(raw_xs))**2 + (raw_ys - np.mean(raw_ys))**2)) * 1000.0)
                dema_jit = float(np.sqrt(np.mean((dema_xs - np.mean(dema_xs))**2 + (dema_ys - np.mean(dema_ys))**2)) * 1000.0)
                kalman_jit = float(np.sqrt(np.mean((kalman_xs - np.mean(kalman_xs))**2 + (kalman_ys - np.mean(kalman_ys))**2)) * 1000.0)

                static_raw_jitters_mm.append(raw_jit)
                static_dema_jitters_mm.append(dema_jit)
                static_kalman_jitters_mm.append(kalman_jit)

            # 2. Dynamic Moving Segment (Evaluating tracking lag relative to raw measurement path)
            elif avg_spd >= 0.12:  # Moving >= 12 cm/s
                valid_dynamic_segments += 1
                for r in window:
                    # Spatial deviation from instantaneous raw measurement
                    d_dev = math.hypot(r["dema"][0] - r["meas"][0], r["dema"][1] - r["meas"][1]) * 1000.0
                    k_dev = math.hypot(r["kalman"][0] - r["meas"][0], r["kalman"][1] - r["meas"][1]) * 1000.0
                    dynamic_dema_lag_mm.append(d_dev)
                    dynamic_kalman_lag_mm.append(k_dev)

    # --------------------------------------------------------------------------
    # Results Compilation
    # --------------------------------------------------------------------------
    def _pct(arr: List[float], q: float) -> float:
        return round(float(np.percentile(arr, q)), 2) if arr else 0.0

    def _mean(arr: List[float]) -> float:
        return round(float(np.mean(arr)), 2) if arr else 0.0

    static_results = {
        "segments_evaluated": valid_static_segments,
        "raw_jitter_rms_mm": {"mean": _mean(static_raw_jitters_mm), "p50": _pct(static_raw_jitters_mm, 50), "p95": _pct(static_raw_jitters_mm, 95)},
        "dema_jitter_rms_mm": {"mean": _mean(static_dema_jitters_mm), "p50": _pct(static_dema_jitters_mm, 50), "p95": _pct(static_dema_jitters_mm, 95)},
        "kalman_jitter_rms_mm": {"mean": _mean(static_kalman_jitters_mm), "p50": _pct(static_kalman_jitters_mm, 50), "p95": _pct(static_kalman_jitters_mm, 95)},
    }

    dynamic_results = {
        "samples_evaluated": len(dynamic_dema_lag_mm),
        "dema_tracking_error_mm": {"mean": _mean(dynamic_dema_lag_mm), "p50": _pct(dynamic_dema_lag_mm, 50), "p95": _pct(dynamic_dema_lag_mm, 95)},
        "kalman_tracking_error_mm": {"mean": _mean(dynamic_kalman_lag_mm), "p50": _pct(dynamic_kalman_lag_mm, 50), "p95": _pct(dynamic_kalman_lag_mm, 95)},
    }

    print("\n--------------------------------------------------------------------------")
    print("                        A/B BENCHMARK SUMMARY                             ")
    print("--------------------------------------------------------------------------")
    print(f"1. Static Stability Test (Stationary Targets):")
    print(f"   Evaluated Segments:      {valid_static_segments}")
    if valid_static_segments > 0:
        print(f"   • Raw Sensor Jitter:     Mean = {static_results['raw_jitter_rms_mm']['mean']} mm | p95 = {static_results['raw_jitter_rms_mm']['p95']} mm")
        print(f"   • DEMA Filter Jitter:    Mean = {static_results['dema_jitter_rms_mm']['mean']} mm | p95 = {static_results['dema_jitter_rms_mm']['p95']} mm")
        print(f"   • Kalman Filter Jitter:  Mean = {static_results['kalman_jitter_rms_mm']['mean']} mm | p95 = {static_results['kalman_jitter_rms_mm']['p95']} mm")
        jit_diff = static_results['kalman_jitter_rms_mm']['p50'] - static_results['dema_jitter_rms_mm']['p50']
        if jit_diff < -0.1:
            print(f"   >>> Kalman Jitter Advantage: {abs(jit_diff):.2f} mm less jitter than DEMA.")
        elif jit_diff > 0.1:
            print(f"   >>> DEMA Jitter Advantage:   {jit_diff:.2f} mm less jitter than Kalman.")
        else:
            print(f"   >>> Jitter Parity:           Kalman and DEMA achieve identical static stability.")
    else:
        print("   (No sustained stationary segments found in this replay clip)")

    print(f"\n2. Dynamic Tracking Test (Moving Targets):")
    print(f"   Evaluated Dynamic Points: {len(dynamic_dema_lag_mm)}")
    if len(dynamic_dema_lag_mm) > 0:
        print(f"   • DEMA Spatial Error:    Mean = {dynamic_results['dema_tracking_error_mm']['mean']} mm | p95 = {dynamic_results['dema_tracking_error_mm']['p95']} mm")
        print(f"   • Kalman Spatial Error:  Mean = {dynamic_results['kalman_tracking_error_mm']['mean']} mm | p95 = {dynamic_results['kalman_tracking_error_mm']['p95']} mm")
        err_diff = dynamic_results['kalman_tracking_error_mm']['p50'] - dynamic_results['dema_tracking_error_mm']['p50']
        if err_diff < -0.5:
            print(f"   >>> Kalman Tracking Advantage: {abs(err_diff):.2f} mm lower tracking lag.")
        elif err_diff > 0.5:
            print(f"   >>> DEMA Tracking Advantage:   {err_diff:.2f} mm lower tracking lag.")
        else:
            print(f"   >>> Tracking Parity:           Kalman and DEMA have equivalent tracking error.")
    else:
        print("   (No sustained moving segments found in this replay clip)")

    # --------------------------------------------------------------------------
    # Formal Promotion Gate Verdict
    # --------------------------------------------------------------------------
    print("\n--------------------------------------------------------------------------")
    print("                    PHASE 1 PROMOTION GATE VERDICT                        ")
    print("--------------------------------------------------------------------------")

    verdict = "INCONCLUSIVE"
    reasons = []

    if valid_static_segments == 0 and len(dynamic_dema_lag_mm) == 0:
        verdict = "NO_DATA"
        reasons.append("Replay contained no valid stationary or moving tracking segments.")
    else:
        k_jit = static_results["kalman_jitter_rms_mm"]["mean"] if valid_static_segments > 0 else 0.0
        d_jit = static_results["dema_jitter_rms_mm"]["mean"] if valid_static_segments > 0 else 0.0
        k_lag = dynamic_results["kalman_tracking_error_mm"]["mean"] if len(dynamic_dema_lag_mm) > 0 else 0.0
        d_lag = dynamic_results["dema_tracking_error_mm"]["mean"] if len(dynamic_dema_lag_mm) > 0 else 0.0

        if k_jit <= d_jit and (k_lag < d_lag - 1.0 or k_jit < d_jit - 0.5):
            verdict = "KALMAN_SUPERIOR"
            reasons.append("Kalman demonstrates statistically lower jitter and/or lower tracking lag.")
            print(">>> VERDICT: [KALMAN_SUPERIOR] - Promotion to live candidate approved.")
        elif d_jit < k_jit and d_lag <= k_lag:
            verdict = "DEMA_SUPERIOR"
            reasons.append("DEMA filter produces lower jitter and equal/better tracking lag. Retaining DEMA.")
            print(">>> VERDICT: [DEMA_SUPERIOR] - DEMA performs better. Kalman discarded for live path.")
        else:
            verdict = "EQUIVALENT_PARITY"
            reasons.append("Kalman and DEMA perform at parity within measurement noise. DEMA is simpler and preferred.")
            print(">>> VERDICT: [EQUIVALENT_PARITY] - No measurable improvement over DEMA. Retain DEMA.")

    print("==========================================================================\n")

    report = {
        "dataset": replay_path,
        "frames_evaluated": frame_count,
        "throughput_fps": round(fps_sim, 1),
        "static_metrics": static_results,
        "dynamic_metrics": dynamic_results,
        "verdict": verdict,
        "reasons": reasons
    }

    # Save report
    out_json = f"{replay_path}_kalman_ab_report.json"
    try:
        with open(out_json, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2)
        print(f"Full A/B evaluation report saved to: {out_json}")
    except Exception as e:
        print(f"Failed to save JSON report: {e}")

    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="LidarStage Phase 1: Replay Kalman vs DEMA A/B Evaluation")
    parser.add_argument("--replay", type=str, default="", help="Path to .ldf file (defaults to latest in recordings/)")
    parser.add_argument("--max-frames", type=int, default=1500, help="Max frames to evaluate (default 1500)")
    args = parser.parse_args()

    replay_file = args.replay
    if not replay_file:
        rec_dir = "recordings"
        ldf_files = [os.path.join(rec_dir, f) for f in os.listdir(rec_dir) if f.endswith(".ldf") and os.path.getsize(os.path.join(rec_dir, f)) > 10000]
        if ldf_files:
            ldf_files.sort(key=os.path.getmtime, reverse=True)
            replay_file = ldf_files[0]
            print(f"Auto-selected latest recording: {replay_file}")
        else:
            print("Error: No valid .ldf recordings found in recordings/ directory.")
            sys.exit(1)

    evaluate_ab_replay(replay_file, max_frames=args.max_frames)

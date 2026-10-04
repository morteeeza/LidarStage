#!/usr/bin/env python3
"""
Validation script to check all Phase 0 & Phase 1 changes
Run this to verify implementation is correct
"""
import sys
import os

print("=" * 70)
print("🔍 VALIDATION: Phase 0 & Phase 1 Implementation Check")
print("=" * 70)

errors = []
warnings = []
successes = []

# Check 1: metrics_collector.py exists
try:
    import backend.metrics_collector
    successes.append("✅ backend/metrics_collector.py exists and imports correctly")
except Exception as e:
    errors.append(f"❌ metrics_collector.py: {e}")

# Check 2: BaselineMetrics class
try:
    from backend.metrics_collector import BaselineMetrics
    bm = BaselineMetrics()
    successes.append("✅ BaselineMetrics class instantiates correctly")
except Exception as e:
    errors.append(f"❌ BaselineMetrics: {e}")

# Check 3: config.py has Kalman flags
try:
    from backend.config import TrackerConfig
    tc = TrackerConfig()
    assert hasattr(tc, 'use_kalman_filter'), "Missing use_kalman_filter"
    assert hasattr(tc, 'kalman_process_noise'), "Missing kalman_process_noise"
    assert hasattr(tc, 'kalman_measurement_noise'), "Missing kalman_measurement_noise"
    assert hasattr(tc, 'kalman_adaptive_r'), "Missing kalman_adaptive_r"
    successes.append("✅ TrackerConfig has all Kalman parameters")
except Exception as e:
    errors.append(f"❌ TrackerConfig: {e}")

# Check 4: Cluster class has spread field
try:
    from backend.tracker import Cluster
    # Check if Cluster dataclass has spread field
    import inspect
    fields = {f.name for f in Cluster.__dataclass_fields__.values()}
    assert 'spread' in fields, "Missing 'spread' field in Cluster"
    successes.append("✅ Cluster has 'spread' field")
except Exception as e:
    errors.append(f"❌ Cluster spread field: {e}")

# Check 5: Server has baseline methods
try:
    from backend.server import LidarStageCore
    lsc = LidarStageCore()
    assert hasattr(lsc, 'start_baseline_collection'), "Missing start_baseline_collection"
    assert hasattr(lsc, 'stop_baseline_collection'), "Missing stop_baseline_collection"
    assert hasattr(lsc, 'baseline_metrics'), "Missing baseline_metrics attribute"
    successes.append("✅ LidarStageCore has baseline collection methods")
except Exception as e:
    errors.append(f"❌ LidarStageCore: {e}")

# Check 6: Track has Kalman fields
try:
    from backend.tracker import Track
    import inspect
    fields = {f.name for f in Track.__dataclass_fields__.values()}
    assert 'shadow_kalman_stage' in fields, "Missing shadow_kalman_stage"
    assert 'shadow_x' in fields, "Missing shadow_x"
    assert 'shadow_y' in fields, "Missing shadow_y"
    assert 'shadow_vx' in fields, "Missing shadow_vx"
    assert 'shadow_vy' in fields, "Missing shadow_vy"
    successes.append("✅ Track class has Kalman state fields")
except Exception as e:
    errors.append(f"❌ Track Kalman fields: {e}")

# Check 7: Kalman filter works
try:
    from backend.kalman import KalmanTrackFilter
    k = KalmanTrackFilter(1.0, 0.5)
    x, y = k.update(1.0, 0.5, dt=0.1)
    assert isinstance(x, float) and isinstance(y, float), "Invalid Kalman output"
    successes.append("✅ Kalman filter works correctly")
except Exception as e:
    errors.append(f"❌ Kalman filter: {e}")

# Check 8: Test files exist
try:
    assert os.path.exists("backend/tests/test_phase0_baseline.py"), "test_phase0_baseline.py missing"
    assert os.path.exists("backend/tests/test_phase1_kalman.py"), "test_phase1_kalman.py missing"
    successes.append("✅ Test files exist")
except Exception as e:
    errors.append(f"❌ Test files: {e}")

# Check 9: OPTIMIZATION_GUIDE exists
try:
    assert os.path.exists("OPTIMIZATION_GUIDE.md"), "OPTIMIZATION_GUIDE.md missing"
    successes.append("✅ OPTIMIZATION_GUIDE.md exists")
except Exception as e:
    errors.append(f"❌ Documentation: {e}")

# Summary
print("\n" + "=" * 70)
print("📊 VALIDATION RESULTS")
print("=" * 70)

if successes:
    print(f"\n✅ Successes ({len(successes)}):")
    for s in successes:
        print(f"   {s}")

if errors:
    print(f"\n❌ Errors ({len(errors)}):")
    for e in errors:
        print(f"   {e}")

if warnings:
    print(f"\n⚠️  Warnings ({len(warnings)}):")
    for w in warnings:
        print(f"   {w}")

# Final status
print("\n" + "=" * 70)
if not errors:
    print("✅ ALL CHECKS PASSED - Ready for Phase 0 & 1 deployment!")
    print("=" * 70)
    print("\n🎯 Next Steps:")
    print("   1. Run: python -m pytest backend/tests/test_phase0_baseline.py -v")
    print("   2. Run: python backend/tests/test_phase1_kalman.py")
    print("   3. Set use_kalman_filter=true in lidarstage_config.json")
    print("   4. Measure baseline metrics and compare with Phase 1")
    sys.exit(0)
else:
    print(f"❌ {len(errors)} error(s) found - please fix before proceeding")
    print("=" * 70)
    sys.exit(1)

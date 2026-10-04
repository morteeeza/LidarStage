"""
Phase 4: Drift Monitoring Test Suite
Tests system health monitoring and automatic recovery
"""

import sys
import json
import time
import numpy as np
sys.path.insert(0, 'h:/lidar new')

from backend.drift_monitor import DriftMonitor, DriftLevel, DriftMetrics


def test_background_quality_check():
    """Test background model quality checking"""
    print("\n" + "=" * 70)
    print("🧪 TEST 1: BACKGROUND QUALITY CHECK")
    print("=" * 70)
    
    monitor = DriftMonitor()
    
    # Good background model
    good_bg = {
        'created_time': time.time() - 3600,  # 1 hour old
        'num_active_bins': 700,
        'num_bins': 720,
        'mean_variance': 0.001
    }
    
    quality_good = monitor.check_background_quality(good_bg)
    print(f"\n✅ Good BG model: quality={quality_good:.3f}")
    
    # Old background model
    old_bg = {
        'created_time': time.time() - (24 * 3600),  # 24 hours old
        'num_active_bins': 700,
        'num_bins': 720,
        'mean_variance': 0.001
    }
    
    quality_old = monitor.check_background_quality(old_bg)
    print(f"⚠️  Old BG model: quality={quality_old:.3f}")
    
    # Poor background model
    poor_bg = {
        'created_time': time.time() - 3600,
        'num_active_bins': 200,  # Only 28% coverage
        'num_bins': 720,
        'mean_variance': 0.1  # High variance
    }
    
    quality_poor = monitor.check_background_quality(poor_bg)
    print(f"❌ Poor BG model: quality={quality_poor:.3f}")
    
    if quality_good > quality_old > quality_poor:
        print(f"\n✅ PASS: Quality ranking correct")
        return True
    else:
        print(f"\n❌ FAIL: Quality ranking incorrect")
        return False


def test_drift_measurement():
    """Test drift rate measurement"""
    print("\n" + "=" * 70)
    print("🧪 TEST 2: DRIFT RATE MEASUREMENT")
    print("=" * 70)
    
    monitor = DriftMonitor()
    
    # Simulate healthy state
    healthy_metrics = {
        'background_quality': 0.9,
        'mean_tracking_error_mm': 1.5,
        'tracking_variance_mm2': 0.5,
        'jitter_rms_mm': 2.0,
        'frame_dropout_rate': 0.02,
        'background_age_sec': 300
    }
    
    # Build history
    for i in range(20):
        error = 1.5 + np.random.normal(0, 0.2)  # Stable ~1.5mm
        metrics_dict = healthy_metrics.copy()
        metrics_dict['mean_tracking_error_mm'] = error
        drift = monitor.measure_drift(metrics_dict)
    
    print(f"\n📊 Healthy State:")
    print(f"   Drift rate: {drift.drift_rate_mm_per_hour:.2f} mm/hour")
    print(f"   Drift level: {drift.drift_level.name}")
    print(f"   Confidence: {drift.confidence:.2f}")
    
    if drift.drift_level == DriftLevel.HEALTHY:
        print(f"✅ PASS: Correctly detected healthy state")
    else:
        print(f"⚠️  WARNING: Expected HEALTHY, got {drift.drift_level.name}")
    
    # Simulate degrading state
    monitor2 = DriftMonitor()
    degrading_metrics = healthy_metrics.copy()
    
    for i in range(20):
        error = 1.5 + (i * 0.2) + np.random.normal(0, 0.1)  # Increasing error
        degrading_metrics['mean_tracking_error_mm'] = error
        drift = monitor2.measure_drift(degrading_metrics)
    
    print(f"\n📊 Degrading State:")
    print(f"   Drift rate: {drift.drift_rate_mm_per_hour:.2f} mm/hour")
    print(f"   Drift level: {drift.drift_level.name}")
    
    if drift.drift_level != DriftLevel.HEALTHY:
        print(f"✅ PASS: Correctly detected degradation")
        return True
    else:
        print(f"❌ FAIL: Failed to detect degradation")
        return False


def test_degradation_detection():
    """Test automatic degradation detection"""
    print("\n" + "=" * 70)
    print("🧪 TEST 3: DEGRADATION DETECTION")
    print("=" * 70)
    
    monitor = DriftMonitor()
    
    # Build some history
    for i in range(10):
        metrics_dict = {
            'background_quality': 0.9,
            'mean_tracking_error_mm': 1.5,
            'tracking_variance_mm2': 0.5,
            'jitter_rms_mm': 2.0,
            'frame_dropout_rate': 0.02,
            'background_age_sec': 300
        }
        monitor.measure_drift(metrics_dict)
    
    # Healthy state
    metrics_dict = {
        'background_quality': 0.9,
        'mean_tracking_error_mm': 1.5,
        'tracking_variance_mm2': 0.5,
        'jitter_rms_mm': 2.0,
        'frame_dropout_rate': 0.02,
        'background_age_sec': 300
    }
    healthy_drift = monitor.measure_drift(metrics_dict)
    is_degrading_h, reason_h = monitor.detect_degradation(healthy_drift)
    print(f"\n✅ Healthy: degrading={is_degrading_h}, reason='{reason_h}'")
    
    # Create degraded metrics
    metrics_dict = {
        'background_quality': 0.5,  # Low quality
        'mean_tracking_error_mm': 6.0,  # High error
        'tracking_variance_mm2': 2.0,
        'jitter_rms_mm': 5.0,
        'frame_dropout_rate': 0.15,  # High dropout
        'background_age_sec': 7200  # 2 hours old
    }
    degraded_drift = monitor.measure_drift(metrics_dict)
    is_degrading_d, reason_d = monitor.detect_degradation(degraded_drift)
    print(f"❌ Degraded: degrading={is_degrading_d}, reason='{reason_d}'")
    
    if not is_degrading_h and is_degrading_d:
        print(f"\n✅ PASS: Correctly detected degradation")
        return True
    else:
        print(f"\n❌ FAIL: Degradation detection failed")
        return False


def test_recovery_suggestion():
    """Test recovery action suggestion"""
    print("\n" + "=" * 70)
    print("🧪 TEST 4: RECOVERY SUGGESTION")
    print("=" * 70)
    
    monitor = DriftMonitor()
    
    # Build history
    for i in range(10):
        metrics_dict = {
            'background_quality': 0.9,
            'mean_tracking_error_mm': 1.5,
            'tracking_variance_mm2': 0.5,
            'jitter_rms_mm': 2.0,
            'frame_dropout_rate': 0.02,
            'background_age_sec': 300
        }
        monitor.measure_drift(metrics_dict)
    
    # Scenario 1: Healthy
    metrics_dict = {
        'background_quality': 0.9,
        'mean_tracking_error_mm': 1.5,
        'tracking_variance_mm2': 0.5,
        'jitter_rms_mm': 2.0,
        'frame_dropout_rate': 0.02,
        'background_age_sec': 300
    }
    drift = monitor.measure_drift(metrics_dict)
    is_degrading, _ = monitor.detect_degradation(drift)
    action = monitor.suggest_recovery(drift, is_degrading)
    print(f"\n✅ Healthy state: action={action.action_type}")
    
    # Scenario 2: Low background quality
    metrics_dict['background_quality'] = 0.5
    drift = monitor.measure_drift(metrics_dict)
    is_degrading, _ = monitor.detect_degradation(drift)
    action = monitor.suggest_recovery(drift, is_degrading)
    print(f"❌ Low BG quality: action={action.action_type}")
    
    # Scenario 3: Severe drift
    metrics_dict['background_quality'] = 0.9
    for i in range(20):
        err = 1.5 + i * 0.3
        metrics_dict['mean_tracking_error_mm'] = err
        drift = monitor.measure_drift(metrics_dict)
    
    is_degrading, _ = monitor.detect_degradation(drift)
    action = monitor.suggest_recovery(drift, is_degrading)
    print(f"❌ Severe drift: action={action.action_type}")
    
    if action.action_type != "none":
        print(f"\n✅ PASS: Recovery suggestions working")
        return True
    else:
        print(f"\n❌ FAIL: Recovery suggestions failed")
        return False


def test_health_status():
    """Test health status reporting"""
    print("\n" + "=" * 70)
    print("🧪 TEST 5: HEALTH STATUS REPORTING")
    print("=" * 70)
    
    monitor = DriftMonitor()
    
    # Build history
    for i in range(20):
        metrics_dict = {
            'background_quality': 0.85 - i * 0.02,  # Declining
            'mean_tracking_error_mm': 1.5 + i * 0.15,
            'tracking_variance_mm2': 0.5 + i * 0.02,
            'jitter_rms_mm': 2.0 + i * 0.1,
            'frame_dropout_rate': 0.02 + i * 0.003,
            'background_age_sec': 300 + i * 60
        }
        monitor.measure_drift(metrics_dict)
    
    # Get health status
    health = monitor.get_health_status()
    
    print(f"\n📊 Health Status:")
    print(f"   Status: {health['status']}")
    print(f"   Drift level: {health['drift_level']}")
    print(f"   Drift rate: {health['drift_rate_mm_per_hour']:.2f} mm/hour")
    print(f"   BG quality: {health['background_quality']:.3f}")
    print(f"   Recommended action: {health['recommended_action']}")
    print(f"   Urgency: {health['action_urgency']}")
    
    if health['status'] in ['healthy', 'degrading', 'critical']:
        print(f"\n✅ PASS: Health status reporting working")
        return True
    else:
        print(f"\n❌ FAIL: Invalid health status")
        return False


def test_automatic_recovery():
    """Test automatic recovery execution"""
    print("\n" + "=" * 70)
    print("🧪 TEST 6: AUTOMATIC RECOVERY")
    print("=" * 70)
    
    monitor = DriftMonitor()
    monitor.auto_recovery_enabled = True
    
    from backend.drift_monitor import RecoveryAction
    
    # Test recovery attempt
    action = RecoveryAction(
        action_type="reset_background",
        urgency="high",
        reason="Test",
        estimated_downtime_sec=10
    )
    
    initial_count = monitor.recovery_attempt_count
    success = monitor.auto_recover(action)
    
    print(f"\n📊 Recovery Execution:")
    print(f"   Initial attempts: {initial_count}")
    print(f"   Recovery success: {success}")
    print(f"   Recovery attempts: {monitor.recovery_attempt_count}")
    
    if success and monitor.recovery_attempt_count > initial_count:
        print(f"\n✅ PASS: Automatic recovery working")
        return True
    else:
        print(f"\n❌ FAIL: Automatic recovery failed")
        return False


def run_phase4_tests():
    """Run all Phase 4 tests"""
    print("\n🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀")
    print("PHASE 4: DRIFT MONITORING TEST SUITE")
    print("🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀")
    
    results = {
        "background_quality": test_background_quality_check(),
        "drift_measurement": test_drift_measurement(),
        "degradation_detection": test_degradation_detection(),
        "recovery_suggestion": test_recovery_suggestion(),
        "health_status": test_health_status(),
        "auto_recovery": test_automatic_recovery(),
    }
    
    # Summary
    print("\n" + "=" * 70)
    print("✅ PHASE 4 TEST SUMMARY")
    print("=" * 70)
    passed = sum(1 for v in results.values() if v)
    total = len(results)
    print(f"📊 Results: {passed}/{total} tests passed")
    
    for test_name, result in results.items():
        status = "✅" if result else "❌"
        print(f"   {status} {test_name}")
    
    if passed == total:
        print("\n✅ ALL TESTS PASSED")
    else:
        print(f"\n⚠️  {total - passed} test(s) failed")
    
    print("=" * 70)
    
    return passed == total


if __name__ == "__main__":
    success = run_phase4_tests()
    sys.exit(0 if success else 1)

"""
Phase 3: Calibration Validation Test Suite
Tests calibration quality monitoring and validation
"""

import sys
import json
import math
import time
import numpy as np
from dataclasses import dataclass
sys.path.insert(0, 'h:/lidar new')

from backend.calibration_validator import CalibrationValidator, ValidationPoint
from backend.config import TrackerConfig


def test_validation_point_detection():
    """Test automatic validation point detection"""
    print("\n" + "=" * 70)
    print("🧪 TEST 1: VALIDATION POINT DETECTION")
    print("=" * 70)
    
    validator = CalibrationValidator()
    
    # Simulate detected validation points
    from dataclasses import dataclass
    
    @dataclass
    class MockTrack:
        norm_x: float
        norm_y: float
        x: float
        y: float
        confirm_count: int
    
    # Create mock tracks at known positions
    tracks = [
        MockTrack(0.1, 0.1, 0.1, 0.1, 5),
        MockTrack(0.5, 0.5, 0.5, 0.5, 5),
        MockTrack(0.9, 0.9, 0.9, 0.9, 5),
    ]
    
    # Detect validation points
    points = validator.detect_validation_points(tracks)
    
    print(f"\n📊 Detected {len(points)} validation points:")
    for i, p in enumerate(points):
        print(f"   Point {i+1}: ({p.norm_x:.2f}, {p.norm_y:.2f}), error={p.error_mm:.2f}mm")
    
    if len(points) >= 3:
        print(f"\n✅ PASS: Detected {len(points)} points >= 3")
        return True
    else:
        print(f"\n❌ FAIL: Only detected {len(points)} points")
        return False


def test_quality_score_computation():
    """Test quality score computation"""
    print("\n" + "=" * 70)
    print("🧪 TEST 2: QUALITY SCORE COMPUTATION")
    print("=" * 70)
    
    validator = CalibrationValidator()
    validator.quality_threshold = 0.85
    
    # Create synthetic validation points
    # Good case: evenly distributed, low error
    np.random.seed(42)
    points = []
    for x in np.linspace(0.1, 0.9, 5):
        for y in np.linspace(0.1, 0.9, 5):
            error = np.random.normal(1.0, 0.3)  # ~1mm mean error
            vp = ValidationPoint(
                norm_x=x,
                norm_y=y,
                mm_x=x * 2000,
                mm_y=y * 1125,
                expected_norm_x=x,
                expected_norm_y=y,
                error_mm=max(0, error),
                confidence=0.9
            )
            points.append(vp)
            validator.validation_points.append(vp)
    
    # Compute quality
    metrics = validator.compute_quality_score()
    
    print(f"\n📊 Quality Metrics:")
    print(f"   Quality Score: {metrics.quality_score:.3f} (threshold={validator.quality_threshold})")
    print(f"   Mean Error: {metrics.mean_error_mm:.2f} mm")
    print(f"   Max Error: {metrics.max_error_mm:.2f} mm")
    print(f"   P95 Error: {metrics.error_p95_mm:.2f} mm")
    print(f"   Coverage: {metrics.coverage_percent:.1f}%")
    print(f"   Uniformity: {metrics.coverage_uniformity:.2f}")
    print(f"   Acceptable: {metrics.is_acceptable}")
    
    if metrics.quality_score > 0.7:
        print(f"\n✅ PASS: Quality score {metrics.quality_score:.3f} > 0.7")
        return True
    else:
        print(f"\n❌ FAIL: Quality score {metrics.quality_score:.3f} ≤ 0.7")
        return False


def test_homography_validation():
    """Test homography matrix validation"""
    print("\n" + "=" * 70)
    print("🧪 TEST 3: HOMOGRAPHY MATRIX VALIDATION")
    print("=" * 70)
    
    validator = CalibrationValidator()
    
    # Good homography matrix
    good_h = np.array([
        [0.71, 0.02, 0.53],
        [0.02, -1.39, 0.48],
        [0.022, 0.003, 1.0]
    ])
    
    quality_good, status_good = validator.validate_homography(good_h)
    print(f"\n✅ Good matrix: quality={quality_good:.3f}, status={status_good}")
    
    # Singular matrix
    singular_h = np.array([
        [1.0, 2.0, 3.0],
        [2.0, 4.0, 6.0],
        [3.0, 6.0, 9.0]
    ])
    
    quality_sing, status_sing = validator.validate_homography(singular_h)
    print(f"❌ Singular matrix: quality={quality_sing:.3f}, status={status_sing}")
    
    # No matrix
    quality_none, status_none = validator.validate_homography(None)
    print(f"❌ No matrix: quality={quality_none:.3f}, status={status_none}")
    
    if quality_good > quality_sing and quality_sing < 0.1:
        print(f"\n✅ PASS: Good matrix scores higher than singular")
        return True
    else:
        print(f"\n❌ FAIL: Quality comparison incorrect")
        return False


def test_coverage_check():
    """Test spatial coverage analysis"""
    print("\n" + "=" * 70)
    print("🧪 TEST 4: COVERAGE ANALYSIS")
    print("=" * 70)
    
    validator = CalibrationValidator()
    
    # Create validation points covering all quadrants
    from dataclasses import replace
    vp_template = ValidationPoint(0, 0, 0, 0, 0, 0, 0, 0.9)
    
    # Top-left
    validator.validation_points.append(replace(vp_template, norm_x=0.2, norm_y=0.2))
    # Top-right
    validator.validation_points.append(replace(vp_template, norm_x=0.8, norm_y=0.2))
    # Bottom-left
    validator.validation_points.append(replace(vp_template, norm_x=0.2, norm_y=0.8))
    # Bottom-right
    validator.validation_points.append(replace(vp_template, norm_x=0.8, norm_y=0.8))
    
    coverage = validator.check_coverage()
    
    print(f"\n📊 Coverage Analysis:")
    print(f"   Coverage: {coverage['coverage_percent']:.1f}%")
    print(f"   Quadrants: {coverage['areas']}")
    print(f"   Total points: {coverage['total_points']}")
    
    if coverage['coverage_percent'] >= 75:  # All 4 quadrants
        print(f"\n✅ PASS: Coverage {coverage['coverage_percent']:.1f}% >= 75%")
        return True
    else:
        print(f"\n❌ FAIL: Coverage {coverage['coverage_percent']:.1f}% < 75%")
        return False


def test_rollback_detection():
    """Test automatic rollback detection"""
    print("\n" + "=" * 70)
    print("🧪 TEST 5: ROLLBACK DETECTION")
    print("=" * 70)
    
    validator = CalibrationValidator()
    
    from backend.calibration_validator import CalibrationQualityMetrics
    
    # Simulate quality decline over time
    for i in range(15):
        quality_score = 0.9 - (i * 0.05)  # Declining quality
        metrics = CalibrationQualityMetrics(
            coverage_percent=90,
            mean_error_mm=1.0 + i * 0.2,
            max_error_mm=2.0 + i * 0.3,
            error_p95_mm=1.5 + i * 0.25,
            point_count=20,
            homography_determinant=1.0,
            coverage_uniformity=0.8,
            quality_score=max(0, quality_score),
            is_acceptable=quality_score > 0.85
        )
        validator.quality_history.append(metrics)
    
    should_rollback, reason = validator.suggest_rollback()
    
    print(f"\n📊 Rollback Analysis:")
    print(f"   Should rollback: {should_rollback}")
    print(f"   Reason: {reason}")
    
    scores = [m.quality_score for m in list(validator.quality_history)[-6:]]
    print(f"   Recent scores: {[f'{s:.2f}' for s in scores]}")
    
    if should_rollback:
        print(f"\n✅ PASS: Rollback detected for declining quality")
        return True
    else:
        print(f"\n⚠️  WARNING: No rollback detected")
        return False


def test_quality_monitoring_integration():
    """Integration test: full quality monitoring cycle"""
    print("\n" + "=" * 70)
    print("🧪 TEST 6: QUALITY MONITORING INTEGRATION")
    print("=" * 70)
    
    validator = CalibrationValidator()
    
    # Simulate complete monitoring cycle
    @dataclass
    class MockTrack:
        norm_x: float
        norm_y: float
        x: float
        y: float
        confirm_count: int
    
    # Generate validation points
    tracks = []
    for i in range(20):
        x = 0.1 + (i % 5) * 0.2
        y = 0.1 + (i // 5) * 0.25
        tracks.append(MockTrack(x, y, x, y, 5))
    
    # Detect points
    points = validator.detect_validation_points(tracks)
    print(f"\n📊 Detected {len(points)} points")
    
    # Get quality
    metrics = validator.compute_quality_score()
    print(f"   Quality: {metrics.quality_score:.3f}")
    print(f"   Mean error: {metrics.mean_error_mm:.2f}mm")
    print(f"   Coverage: {metrics.coverage_percent:.1f}%")
    
    # Check coverage
    coverage = validator.check_coverage()
    print(f"   Coverage detail: {coverage['coverage_percent']:.1f}%")
    
    # Get full summary
    summary = validator.get_summary()
    print(f"   Acceptable: {summary['is_acceptable']}")
    print(f"   Rollback suggested: {summary['should_rollback']}")
    
    if len(points) > 0 and metrics.quality_score > 0.5:
        print(f"\n✅ PASS: Integration test successful")
        return True
    else:
        print(f"\n❌ FAIL: Integration test failed")
        return False


def run_phase3_tests():
    """Run all Phase 3 tests"""
    print("\n🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀")
    print("PHASE 3: CALIBRATION VALIDATION TEST SUITE")
    print("🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀🚀")
    
    results = {
        "validation_detection": test_validation_point_detection(),
        "quality_score": test_quality_score_computation(),
        "homography_validation": test_homography_validation(),
        "coverage_check": test_coverage_check(),
        "rollback_detection": test_rollback_detection(),
        "integration": test_quality_monitoring_integration(),
    }
    
    # Summary
    print("\n" + "=" * 70)
    print("✅ PHASE 3 TEST SUMMARY")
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
    success = run_phase3_tests()
    sys.exit(0 if success else 1)

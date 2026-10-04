"""
Phase 2: Latency Compensation Test
Tests velocity-based prediction to compensate for measured system latency
"""
import sys
import math
import numpy as np
sys.path.insert(0, 'h:/lidar new')

from backend.latency_compensator import LatencyCompensator


def test_basic_prediction():
    """Test basic linear extrapolation"""
    print("\n" + "=" * 70)
    print("🧪 TEST 1: Basic Latency Compensation")
    print("=" * 70)
    
    comp = LatencyCompensator(max_extrapolation_ms=150.0)
    
    # Test case: moving at 1 m/s, 100ms latency
    current_x, current_y = 1.0, 0.5
    vx, vy = 1.0, 0.0  # 1 m/s horizontal
    latency_ms = 100.0
    
    pred_x, pred_y = comp.predict(current_x, current_y, vx, vy, latency_ms)
    
    # Expected: x += 1.0 * 0.1 = 1.1
    expected_x = 1.1
    error = abs(pred_x - expected_x)
    
    print(f"\n📊 Results:")
    print(f"   Current position: ({current_x}, {current_y})")
    print(f"   Velocity: ({vx}, {vy}) m/s")
    print(f"   Latency: {latency_ms} ms")
    print(f"   Predicted position: ({pred_x:.3f}, {pred_y:.3f})")
    print(f"   Expected: ({expected_x:.3f}, {current_y:.3f})")
    print(f"   Error: {error*1000:.2f} mm")
    
    assert error < 0.001, f"Prediction error too large: {error}"
    print(f"   ✅ PASS: Prediction accurate to <1mm")
    
    return True


def test_stationary_no_prediction():
    """Test that stationary objects are not predicted"""
    print("\n" + "=" * 70)
    print("🧪 TEST 2: No Prediction for Stationary Targets")
    print("=" * 70)
    
    comp = LatencyCompensator(min_speed_threshold=0.1)
    
    # Stationary target
    x, y = 1.0, 0.5
    vx, vy = 0.0, 0.0  # Stationary
    latency_ms = 100.0
    
    pred_x, pred_y = comp.predict(x, y, vx, vy, latency_ms)
    
    print(f"\n📊 Results:")
    print(f"   Position: ({x}, {y})")
    print(f"   Velocity: ({vx}, {vy}) m/s (stationary)")
    print(f"   Latency: {latency_ms} ms")
    print(f"   Predicted: ({pred_x}, {pred_y})")
    
    assert pred_x == x and pred_y == y, "Predicted position should not change"
    print(f"   ✅ PASS: No prediction for stationary targets")
    
    return True


def test_low_latency_skip():
    """Test that low latency is not compensated"""
    print("\n" + "=" * 70)
    print("🧪 TEST 3: Skip Compensation for Low Latency")
    print("=" * 70)
    
    comp = LatencyCompensator(min_latency_for_compensation_ms=50.0)
    
    # Low latency (20ms)
    x, y = 1.0, 0.5
    vx, vy = 1.0, 0.0
    latency_ms = 20.0  # Less than 50ms threshold
    
    pred_x, pred_y = comp.predict(x, y, vx, vy, latency_ms)
    
    print(f"\n📊 Results:")
    print(f"   Latency: {latency_ms} ms (< 50ms threshold)")
    print(f"   Predicted: ({pred_x}, {pred_y})")
    print(f"   Original: ({x}, {y})")
    
    assert pred_x == x and pred_y == y, "Should not compensate low latency"
    print(f"   ✅ PASS: Low latency correctly skipped")
    
    return True


def test_bounds_checking():
    """Test that prediction doesn't exceed max bounds"""
    print("\n" + "=" * 70)
    print("🧪 TEST 4: Prediction Bounds Checking")
    print("=" * 70)
    
    comp = LatencyCompensator(max_extrapolation_ms=100.0)
    
    # High latency - should be clamped
    x, y = 0.0, 0.0
    vx, vy = 1.0, 0.0
    latency_ms = 500.0  # Very high - should be clamped to 100ms
    
    pred_x, pred_y = comp.predict(x, y, vx, vy, latency_ms)
    
    # Max prediction = 1.0 * (100/1000) = 0.1
    max_expected = 0.1
    
    print(f"\n📊 Results:")
    print(f"   Requested latency: {latency_ms} ms")
    print(f"   Max extrapolation: 100.0 ms")
    print(f"   Predicted: ({pred_x:.3f}, {pred_y:.3f})")
    print(f"   Max expected: ({max_expected:.3f}, 0.0)")
    
    assert pred_x <= max_expected + 0.001, f"Prediction exceeds bounds: {pred_x}"
    print(f"   ✅ PASS: Prediction correctly bounded")
    
    return True


def test_normalized_coordinates():
    """Test prediction in normalized display space"""
    print("\n" + "=" * 70)
    print("🧪 TEST 5: Normalized Coordinate Prediction")
    print("=" * 70)
    
    comp = LatencyCompensator(max_extrapolation_ms=150.0)
    
    # Display 2m x 1m, cursor at center moving right
    norm_x, norm_y = 0.5, 0.5
    vx_stage = 1.0  # 1 m/s (stage space)
    vy_stage = 0.0
    latency_ms = 100.0
    disp_w = 2.0
    disp_h = 1.0
    
    pred_nx, pred_ny = comp.predict_normalized(
        norm_x, norm_y, vx_stage, vy_stage, latency_ms,
        disp_w, disp_h
    )
    
    # Expected: norm_x + (1.0/2.0) * 0.1 = 0.5 + 0.05 = 0.55
    expected_nx = 0.55
    
    print(f"\n📊 Results:")
    print(f"   Current normalized: ({norm_x}, {norm_y})")
    print(f"   Stage velocity: ({vx_stage}, {vy_stage}) m/s")
    print(f"   Display size: {disp_w}m x {disp_h}m")
    print(f"   Latency: {latency_ms} ms")
    print(f"   Predicted normalized: ({pred_nx:.3f}, {pred_ny:.3f})")
    print(f"   Expected: ({expected_nx:.3f}, {norm_y:.3f})")
    
    error = abs(pred_nx - expected_nx)
    assert error < 0.001, f"Error too large: {error}"
    
    # Check clamping
    assert 0.0 <= pred_nx <= 1.0, "Normalized coordinate out of bounds"
    assert 0.0 <= pred_ny <= 1.0, "Normalized coordinate out of bounds"
    print(f"   ✅ PASS: Normalized prediction correct and clamped")
    
    return True


def test_edge_case_at_boundary():
    """Test prediction clamping at display boundaries"""
    print("\n" + "=" * 70)
    print("🧪 TEST 6: Boundary Clamping")
    print("=" * 70)
    
    comp = LatencyCompensator()
    
    # Near right edge, moving right - should clamp to 1.0
    norm_x, norm_y = 0.95, 0.5
    vx_stage = 1.0
    vy_stage = 0.0
    latency_ms = 100.0
    
    pred_nx, pred_ny = comp.predict_normalized(
        norm_x, norm_y, vx_stage, vy_stage, latency_ms,
        display_width_m=2.0, display_height_m=1.0
    )
    
    print(f"\n📊 Results:")
    print(f"   Position near boundary: {norm_x}")
    print(f"   Moving right with high latency")
    print(f"   Predicted: {pred_nx}")
    print(f"   Clamped to [0-1]: {pred_nx} <= 1.0")
    
    assert pred_nx <= 1.0, "Should clamp to 1.0"
    print(f"   ✅ PASS: Boundary clamping works")
    
    return True


def test_diagonal_movement():
    """Test prediction with diagonal movement"""
    print("\n" + "=" * 70)
    print("🧪 TEST 7: Diagonal Movement Prediction")
    print("=" * 70)
    
    comp = LatencyCompensator()
    
    # Diagonal movement at 45 degrees
    x, y = 1.0, 0.5
    speed = math.sqrt(2)  # ~1.414 m/s
    vx = speed * math.cos(math.radians(45))  # ~1.0 m/s
    vy = speed * math.sin(math.radians(45))  # ~1.0 m/s
    latency_ms = 100.0
    
    pred_x, pred_y = comp.predict(x, y, vx, vy, latency_ms)
    
    # Expected displacement: (vx, vy) * 0.1
    expected_x = x + vx * 0.1
    expected_y = y + vy * 0.1
    
    error_x = abs(pred_x - expected_x)
    error_y = abs(pred_y - expected_y)
    
    print(f"\n📊 Results:")
    print(f"   Speed: {speed:.3f} m/s at 45°")
    print(f"   Velocity: ({vx:.3f}, {vy:.3f}) m/s")
    print(f"   Predicted: ({pred_x:.3f}, {pred_y:.3f})")
    print(f"   Expected: ({expected_x:.3f}, {expected_y:.3f})")
    print(f"   Error: ({error_x*1000:.2f}, {error_y*1000:.2f}) mm")
    
    assert error_x < 0.001 and error_y < 0.001, "Diagonal prediction error too large"
    print(f"   ✅ PASS: Diagonal movement predicted correctly")
    
    return True


def run_phase2_tests():
    """Run all Phase 2 tests"""
    print("\n" + "🚀" * 35)
    print("PHASE 2: LATENCY COMPENSATION TEST SUITE")
    print("🚀" * 35)
    
    results = {}
    
    try:
        results["basic_prediction"] = test_basic_prediction()
        results["stationary_skip"] = test_stationary_no_prediction()
        results["low_latency_skip"] = test_low_latency_skip()
        results["bounds_checking"] = test_bounds_checking()
        results["normalized_coords"] = test_normalized_coordinates()
        results["boundary_clamp"] = test_edge_case_at_boundary()
        results["diagonal_movement"] = test_diagonal_movement()
        
        # Summary
        print("\n" + "=" * 70)
        print("✅ PHASE 2 TEST COMPLETE")
        print("=" * 70)
        
        passed = sum(1 for v in results.values() if v)
        total = len(results)
        
        print(f"\n📊 Test Results: {passed}/{total} passed")
        for test_name, result in results.items():
            status = "✅ PASS" if result else "❌ FAIL"
            print(f"   {status}: {test_name}")
        
        print("\n💡 Next Steps:")
        print("   1. Set enable_latency_compensation=true in config")
        print("   2. Measure perceived latency improvement")
        print("   3. Verify tracking smoothness improves")
        print("   4. Monitor for prediction overshooting")
        print("=" * 70 + "\n")
        
        return {"status": "PASSED", "tests": results}
    
    except Exception as e:
        print(f"\n❌ ERROR in test suite: {e}")
        import traceback
        traceback.print_exc()
        return {"status": "FAILED", "error": str(e)}


if __name__ == "__main__":
    result = run_phase2_tests()
    sys.exit(0 if result["status"] == "PASSED" else 1)

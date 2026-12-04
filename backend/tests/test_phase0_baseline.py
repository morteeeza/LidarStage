"""
Phase 0: Baseline Metrics Collection Test
Measures jitter, latency, and calibration errors
"""
import sys
import time
import math
sys.path.insert(0, 'h:/lidar new')

from backend.server import LidarStageCore


def test_jitter_measurement():
    """Measure jitter with mock sensor"""
    print("\n" + "=" * 70)
    print("🧪 TEST 1: JITTER MEASUREMENT (Stationary Touch)")
    print("=" * 70)
    
    # Initialize server
    core = LidarStageCore()
    core.start("mock")  # Use mock sensor for testing
    
    # Start baseline collection
    core.start_baseline_collection()
    
    print("⏳ Recording stationary touch for ~2 seconds...")
    print("   (Make sure one object stays still in view)")
    
    # Collect for ~2 seconds (at ~10Hz = ~20 frames)
    start_time = time.time()
    while time.time() - start_time < 2.0:
        time.sleep(0.05)
    
    # Get results
    summary = core.stop_baseline_collection()
    core.transport.stop()
    
    # Validate
    jitter_rms = summary['jitter']['rms_mm']
    print(f"\n📈 Results:")
    print(f"   Jitter RMS: {jitter_rms:.2f} mm")
    
    if jitter_rms < 5.0:
        print(f"   ✅ PASS: Jitter is low")
    elif jitter_rms < 8.0:
        print(f"   ⚠️  ACCEPTABLE: Jitter is moderate")
    else:
        print(f"   ❌ WARNING: Jitter is high (>8mm)")
    
    return summary


def test_latency_measurement():
    """Measure end-to-end latency"""
    print("\n" + "=" * 70)
    print("🧪 TEST 2: LATENCY MEASUREMENT (End-to-End)")
    print("=" * 70)
    
    core = LidarStageCore()
    core.start("mock")
    
    print("⏳ Waiting for telemetry frames...")
    start_time = time.time()
    while core.telemetry._total_records < 10 and (time.time() - start_time) < 2.5:
        time.sleep(0.05)
    
    # Get telemetry summary (already collected in on_lidar_frame)
    telemetry = core.telemetry.get_summary()
    core.transport.stop()
    
    print(f"\n📈 Results:")
    if "arrival_to_dispatch_ms" in telemetry:
        p50 = telemetry['arrival_to_dispatch_ms']['p50']
        p95 = telemetry['arrival_to_dispatch_ms']['p95']
        p99 = telemetry['arrival_to_dispatch_ms']['p99']
        mean = telemetry['arrival_to_dispatch_ms']['mean']
        print(f"   P50 Latency: {p50:.2f} ms")
        print(f"   P95 Latency: {p95:.2f} ms")
        print(f"   P99 Latency: {p99:.2f} ms")
        print(f"   Mean Latency: {mean:.2f} ms")
        assert p95 is not None
    else:
        print("   Status: NO_DATA")
    
    p95 = telemetry['arrival_to_dispatch_ms']['p95']
    if p95 < 20.0:
        print(f"   ✅ PASS: Latency within spec (<20ms)")
    else:
        print(f"   ⚠️  WARNING: Latency may be high (p95={p95:.1f}ms)")
    
    return telemetry


def test_frame_rate():
    """Measure sensor frame rate"""
    print("\n" + "=" * 70)
    print("🧪 TEST 3: FRAME RATE MEASUREMENT")
    print("=" * 70)
    
    core = LidarStageCore()
    core.start("mock")
    core.start_baseline_collection()
    
    print("⏳ Recording frame intervals for 20 frames...")
    
    start_time = time.time()
    last_seq = core.frame_counter
    accumulated_frames = 0
    while accumulated_frames < 20 and (time.time() - start_time) < 3.0:
        if core.frame_counter != last_seq:
            accumulated_frames += 1
            last_seq = core.frame_counter
        time.sleep(0.02)
    
    summary = core.stop_baseline_collection()
    core.transport.stop()
    
    print(f"\n📈 Results:")
    effective_hz = summary['frame_rate']['effective_hz']
    print(f"   Effective Frame Rate: {effective_hz:.1f} Hz")
    print(f"   Mean Interval: {summary['frame_rate']['mean_interval_ms']:.2f} ms")
    print(f"   Std Dev: {summary['frame_rate']['std_interval_ms']:.2f} ms")
    
    if 8 < effective_hz < 15:
        print(f"   ✅ PASS: Frame rate in expected range (8-15 Hz)")
    else:
        print(f"   ⚠️  WARNING: Unexpected frame rate")
    
    return summary


def run_all_tests():
    """Run complete Phase 0 test suite"""
    print("\n" + "🚀" * 35)
    print("PHASE 0: BASELINE METRICS COLLECTION TEST SUITE")
    print("🚀" * 35)
    
    try:
        # Test 1: Jitter
        jitter_result = test_jitter_measurement()
        time.sleep(1)
        
        # Test 2: Latency
        latency_result = test_latency_measurement()
        time.sleep(1)
        
        # Test 3: Frame Rate
        framerate_result = test_frame_rate()
        
        # Summary
        print("\n" + "=" * 70)
        print("✅ PHASE 0 TEST COMPLETE")
        print("=" * 70)
        print("\n📊 Summary of Baseline Metrics:")
        print(f"   Jitter RMS: {jitter_result['jitter']['rms_mm']:.2f} mm")
        print(f"   Latency P95: {latency_result['arrival_to_dispatch_ms']['p95']:.2f} ms")
        print(f"   Frame Rate: {framerate_result['frame_rate']['effective_hz']:.1f} Hz")
        print("\n📁 Full report saved to: h:/lidar new/baseline_metrics.json")
        print("=" * 70 + "\n")
        
        return {
            "status": "PASSED",
            "jitter_mm": jitter_result['jitter']['rms_mm'],
            "latency_ms": latency_result['arrival_to_dispatch_ms']['p95'],
            "frame_rate_hz": framerate_result['frame_rate']['effective_hz']
        }
    
    except Exception as e:
        print(f"\n❌ ERROR in test suite: {e}")
        import traceback
        traceback.print_exc()
        return {"status": "FAILED", "error": str(e)}


if __name__ == "__main__":
    result = run_all_tests()
    sys.exit(0 if result["status"] == "PASSED" else 1)

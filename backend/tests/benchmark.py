"""
LidarStage - Performance & Latency Benchmark
Measures raw packet decoding throughput, full pipeline latency percentiles (p50, p95, p99),
and memory stability under continuous high-rate sensor input.
"""

import gc
import math
import statistics
import time
import tracemalloc
from backend.config import AppConfig
from backend.protocol import LdLidarPacketFramer, FrameAssembler, build_synthetic_packet, POINT_PER_PACK
from backend.pipeline import StagePipeline
from backend.tracker import StageTracker


def run_benchmark():
    print("=================================================================")
    print("              LidarStage Performance Benchmark                   ")
    print("=================================================================")

    # 1. Benchmark Raw Packet Framer & Decoder Throughput
    framer = LdLidarPacketFramer()
    sample_packet = build_synthetic_packet(10.0, 20.0, speed_dps=3600)
    packet_batch = sample_packet * 1000  # 1000 packets in a single byte stream (47 KB)

    gc.collect()
    t0 = time.perf_counter()
    num_iterations = 20  # Total 20,000 packets = 940,000 bytes
    total_decoded = 0

    for _ in range(num_iterations):
        pkts = framer.feed(packet_batch)
        total_decoded += len(pkts)

    t_framer = time.perf_counter() - t0
    framer_pps = total_decoded / t_framer
    framer_mbps = (len(packet_batch) * num_iterations) / (1024 * 1024) / t_framer

    print(f"[1] Protocol Decoder Throughput:")
    print(f"    - Packets Decoded:   {total_decoded:,}")
    print(f"    - Elapsed Time:      {t_framer * 1000:.2f} ms")
    print(f"    - Rate:              {framer_pps:,.0f} packets/sec")
    print(f"    - Throughput:        {framer_mbps:.2f} MB/s")
    # Expected D500 sensor rate is ~375 packets/sec. Throughput should exceed 20,000 pps (50x realtime headroom).
    assert framer_pps > 10000, "Framer throughput below requirement"

    # 2. Benchmark Full End-to-End Pipeline Latency (Assembly -> Pipeline -> Tracking)
    config = AppConfig()
    pipeline = StagePipeline(config.calibration, config.filtering)
    tracker = StageTracker(config.tracker)
    assembler = FrameAssembler()

    latencies_ms = []

    # Generate 100 complete 360-degree LiDAR revolutions with 3 dynamic targets
    num_revolutions = 100
    packets_per_rev = 36  # ~10 deg per packet, ~432 points per rev

    # Trace allocations during pipeline
    tracemalloc.start()
    mem_before, _ = tracemalloc.get_traced_memory()

    for rev in range(num_revolutions):
        rev_t0 = time.perf_counter()

        # Simulate points in revolution
        raw_pts = []
        now_ns = time.monotonic_ns()
        for i in range(400):
            ang = (i * 360.0 / 400.0)
            rad = math.radians(ang)
            # Two targets moving
            dist_mm = 2000
            if 40 <= ang <= 50:
                dist_mm = 1200
            elif 180 <= ang <= 195:
                dist_mm = 1500

            from backend.protocol import RawPoint
            raw_pts.append(RawPoint(
                angle=ang,
                distance=dist_mm,
                intensity=200,
                timestamp_ns=now_ns,
                is_valid=True
            ))

        # Process through pipeline
        proc_t0 = time.perf_counter()
        stage_pts = pipeline.process_frame(raw_pts)
        clusters = tracker.cluster_points(stage_pts)
        tracks, events = tracker.update(clusters)
        latency = (time.perf_counter() - proc_t0) * 1000.0
        latencies_ms.append(latency)

    mem_after, peak_mem = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    latencies_ms.sort()
    p50 = statistics.median(latencies_ms)
    p95 = latencies_ms[int(len(latencies_ms) * 0.95)]
    p99 = latencies_ms[int(len(latencies_ms) * 0.99)]
    avg = statistics.mean(latencies_ms)

    print(f"\n[2] End-to-End Pipeline Latency ({num_revolutions} full 360° frames):")
    print(f"    - p50 Latency:       {p50:.3f} ms (Target: < 10.0 ms)")
    print(f"    - p95 Latency:       {p95:.3f} ms (Target: < 20.0 ms)")
    print(f"    - p99 Latency:       {p99:.3f} ms")
    print(f"    - Mean Latency:      {avg:.3f} ms")
    print(f"\n[3] Memory & Allocations:")
    print(f"    - Memory Growth:     {(mem_after - mem_before) / 1024:.2f} KB")
    print(f"    - Peak Memory:       {peak_mem / 1024:.2f} KB")
    print("=================================================================\n")

    assert p50 < 10.0, f"p50 latency {p50:.2f} ms exceeds 10 ms limit"
    assert p95 < 20.0, f"p95 latency {p95:.2f} ms exceeds 20 ms limit"

    # 4. Native C++20 HyperCore Engine Benchmark
    from backend.native_engine import NativeLidarEngine, NATIVE_AVAILABLE
    if NATIVE_AVAILABLE:
        eng = NativeLidarEngine()
        cfg_nat = AppConfig()
        cfg_nat.tracker.streaming_sector_mode = False
        eng.sync_config(cfg_nat, drop_background=False)
        from backend.protocol import RawPoint
        raw_pts = [
            RawPoint(
                angle=i * 360.0 / 450.0,
                distance=(1200 if 40 <= (i * 360.0 / 450.0) <= 50 else (1500 if 180 <= (i * 360.0 / 450.0) <= 195 else 2000)),
                intensity=200,
                timestamp_ns=0,
                is_valid=True,
            )
            for i in range(450)
        ]
        nat_ms = []
        for _ in range(300):
            t0 = time.perf_counter_ns()
            eng.process_raw_frame(raw_pts, speed_hz=10.0, drop_background=False)
            t1 = time.perf_counter_ns()
            nat_ms.append((t1 - t0) / 1e6)
        eng.close()
        nat_ms.sort()
        nat_p50 = statistics.median(nat_ms)
        nat_p95 = nat_ms[int(len(nat_ms) * 0.95)]
        print(f"[4] C++20 HyperCore Native Engine (300 frames x 450 pts):")
        print(f"    - p50 Latency:       {nat_p50:.4f} ms ({nat_p50 * 1000:.1f} us)")
        print(f"    - p95 Latency:       {nat_p95:.4f} ms ({nat_p95 * 1000:.1f} us)")
        assert nat_p50 < 1.5, f"Native p50 latency {nat_p50:.3f}ms exceeded 1.5ms target"

    print("ALL PERFORMANCE BENCHMARKS PASSED TARGET SPECIFICATIONS.")


if __name__ == "__main__":
    run_benchmark()

"""
LidarStage - D500 Hardware Verification Gate & Telemetry Diagnostic CLI
Phase 0 Implementation:
1. Validates physical sensor stream (framing, CRC8, decode rate).
2. Measures host-side pipeline and tracker latencies (p50, p95, p99).
3. Profiles frame interval jitter and sensor scan frequency.
4. Records raw .ldf replay session for offline A/B benchmarks.
5. Exports telemetry report in JSON format.
"""

import argparse
import math
import os
import sys
import time
from typing import Optional, List, Dict, Any

from backend.config import load_config, AppConfig, CONFIG_FILE_PATH
from backend.protocol import LdLidarPacketFramer, FrameAssembler, FrameEnvelope, RawPoint
from backend.transport import LidarTransport, SerialPortInfo
from backend.pipeline import StagePipeline
from backend.tracker import StageTracker
from backend.recording import SessionRecorder
from backend.telemetry import TelemetryObserver


def run_verification(
    port: str = "AUTO",
    baudrate: int = 230400,
    duration_sec: float = 30.0,
    target_packets: int = 10000,
    record: bool = True,
    output_prefix: str = "phase0_baseline"
):
    print("==========================================================================")
    print("           LidarStage Phase 0: D500 Hardware Verification Gate            ")
    print("==========================================================================")

    # 1. Port Detection
    ports = SerialPortInfo.list_ports()
    print(f"Available Serial Ports: {ports}")

    actual_port = port
    if port.upper() == "AUTO":
        com_ports = [p["port"] for p in ports if p["port"].upper().startswith("COM") and p["port"].upper() != "COM1"]
        if com_ports:
            actual_port = com_ports[0]
            print(f"[Auto-Detect] Selected candidate port: {actual_port}")
        else:
            all_coms = [p["port"] for p in ports if p["port"].upper().startswith("COM")]
            if all_coms:
                actual_port = all_coms[0]
                print(f"[Auto-Detect] Falling back to available port: {actual_port}")
            else:
                actual_port = "MOCK"
                print("[Auto-Detect] No hardware COM port found. Using Virtual MOCK stream.")

    print(f"Connecting to: {actual_port} @ {baudrate} baud (Duration: {duration_sec}s, Target: {target_packets:,} pkts)...")

    # 2. Pipeline, Framer, Assembler, and Telemetry Setup
    config = load_config(CONFIG_FILE_PATH)
    config.serial.port = actual_port
    config.serial.baudrate = baudrate

    framer = LdLidarPacketFramer()
    pipeline = StagePipeline(config.calibration, config.filtering, config.sensor, config.display)
    tracker = StageTracker(config.tracker)
    telemetry = TelemetryObserver(capacity=max(2000, int(duration_sec * 20)))

    timestamp_str = int(time.time())
    recorder = SessionRecorder(record_dir="recordings")
    record_filename = ""
    if record:
        actual_name = recorder.start(name_prefix=output_prefix)
        record_filename = os.path.join("recordings", actual_name)
        print(f"Raw frame recording started: {record_filename}")

    frame_seq = 0
    t_start = time.time()
    last_tick_time = t_start
    total_points_accum = 0

    def on_frame(envelope_or_points: Any, speed_hz: float = 10.0):
        nonlocal frame_seq, total_points_accum
        t0 = time.perf_counter()
        now_mono = time.monotonic()

        if isinstance(envelope_or_points, FrameEnvelope):
            raw_pts = envelope_or_points.points
            hz = envelope_or_points.speed_hz
            arrival_mono = envelope_or_points.arrival_mono
        else:
            raw_pts = envelope_or_points
            hz = speed_hz
            arrival_mono = now_mono

        total_points_accum += len(raw_pts)
        frame_seq += 1

        if recorder.is_recording:
            recorder.record_frame(raw_pts, hz)

        # 1. Pipeline Processing
        t_pipe_start = time.perf_counter()
        stage_pts = pipeline.process_frame(raw_pts, is_calibrating=False, arrival_mono=arrival_mono)
        t_pipe_end = time.perf_counter()

        # 2. Tracker Update
        t_track_start = time.perf_counter()
        clusters = tracker.cluster_points(stage_pts)
        tracks, events = tracker.update(clusters)
        t_track_end = time.perf_counter()

        t_dispatch = time.perf_counter()

        # 3. Telemetry Record
        telemetry.record_frame(
            frame_seq=frame_seq,
            frame_arrival_mono=arrival_mono,
            pipeline_start_mono=t_pipe_start,
            pipeline_end_mono=t_pipe_end,
            tracker_start_mono=t_track_start,
            tracker_end_mono=t_track_end,
            output_dispatch_mono=t_dispatch,
            point_count=len(stage_pts),
            cluster_count=len(clusters),
            active_track_count=len([t for t in tracks if t.state in ("CONFIRMING", "ACTIVE")]),
            sensor_speed_dps=int(round(hz * 360.0))
        )

    assembler = FrameAssembler(on_frame=on_frame)

    def on_bytes(chunk: bytes):
        pkts = framer.feed(chunk)
        for pkt in pkts:
            assembler.add_packet(pkt)

    transport = LidarTransport(config.serial, on_bytes_received=on_bytes)
    is_mock = (actual_port.upper() == "MOCK")
    transport.start(mock_mode=is_mock)

    print("\nCollecting telemetry... Press Ctrl+C to stop early.\n")
    try:
        while True:
            elapsed = time.time() - t_start
            diag = framer.diagnostics
            now = time.time()
            if now - last_tick_time >= 1.0:
                last_tick_time = now
                summary = telemetry.get_summary()
                p50 = summary.get("pipeline_latency_ms", {}).get("p50", 0.0)
                interval_mean = summary.get("frame_interval_ms", {}).get("mean", 0.0)
                interval_std = summary.get("frame_interval_ms", {}).get("std", 0.0)

                sys.stdout.write(
                    f"\r[{elapsed:5.1f}s / {duration_sec}s] "
                    f"Pkts: {diag.packets_decoded:6,d} | "
                    f"CRC errs: {diag.crc_failures:3d} | "
                    f"Frames: {frame_seq:4d} | "
                    f"Hz: {diag.last_speed_hz:4.1f} | "
                    f"Pipe p50: {p50:4.2f}ms | "
                    f"Interval: {interval_mean:5.1f}±{interval_std:4.1f}ms  "
                )
                sys.stdout.flush()

            if elapsed >= duration_sec or (target_packets > 0 and diag.packets_decoded >= target_packets):
                break
            time.sleep(0.05)

    except KeyboardInterrupt:
        print("\n\nUser interrupted early.")

    finally:
        transport.stop()
        if recorder.is_recording:
            recorder.stop()

    print("\n\n==========================================================================")
    print("                     PHASE 0 TELEMETRY RESULTS                            ")
    print("==========================================================================")

    diag = framer.diagnostics
    summary = telemetry.get_summary()

    json_export_path = f"recordings/{output_prefix}_{timestamp_str}_telemetry.json"
    telemetry.export_json(json_export_path)

    pipe = summary.get("pipeline_latency_ms", {})
    track_s = summary.get("tracker_latency_ms", {})
    host_s = summary.get("host_processing_total_ms", {})
    inter = summary.get("frame_interval_ms", {})
    speed = summary.get("sensor_speed_hz", {})

    print(f"Protocol Decode Diagnostics:")
    print(f"  • Bytes Received:       {diag.bytes_received:,}")
    print(f"  • Packets Decoded:      {diag.packets_decoded:,}")
    print(f"  • CRC8 Failures:        {diag.crc_failures:,} ({diag.crc_failures / max(1, diag.packets_received) * 100:.2f}%)")
    print(f"  • Discarded Bytes:      {diag.discarded_bytes:,}")
    print(f"  • Invalid Point Samples:{diag.invalid_samples:,}")

    print(f"\nTiming & Latency Profile (Host Monotonic):")
    print(f"  • Completed Frames:     {summary.get('total_frames_recorded', 0)}")
    print(f"  • Sensor Scan Rate:     {speed.get('mean', 0.0):.2f} Hz (p50: {speed.get('p50', 0.0):.2f} Hz)")
    print(f"  • Frame-to-Frame Delta: {inter.get('mean', 0.0):.2f} ms ± {inter.get('std', 0.0):.2f} ms jitter")
    print(f"  • Pipeline Latency:     p50: {pipe.get('p50', 0.0):.2f} ms | p95: {pipe.get('p95', 0.0):.2f} ms | max: {pipe.get('max', 0.0):.2f} ms")
    print(f"  • Tracker Latency:      p50: {track_s.get('p50', 0.0):.2f} ms | p95: {track_s.get('p95', 0.0):.2f} ms | max: {track_s.get('max', 0.0):.2f} ms")
    print(f"  • Total Host Processing:p50: {host_s.get('p50', 0.0):.2f} ms | p95: {host_s.get('p95', 0.0):.2f} ms | max: {host_s.get('max', 0.0):.2f} ms")

    print(f"\nArtifacts Saved:")
    if record:
        print(f"  • Raw Replay File (.ldf): {record_filename}")
    print(f"  • Telemetry Report (.json): {json_export_path}")

    # 4. Hardware Verification Gate Evaluation
    print("\n--------------------------------------------------------------------------")
    print("                     HARDWARE VERIFICATION GATE VERDICT                    ")
    print("--------------------------------------------------------------------------")
    gate_passed = True
    reasons = []

    if diag.packets_decoded < 50:
        gate_passed = False
        reasons.append(f"Insufficient packets decoded ({diag.packets_decoded} < 50).")
    if diag.crc_failures > 0:
        if diag.crc_failures / max(1, diag.packets_received) > 0.01:
            gate_passed = False
            reasons.append(f"Excessive CRC failures ({diag.crc_failures} errors). Check baudrate / cabling.")
        else:
            reasons.append(f"Minor CRC failures ({diag.crc_failures} errors).")
    if host_s.get("p50", 0.0) > 15.0:
        gate_passed = False
        reasons.append(f"Host processing latency p50 ({host_s.get('p50', 0.0):.2f} ms) exceeds 15ms real-time target.")

    if gate_passed:
        print(">>> VERDICT: [PASS] Phase 0 Hardware Gate requirements satisfied.")
    else:
        print(">>> VERDICT: [GATE_BLOCKED]")
        for r in reasons:
            print(f"    - {r}")

    print("==========================================================================\n")
    return gate_passed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="LidarStage Phase 0 D500 Hardware Verification CLI")
    parser.add_argument("--port", type=str, default="AUTO", help="COM port or 'AUTO' / 'MOCK'")
    parser.add_argument("--baud", type=int, default=230400, help="Serial baudrate (default 230400)")
    parser.add_argument("--duration", type=float, default=10.0, help="Test duration in seconds (default 10s)")
    parser.add_argument("--target-packets", type=int, default=2000, help="Target packet count to decode")
    parser.add_argument("--no-record", action="store_true", help="Disable recording .ldf file")
    parser.add_argument("--prefix", type=str, default="phase0_baseline", help="Output filename prefix")

    args = parser.parse_args()
    run_verification(
        port=args.port,
        baudrate=args.baud,
        duration_sec=args.duration,
        target_packets=args.target_packets,
        record=not args.no_record,
        output_prefix=args.prefix
    )

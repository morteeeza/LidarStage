"""
LidarStage - Real-time metrics collector for baseline measurement
Measures jitter, latency, and calibration error without performance impact
"""
import time
import json
import statistics
from typing import List, Dict, Any
from dataclasses import dataclass, field
import numpy as np


@dataclass
class BaselineMetrics:
    """Collects jitter, latency, and calibration error metrics"""
    
    # Jitter measurements (stationary touch)
    stationary_positions: List[tuple] = field(default_factory=list)
    stationary_timestamps: List[float] = field(default_factory=list)
    
    # Latency measurements
    touch_to_detect_latencies: List[float] = field(default_factory=list)
    frame_intervals: List[float] = field(default_factory=list)
    
    # Calibration error
    validation_errors_mm: List[float] = field(default_factory=list)
    
    def add_stationary_sample(self, x: float, y: float, timestamp: float):
        """Record position during stationary test"""
        self.stationary_positions.append((x, y))
        self.stationary_timestamps.append(timestamp)
    
    def add_latency_sample(self, latency_ms: float):
        """Record end-to-end latency"""
        self.touch_to_detect_latencies.append(latency_ms)
    
    def add_frame_interval(self, interval_ms: float):
        """Record frame-to-frame interval"""
        self.frame_intervals.append(interval_ms)
    
    def add_calibration_error(self, error_mm: float):
        """Record calibration validation error"""
        self.validation_errors_mm.append(error_mm)
    
    def compute_jitter_rms_mm(self) -> float:
        """Calculate RMS jitter for stationary touch"""
        if len(self.stationary_positions) < 10:
            return 0.0
        
        positions = np.array(self.stationary_positions)
        mean_pos = np.mean(positions, axis=0)
        deviations = positions - mean_pos
        distances = np.sqrt(np.sum(deviations**2, axis=1))
        
        # Convert to mm (assuming positions in meters)
        return float(np.sqrt(np.mean(distances**2)) * 1000.0)
    
    def compute_jitter_p95_mm(self) -> float:
        """95th percentile jitter"""
        if len(self.stationary_positions) < 10:
            return 0.0
        
        positions = np.array(self.stationary_positions)
        mean_pos = np.mean(positions, axis=0)
        deviations = positions - mean_pos
        distances = np.sqrt(np.sum(deviations**2, axis=1)) * 1000.0
        
        return float(np.percentile(distances, 95))
    
    def compute_jitter_max_mm(self) -> float:
        """Maximum jitter displacement"""
        if len(self.stationary_positions) < 2:
            return 0.0
        
        positions = np.array(self.stationary_positions)
        mean_pos = np.mean(positions, axis=0)
        deviations = positions - mean_pos
        distances = np.sqrt(np.sum(deviations**2, axis=1)) * 1000.0
        
        return float(np.max(distances))
    
    def get_summary(self) -> Dict[str, Any]:
        """Generate complete baseline report"""
        errors_array = np.array(self.validation_errors_mm) if self.validation_errors_mm else np.array([])
        latencies_array = np.array(self.touch_to_detect_latencies) if self.touch_to_detect_latencies else np.array([])
        intervals_array = np.array(self.frame_intervals) if self.frame_intervals else np.array([])
        
        return {
            "jitter": {
                "rms_mm": round(self.compute_jitter_rms_mm(), 2),
                "p95_mm": round(self.compute_jitter_p95_mm(), 2),
                "max_mm": round(self.compute_jitter_max_mm(), 2),
                "samples": len(self.stationary_positions)
            },
            "latency": {
                "mean_ms": round(statistics.mean(latencies_array), 2) if len(latencies_array) > 0 else 0.0,
                "p50_ms": round(float(np.percentile(latencies_array, 50)), 2) if len(latencies_array) > 0 else 0.0,
                "p95_ms": round(float(np.percentile(latencies_array, 95)), 2) if len(latencies_array) > 10 else 0.0,
                "p99_ms": round(float(np.percentile(latencies_array, 99)), 2) if len(latencies_array) > 10 else 0.0,
            },
            "frame_rate": {
                "mean_interval_ms": round(statistics.mean(intervals_array), 2) if len(intervals_array) > 0 else 0.0,
                "std_interval_ms": round(statistics.stdev(intervals_array), 2) if len(intervals_array) > 1 else 0.0,
                "effective_hz": round(1000.0 / statistics.mean(intervals_array), 1) if len(intervals_array) > 0 else 0.0,
            },
            "calibration": {
                "validation_rms_mm": round(float(np.sqrt(np.mean(errors_array**2))), 2) if len(errors_array) > 0 else 0.0,
                "validation_p95_mm": round(float(np.percentile(errors_array, 95)), 2) if len(errors_array) > 10 else 0.0,
                "validation_max_mm": round(float(np.max(errors_array)), 2) if len(errors_array) > 0 else 0.0,
            }
        }
    
    def save_report(self, filepath: str = "baseline_metrics.json") -> bool:
        """Save baseline report to file"""
        try:
            report = {
                "timestamp": time.time(),
                "summary": self.get_summary(),
                "raw_data": {
                    "stationary_positions": self.stationary_positions,
                    "latencies_ms": self.touch_to_detect_latencies,
                    "frame_intervals_ms": self.frame_intervals,
                    "calibration_errors_mm": self.validation_errors_mm,
                }
            }
            
            with open(filepath, 'w') as f:
                json.dump(report, f, indent=2)
            
            print(f"✅ Baseline metrics saved to {filepath}")
            return True
        except Exception as e:
            print(f"❌ Error saving baseline metrics: {e}")
            return False

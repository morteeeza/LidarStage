"""
LidarStage - Time-based Latency Compensation with Velocity Prediction
Phase 2: Compensates for measured system latency by extrapolating position
based on velocity, with safety bounds to prevent runaway predictions.
"""
import math
from typing import Tuple


class LatencyCompensator:
    """
    Predicts future position based on velocity and measured latency.
    Compensates for end-to-end system delay in real-time tracking systems.
    """
    
    def __init__(
        self,
        max_extrapolation_ms: float = 150.0,
        min_speed_threshold: float = 0.1,
        min_latency_for_compensation_ms: float = 50.0,
    ):
        """
        Initialize latency compensator.
        
        Args:
            max_extrapolation_ms: Maximum prediction horizon (ms)
            min_speed_threshold: Minimum velocity to enable prediction (m/s)
            min_latency_for_compensation_ms: Only compensate if latency > this (ms)
        """
        self.max_extrapolation_ms = max(10.0, min(300.0, float(max_extrapolation_ms)))
        self.min_speed_threshold = max(0.01, float(min_speed_threshold))
        self.min_latency_for_compensation_ms = float(min_latency_for_compensation_ms)
    
    def predict(
        self,
        x: float,
        y: float,
        vx: float,
        vy: float,
        latency_ms: float,
    ) -> Tuple[float, float]:
        """
        Predict position after compensating for latency.
        
        Uses linear extrapolation: position = current + velocity * dt
        
        Args:
            x, y: Current position (meters, stage space)
            vx, vy: Velocity (m/s)
            latency_ms: Measured end-to-end latency (milliseconds)
        
        Returns:
            (pred_x, pred_y): Predicted position in stage space
        """
        # Skip if speed too low (stationary)
        speed = math.hypot(vx, vy)
        if speed < self.min_speed_threshold:
            return x, y
        
        # Skip if latency too low (not worth it)
        if latency_ms < self.min_latency_for_compensation_ms:
            return x, y
        
        # Bound latency to max extrapolation horizon
        dt_comp = min(latency_ms, self.max_extrapolation_ms) / 1000.0
        
        # Linear extrapolation
        pred_x = x + vx * dt_comp
        pred_y = y + vy * dt_comp
        
        return pred_x, pred_y
    
    def predict_normalized(
        self,
        norm_x: float,
        norm_y: float,
        vx_stage: float,
        vy_stage: float,
        latency_ms: float,
        display_width_m: float = 2.0,
        display_height_m: float = 1.125,
    ) -> Tuple[float, float]:
        """
        Predict normalized display coordinates with latency compensation.
        
        Converts velocity from stage space to normalized space, performs
        prediction, and clamps result to valid range [0, 1].
        
        Args:
            norm_x, norm_y: Current normalized position [0-1]
            vx_stage, vy_stage: Velocity in stage space (m/s)
            latency_ms: Measured end-to-end latency (milliseconds)
            display_width_m, display_height_m: Display dimensions (meters)
        
        Returns:
            (pred_norm_x, pred_norm_y): Predicted normalized position, clamped to [0,1]
        """
        # Skip if speed too low or latency too low
        speed = math.hypot(vx_stage, vy_stage)
        if speed < self.min_speed_threshold or latency_ms < self.min_latency_for_compensation_ms:
            return norm_x, norm_y
        
        # Convert velocity to normalized space (normalized units per second)
        vx_norm = vx_stage / max(0.1, display_width_m)
        vy_norm = vy_stage / max(0.1, display_height_m)
        
        # Bound latency
        dt_comp = min(latency_ms, self.max_extrapolation_ms) / 1000.0
        
        # Predict in normalized space
        pred_norm_x = norm_x + vx_norm * dt_comp
        pred_norm_y = norm_y + vy_norm * dt_comp
        
        # Clamp to valid range [0, 1]
        pred_norm_x = max(0.0, min(1.0, pred_norm_x))
        pred_norm_y = max(0.0, min(1.0, pred_norm_y))
        
        return pred_norm_x, pred_norm_y
    
    def predict_mm(
        self,
        mm_x: float,
        mm_y: float,
        vx_stage: float,
        vy_stage: float,
        latency_ms: float,
    ) -> Tuple[float, float]:
        """
        Predict position in millimeters (physical display coordinates).
        
        Args:
            mm_x, mm_y: Current position (millimeters)
            vx_stage, vy_stage: Velocity in stage space (m/s)
            latency_ms: Measured end-to-end latency (milliseconds)
        
        Returns:
            (pred_mm_x, pred_mm_y): Predicted position in millimeters
        """
        speed = math.hypot(vx_stage, vy_stage)
        if speed < self.min_speed_threshold or latency_ms < self.min_latency_for_compensation_ms:
            return mm_x, mm_y
        
        # Convert mm to meters
        vx_mm = vx_stage * 1000.0  # m/s to mm/s
        vy_mm = vy_stage * 1000.0
        
        # Bound latency
        dt_comp = min(latency_ms, self.max_extrapolation_ms) / 1000.0
        
        # Predict
        pred_mm_x = mm_x + vx_mm * dt_comp
        pred_mm_y = mm_y + vy_mm * dt_comp
        
        return pred_mm_x, pred_mm_y
    
    def get_config_dict(self) -> dict:
        """Return current configuration for logging/diagnostics"""
        return {
            "max_extrapolation_ms": self.max_extrapolation_ms,
            "min_speed_threshold": self.min_speed_threshold,
            "min_latency_for_compensation_ms": self.min_latency_for_compensation_ms,
        }

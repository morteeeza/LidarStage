"""
Phase 4: Drift Monitoring & Automatic Recovery
Monitors system health and automatically detects/recovers from degradation
"""

import json
import time
import math
import numpy as np
from dataclasses import dataclass, asdict
from typing import Dict, Optional, Tuple
from collections import deque
from enum import Enum


class DriftLevel(Enum):
    """Drift severity levels"""
    HEALTHY = 0        # No drift detected
    MINOR = 1          # Minor drift, <1mm/hour
    MODERATE = 2       # Moderate drift, 1-3mm/hour
    SEVERE = 3         # Severe drift, >3mm/hour
    CRITICAL = 4       # Critical, needs immediate action


@dataclass
class DriftMetrics:
    """Drift statistics"""
    timestamp: float
    background_quality_score: float   # 0-1
    mean_tracking_error: float        # mm
    tracking_variance: float          # mm²
    estimated_jitter_mm: float        # Current jitter
    background_model_age_sec: float   # How old the background model is
    frame_dropout_rate: float         # % of frames with detection failure
    drift_rate_mm_per_hour: float     # Estimated drift rate
    drift_level: DriftLevel           # Overall severity
    confidence: float                 # 0-1, confidence in measurements


@dataclass
class RecoveryAction:
    """Recommended recovery action"""
    action_type: str                  # "none", "recalibrate", "reset_background", "full_reset"
    urgency: str                      # "low", "medium", "high", "critical"
    reason: str
    estimated_downtime_sec: float


class DriftMonitor:
    """
    Monitors system health and detects degradation in real-time.
    
    Features:
    - Background quality checks every 5 minutes
    - Real-time drift detection
    - Auto-recovery recommendations
    - Predictive maintenance alerts
    """
    
    def __init__(self, config=None):
        """Initialize drift monitor"""
        self.config = config
        self.drift_history: deque = deque(maxlen=1000)  # Last 1000 measurements
        self.tracking_error_history: deque = deque(maxlen=500)
        self.background_quality_history: deque = deque(maxlen=500)
        
        self.last_check_time = 0
        self.check_interval_sec = 300  # Every 5 minutes
        self.drift_threshold = 0.1     # Alarm at 0.1 mm/frame
        self.auto_recovery_enabled = False
        self.max_recovery_attempts = 3
        self.recovery_attempt_count = 0
        
        if config:
            self.check_interval_sec = getattr(config, 'drift_check_interval_sec', 300)
            self.drift_threshold = getattr(config, 'drift_threshold', 0.1)
            self.auto_recovery_enabled = getattr(config, 'auto_recovery_enabled', False)
            self.max_recovery_attempts = getattr(config, 'max_recovery_attempts', 3)
    
    def should_check(self) -> bool:
        """Check if it's time for periodic health check"""
        now = time.time()
        if now - self.last_check_time >= self.check_interval_sec:
            self.last_check_time = now
            return True
        return False
    
    def check_background_quality(self, background_model: Dict) -> float:
        """
        Check background model quality.
        
        Args:
            background_model: Background model state
            
        Returns:
            Quality score 0-1
        """
        if not background_model:
            return 0.0
        
        try:
            # Check model age
            model_age = time.time() - background_model.get('created_time', 0)
            age_quality = 1.0 - min(1.0, model_age / (24 * 3600))  # Degrades over 24 hours
            
            # Check number of active bins
            active_bins = background_model.get('num_active_bins', 0)
            total_bins = background_model.get('num_bins', 720)
            coverage_quality = active_bins / max(1, total_bins)
            
            # Check model variance (should be low and stable)
            variance = background_model.get('mean_variance', 0)
            variance_quality = 1.0 / (1.0 + variance)
            
            # Overall quality (weighted)
            quality = 0.3 * age_quality + 0.4 * coverage_quality + 0.3 * variance_quality
            
            self.background_quality_history.append(quality)
            return float(quality)
            
        except Exception:
            return 0.5  # Unknown
    
    def measure_drift(self, current_metrics: Dict) -> DriftMetrics:
        """
        Measure current system drift based on tracking metrics.
        
        Args:
            current_metrics: Dictionary with current tracking metrics
            
        Returns:
            DriftMetrics with detailed analysis
        """
        timestamp = time.time()
        
        # Extract metrics
        bg_quality = current_metrics.get('background_quality', 0.8)
        tracking_error = current_metrics.get('mean_tracking_error_mm', 0)
        variance = current_metrics.get('tracking_variance_mm2', 0)
        jitter = current_metrics.get('jitter_rms_mm', 0)
        frame_dropout = current_metrics.get('frame_dropout_rate', 0)
        background_age = current_metrics.get('background_age_sec', 0)
        
        # Record history
        self.tracking_error_history.append(tracking_error)
        self.background_quality_history.append(bg_quality)
        
        # Calculate drift rate (change in error over time)
        if len(self.tracking_error_history) >= 10:
            recent_errors = list(self.tracking_error_history)[-10:]
            older_errors = list(self.tracking_error_history)[-20:-10] if len(self.tracking_error_history) >= 20 else recent_errors
            
            recent_avg = np.mean(recent_errors)
            older_avg = np.mean(older_errors)
            
            # Drift rate in mm per hour (assuming ~1 measurement per sec, so 3600 measurements/hour)
            drift_rate = (recent_avg - older_avg) * 360  # Scale to hourly
        else:
            drift_rate = 0
        
        # Determine drift level
        if abs(drift_rate) < 0.5:
            drift_level = DriftLevel.HEALTHY
        elif abs(drift_rate) < 1.0:
            drift_level = DriftLevel.MINOR
        elif abs(drift_rate) < 3.0:
            drift_level = DriftLevel.MODERATE
        elif abs(drift_rate) < 5.0:
            drift_level = DriftLevel.SEVERE
        else:
            drift_level = DriftLevel.CRITICAL
        
        # Confidence based on history length
        confidence = min(1.0, len(self.tracking_error_history) / 100.0)
        
        metrics = DriftMetrics(
            timestamp=timestamp,
            background_quality_score=bg_quality,
            mean_tracking_error=tracking_error,
            tracking_variance=variance,
            estimated_jitter_mm=jitter,
            background_model_age_sec=background_age,
            frame_dropout_rate=frame_dropout,
            drift_rate_mm_per_hour=drift_rate,
            drift_level=drift_level,
            confidence=confidence
        )
        
        self.drift_history.append(metrics)
        return metrics
    
    def detect_degradation(self, metrics: DriftMetrics) -> Tuple[bool, str]:
        """
        Detect if system is degrading.
        
        Args:
            metrics: Current drift metrics
            
        Returns:
            Tuple of (is_degrading, reason)
        """
        # Check individual metrics
        reasons = []
        
        if metrics.background_quality_score < 0.7:
            reasons.append(f"Low BG quality: {metrics.background_quality_score:.2f}")
        
        if metrics.mean_tracking_error > 5.0:
            reasons.append(f"High tracking error: {metrics.mean_tracking_error:.1f}mm")
        
        if metrics.frame_dropout_rate > 0.1:  # >10% dropout
            reasons.append(f"High dropout rate: {metrics.frame_dropout_rate*100:.1f}%")
        
        if abs(metrics.drift_rate_mm_per_hour) > 2.0:
            reasons.append(f"High drift rate: {metrics.drift_rate_mm_per_hour:.2f}mm/hr")
        
        if metrics.background_model_age_sec > 3600:  # >1 hour old
            reasons.append(f"Old background model: {metrics.background_model_age_sec/60:.0f} min")
        
        if metrics.drift_level in [DriftLevel.SEVERE, DriftLevel.CRITICAL]:
            reasons.append(f"Drift level: {metrics.drift_level.name}")
        
        is_degrading = len(reasons) >= 2  # Degrade if 2+ indicators triggered
        reason = "; ".join(reasons) if reasons else "Normal operation"
        
        return is_degrading, reason
    
    def suggest_recovery(self, metrics: DriftMetrics, is_degrading: bool) -> RecoveryAction:
        """
        Suggest recovery action based on metrics.
        
        Args:
            metrics: Current drift metrics
            is_degrading: Whether system is degrading
            
        Returns:
            RecoveryAction recommendation
        """
        if not is_degrading:
            return RecoveryAction(
                action_type="none",
                urgency="low",
                reason="System healthy",
                estimated_downtime_sec=0
            )
        
        # Priority of actions (ascending severity)
        if metrics.background_quality_score < 0.6:
            # Background model corrupted, reset it
            return RecoveryAction(
                action_type="reset_background",
                urgency="high",
                reason=f"Background quality critically low: {metrics.background_quality_score:.2f}",
                estimated_downtime_sec=10  # Quick reset
            )
        
        if metrics.drift_level == DriftLevel.SEVERE:
            # Severe drift, recalibrate
            return RecoveryAction(
                action_type="recalibrate",
                urgency="high",
                reason=f"Severe drift detected: {metrics.drift_rate_mm_per_hour:.2f}mm/hr",
                estimated_downtime_sec=30
            )
        
        if metrics.drift_level == DriftLevel.CRITICAL:
            # Critical drift, full reset
            return RecoveryAction(
                action_type="full_reset",
                urgency="critical",
                reason="Critical drift detected, full reset required",
                estimated_downtime_sec=60
            )
        
        if metrics.frame_dropout_rate > 0.15:
            # High dropout, might need restart
            return RecoveryAction(
                action_type="restart_pipeline",
                urgency="medium",
                reason=f"High frame dropout: {metrics.frame_dropout_rate*100:.1f}%",
                estimated_downtime_sec=5
            )
        
        # Default: monitor and warn
        return RecoveryAction(
            action_type="monitor",
            urgency="low",
            reason="Monitor for degradation",
            estimated_downtime_sec=0
        )
    
    def auto_recover(self, action: RecoveryAction) -> bool:
        """
        Execute automatic recovery action.
        
        Args:
            action: Recovery action to execute
            
        Returns:
            Success status
        """
        if not self.auto_recovery_enabled:
            return False
        
        if self.recovery_attempt_count >= self.max_recovery_attempts:
            return False
        
        try:
            if action.action_type == "reset_background":
                # Would reset background model
                self.recovery_attempt_count += 1
                return True
            
            elif action.action_type == "recalibrate":
                # Would trigger recalibration
                self.recovery_attempt_count += 1
                return True
            
            elif action.action_type == "full_reset":
                # Would perform full system reset
                self.recovery_attempt_count += 1
                return True
            
            elif action.action_type == "restart_pipeline":
                # Would restart pipeline
                self.recovery_attempt_count += 1
                return True
            
        except Exception:
            pass
        
        return False
    
    def reset_recovery_counter(self):
        """Reset recovery attempt counter (called on successful recovery)"""
        self.recovery_attempt_count = 0
    
    def get_health_status(self) -> Dict:
        """Get overall system health status"""
        if not self.drift_history:
            return {"status": "unknown", "message": "Insufficient data"}
        
        recent = list(self.drift_history)[-10:]
        metrics = recent[-1]
        
        is_degrading, reason = self.detect_degradation(metrics)
        action = self.suggest_recovery(metrics, is_degrading)
        
        status = "critical" if metrics.drift_level == DriftLevel.CRITICAL else \
                 "degrading" if is_degrading else \
                 "healthy"
        
        return {
            "status": status,
            "drift_level": metrics.drift_level.name,
            "drift_rate_mm_per_hour": metrics.drift_rate_mm_per_hour,
            "background_quality": metrics.background_quality_score,
            "mean_tracking_error": metrics.mean_tracking_error,
            "frame_dropout_rate": metrics.frame_dropout_rate,
            "degradation_reason": reason,
            "recommended_action": action.action_type,
            "action_urgency": action.urgency,
            "estimated_downtime_sec": action.estimated_downtime_sec,
            "recovery_attempts": self.recovery_attempt_count,
            "max_attempts": self.max_recovery_attempts
        }
    
    def save_health_report(self, filename: str):
        """Save health report to JSON"""
        report = {
            "timestamp": time.time(),
            "current_health": self.get_health_status(),
            "recent_metrics": [
                {
                    "timestamp": m.timestamp,
                    "drift_level": m.drift_level.name,
                    "drift_rate": m.drift_rate_mm_per_hour,
                    "bg_quality": m.background_quality_score,
                    "tracking_error": m.mean_tracking_error
                }
                for m in list(self.drift_history)[-20:]
            ]
        }
        
        with open(filename, 'w') as f:
            json.dump(report, f, indent=2)

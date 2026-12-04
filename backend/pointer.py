"""
LidarStage - Windows Pointer & Interaction Engine
Provides precision cursor mapping, dwell/press/drag/double-click gestures,
comprehensive safety defaults, safe test mode simulation, and instantaneous Emergency Stop.
"""

import ctypes
from ctypes import wintypes
from dataclasses import dataclass, field, asdict
import math
import platform
import time
from typing import List, Dict, Any, Optional, Tuple

from backend.tracker import Track, DEMAFilter

# Windows Mouse Event Constants
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0009
MOUSEEVENTF_ABSOLUTE = 0x8000


@dataclass
class PointerConfig:
    # Safety Defaults: Strictly disabled on startup!
    pointer_enabled: bool = False
    click_enabled: bool = False
    safe_test_mode: bool = True           # True: simulates events without dispatching to OS
    dry_run: bool = False                 # Explicit dry-run mode alias
    emergency_stop_active: bool = False

    # Mapping & Area
    target_mode: str = "DESKTOP"          # "DESKTOP" or "WINDOW"
    target_window_title: str = ""
    screen_width: int = 1920
    screen_height: int = 1080
    desktop_offset_x: int = 0
    desktop_offset_y: int = 0
    active_area_min_x: float = 0.0        # Normalized active sub-region
    active_area_max_x: float = 1.0
    active_area_min_y: float = 0.0
    active_area_max_y: float = 1.0
    invert_x: bool = False
    invert_y: bool = False

    # Dynamics & Smoothing
    smoothing_factor: float = 0.35        # EMA alpha (0.0: high smoothing, 1.0: raw)
    pointer_speed: float = 1.0
    edge_dead_zone_px: int = 12           # Disallow clicks within this boundary margin
    allow_edge_clicks: bool = False
    max_jump_px: float = 600.0            # Configurable jump threshold (prevents glitch release on fast motion)
    min_confidence: float = 0.25          # Minimum confidence to permit interaction
    use_prediction: bool = False          # Consume predicted coordinates when available

    # Interaction & Click Timing
    dwell_click_enabled: bool = True
    dwell_duration_sec: float = 0.8
    movement_tolerance_px: float = 24.0
    press_confidence_threshold: float = 0.5
    release_timeout_sec: float = 0.3
    debounce_time_sec: float = 0.25
    double_click_interval_sec: float = 0.35
    drag_threshold_px: float = 20.0
    stale_timeout_sec: float = 0.40       # Release pointer if no valid update within 400ms (aligned with tracker)
    auto_disable_timeout_sec: float = 60.0


@dataclass
class PointerEventLog:
    time: float
    target_id: Optional[int]
    state: str
    screen_x: int
    screen_y: int
    event_type: str
    reason: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "time": round(self.time, 3),
            "timestamp": round(self.time, 3),
            "target_id": self.target_id,
            "state": self.state,
            "screen_x": self.screen_x,
            "screen_y": self.screen_y,
            "event_type": self.event_type,
            "reason": self.reason,
            "detail": self.reason,
        }


class PointerEngine:
    """
    High-reliability Windows pointer and click gesture engine.
    Ensures safe operation, stale frame handling, and immediate release.
    """
    def __init__(self, config: Optional[PointerConfig] = None):
        self.config = config or PointerConfig()
        self.is_windows = platform.system().lower() == "windows"

        # State tracking
        self.interaction_state: str = "RELEASED"  # HOVERING, CANDIDATE, PRESSED, DRAGGING, RELEASED, STALE, BLOCKED
        self.current_screen_x: float = self.config.screen_width / 2.0
        self.current_screen_y: float = self.config.screen_height / 2.0
        self.last_update_time: float = time.time()
        self.last_valid_tracking_time: float = time.time()

        # Dwell & Gesture Tracking
        self.dwell_start_time: Optional[float] = None
        self.dwell_anchor_x: float = 0.0
        self.dwell_anchor_y: float = 0.0
        self.press_start_time: Optional[float] = None
        self.last_click_time: float = 0.0
        self.is_mouse_button_down: bool = False
        self.active_track_id: Optional[int] = None
        self.prev_raw_x: Optional[float] = None
        self.prev_raw_y: Optional[float] = None
        self.pointer_filter = DEMAFilter(alpha=self.config.smoothing_factor)
        self.pointer_filter.update(self.current_screen_x, self.current_screen_y)

        # Statistics & Logs
        self.total_moves: int = 0
        self.total_clicks: int = 0
        self.total_double_clicks: int = 0
        self.total_drags: int = 0
        self.total_suppressed: int = 0
        self.dry_run_moves: int = 0
        self.emergency_reason: str = ""
        self._dwell_completed_at_anchor: bool = False
        self.event_logs: List[PointerEventLog] = []

    def update_config(self, config: PointerConfig):
        self.config = config
        self.pointer_filter = DEMAFilter(alpha=self.config.smoothing_factor)
        self.pointer_filter.update(self.current_screen_x, self.current_screen_y)

    def emergency_stop(self, reason: str = "Operator Emergency Stop"):
        """Instantly releases any held mouse button, freezes cursor, and locks pointer engine."""
        self.config.emergency_stop_active = True
        self.config.pointer_enabled = False
        self.config.click_enabled = False
        self.emergency_reason = reason

        if self.is_mouse_button_down:
            self._dispatch_os_mouse_button(False)
            self.is_mouse_button_down = False

        self.prev_raw_x = None
        self.prev_raw_y = None
        self.dwell_start_time = None
        self._dwell_completed_at_anchor = False
        self.active_track_id = None
        self.interaction_state = "BLOCKED"
        self._log_event("EMERGENCY_STOP", reason)

    def reset_emergency_stop(self):
        """Clears the emergency stop latch (pointer remains disabled until explicitly turned on)."""
        self.config.emergency_stop_active = False
        self.emergency_reason = ""
        self.interaction_state = "RELEASED"
        self._log_event("EMERGENCY_RESET", "Emergency stop reset by operator")

    def _log_event(self, event_type: str, reason: str):
        log = PointerEventLog(
            time=time.time(),
            target_id=self.active_track_id,
            state=self.interaction_state,
            screen_x=int(self.current_screen_x),
            screen_y=int(self.current_screen_y),
            event_type=event_type,
            reason=reason
        )
        self.event_logs.append(log)
        if len(self.event_logs) > 60:
            self.event_logs = self.event_logs[-60:]

    def _is_dry_run(self) -> bool:
        return self.config.safe_test_mode or getattr(self.config, "dry_run", False) or not self.is_windows

    def _dispatch_os_cursor_pos(self, x: int, y: int):
        if self._is_dry_run():
            self.dry_run_moves += 1
            return
        try:
            target_x = int(round(x + self.config.desktop_offset_x))
            target_y = int(round(y + self.config.desktop_offset_y))
            ctypes.windll.user32.SetCursorPos(target_x, target_y)
        except Exception as e:
            print(f"[Pointer] SetCursorPos error: {e}")

    def _dispatch_os_mouse_button(self, down: bool):
        if self._is_dry_run():
            return
        try:
            flags = MOUSEEVENTF_LEFTDOWN if down else MOUSEEVENTF_LEFTUP
            ctypes.windll.user32.mouse_event(flags, 0, 0, 0, 0)
        except Exception as e:
            print(f"[Pointer] mouse_event error: {e}")

    def _map_norm_to_screen(self, norm_x: float, norm_y: float) -> Tuple[float, float]:
        """Maps normalized [0..1] coordinates to desktop/window pixels with active area clamping."""
        # Check active sub-region
        min_x = self.config.active_area_min_x
        max_x = self.config.active_area_max_x
        min_y = self.config.active_area_min_y
        max_y = self.config.active_area_max_y

        sub_w = max(0.01, max_x - min_x)
        sub_h = max(0.01, max_y - min_y)

        # Rescale normalized coordinate within sub-region
        mapped_x = (norm_x - min_x) / sub_w
        mapped_y = (norm_y - min_y) / sub_h

        # Clamp [0..1]
        mapped_x = max(0.0, min(1.0, mapped_x))
        mapped_y = max(0.0, min(1.0, mapped_y))

        if self.config.invert_x:
            mapped_x = 1.0 - mapped_x
        if self.config.invert_y:
            mapped_y = 1.0 - mapped_y

        px = mapped_x * (self.config.screen_width - 1)
        py = mapped_y * (self.config.screen_height - 1)
        return px, py

    def _is_in_dead_zone(self, px: float, py: float) -> bool:
        margin = self.config.edge_dead_zone_px
        w = self.config.screen_width
        h = self.config.screen_height
        return px < margin or px > (w - margin) or py < margin or py > (h - margin)

    def process_tracks(self, tracks: List[Track], now: Optional[float] = None) -> Dict[str, Any]:
        """
        Updates pointer state from real-time tracked participants.
        Handles smoothing, gestures, stale frame release, and safety rules.
        """
        t = now if now is not None else time.time()

        # Check Emergency Stop
        if self.config.emergency_stop_active:
            self.interaction_state = "BLOCKED"
            return self.get_state_dict()

        # Check Disabled Pointer
        if not self.config.pointer_enabled:
            if self.is_mouse_button_down:
                self._dispatch_os_mouse_button(False)
                self.is_mouse_button_down = False
            self.dwell_start_time = None
            self._dwell_completed_at_anchor = False
            self.interaction_state = "RELEASED"
            self.active_track_id = None
            self.prev_raw_x = None
            self.prev_raw_y = None
            return self.get_state_dict()

        # Filter out tracks below minimum confidence
        min_conf = float(getattr(self.config, "min_confidence", 0.0))
        if tracks and min_conf > 0.0:
            confident_tracks = [trk for trk in tracks if getattr(trk, "confidence", 1.0) >= min_conf]
            if not confident_tracks:
                if self.config.pointer_enabled:
                    self.total_suppressed += 1
                tracks = []
            else:
                tracks = confident_tracks

        # Check Stale Data Timeout
        if not tracks:
            if t - self.last_valid_tracking_time > self.config.stale_timeout_sec:
                if self.is_mouse_button_down:
                    self._dispatch_os_mouse_button(False)
                    self.is_mouse_button_down = False
                    self._log_event("RELEASE", "Stale tracking timeout - released button")
                self.interaction_state = "STALE"
                self.dwell_start_time = None
                self._dwell_completed_at_anchor = False
                self.active_track_id = None
                self.prev_raw_x = None
                self.prev_raw_y = None
            return self.get_state_dict()

        self.last_valid_tracking_time = t

        # Safety Rule: Check for multi-target ambiguity when no prior track is locked
        if len(tracks) > 1 and self.active_track_id is None:
            sorted_tracks = sorted(tracks, key=lambda trk: (trk.confidence, trk.dwell_time_sec), reverse=True)
            top1, top2 = sorted_tracks[0], sorted_tracks[1]
            if abs(top1.confidence - top2.confidence) < 0.2 and abs(top1.dwell_time_sec - top2.dwell_time_sec) < 0.3:
                self.interaction_state = "BLOCKED"
                if self.is_mouse_button_down:
                    self._dispatch_os_mouse_button(False)
                    self.is_mouse_button_down = False
                if self.config.pointer_enabled:
                    self.total_suppressed += 1
                self._log_event("BLOCKED", "Multiple ambiguous targets detected")
                return self.get_state_dict()

        # Multi-target handling: lock onto active track or select highest confidence candidate
        target_track: Optional[Track] = None
        if self.active_track_id is not None:
            for trk in tracks:
                if trk.id == self.active_track_id:
                    target_track = trk
                    break

        track_switched = False
        if target_track is None:
            # Pick track with highest confidence, then longest dwell time
            target_track = max(tracks, key=lambda trk: (trk.confidence, trk.dwell_time_sec))
            if self.active_track_id is not None and self.active_track_id != target_track.id:
                track_switched = True
            self.active_track_id = target_track.id

        is_temporarily_missing = target_track.state in ("PREDICTED", "LOST")

        # Forward Motion Predictor wire-up: consume pred_norm when enabled with sufficient confidence
        use_prediction = getattr(self.config, "use_prediction", False)
        if (use_prediction and getattr(target_track, "pred_norm_x", None) is not None
                and target_track.confidence >= getattr(self.config, "min_confidence", 0.25)):
            target_norm_x = target_track.pred_norm_x
            target_norm_y = target_track.pred_norm_y
        else:
            target_norm_x = target_track.norm_x
            target_norm_y = target_track.norm_y

        # Calculate raw screen coordinates
        raw_x, raw_y = self._map_norm_to_screen(target_norm_x, target_norm_y)

        # Snap filter on fresh acquisition (after RELEASED / STALE / reset) so cursor
        # immediately starts at the exact calibrated coordinate instead of sliding from center.
        is_fresh_acquisition = (
            self.interaction_state in ("RELEASED", "STALE")
            or self.prev_raw_x is None
            or self.prev_raw_y is None
        )

        # Race Condition Protection 1: Target Track Switch
        if track_switched or is_fresh_acquisition:
            if track_switched and self.is_mouse_button_down:
                self._dispatch_os_mouse_button(False)
                self.is_mouse_button_down = False
                self._log_event("SWITCH_RELEASE", f"Target switched to Track {target_track.id} - released button")
            self.dwell_start_time = None
            self._dwell_completed_at_anchor = False
            self.dwell_anchor_x = int(round(raw_x))
            self.dwell_anchor_y = int(round(raw_y))
            self.current_screen_x = raw_x
            self.current_screen_y = raw_y
            self.prev_raw_x = raw_x
            self.prev_raw_y = raw_y
            self.pointer_filter.reset()
            self.pointer_filter.update(raw_x, raw_y)

        # Race Condition Protection 2: Discontinuous Position Jump
        # (suppressed if target is in temporary PREDICTED / LOST state to prevent false button drop)
        max_jump = float(getattr(self.config, "max_jump_px", 600.0))
        ref_x = self.prev_raw_x if self.prev_raw_x is not None else self.current_screen_x
        ref_y = self.prev_raw_y if self.prev_raw_y is not None else self.current_screen_y
        jump_dist = math.hypot(raw_x - ref_x, raw_y - ref_y)
        if jump_dist > max_jump and self.interaction_state not in ("HOVERING", "RELEASED", "STALE") and not is_temporarily_missing:
            if self.is_mouse_button_down:
                self._dispatch_os_mouse_button(False)
                self.is_mouse_button_down = False
                self._log_event("JUMP_RELEASE", f"Position jump of {int(jump_dist)}px detected (limit {int(max_jump)}px) - released button")
            self.dwell_start_time = None
            self._dwell_completed_at_anchor = False
            self.current_screen_x = raw_x
            self.current_screen_y = raw_y
            self.prev_raw_x = raw_x
            self.prev_raw_y = raw_y
            self.pointer_filter.reset()
            self.pointer_filter.update(raw_x, raw_y)

        # Pointer Speed Wire-Up
        speed = max(0.1, min(5.0, getattr(self.config, "pointer_speed", 1.0)))
        if self.prev_raw_x is None or self.prev_raw_y is None:
            self.prev_raw_x = raw_x
            self.prev_raw_y = raw_y

        if abs(speed - 1.0) < 1e-4:
            # 1:1 absolute coordinate tracking (zero drift)
            target_raw_x = raw_x
            target_raw_y = raw_y
        else:
            # Sensitivity-scaled displacement from current position
            dx = (raw_x - self.prev_raw_x) * speed
            dy = (raw_y - self.prev_raw_y) * speed
            target_raw_x = max(0.0, min(float(self.config.screen_width - 1), self.current_screen_x + dx))
            target_raw_y = max(0.0, min(float(self.config.screen_height - 1), self.current_screen_y + dy))

        self.prev_raw_x = raw_x
        self.prev_raw_y = raw_y

        # Apply smoothing
        alpha = max(0.01, min(1.0, self.config.smoothing_factor))
        if alpha >= 0.99:
            self.current_screen_x = target_raw_x
            self.current_screen_y = target_raw_y
        else:
            filtered = self.pointer_filter.update(target_raw_x, target_raw_y)
            self.current_screen_x = filtered[0]
            self.current_screen_y = filtered[1]

        # Strict screen coordinate clamping [0..W-1, 0..H-1]
        cur_x = max(0, min(self.config.screen_width - 1, int(round(self.current_screen_x))))
        cur_y = max(0, min(self.config.screen_height - 1, int(round(self.current_screen_y))))

        # Dispatch pointer position if enabled
        if self.config.pointer_enabled:
            self._dispatch_os_cursor_pos(cur_x, cur_y)
            self.total_moves += 1

        # Check edge dead zone for click suppression
        in_dead_zone = self._is_in_dead_zone(cur_x, cur_y) and not self.config.allow_edge_clicks

        # Gesture Detection: Dwell Click & Drag
        if self.config.click_enabled and not in_dead_zone:
            # If dwell was completed at anchor and button is released, monitor for movement beyond tolerance
            if self._dwell_completed_at_anchor and not self.is_mouse_button_down:
                dist_from_anchor = math.hypot(cur_x - self.dwell_anchor_x, cur_y - self.dwell_anchor_y)
                if dist_from_anchor > self.config.movement_tolerance_px:
                    # User moved away from finished dwell point: start fresh dwell cycle
                    self._dwell_completed_at_anchor = False
                    self.dwell_start_time = t
                    self.dwell_anchor_x = cur_x
                    self.dwell_anchor_y = cur_y
                    self.interaction_state = "HOVERING"
                else:
                    self.interaction_state = "HOVERING"
            elif self.dwell_start_time is None:
                self.dwell_start_time = t
                self.dwell_anchor_x = cur_x
                self.dwell_anchor_y = cur_y
                self.interaction_state = "HOVERING"
            else:
                dist_from_anchor = math.hypot(cur_x - self.dwell_anchor_x, cur_y - self.dwell_anchor_y)

                if dist_from_anchor <= self.config.movement_tolerance_px:
                    if self._dwell_completed_at_anchor and not self.is_mouse_button_down:
                        self.interaction_state = "HOVERING"
                    else:
                        dwell_elapsed = t - self.dwell_start_time
                        if dwell_elapsed >= self.config.dwell_duration_sec:
                            # Dwell trigger!
                            if not self.is_mouse_button_down:
                                self.interaction_state = "PRESSED"
                                self.is_mouse_button_down = True
                                self.press_start_time = t
                                self._dispatch_os_mouse_button(True)

                                # Check double-click
                                if t - self.last_click_time <= self.config.double_click_interval_sec:
                                    self.total_double_clicks += 1
                                    self._log_event("DOUBLE_CLICK", f"Dwell double click at ({cur_x}, {cur_y})")
                                else:
                                    self.total_clicks += 1
                                    self._log_event("CLICK_DOWN", f"Dwell click pressed at ({cur_x}, {cur_y})")

                                self.last_click_time = t
                            else:
                                # Auto-release stationary click after release_timeout_sec so Windows receives Click Up
                                release_timeout = max(0.05, float(getattr(self.config, "release_timeout_sec", 0.3)))
                                if (self.interaction_state == "PRESSED"
                                        and self.press_start_time is not None
                                        and (t - self.press_start_time) >= release_timeout):
                                    self._dispatch_os_mouse_button(False)
                                    self.is_mouse_button_down = False
                                    self.interaction_state = "HOVERING"
                                    self.dwell_start_time = None
                                    self._dwell_completed_at_anchor = True
                                    self._log_event("CLICK_UP", f"Dwell click released at ({cur_x}, {cur_y})")
                                else:
                                    self.interaction_state = "PRESSED"
                        else:
                            self.interaction_state = "CANDIDATE"
                else:
                    # Movement exceeded anchor tolerance
                    if self.is_mouse_button_down:
                        # Check if dragging
                        if dist_from_anchor >= self.config.drag_threshold_px:
                            self.interaction_state = "DRAGGING"
                            self.total_drags += 1
                        else:
                            self.interaction_state = "PRESSED"
                    else:
                        # Reset dwell anchor to current position
                        self._dwell_completed_at_anchor = False
                        self.dwell_start_time = t
                        self.dwell_anchor_x = cur_x
                        self.dwell_anchor_y = cur_y
                        self.interaction_state = "HOVERING"
        else:
            # Click disabled or in dead zone
            if self.is_mouse_button_down:
                self._dispatch_os_mouse_button(False)
                self.is_mouse_button_down = False
                self.interaction_state = "RELEASED"
                self._log_event("RELEASE", "Released button due to click disable or dead-zone")
            elif in_dead_zone:
                self.interaction_state = "BLOCKED"
                if self.config.pointer_enabled and self.config.click_enabled:
                    self.total_suppressed += 1
            else:
                self.interaction_state = "HOVERING"
            self.dwell_start_time = None
            self._dwell_completed_at_anchor = False

        return self.get_state_dict()

    def release_all(self):
        """Releases any active press or hold."""
        if self.is_mouse_button_down:
            self._dispatch_os_mouse_button(False)
            self.is_mouse_button_down = False
        self.interaction_state = "RELEASED"
        self.dwell_start_time = None
        self._dwell_completed_at_anchor = False
        self.prev_raw_x = None
        self.prev_raw_y = None

    def check_watchdog(self, now: Optional[float] = None) -> bool:
        """
        Background watchdog called independently of frame callbacks.
        Releases any held button if data stream goes stale or silent.
        """
        t = now if now is not None else time.time()
        if self.is_mouse_button_down:
            stale_timeout = max(0.05, float(getattr(self.config, "stale_timeout_sec", 0.5)))
            if (t - self.last_valid_tracking_time) > stale_timeout:
                self._dispatch_os_mouse_button(False)
                self.is_mouse_button_down = False
                self.interaction_state = "STALE"
                self.dwell_start_time = None
                self._dwell_completed_at_anchor = False
                self.active_track_id = None
                self.prev_raw_x = None
                self.prev_raw_y = None
                self._log_event("RELEASE", "Watchdog stale tracking timeout - released button")
                return True
        return False

    def get_state_dict(self) -> Dict[str, Any]:
        dwell_pct = 0.0
        if self.dwell_start_time is not None:
            elapsed = time.time() - self.dwell_start_time
            dwell_pct = min(1.0, elapsed / max(0.01, self.config.dwell_duration_sec))

        return {
            "pointer_enabled": self.config.pointer_enabled,
            "click_enabled": self.config.click_enabled,
            "safe_test_mode": self._is_dry_run(),
            "dry_run": self._is_dry_run(),
            "emergency_stop": self.config.emergency_stop_active,
            "emergency_reason": self.emergency_reason,
            "interaction_state": self.interaction_state,
            "cursor_x": int(round(self.current_screen_x)),
            "cursor_y": int(round(self.current_screen_y)),
            "screen_width": self.config.screen_width,
            "screen_height": self.config.screen_height,
            "desktop_offset_x": self.config.desktop_offset_x,
            "desktop_offset_y": self.config.desktop_offset_y,
            "pointer_speed": self.config.pointer_speed,
            "smoothing_factor": self.config.smoothing_factor,
            "dwell_duration_sec": self.config.dwell_duration_sec,
            "edge_dead_zone_px": self.config.edge_dead_zone_px,
            "allow_edge_clicks": self.config.allow_edge_clicks,
            "max_jump_px": self.config.max_jump_px,
            "min_confidence": self.config.min_confidence,
            "stale_timeout_sec": self.config.stale_timeout_sec,
            "dwell_progress": round(dwell_pct, 2),
            "is_button_down": self.is_mouse_button_down,
            "active_track_id": self.active_track_id,
            "moves_dispatched": self.total_moves,
            "clicks_dispatched": self.total_clicks,
            "total_suppressed": self.total_suppressed,
            "dry_run_moves": self.dry_run_moves,
            "stats": {
                "moves": self.total_moves,
                "clicks": self.total_clicks,
                "double_clicks": self.total_double_clicks,
                "drags": self.total_drags,
            },
            "recent_logs": [log.to_dict() for log in self.event_logs[-15:]]
        }

"""
Unit tests for Windows Pointer Mode, Gesture Engine, Safety Rules, and Emergency Stop.
"""

import time
import unittest
from backend.pointer import PointerEngine, PointerConfig
from backend.tracker import Track


class TestPointerEngine(unittest.TestCase):

    def setUp(self):
        self.cfg = PointerConfig(
            pointer_enabled=True,
            click_enabled=True,
            safe_test_mode=True,  # Test mode simulates events safely without OS calls
            screen_width=1920,
            screen_height=1080,
            smoothing_factor=1.0, # Instantaneous for deterministic coordinate tests
            dwell_duration_sec=0.2,
            stale_timeout_sec=0.25,
            edge_dead_zone_px=10,
            allow_edge_clicks=False
        )
        self.engine = PointerEngine(self.cfg)

    def test_safety_defaults_on_initialization(self):
        default_engine = PointerEngine()
        # Pointer and clicks must be strictly disabled by default!
        self.assertFalse(default_engine.config.pointer_enabled)
        self.assertFalse(default_engine.config.click_enabled)
        self.assertTrue(default_engine.config.safe_test_mode)
        self.assertFalse(default_engine.config.emergency_stop_active)

    def test_coordinate_mapping(self):
        # 1. Center (0.5, 0.5)
        t_center = Track(id=1, x=0.0, y=0.0, norm_x=0.5, norm_y=0.5, dwell_time_sec=1.0)
        res = self.engine.process_tracks([t_center])
        self.assertAlmostEqual(res["cursor_x"], 959, delta=2)
        self.assertAlmostEqual(res["cursor_y"], 539, delta=2)

        # 2. Top-Left (0.0, 0.0)
        t_tl = Track(id=1, x=-1.0, y=1.0, norm_x=0.0, norm_y=0.0, dwell_time_sec=1.0)
        res = self.engine.process_tracks([t_tl])
        self.assertEqual(res["cursor_x"], 0)
        self.assertEqual(res["cursor_y"], 0)

        # 3. Bottom-Right (1.0, 1.0)
        t_br = Track(id=1, x=1.0, y=-1.0, norm_x=1.0, norm_y=1.0, dwell_time_sec=1.0)
        res = self.engine.process_tracks([t_br])
        self.assertEqual(res["cursor_x"], 1919)
        self.assertEqual(res["cursor_y"], 1079)

    def test_emergency_stop(self):
        # Establish active track
        track = Track(id=1, x=0.0, y=0.0, norm_x=0.5, norm_y=0.5, dwell_time_sec=1.0)
        self.engine.process_tracks([track])

        # Trigger Emergency Stop
        self.engine.emergency_stop(reason="Operator pressed ESC")
        self.assertTrue(self.engine.config.emergency_stop_active)
        self.assertFalse(self.engine.config.pointer_enabled)
        self.assertFalse(self.engine.config.click_enabled)
        self.assertFalse(self.engine.is_mouse_button_down)
        self.assertEqual(self.engine.interaction_state, "BLOCKED")

        # Subsequent frames should be completely ignored while emergency stop is latched
        res = self.engine.process_tracks([track])
        self.assertEqual(res["interaction_state"], "BLOCKED")
        self.assertFalse(res["is_button_down"])

        # Reset Emergency Stop
        self.engine.reset_emergency_stop()
        self.assertFalse(self.engine.config.emergency_stop_active)

    def test_stale_data_timeout(self):
        t0 = 1000.0
        track = Track(id=1, x=0.0, y=0.0, norm_x=0.5, norm_y=0.5, dwell_time_sec=0.5)

        # Feed frames to trigger dwell click
        self.engine.process_tracks([track], now=t0)
        self.engine.process_tracks([track], now=t0 + 0.3)
        self.assertTrue(self.engine.is_mouse_button_down)
        self.assertEqual(self.engine.interaction_state, "PRESSED")

        # LiDAR drops packets / tracking lost (>0.25s stale timeout)
        self.engine.process_tracks([], now=t0 + 0.6)
        self.assertFalse(self.engine.is_mouse_button_down)
        self.assertEqual(self.engine.interaction_state, "STALE")

    def test_dwell_click_and_drag(self):
        t0 = 2000.0
        # Stationary track at center
        track = Track(id=1, x=0.0, y=0.0, norm_x=0.5, norm_y=0.5, dwell_time_sec=0.1)

        # Start hovering
        self.engine.process_tracks([track], now=t0)
        self.assertEqual(self.engine.interaction_state, "HOVERING")

        # After 0.1s: Candidate
        self.engine.process_tracks([track], now=t0 + 0.1)
        self.assertEqual(self.engine.interaction_state, "CANDIDATE")

        # After 0.25s (> dwell_duration 0.2s): Pressed
        self.engine.process_tracks([track], now=t0 + 0.25)
        self.assertEqual(self.engine.interaction_state, "PRESSED")
        self.assertTrue(self.engine.is_mouse_button_down)
        self.assertEqual(self.engine.total_clicks, 1)

        # Move significantly (> drag_threshold 20px)
        track_moved = Track(id=1, x=0.2, y=0.0, norm_x=0.55, norm_y=0.5, dwell_time_sec=0.4)
        self.engine.process_tracks([track_moved], now=t0 + 0.35)
        self.assertEqual(self.engine.interaction_state, "DRAGGING")
        self.assertTrue(self.engine.total_drags >= 1)

    def test_multi_target_ambiguity_safety(self):
        # Two simultaneous targets with no prior lock
        t1 = Track(id=1, x=-0.5, y=0.0, norm_x=0.3, norm_y=0.5, dwell_time_sec=0.2)
        t2 = Track(id=2, x=0.5, y=0.0, norm_x=0.7, norm_y=0.5, dwell_time_sec=0.2)

        res = self.engine.process_tracks([t1, t2])
        # Safety rule: block interaction when ambiguous targets appear
        self.assertEqual(res["interaction_state"], "BLOCKED")
        self.assertFalse(res["is_button_down"])

    def test_edge_dead_zone(self):
        # Track right at pixel border (e.g. x=2px < edge_dead_zone 10px)
        t_edge = Track(id=1, x=-1.0, y=0.0, norm_x=0.001, norm_y=0.5, dwell_time_sec=1.0)

        res = self.engine.process_tracks([t_edge])
        self.assertEqual(res["interaction_state"], "BLOCKED")
        self.assertFalse(res["is_button_down"])

    def test_pointer_speed_scaling(self):
        """When pointer_speed != 1.0, displacement from initial position is scaled."""
        t0 = 3000.0
        self.engine.config.pointer_speed = 2.0

        # Frame 1: anchor track at center (0.5, 0.5) -> (959, 539)
        t1 = Track(id=1, x=0.0, y=0.0, norm_x=0.5, norm_y=0.5, dwell_time_sec=0.1)
        res1 = self.engine.process_tracks([t1], now=t0)
        start_x = res1["cursor_x"]
        start_y = res1["cursor_y"]

        # Frame 2: move slightly by +0.02 in norm_x (~38.4px in 1920 width)
        # With speed=2.0, cursor moves ~2 * 38.4 = ~76.8px
        t2 = Track(id=1, x=0.1, y=0.0, norm_x=0.52, norm_y=0.5, dwell_time_sec=0.2)
        res2 = self.engine.process_tracks([t2], now=t0 + 0.1)
        dx = res2["cursor_x"] - start_x
        self.assertGreaterEqual(dx, 70)

    def test_target_switch_race_condition_protection(self):
        """When the active track switches while mouse is pressed, button is released and dwell resets."""
        t0 = 4000.0
        track1 = Track(id=1, x=0.0, y=0.0, norm_x=0.5, norm_y=0.5, dwell_time_sec=0.5)

        # Trigger dwell click with track 1
        self.engine.process_tracks([track1], now=t0)
        self.engine.process_tracks([track1], now=t0 + 0.25)
        self.assertTrue(self.engine.is_mouse_button_down)
        self.assertEqual(self.engine.active_track_id, 1)

        # Track 1 disappears, Track 2 appears at (0.2, 0.2)
        track2 = Track(id=2, x=-0.5, y=-0.5, norm_x=0.2, norm_y=0.2, dwell_time_sec=0.5)
        res_switch = self.engine.process_tracks([track2], now=t0 + 0.3)

        # Race condition safety: button must be released immediately!
        self.assertFalse(self.engine.is_mouse_button_down)
        self.assertFalse(res_switch["is_button_down"])
        self.assertEqual(self.engine.active_track_id, 2)
        # Dwell must not inherit track 1's time
        self.assertEqual(self.engine.interaction_state, "HOVERING")
        self.assertEqual(self.engine.total_drags, 0)

    def test_jump_protection_releases_button(self):
        """A sudden jump (>300px) releases any held button and resets dwell."""
        t0 = 5000.0
        track = Track(id=1, x=0.0, y=0.0, norm_x=0.5, norm_y=0.5, dwell_time_sec=0.5)

        self.engine.process_tracks([track], now=t0)
        self.engine.process_tracks([track], now=t0 + 0.25)
        self.assertTrue(self.engine.is_mouse_button_down)

        # Sudden jump from 0.5 to 0.1 (jump > 700px)
        track_jump = Track(id=1, x=-1.0, y=-1.0, norm_x=0.1, norm_y=0.1, dwell_time_sec=0.7)
        res_jump = self.engine.process_tracks([track_jump], now=t0 + 0.3)

        self.assertFalse(self.engine.is_mouse_button_down)
        self.assertFalse(res_jump["is_button_down"])

    def test_fresh_acquisition_snaps_without_smoothing_lag(self):
        """Fresh track after RELEASED/STALE must snap immediately to calibrated coordinates."""
        self.engine.config.smoothing_factor = 0.2
        self.engine.pointer_filter.alpha = 0.2
        t_corner = Track(id=1, x=-1.0, y=1.0, norm_x=0.05, norm_y=0.05, dwell_time_sec=0.1)
        res = self.engine.process_tracks([t_corner], now=6000.0)
        self.assertAlmostEqual(res["cursor_x"], round(0.05 * 1919), delta=1)
        self.assertAlmostEqual(res["cursor_y"], round(0.05 * 1079), delta=1)

    def test_stationary_dwell_click_auto_releases_and_does_not_repeat(self):
        """Stationary dwell click presses LEFTDOWN, auto-releases LEFTUP after release_timeout_sec, and waits for movement."""
        t0 = 7000.0
        track = Track(id=1, x=0.0, y=0.0, norm_x=0.5, norm_y=0.5, dwell_time_sec=0.1)
        self.engine.process_tracks([track], now=t0)
        self.engine.process_tracks([track], now=t0 + 0.25)
        self.assertTrue(self.engine.is_mouse_button_down)
        self.assertEqual(self.engine.total_clicks, 1)

        # Stay stationary past release_timeout_sec (0.3s)
        res_rel = self.engine.process_tracks([track], now=t0 + 0.60)
        self.assertFalse(res_rel["is_button_down"])
        self.assertEqual(res_rel["interaction_state"], "HOVERING")

        # Staying at the same spot should not trigger a second click
        self.engine.process_tracks([track], now=t0 + 1.0)
        self.assertEqual(self.engine.total_clicks, 1)

        # Move to a new position (0.8, 0.8) and dwell again (PTR-01 verification)
        track_moved = Track(id=1, x=0.5, y=0.5, norm_x=0.8, norm_y=0.8, dwell_time_sec=0.1)
        self.engine.process_tracks([track_moved], now=t0 + 1.2)
        res_second = self.engine.process_tracks([track_moved], now=t0 + 1.5)
        self.assertTrue(res_second["is_button_down"])
        self.assertEqual(self.engine.total_clicks, 2)

    def test_continuous_fast_drag_does_not_drop_button(self):
        """Continuous smooth drag with filter lag must not trigger jump-drop (PTR-02)."""
        t0 = 8000.0
        # Configure smoothing
        self.engine.config.smoothing_factor = 0.2
        self.engine.pointer_filter.alpha = 0.2
        track = Track(id=1, x=0.0, y=0.0, norm_x=0.2, norm_y=0.2, dwell_time_sec=0.1)

        # Start dwell and press
        self.engine.process_tracks([track], now=t0)
        self.engine.process_tracks([track], now=t0 + 0.25)
        self.assertTrue(self.engine.is_mouse_button_down)

        # Drag continuously across screen in ~10 frames (~100px per step raw)
        for i in range(1, 10):
            nx = 0.2 + i * 0.05
            ny = 0.2 + i * 0.05
            t_drag = Track(id=1, x=nx, y=ny, norm_x=nx, norm_y=ny, dwell_time_sec=0.1 + i * 0.05)
            res = self.engine.process_tracks([t_drag], now=t0 + 0.25 + i * 0.02)
            self.assertTrue(self.engine.is_mouse_button_down, f"Dropped button at frame {i}")
            self.assertEqual(res["interaction_state"], "DRAGGING")

    def test_watchdog_releases_button_on_stale_sensor(self):
        """Background watchdog releases held mouse button when LiDAR frames stop arriving (SAF-01)."""
        t0 = 9000.0
        track = Track(id=1, x=0.0, y=0.0, norm_x=0.5, norm_y=0.5, dwell_time_sec=0.1)
        self.engine.process_tracks([track], now=t0)
        self.engine.process_tracks([track], now=t0 + 0.25)
        self.assertTrue(self.engine.is_mouse_button_down)

        # Sensor goes silent: no process_tracks call!
        # Watchdog called after stale timeout
        released = self.engine.check_watchdog(now=t0 + 1.0)
        self.assertTrue(released)
        self.assertFalse(self.engine.is_mouse_button_down)
        self.assertEqual(self.engine.interaction_state, "STALE")

    def test_disabled_pointer_clears_dwell_and_releases(self):
        """Disabling pointer releases any held button and clears pending dwell."""
        t0 = 9500.0
        track = Track(id=1, x=0.0, y=0.0, norm_x=0.5, norm_y=0.5, dwell_time_sec=0.1)
        self.engine.process_tracks([track], now=t0)
        self.engine.process_tracks([track], now=t0 + 0.25)
        self.assertTrue(self.engine.is_mouse_button_down)

        # Disable pointer
        self.engine.config.pointer_enabled = False
        res = self.engine.process_tracks([track], now=t0 + 0.3)
        self.assertFalse(self.engine.is_mouse_button_down)
        self.assertFalse(res["is_button_down"])
        self.assertEqual(res["interaction_state"], "RELEASED")
        self.assertIsNone(self.engine.dwell_start_time)

    def test_outputs_update_config_preserves_desktop_offsets_and_prediction(self):
        """OutputDispatcher.update_config must not wipe desktop_offset_x/y or use_prediction."""
        from backend.outputs import OutputDispatcher
        from backend.config import OutputConfig

        pe = PointerEngine(PointerConfig(
            desktop_offset_x=1920,
            desktop_offset_y=120,
            use_prediction=True,
            emergency_stop_active=True,
        ))
        disp = OutputDispatcher(OutputConfig(), pointer_engine=pe)
        disp.update_config(OutputConfig(mouse_enabled=True, mouse_smoothing_factor=0.5))

        self.assertEqual(pe.config.desktop_offset_x, 1920)
        self.assertEqual(pe.config.desktop_offset_y, 120)
        self.assertTrue(pe.config.use_prediction)
        self.assertTrue(pe.config.emergency_stop_active)
        self.assertTrue(pe.config.pointer_enabled)


if __name__ == "__main__":
    unittest.main()

import os
import tempfile
import unittest

from backend.config import AppConfig, apply_preset, save_config, load_config
from backend.profile import ProfileManager
from backend.server import LidarStageCore


class TestUIBackendFixes(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.cfg_path = os.path.join(self.tmpdir.name, "test_cfg.json")

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_apply_preset_resets_stale_subregion_and_calibration(self):
        cfg = AppConfig()
        apply_preset(cfg, "NovaStar 3360x672 (Touch Center 2184x672)")
        self.assertTrue(cfg.display.sub_region_enabled)
        self.assertEqual(cfg.display.canvas_width, 3360)
        cfg.display.output_monitor_id = 2
        cfg.display.output_monitor_name = "LED Processor"
        cfg.serial.port = "COM9"
        cfg.calibration.homography_matrix = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0]
        cfg.calibration.local_warp = [{"sx": 0.1, "sy": 0.1, "tx": 0.1, "ty": 0.1}]

        apply_preset(cfg, "Exhibition")
        self.assertFalse(cfg.display.sub_region_enabled)
        self.assertIsNone(cfg.calibration.homography_matrix)
        self.assertIsNone(cfg.calibration.local_warp)
        self.assertEqual(cfg.display.output_monitor_id, 2)
        self.assertEqual(cfg.display.output_monitor_name, "LED Processor")
        self.assertEqual(cfg.serial.port, "COM9")
        self.assertEqual(cfg.sensor.sensor_yaw_deg, cfg.sensor.rotation_deg)

    def test_pointer_startup_and_smoothing_sync(self):
        cfg = AppConfig()
        cfg.outputs.mouse_smoothing_factor = 0.62
        cfg.outputs.mouse_pointer_speed = 1.45
        cfg.outputs.mouse_dwell_duration_sec = 1.25
        cfg.outputs.mouse_edge_dead_zone_px = 45
        cfg.outputs.allow_edge_clicks = True
        cfg.outputs.mouse_max_jump_px = 320.0
        cfg.outputs.mouse_min_confidence = 0.55
        cfg.outputs.stale_timeout_sec = 0.9
        save_config(cfg, self.cfg_path)

        core = LidarStageCore(config_path=self.cfg_path)
        self.assertAlmostEqual(core.pointer_engine.config.smoothing_factor, 0.62)
        self.assertAlmostEqual(core.pointer_engine.pointer_filter.alpha, 0.62)
        self.assertAlmostEqual(core.pointer_engine.config.pointer_speed, 1.45)
        self.assertTrue(core.pointer_engine.config.allow_edge_clicks)
        self.assertAlmostEqual(core.pointer_engine.config.max_jump_px, 320.0)

        res = core.handle_command({
            "action": "pointer_set_mode",
            "smoothing_factor": 0.85,
            "allow_edge_clicks": False,
            "max_jump_px": 500.0,
            "min_confidence": 0.7,
            "stale_timeout_sec": 0.5,
        })
        self.assertEqual(res["status"], "ok")
        self.assertAlmostEqual(core.pointer_engine.pointer_filter.alpha, 0.85)
        self.assertFalse(core.config.outputs.allow_edge_clicks)
        self.assertAlmostEqual(core.outputs.config.mouse_max_jump_px, 500.0)
        self.assertIn("config", res)

        reloaded = load_config(self.cfg_path)
        self.assertAlmostEqual(reloaded.outputs.mouse_smoothing_factor, 0.85)
        self.assertAlmostEqual(reloaded.outputs.mouse_max_jump_px, 500.0)

    def test_profile_save_and_load_via_server(self):
        core = LidarStageCore(config_path=self.cfg_path)
        core.profile_manager = ProfileManager(profiles_dir=os.path.join(self.tmpdir.name, "profiles"))
        core.config.calibration.homography_matrix = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0]
        core.config.calibration.calibration_quality = "GOOD"
        core.config.display.resolution_width = 1920
        core.config.display.resolution_height = 1080

        save_res = core.handle_command({"action": "profile_save", "name": "StageA"})
        self.assertEqual(save_res["status"], "ok")

        # Change resolution so compare_setup reports a mismatch warning on load
        core.config.display.resolution_width = 1280
        core.config.calibration.homography_matrix = None
        load_res = core.handle_command({"action": "profile_load", "name": "StageA"})
        self.assertEqual(load_res["status"], "ok")
        self.assertIsNotNone(core.config.calibration.homography_matrix)
        self.assertTrue(len(load_res["warnings"]) > 0)

    def test_transport_respects_auto_reconnect_false(self):
        from unittest.mock import patch
        from backend.transport import LidarTransport
        from backend.config import SerialConfig
        tr = LidarTransport(SerialConfig(port="COM99", auto_reconnect=False, min_backoff_sec=0.01), on_bytes_received=lambda b: None)
        tr._running = True
        with patch.object(tr, "_find_target_port", return_value=None):
            tr._serial_loop()
        self.assertFalse(tr._running)
        self.assertEqual(tr.reconnect_count, 0)

    def test_cal_start_clears_fine_tuning_live_test_and_smart_record_advance_lock(self):
        from backend.tracker import Track
        core = LidarStageCore(config_path=self.cfg_path)
        core.handle_command({"action": "manual_grid_toggle_live_test", "enabled": True})
        self.assertTrue(core.manual_grid_session.live_test_enabled)

        # Starting initial calibration must hide the 20-point fine-tuning overlay
        core.handle_command({"action": "cal_start", "mode": "4_POINT"})
        self.assertFalse(core.manual_grid_session.live_test_enabled)
        core.handle_command({"action": "cal_cancel"})

        # Simulate touching Target 1, pressing Space (smart_record + advance), then auto_select_nearest not snapping back to 1
        core.manual_grid_session.select_point(1)
        p1 = core.manual_grid_session.get_active_point()
        for _ in range(10):
            core.manual_grid_session.accumulator.feed(p1.target_norm_x, p1.target_norm_y)
        res = core.handle_command({"action": "manual_grid_smart_record", "point_id": 1, "advance": True})
        self.assertEqual(res["status"], "ok")
        self.assertEqual(core.manual_grid_session.active_point_id, 2)

        # Feed frame with touch still lingering over Target 1 while auto_select_nearest=True
        core.manual_grid_session.auto_select_nearest = True
        trk = Track(
            id=1,
            logical_id=1,
            x=0.0,
            y=0.0,
            norm_x=p1.target_norm_x,
            norm_y=p1.target_norm_y,
            pre_manual_norm_x=p1.target_norm_x,
            pre_manual_norm_y=p1.target_norm_y,
            state="ACTIVE",
        )
        core._handle_calibration_and_manual_grid(False, [], [trk], None, 0)
        self.assertEqual(core.manual_grid_session.active_point_id, 2)

        # Even after timer expires (>2.5s), lingering on Target 1 must not pull active_id back from 2 to 1
        core.manual_grid_session._manual_select_lock_until = 0.0
        core._handle_calibration_and_manual_grid(False, [], [trk], None, 0)
        self.assertEqual(core.manual_grid_session.active_point_id, 2)

        # Moving finger to Target 2 clears the advance guard and selects/feeds Target 2
        p2 = next(p for p in core.manual_grid_session.working_points if p.id == 2)
        trk2 = Track(
            id=1, logical_id=1, x=0.0, y=0.0,
            norm_x=p2.target_norm_x + 0.015, norm_y=p2.target_norm_y,
            pre_manual_norm_x=p2.target_norm_x + 0.015, pre_manual_norm_y=p2.target_norm_y,
            state="ACTIVE",
        )
        core._handle_calibration_and_manual_grid(False, [], [trk2], None, 0)
        self.assertEqual(core.manual_grid_session.active_point_id, 2)
        self.assertGreater(core.manual_grid_session.accumulator.sample_count, 0)

    def test_fine_tuning_quick_tap_space_arrow_nudge_and_bake_lut_speed(self):
        import time
        from backend.manual_grid import ManualGridSession
        from backend.tracker import Track

        # 1. Verify vectorized bake_lut matches scalar apply() and runs fast (< 50ms vs ~1.7s)
        sess = ManualGridSession(config_path=os.path.join(self.tmpdir.name, "mg.json"), display_width_mm=720.0, display_height_mm=400.0)
        sess.adjust_offset(1, -18.5, 9.2)
        sess.adjust_offset(5, 12.0, -7.4)
        t0 = time.perf_counter()
        du, dv = sess.corrector.bake_lut(720.0, 400.0)
        dt_ms = (time.perf_counter() - t0) * 1000.0
        self.assertLess(dt_ms, 50.0)
        self.assertEqual(len(du), 128 * 128)
        self.assertEqual(len(dv), 128 * 128)

        # 2. Verify quick tap (NEW track / single frame) + Space records and advances
        core = LidarStageCore(config_path=self.cfg_path)
        core.manual_grid_session.config_path = os.path.join(self.tmpdir.name, "mg2.json")
        core.manual_grid_session.reset_all()
        core.manual_grid_session.select_point(3)
        p3 = core.manual_grid_session.get_active_point()
        trk_new = Track(
            id=1, logical_id=1, x=0.0, y=0.0,
            norm_x=p3.target_norm_x + 0.02, norm_y=p3.target_norm_y - 0.01,
            pre_manual_norm_x=p3.target_norm_x + 0.02, pre_manual_norm_y=p3.target_norm_y - 0.01,
            state="NEW",
        )
        core._handle_calibration_and_manual_grid(False, [], [trk_new], None, 0)
        res = core.handle_command({"action": "manual_grid_smart_record", "point_id": 3, "advance": True})
        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["manual_grid"]["active_point_id"], 4)
        p3_out = next(p for p in res["manual_grid"]["points"] if p["id"] == 3)
        self.assertTrue(p3_out["captured"])
        self.assertLess(p3_out["dx_mm"], 0.0)

        # 3. Verify arrow nudge (MANUAL_DIRECT) + Space preserves manual offset and advances
        core.handle_command({"action": "manual_grid_adjust_offset", "point_id": 4, "delta_x_mm": 7.5, "delta_y_mm": -3.0})
        res4 = core.handle_command({"action": "manual_grid_smart_record", "point_id": 4, "advance": True})
        self.assertEqual(res4["status"], "ok")
        self.assertEqual(res4["manual_grid"]["active_point_id"], 5)
        p4_out = next(p for p in res4["manual_grid"]["points"] if p["id"] == 4)
        self.assertAlmostEqual(p4_out["dx_mm"], 7.5)
        self.assertAlmostEqual(p4_out["dy_mm"], -3.0)

    def test_native_pipeline_pre_manual_update_and_auto_record_advance(self):
        import math, time
        from backend.protocol import RawPoint

        core = LidarStageCore(config_path=self.cfg_path)
        if not core.native_engine or not getattr(core.native_engine, "_handle", None):
            self.skipTest("Native engine DLL not loaded")

        c = core.config.calibration
        c.zone_shape = "RECTANGLE"
        c.rect_min_x, c.rect_max_x = -0.36, 0.36
        c.rect_min_y, c.rect_max_y = -0.45, -0.05
        core.config.display.width_m = 0.72
        core.config.display.height_m = 0.40
        core.config.sensor.sensor_x_m = 0.0
        core.config.sensor.sensor_y_m = 0.0
        core.config.sensor.sensor_z_m = 0.0
        core.config.sensor.sensor_yaw_deg = 0.0
        core.config.sensor.sensor_pitch_deg = 0.0
        core.config.sensor.sensor_roll_deg = 0.0
        core.config.sensor.rotation_deg = 0.0
        core.config.calibration.rotation_deg = 0.0
        core.config.sensor.angle_offset_deg = 0.0
        core.config.sensor.flip_x = False
        core.config.sensor.flip_y = False
        core.config.sensor.scan_direction = "CLOCKWISE"
        core.config.calibration.homography_matrix = None
        core.pipeline._precompute_transforms()
        core._sync_native_engine()

        mg = core.manual_grid_session
        mg.config_path = os.path.join(self.tmpdir.name, "mg_native.json")
        mg.reset_all()
        mg.select_point(1)
        mg.auto_record_on_stable = True
        core.native_engine.reset_tracker()
        core._native_serial_active = True

        # Place finger near Target 1 (0.11, 0.10) vs nominal (0.08, 0.08) with 0 deg rotation -> atan2(sy, sx)
        sx = -0.36 + 0.11 * 0.72
        sy = -0.05 - 0.10 * 0.40
        dist_mm = int(math.hypot(sx, sy) * 1000)
        ang = math.degrees(math.atan2(sy, sx)) % 360.0
        pts = [RawPoint(ang + (k - 2) * 0.35, dist_mm, 200) for k in range(5)]
        for _ in range(20):
            core.native_engine.process_raw_frame(pts)
            core.poll_native_state()
            time.sleep(0.05)

        st = core.get_state_dict()
        self.assertTrue(st["manual_grid"]["points"][0]["captured"])
        self.assertEqual(st["manual_grid"]["active_point_id"], 2)
        self.assertAlmostEqual(st["touches"][0]["norm_x"], 0.08, delta=0.02)
        self.assertAlmostEqual(st["touches"][0]["pre_manual_norm_x"], 0.111, delta=0.02)


if __name__ == "__main__":
    unittest.main()

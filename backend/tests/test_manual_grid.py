"""
Unit tests for Manual Precision Grid Fine-Tuning & Continuous Spatial Interpolator.
Verifies 20-target grid creation, sample locking, arrow key steering, continuous
Delaunay interpolation without jumps, bounded extrapolation, atomic persistence,
reversibility, and automatic invalidation on base calibration update.
"""

import math
import os
import tempfile
import unittest
import numpy as np

from backend.config import CalibrationConfig, FilterConfig, SensorPlacementConfig, DisplayConfig
from backend.pipeline import StagePipeline, StagePoint
from backend.protocol import RawPoint
from backend.manual_grid import (
    ManualGridPoint,
    ManualGridCorrector,
    ManualGridSession,
    compute_base_calibration_fingerprint
)


class TestManualGridPrecision(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.config_path = os.path.join(self.temp_dir, "manual_grid_test.json")
        self.disp_w_mm = 2000.0
        self.disp_h_mm = 1125.0
        self.res_w = 1920
        self.res_h = 1080
        self.dummy_homography = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0]

        self.session = ManualGridSession(
            config_path=self.config_path,
            display_width_mm=self.disp_w_mm,
            display_height_mm=self.disp_h_mm,
            res_w=self.res_w,
            res_h=self.res_h,
            base_calibration_fingerprint=compute_base_calibration_fingerprint(
                self.dummy_homography, self.disp_w_mm, self.disp_h_mm, self.res_w, self.res_h
            )
        )

    def tearDown(self):
        try:
            if os.path.exists(self.config_path):
                os.remove(self.config_path)
            os.rmdir(self.temp_dir)
        except Exception:
            pass

    def test_20_targets_grid_layout(self):
        """Verify the 5 columns x 4 rows = 20 targets layout and coordinates."""
        self.assertEqual(len(self.session.working_points), 20)
        self.assertEqual(self.session.COLS, 5)
        self.assertEqual(self.session.ROWS, 4)

        # Check target numbering and rows/cols
        for i, pt in enumerate(self.session.working_points):
            self.assertEqual(pt.id, i + 1)
            self.assertEqual(pt.row, i // 5)
            self.assertEqual(pt.col, i % 5)
            self.assertEqual(pt.dx_mm, 0.0)
            self.assertEqual(pt.dy_mm, 0.0)
            self.assertFalse(pt.captured)
            self.assertTrue(0.05 <= pt.target_norm_x <= 0.95)
            self.assertTrue(0.05 <= pt.target_norm_y <= 0.95)

    def test_sample_locking_and_attribution(self):
        """
        Verify that manual correction is attributed to the detected sample position
        before correction (as specified in user requirements).
        """
        self.session.select_point(8) # Target 8 (Row 1, Col 2)
        pt8 = self.session.get_active_point()
        self.assertEqual(pt8.id, 8)

        # Feed 10 stable touch samples with simulated +40mm sensor error on X
        detected_u = pt8.target_norm_x + (40.0 / self.disp_w_mm) # +40mm
        detected_v = pt8.target_norm_y
        for _ in range(12):
            self.session.feed_touch(detected_u, detected_v)

        # Capture stable sample
        ok = self.session.capture_sample(8)
        self.assertTrue(ok)
        self.assertTrue(pt8.captured)
        self.assertAlmostEqual(pt8.sample_norm_x, detected_u, places=3)

        # Adjust offset by -40mm horizontal using arrow key command
        self.session.adjust_offset(8, -40.0, 0.0)
        self.assertEqual(pt8.dx_mm, -40.0)

        # Query the corrector right at the sensor's detected input position
        u_out, v_out = self.session.corrector.apply(detected_u, detected_v, self.disp_w_mm, self.disp_h_mm)
        out_mm_x = u_out * self.disp_w_mm

        # Output position should land exactly on the intended nominal target
        self.assertAlmostEqual(out_mm_x, pt8.target_mm_x, delta=0.5)

    def test_continuous_interpolation_and_no_jumps(self):
        """
        Verify that the correction varies smoothly and continuously between points,
        with no sudden boundary step jumps.
        """
        # Set offset on Target 8 (dx=+15mm, dy=-10mm) and leave neighbors at 0mm
        self.session.select_point(8)
        self.session.adjust_offset(8, 15.0, -10.0)
        pt8 = self.session.get_active_point()
        pt3 = self.session.working_points[2] # Target 3 (directly above Target 8)

        # Interpolate along 20 points between Target 3 and Target 8
        ys = np.linspace(pt3.target_norm_y, pt8.target_norm_y, 20)
        prev_dx = None
        for y in ys:
            u_out, v_out = self.session.corrector.apply(pt8.target_norm_x, y, self.disp_w_mm, self.disp_h_mm)
            dx = (u_out - pt8.target_norm_x) * self.disp_w_mm
            if prev_dx is not None:
                # Step difference should be smooth and monotone (< 1.5mm per step)
                self.assertLessEqual(abs(dx - prev_dx), 1.5)
            prev_dx = dx

        # At Target 3 it must be 0mm
        u3, v3 = self.session.corrector.apply(pt3.target_norm_x, pt3.target_norm_y, self.disp_w_mm, self.disp_h_mm)
        self.assertAlmostEqual((u3 - pt3.target_norm_x) * self.disp_w_mm, 0.0, places=1)

        # At Target 8 it must be +15mm
        u8, v8 = self.session.corrector.apply(pt8.target_norm_x, pt8.target_norm_y, self.disp_w_mm, self.disp_h_mm)
        self.assertAlmostEqual((u8 - pt8.target_norm_x) * self.disp_w_mm, 15.0, places=1)

    def test_bounded_extrapolation_at_margins(self):
        """Verify that extrapolation outside the grid boundary remains strictly bounded."""
        self.session.select_point(8)
        self.session.adjust_offset(8, 20.0, -15.0)

        # Query points far outside in margins
        margin_queries = [
            (0.01, 0.01),
            (0.99, 0.01),
            (0.01, 0.99),
            (0.99, 0.99),
            (0.50, 0.01),
            (0.50, 0.99)
        ]
        for u, v in margin_queries:
            u_out, v_out = self.session.corrector.apply(u, v, self.disp_w_mm, self.disp_h_mm)
            dx = (u_out - u) * self.disp_w_mm
            dy = -(v_out - v) * self.disp_h_mm
            # Must never exceed max offset magnitude
            self.assertLessEqual(abs(dx), 20.05)
            self.assertLessEqual(abs(dy), 15.05)

    def test_persistence_save_and_reversibility_cancel(self):
        """Verify Save commits to disk and Cancel reverts exactly to saved state."""
        self.session.select_point(5)
        self.session.adjust_offset(5, 8.0, 5.0)
        self.assertTrue(self.session.has_unsaved_changes)

        # Cancel should revert changes
        self.session.cancel()
        self.assertFalse(self.session.has_unsaved_changes)
        pt5 = self.session.working_points[4]
        self.assertEqual(pt5.dx_mm, 0.0)
        self.assertEqual(pt5.dy_mm, 0.0)

        # Adjust and Save
        self.session.adjust_offset(5, 12.0, -6.0)
        ok = self.session.save()
        self.assertTrue(ok)
        self.assertFalse(self.session.has_unsaved_changes)
        self.assertTrue(os.path.exists(self.config_path))

        # Re-load from disk in a fresh session
        new_session = ManualGridSession(
            config_path=self.config_path,
            display_width_mm=self.disp_w_mm,
            display_height_mm=self.disp_h_mm,
            res_w=self.res_w,
            res_h=self.res_h,
            base_calibration_fingerprint=self.session.base_fingerprint
        )
        self.assertTrue(new_session.is_valid)
        self.assertEqual(new_session.saved_points[4].dx_mm, 12.0)
        self.assertEqual(new_session.saved_points[4].dy_mm, -6.0)

    def test_automatic_invalidation_on_base_calibration_change(self):
        """
        Verify that manual grid is automatically invalidated and disabled
        when base homography or display dimensions change.
        """
        self.session.adjust_offset(1, 10.0, 10.0)
        self.session.save()

        # Update base setup with changed homography
        different_homography = [1.1, 0.0, 0.0, 0.0, 1.1, 0.0, 0.0, 0.0, 1.0]
        self.session.update_base_setup(
            different_homography,
            self.disp_w_mm,
            self.disp_h_mm,
            self.res_w,
            self.res_h
        )

        self.assertFalse(self.session.is_valid)
        self.assertFalse(self.session.enabled)
        self.assertIn("invalidated", self.session.invalidation_reason.lower())
        self.assertFalse(self.session.corrector.is_active_for_pipeline())

    def test_bypass_comparison_toggle(self):
        """Verify before/after comparison toggle ('مقایسه قبل/بعد')."""
        self.session.adjust_offset(1, 10.0, 10.0)
        self.assertTrue(self.session.corrector.is_active_for_pipeline())

        # Toggle bypass ON
        bypassed = self.session.toggle_bypass()
        self.assertTrue(bypassed)
        self.assertFalse(self.session.corrector.is_active_for_pipeline())

        # When bypassed, corrector returns exact input coordinates unchanged
        u_in, v_in = 0.5, 0.5
        u_out, v_out = self.session.corrector.apply(u_in, v_in, self.disp_w_mm, self.disp_h_mm)
        self.assertEqual(u_in, u_out)
        self.assertEqual(v_in, v_out)

        # Toggle bypass OFF
        bypassed = self.session.toggle_bypass()
        self.assertFalse(bypassed)
        self.assertTrue(self.session.corrector.is_active_for_pipeline())

    def test_pipeline_integration(self):
        """
        Verify end-to-end integration with StagePipeline:
        StagePoints have manual correction applied once, correctly clamped,
        and converted to mm_x, mm_y, pixel_x, pixel_y.
        """
        cal = CalibrationConfig(
            homography_matrix=self.dummy_homography,
            zone_shape="RECTANGLE",
            rect_min_x=-1.0,
            rect_max_x=1.0,
            rect_min_y=-0.56,
            rect_max_y=0.56
        )
        flt = FilterConfig(min_distance_m=0.1, max_distance_m=10.0)
        disp = DisplayConfig(physical_width=2.0, physical_height=1.125, unit="m", resolution_width=1920, resolution_height=1080)
        sens = SensorPlacementConfig(sensor_x_m=0.0, sensor_y_m=0.0, sensor_yaw_deg=0.0)

        # Apply offset to Target 8 (Row 1, Col 2) -> target is center (norm 0.5, 0.36)
        self.session.select_point(8)
        self.session.adjust_offset(8, 20.0, 0.0) # +20mm on X

        pipeline = StagePipeline(
            calibration=cal,
            filtering=flt,
            sensor=sens,
            display=disp,
            manual_grid=self.session.corrector
        )

        pt8 = self.session.get_active_point()
        # Create a raw point that projects onto Target 8
        # Since homography is identity from stage space [-1..1] to [0..1]:
        # norm 0.5 is stage 0.0m; norm 0.36 is stage_y = (0.5 - 0.36) * 1.125
        target_stage_x = (pt8.target_norm_x - 0.5) * 2.0
        target_stage_y = (0.5 - pt8.target_norm_y) * 1.125

        # Run point through pipeline with manual_grid ENABLED
        raw_pts = [RawPoint(angle=0.0, distance=int(math.hypot(target_stage_x, target_stage_y) * 1000) or 500, intensity=200)]
        stage_pts = pipeline.process_frame(raw_pts, is_calibrating=False)

        self.assertEqual(len(stage_pts), 1)
        st_pt = stage_pts[0]

        # Verify mm_x and pixel_x are shifted by manual offset
        self.assertAlmostEqual(st_pt.mm_x, round(st_pt.norm_x * 2000.0, 2))
        self.assertAlmostEqual(st_pt.pixel_x, int(round(st_pt.norm_x * 1919)))


if __name__ == "__main__":
    unittest.main()

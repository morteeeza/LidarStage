"""
LidarStage - Calibration Profile Storage and Hardware Setup Verification
Manages named profile persistence, fingerprint hashing, and setup drift detection.
"""

from dataclasses import asdict
from datetime import datetime
import hashlib
import json
import os
import shutil
import tempfile
from typing import List, Dict, Any, Optional

from backend.config import CalibrationConfig

PROFILES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "profiles")


def compute_setup_fingerprint(
    sensor_or_width: Any = 2000.0,
    display_or_height: Any = 1125.0,
    res_w: Optional[int] = None,
    res_h: Optional[int] = None,
    sensor_x: Optional[float] = None,
    sensor_y: Optional[float] = None,
    sensor_yaw: Optional[float] = None,
    touch_plane_offset_mm: float = 120.0,
    flip_x: bool = False,
    flip_y: bool = False,
    monitor_id: Optional[Any] = None,
    monitor_name: Optional[str] = None,
    width_mm: Optional[float] = None,
    height_mm: Optional[float] = None
) -> str:
    """
    Computes a deterministic 16-character SHA-256 fingerprint representing the physical setup.
    Accepts either (sensor_config, display_config) objects, or individual parameters.
    """
    # Case 1: Config objects passed, e.g. (sensor_config, display_config)
    if hasattr(sensor_or_width, "sensor_x_m") or hasattr(display_or_height, "sensor_x_m"):
        sensor = sensor_or_width if hasattr(sensor_or_width, "sensor_x_m") else display_or_height
        display = display_or_height if hasattr(sensor_or_width, "sensor_x_m") else sensor_or_width
        w_mm = getattr(display, "get_width_in_mm", lambda: 2000.0)() if hasattr(display, "get_width_in_mm") else 2000.0
        h_mm = getattr(display, "get_height_in_mm", lambda: 1125.0)() if hasattr(display, "get_height_in_mm") else 1125.0
        rw = getattr(display, "resolution_width", 1920)
        rh = getattr(display, "resolution_height", 1080)
        sx = getattr(sensor, "sensor_x_m", 0.0)
        sy = getattr(sensor, "sensor_y_m", 0.0)
        syaw = getattr(sensor, "sensor_yaw_deg", 0.0)
        t_off = getattr(display, "touch_plane_offset_mm", 120.0)
        fx = bool(getattr(sensor, "flip_x", False))
        fy = bool(getattr(sensor, "flip_y", False))
        m_id = getattr(display, "output_monitor_id", 0)
        m_name = getattr(display, "output_monitor_name", "")
        raw = f"{w_mm:.1f}:{h_mm:.1f}:{rw}:{rh}:{sx:.3f}:{sy:.3f}:{syaw:.1f}:{t_off:.1f}:{int(fx)}:{int(fy)}:{m_id}:{m_name}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]

    # Case 2: Discrete parameters passed positionally or via keyword arguments
    w_val = width_mm if width_mm is not None else sensor_or_width
    h_val = height_mm if height_mm is not None else display_or_height
    w_mm = float(w_val)
    h_mm = float(h_val)
    rw = res_w or 1920
    rh = res_h or 1080
    sx = sensor_x or 0.0
    sy = sensor_y or 0.0
    syaw = sensor_yaw or 0.0
    fx = bool(flip_x)
    fy = bool(flip_y)
    m_id = monitor_id if monitor_id is not None else 0
    m_name = monitor_name or ""
    raw = f"{w_mm:.1f}:{h_mm:.1f}:{rw}:{rh}:{sx:.3f}:{sy:.3f}:{syaw:.1f}:{touch_plane_offset_mm:.1f}:{int(fx)}:{int(fy)}:{m_id}:{m_name}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


class ProfileManager:
    """Manages saving, loading, listing, and comparison of named calibration profiles."""
    def __init__(self, profiles_dir: str = PROFILES_DIR):
        self.profiles_dir = profiles_dir
        os.makedirs(self.profiles_dir, exist_ok=True)

    def _get_path(self, name: str) -> str:
        safe_name = "".join(c for c in name if c.isalnum() or c in (" ", "_", "-")).strip() or "default"
        return os.path.join(self.profiles_dir, f"{safe_name}.json")

    def save_profile(
        self,
        name: str,
        session: Any,
        sensor_placement: Optional[Any] = None,
        extra_metadata: Optional[Any] = None
    ) -> bool:
        path = self._get_path(name)
        sp = sensor_placement or {}
        if hasattr(sp, "sensor_x_m"):
            sx = float(getattr(sp, "sensor_x_m", 0.0))
            sy = float(getattr(sp, "sensor_y_m", 0.0))
            syaw = float(getattr(sp, "sensor_yaw_deg", 0.0))
            plane_offset = float(getattr(sp, "touch_plane_offset_mm", getattr(sp, "sensor_z_m", 0.12) * 1000.0))
            sp_dict = asdict(sp) if hasattr(sp, "__dataclass_fields__") else vars(sp)
        elif isinstance(sp, dict):
            sx = float(sp.get("sensor_x_m", sp.get("offset_x_m", 0.0)))
            sy = float(sp.get("sensor_y_m", sp.get("offset_y_m", 0.0)))
            syaw = float(sp.get("sensor_yaw_deg", sp.get("rotation_deg", 0.0)))
            plane_offset = float(sp.get("touch_plane_offset_mm", sp.get("distance_from_plane_m", 0.12) * 1000.0 if sp.get("distance_from_plane_m") else 120.0))
            sp_dict = sp
        else:
            sx, sy, syaw, plane_offset, sp_dict = 0.0, 0.0, 0.0, 120.0, {}

        # Extract monitor and display properties
        disp_mon_id = 0
        disp_mon_name = ""
        disp_is_primary = False
        if hasattr(extra_metadata, "resolution_width"):
            disp_w_mm = extra_metadata.get_width_in_mm() if hasattr(extra_metadata, "get_width_in_mm") else 2000.0
            disp_h_mm = extra_metadata.get_height_in_mm() if hasattr(extra_metadata, "get_height_in_mm") else 1125.0
            res_w = extra_metadata.resolution_width
            res_h = extra_metadata.resolution_height
            disp_mon_id = getattr(extra_metadata, "output_monitor_id", 0)
            disp_mon_name = getattr(extra_metadata, "output_monitor_name", "")
            metadata_dict = {}
        elif isinstance(extra_metadata, dict):
            disp_w_mm = extra_metadata.get("width_mm", getattr(session, "display_width_mm", 2000.0))
            disp_h_mm = extra_metadata.get("height_mm", getattr(session, "display_height_mm", 1125.0))
            res_w = extra_metadata.get("res_width", getattr(session, "res_width", 1920))
            res_h = extra_metadata.get("res_height", getattr(session, "res_height", 1080))
            disp_mon_id = extra_metadata.get("monitor_id", 0)
            disp_mon_name = extra_metadata.get("monitor_name", "")
            disp_is_primary = extra_metadata.get("is_primary", False)
            metadata_dict = extra_metadata
        else:
            disp_w_mm = getattr(session, "display_width_mm", 2000.0)
            disp_h_mm = getattr(session, "display_height_mm", 1125.0)
            res_w = getattr(session, "res_width", 1920)
            res_h = getattr(session, "res_height", 1080)
            metadata_dict = {}

        # Extract sensor_transform (flip_x, flip_y, scan_direction)
        fx = bool(sp_dict.get("flip_x", False))
        fy = bool(sp_dict.get("flip_y", False))
        scan_dir = str(sp_dict.get("scan_direction", "CLOCKWISE"))
        sensor_transform = {
            "flip_x": fx,
            "flip_y": fy,
            "scan_direction": scan_dir,
        }

        if hasattr(sp, "sensor_x_m") and hasattr(extra_metadata, "resolution_width"):
            fingerprint = compute_setup_fingerprint(sp, extra_metadata)
        else:
            fingerprint = compute_setup_fingerprint(
                width_mm=disp_w_mm,
                height_mm=disp_h_mm,
                res_w=res_w,
                res_h=res_h,
                sensor_x=sx,
                sensor_y=sy,
                sensor_yaw=syaw,
                touch_plane_offset_mm=plane_offset,
                flip_x=fx,
                flip_y=fy,
                monitor_id=disp_mon_id,
                monitor_name=disp_mon_name
            )

        # Calibration info
        if hasattr(session, "points"):
            mode = getattr(session, "mode", "4_POINT")
            points = [p.to_dict() for p in session.points]
            homography = session.homography_matrix
            local_warp = session.local_warp.to_dict() if session.local_warp else []
            metrics = session.metrics.to_dict() if hasattr(session.metrics, "to_dict") else {}
        else:
            mode = getattr(session, "calibration_mode", "4_POINT")
            points = []
            homography = getattr(session, "homography_matrix", None)
            local_warp = []
            metrics = {"quality": getattr(session, "calibration_quality", "VALID")}

        data = {
            "profile_name": name,
            "timestamp": datetime.now().isoformat(),
            "software_version": "2.0.0",
            "sensor_model": "LD19 / STL-19P / D500",
            "fingerprint": fingerprint,
            "sensor_transform": sensor_transform,
            "display": {
                "monitor_id": disp_mon_id,
                "monitor_name": disp_mon_name,
                "is_primary": disp_is_primary,
                "width_mm": disp_w_mm,
                "height_mm": disp_h_mm,
                "res_width": res_w,
                "res_height": res_h,
            },
            "sensor_placement": sp_dict,
            "calibration": {
                "mode": mode,
                "points": points,
                "homography_matrix": homography,
                "local_warp": local_warp,
                "metrics": metrics,
            },
            "metadata": metadata_dict
        }

        try:
            dir_name = os.path.dirname(os.path.abspath(path))
            os.makedirs(dir_name, exist_ok=True)
            with tempfile.NamedTemporaryFile("w", dir=dir_name, delete=False, encoding="utf-8") as tf:
                json.dump(data, tf, indent=2)
                temp_path = tf.name
            shutil.move(temp_path, path)
            return True
        except Exception as e:
            print(f"[ProfileManager] Error saving profile {name}: {e}")
            return False

    def load_profile(self, name: str, sensor: Optional[Any] = None, display: Optional[Any] = None) -> Any:
        path = self._get_path(name)
        if not os.path.exists(path):
            return (None, "NOT_FOUND", "Profile does not exist") if sensor is not None else None
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as e:
            print(f"[ProfileManager] Error loading profile {name}: {e}")
            return (None, "ERROR", str(e)) if sensor is not None else None

        if sensor is None:
            return data

        # Verification mode
        expected_fp = compute_setup_fingerprint(sensor, display)
        saved_fp = data.get("fingerprint", "")
        status = "VALID" if (saved_fp and saved_fp == expected_fp) else "INVALIDATED"
        msg = "Setup matches stored fingerprint" if status == "VALID" else "Hardware setup or display changed"

        cal_data = data.get("calibration", {})
        cal = CalibrationConfig(
            homography_matrix=cal_data.get("homography_matrix"),
            local_warp=cal_data.get("local_warp"),
            calibration_mode=cal_data.get("mode", "4_POINT"),
            calibration_quality=cal_data.get("metrics", {}).get("quality", "PENDING"),
            calibration_profile_name=name,
            profile_fingerprint=saved_fp,
            profile_status=status
        )
        return cal, status, msg

    def list_profiles(self) -> List[Dict[str, Any]]:
        profiles = []
        if not os.path.exists(self.profiles_dir):
            return []

        for f in os.listdir(self.profiles_dir):
            if f.endswith(".json"):
                path = os.path.join(self.profiles_dir, f)
                try:
                    with open(path, "r", encoding="utf-8") as fp:
                        data = json.load(fp)
                        disp = data.get("display", {})
                        cal = data.get("calibration", {})
                        metrics = cal.get("metrics", {})
                        rw = disp.get("res_width", 1920)
                        rh = disp.get("res_height", 1080)
                        profiles.append({
                            "name": data.get("profile_name", f[:-5]),
                            "filename": f,
                            "timestamp": data.get("timestamp", ""),
                            "fingerprint": data.get("fingerprint", ""),
                            "mode": cal.get("mode", "4_POINT"),
                            "quality": metrics.get("quality", "UNKNOWN"),
                            "display_res": f"{rw}×{rh}",
                            "monitor_name": disp.get("monitor_name", ""),
                            "has_local_warp": bool(cal.get("local_warp")),
                            "has_background": bool(data.get("metadata", {}).get("background")),
                            "mean_pixel_error": metrics.get("mean_pixel_error", 0.0),
                            "mean_physical_error_mm": metrics.get("mean_physical_error_mm", 0.0),
                            "res_width": rw,
                            "res_height": rh,
                            "width_mm": disp.get("width_mm", 2000.0),
                            "height_mm": disp.get("height_mm", 1125.0),
                            "file_size": os.path.getsize(path),
                        })
                except Exception:
                    pass
        return sorted(profiles, key=lambda p: p.get("timestamp", ""), reverse=True)

    def delete_profile(self, name: str) -> bool:
        path = self._get_path(name)
        if os.path.exists(path):
            try:
                os.remove(path)
                return True
            except Exception:
                return False
        return False

    def compare_setup(
        self,
        profile_data: Dict[str, Any],
        current_display: Dict[str, Any],
        current_sensor: Optional[Dict[str, Any]] = None
    ) -> List[str]:
        """
        Checks for material discrepancies between loaded profile and current setup.
        Returns list of warning messages.
        """
        warnings = []
        disp = profile_data.get("display", {})

        cur_w = current_display.get("res_width", 1920)
        cur_h = current_display.get("res_height", 1080)
        saved_w = disp.get("res_width", 1920)
        saved_h = disp.get("res_height", 1080)

        if cur_w != saved_w or cur_h != saved_h:
            warnings.append(f"Resolution changed: profile was saved for {saved_w}x{saved_h}, current is {cur_w}x{cur_h}.")

        cur_pw = current_display.get("width_mm", 2000.0)
        cur_ph = current_display.get("height_mm", 1125.0)
        saved_pw = disp.get("width_mm", 2000.0)
        saved_ph = disp.get("height_mm", 1125.0)

        if abs(cur_pw - saved_pw) > 50.0 or abs(cur_ph - saved_ph) > 50.0:
            warnings.append(f"Physical display size differs from saved profile ({saved_pw:.0f}x{saved_ph:.0f}mm vs {cur_pw:.0f}x{cur_ph:.0f}mm).")

        # Check hardware inversion: flip_x and flip_y
        saved_st = profile_data.get("sensor_transform") or profile_data.get("sensor_placement", {})
        saved_fx = bool(saved_st.get("flip_x", False))
        saved_fy = bool(saved_st.get("flip_y", False))
        if current_sensor:
            cur_fx = bool(current_sensor.get("flip_x", False))
            cur_fy = bool(current_sensor.get("flip_y", False))
            if cur_fx != saved_fx or cur_fy != saved_fy:
                warnings.append(
                    f"Hardware inversion mismatch: profile was calibrated with flip_x={saved_fx}, flip_y={saved_fy}; "
                    f"current hardware setup has flip_x={cur_fx}, flip_y={cur_fy}. Homography mapping will be inverted."
                )

        # Check monitor selection
        saved_mon_name = disp.get("monitor_name")
        if saved_mon_name and current_display.get("monitor_name"):
            if saved_mon_name != current_display.get("monitor_name"):
                warnings.append(
                    f"Display output changed: profile saved for monitor '{saved_mon_name}', current is '{current_display.get('monitor_name')}'."
                )

        # Check sensor pose fingerprint
        saved_fp = profile_data.get("fingerprint")
        if saved_fp and current_sensor:
            cur_fp = compute_setup_fingerprint(
                width_mm=cur_pw,
                height_mm=cur_ph,
                res_w=cur_w,
                res_h=cur_h,
                sensor_x=float(current_sensor.get("sensor_x_m", current_sensor.get("offset_x_m", 0.0))),
                sensor_y=float(current_sensor.get("sensor_y_m", current_sensor.get("offset_y_m", 0.0))),
                sensor_yaw=float(current_sensor.get("sensor_yaw_deg", current_sensor.get("rotation_deg", 0.0))),
                touch_plane_offset_mm=float(
                    current_display.get("touch_plane_offset_mm", current_sensor.get("touch_plane_offset_mm", 120.0))
                ),
                flip_x=bool(current_sensor.get("flip_x", False)),
                flip_y=bool(current_sensor.get("flip_y", False)),
                monitor_id=current_display.get("monitor_id", 0),
                monitor_name=current_display.get("monitor_name", "")
            )
            if saved_fp != cur_fp:
                warnings.append("Profile fingerprint mismatch: sensor mount pose, inversion (flip_x/y), or display parameters have changed since calibration. Calibration status is marked INVALIDATED / NEEDS_RECALIBRATION.")

        return warnings

"""
LidarStage - Sensor Master Calibration
Hardware-level calibration decoupled from venue/wall profiles.
Calibrates intrinsic physical sensor properties: range scale factor, angle offset,
scan direction, and axis inversion. Persisted independently to sensor_master_calibration.json.
"""

from dataclasses import dataclass, asdict
from datetime import datetime
import json
import math
import os
import shutil
import tempfile
from typing import Tuple, Optional, Dict, Any

DEFAULT_SENSOR_CALIBRATION_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "sensor_master_calibration.json"
)


@dataclass
class SensorMasterCalibration:
    range_scale_factor: float = 1.0       # Multiplier for raw radial distance (e.g. 1.002)
    angle_offset_deg: float = 0.0         # Angular index offset in degrees (-180 to 180)
    scan_direction: str = "CLOCKWISE"     # "CLOCKWISE" or "COUNTER_CLOCKWISE"
    flip_x: bool = False                  # Horizontal inversion in sensor frame
    flip_y: bool = False                  # Vertical inversion in sensor frame
    hardware_id: str = "default_sensor"   # Hardware or serial identifier
    calibrated_at: str = ""               # ISO timestamp of last hardware calibration
    notes: str = ""

    def __init__(
        self,
        range_scale_factor: float = 1.0,
        angle_offset_deg: float = 0.0,
        scan_direction: str = "CLOCKWISE",
        flip_x: bool = False,
        flip_y: bool = False,
        hardware_id: str = "default_sensor",
        calibrated_at: str = "",
        # Compatibility aliases
        range_scale: Optional[float] = None,
        ccw_reversed: Optional[bool] = None,
        flip_horizontal: Optional[bool] = None,
        notes: str = ""
    ):
        if range_scale is not None:
            range_scale_factor = range_scale
        if ccw_reversed is True:
            scan_direction = "COUNTER_CLOCKWISE"
        elif ccw_reversed is False:
            scan_direction = "CLOCKWISE"
        if flip_horizontal is not None:
            flip_x = flip_horizontal

        self.range_scale_factor = range_scale_factor
        self.angle_offset_deg = angle_offset_deg
        self.scan_direction = scan_direction
        self.flip_x = flip_x
        self.flip_y = flip_y
        self.hardware_id = hardware_id
        self.calibrated_at = calibrated_at
        self.notes = notes

    @property
    def range_scale(self) -> float:
        return self.range_scale_factor

    @property
    def ccw_reversed(self) -> bool:
        return self.scan_direction.upper() == "COUNTER_CLOCKWISE"

    @property
    def flip_horizontal(self) -> bool:
        return self.flip_x

    def apply_polar(self, dist_mm: float, angle_deg: float) -> Tuple[float, float]:
        """
        Converts raw distance (mm) and raw angle (deg) to calibrated distance (meters)
        and calibrated angle (degrees [0..360)).
        """
        dist_m = (dist_mm * 0.001) * self.range_scale_factor
        ang = (angle_deg + self.angle_offset_deg) % 360.0
        if self.scan_direction.upper() == "COUNTER_CLOCKWISE":
            ang = (360.0 - ang) % 360.0
        return dist_m, ang

    def to_cartesian(self, dist_m: float, angle_deg: float) -> Tuple[float, float]:
        """
        Projects calibrated polar coordinates to sensor-local Cartesian coordinates (meters).
        Applies hardware flip flags.
        """
        rad = math.radians(angle_deg)
        x = dist_m * math.cos(rad)
        y = dist_m * math.sin(rad)
        if self.flip_x:
            x = -x
        if self.flip_y:
            y = -y
        return x, y

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "SensorMasterCalibration":
        valid_keys = {
            "range_scale_factor", "angle_offset_deg", "scan_direction",
            "flip_x", "flip_y", "hardware_id", "calibrated_at", "notes"
        }
        filtered = {k: v for k, v in data.items() if k in valid_keys}
        return cls(**filtered)

    def save(self, file_path: Optional[str] = None, filepath: Optional[str] = None) -> bool:
        path = file_path or filepath or DEFAULT_SENSOR_CALIBRATION_PATH
        self.calibrated_at = datetime.now().isoformat()
        try:
            dir_name = os.path.dirname(os.path.abspath(path))
            os.makedirs(dir_name, exist_ok=True)
            with tempfile.NamedTemporaryFile("w", dir=dir_name, delete=False, encoding="utf-8") as tf:
                json.dump(self.to_dict(), tf, indent=2)
                temp_path = tf.name
            shutil.move(temp_path, path)
            return True
        except Exception as e:
            print(f"[SensorMaster] Error saving calibration to {path}: {e}")
            return False

    @classmethod
    def load(cls, file_path: Optional[str] = None, filepath: Optional[str] = None) -> "SensorMasterCalibration":
        path = file_path or filepath or DEFAULT_SENSOR_CALIBRATION_PATH
        if not os.path.exists(path):
            # Save default configuration if none exists
            default_cal = cls()
            default_cal.save(path)
            return default_cal
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return cls.from_dict(data)
        except Exception as e:
            print(f"[SensorMaster] Error loading calibration from {path}: {e}")
            return cls()

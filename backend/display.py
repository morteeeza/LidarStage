"""
LidarStage - Display & Multi-Monitor Subsystem
Provides hardware monitor discovery, coordinate conversions, and multi-display management.
"""

import ctypes
from ctypes import wintypes
import os
import platform
from typing import List, Dict, Any, Optional, Tuple


def is_windows() -> bool:
    return platform.system().lower() == "windows"


class MonitorInfo:
    def __init__(self, monitor_id: int, name: str, left: int, top: int, right: int, bottom: int, is_primary: bool):
        self.monitor_id = monitor_id
        self.name = name
        self.left = left
        self.top = top
        self.right = right
        self.bottom = bottom
        self.width = max(1, right - left)
        self.height = max(1, bottom - top)
        self.is_primary = is_primary

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.monitor_id,
            "name": self.name,
            "left": self.left,
            "top": self.top,
            "right": self.right,
            "bottom": self.bottom,
            "width": self.width,
            "height": self.height,
            "is_primary": self.is_primary,
            "aspect_ratio": f"{round(self.width / max(1, self.height), 2)}:1",
        }


def enumerate_monitors() -> List[MonitorInfo]:
    """
    Enumerate all active displays on Windows using user32.EnumDisplayMonitors.
    Falls back to a standard default monitor on non-Windows platforms.
    """
    if not is_windows():
        return [MonitorInfo(0, "Default Virtual Display", 0, 0, 1920, 1080, True)]

    monitors: List[MonitorInfo] = []

    try:
        class MONITORINFOEXW(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD),
                ("szDevice", wintypes.WCHAR * 32),
            ]

        def monitor_enum_proc(hmonitor, hdc, lprect, lparam):
            try:
                info = MONITORINFOEXW()
                info.cbSize = ctypes.sizeof(MONITORINFOEXW)
                if ctypes.windll.user32.GetMonitorInfoW(hmonitor, ctypes.byref(info)):
                    r = info.rcMonitor
                    is_primary = bool(info.dwFlags & 1)
                    name = str(info.szDevice).strip() or f"Display {len(monitors) + 1}"
                    monitors.append(MonitorInfo(
                        monitor_id=len(monitors),
                        name=name,
                        left=r.left,
                        top=r.top,
                        right=r.right,
                        bottom=r.bottom,
                        is_primary=is_primary
                    ))
            except Exception:
                pass
            return 1

        MONITORENUMPROC = ctypes.WINFUNCTYPE(
            ctypes.c_int,
            wintypes.HMONITOR,
            wintypes.HDC,
            ctypes.POINTER(wintypes.RECT),
            wintypes.LPARAM
        )

        ctypes.windll.user32.EnumDisplayMonitors(None, None, MONITORENUMPROC(monitor_enum_proc), 0)

    except Exception as e:
        print(f"[Display] Warning enumerating monitors: {e}")

    if not monitors:
        # Fallback primary monitor detection
        try:
            w = ctypes.windll.user32.GetSystemMetrics(0)  # SM_CXSCREEN
            h = ctypes.windll.user32.GetSystemMetrics(1)  # SM_CYSCREEN
            monitors.append(MonitorInfo(0, "Primary Display", 0, 0, w or 1920, h or 1080, True))
        except Exception:
            monitors.append(MonitorInfo(0, "Default Display", 0, 0, 1920, 1080, True))

    return monitors


def normalized_to_display_pixels(
    norm_x: float,
    norm_y: float,
    res_width: int,
    res_height: int,
    flip_x: bool = False,
    flip_y: bool = False
) -> Tuple[int, int]:
    """
    Converts normalized [0..1] coordinates to integer display pixel coordinates.
    """
    nx = 1.0 - norm_x if flip_x else norm_x
    ny = 1.0 - norm_y if flip_y else norm_y
    px = int(round(nx * (res_width - 1)))
    py = int(round(ny * (res_height - 1)))
    return (max(0, min(res_width - 1, px)), max(0, min(res_height - 1, py)))


def display_pixels_to_virtual_desktop(
    screen_x: int,
    screen_y: int,
    monitor: MonitorInfo
) -> Tuple[int, int]:
    """
    Translates monitor-local pixel coordinates to Windows virtual desktop coordinates.
    """
    return (monitor.left + screen_x, monitor.top + screen_y)

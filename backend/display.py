"""
LidarStage - Display & Multi-Monitor Subsystem
Provides hardware monitor discovery, coordinate conversions, and multi-display management.
"""

import ctypes
from ctypes import wintypes
import os
import platform
import subprocess
import threading
import time
from typing import List, Dict, Any, Optional, Tuple


def is_windows() -> bool:
    return platform.system().lower() == "windows"


# Ensure DPI awareness on Windows so GetMonitorInfo returns true physical device pixels
if is_windows():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # Per-monitor DPI aware
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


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
            "monitor_id": self.monitor_id,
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


def find_desktop_runtime() -> Optional[str]:
    """Finds installed Microsoft Edge or Google Chrome executable for App Mode."""
    candidates = [
        os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%LocalAppData%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application\chrome.exe"),
    ]
    for path in candidates:
        if os.path.exists(path):
            return path
    return None


_launch_lock = threading.Lock()
_last_launch_time = 0.0
_launched_process: Optional[subprocess.Popen] = None


def move_target_window_to_monitor(monitor: MonitorInfo, title_keyword: str = "output") -> bool:
    """
    Uses Windows user32 API to find any running LidarStage Output/Target window and
    instantly positions and snaps it onto the target monitor coordinates.
    Strictly avoids moving the main operator dashboard window.
    If multiple duplicate target windows exist, keeps only the first one and closes extras.
    """
    if not is_windows():
        return False
    try:
        hwnds = []

        def enum_proc(hwnd, lparam):
            if ctypes.windll.user32.IsWindowVisible(hwnd):
                length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
                if length > 0:
                    buff = ctypes.create_unicode_buffer(length + 1)
                    ctypes.windll.user32.GetWindowTextW(hwnd, buff, length + 1)
                    title = buff.value.lower()
                    
                    # Strictly distinguish the Output/Target window from the Main Dashboard:
                    # Main Dashboard has "Interactive Exhibition System" or similar in title.
                    is_main_dashboard = "interactive exhibition system" in title or "control panel" in title
                    is_target_output = (
                        "output window" in title
                        or "target output" in title
                        or "lidarstage output" in title
                        or "mode=output" in title
                        or ("output" in title and "lidarstage" in title)
                    )

                    if is_target_output and not is_main_dashboard:
                        hwnds.append(hwnd)
            return True

        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        ctypes.windll.user32.EnumWindows(WNDENUMPROC(enum_proc), 0)

        if not hwnds:
            return False

        # If duplicate target windows are open, close the extras and keep only the first one
        WM_CLOSE = 0x0010
        if len(hwnds) > 1:
            for extra_hwnd in hwnds[1:]:
                try:
                    ctypes.windll.user32.PostMessageW(extra_hwnd, WM_CLOSE, 0, 0)
                except Exception:
                    pass
            hwnds = [hwnds[0]]

        moved = False
        SW_RESTORE = 9
        SWP_SHOWWINDOW = 0x0040
        SWP_FRAMECHANGED = 0x0020
        flags = SWP_SHOWWINDOW | SWP_FRAMECHANGED

        for hwnd in hwnds:
            # Restore if minimized or maximized to allow free repositioning across monitor bounds
            ctypes.windll.user32.ShowWindow(hwnd, SW_RESTORE)
            # Position at exact physical pixel coordinates of the target monitor
            ctypes.windll.user32.SetWindowPos(
                hwnd, 0, monitor.left, monitor.top, monitor.width, monitor.height, flags
            )
            ctypes.windll.user32.SetForegroundWindow(hwnd)
            moved = True
        return moved
    except Exception as e:
        print(f"[Display] Error moving target window: {e}")
        return False


def launch_target_window_on_monitor(
    monitor: MonitorInfo, 
    port: int = 8080, 
    custom_url: Optional[str] = None
) -> bool:
    """
    Launches a single dedicated standalone borderless app window directly on the target monitor
    using Edge/Chrome with native --window-position and --window-size command line flags,
    bypassing browser popup sandboxing and coordinate clamping.
    Strictly debounces and prevents spawning multiple duplicate windows.
    """
    global _last_launch_time, _launched_process

    with _launch_lock:
        now = time.time()
        # Debounce: If requested within 2.0s of a previous launch, do not spawn another process
        if now - _last_launch_time < 2.0:
            move_target_window_to_monitor(monitor)
            return True

        # If an output window already exists, snap it to this monitor directly and avoid duplicate
        if move_target_window_to_monitor(monitor):
            _last_launch_time = now
            return True

        # If our previously launched process is still running, snap it instead of launching again
        if _launched_process is not None and _launched_process.poll() is None:
            _last_launch_time = now
            move_target_window_to_monitor(monitor)
            return True

        runtime = find_desktop_runtime()
        if not runtime:
            print("[Display] No desktop runtime (Edge/Chrome) found.")
            return False

        _last_launch_time = now

        app_url = custom_url or f"http://127.0.0.1:{port}/?mode=output"
        app_data_dir = os.path.expandvars(r"%LOCALAPPDATA%\LidarStage\TargetProfile")
        os.makedirs(app_data_dir, exist_ok=True)

        cmd = [
            runtime,
            f"--app={app_url}",
            f"--window-position={monitor.left},{monitor.top}",
            f"--window-size={monitor.width},{monitor.height}",
            f"--user-data-dir={app_data_dir}",
            "--app-id=LidarStageOutputWindow",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-background-networking",
        ]

        try:
            _launched_process = subprocess.Popen(cmd)

            # Snap with Win32 API repeatedly across the first 2.5s to guarantee exact pixel positioning
            # once the browser window process initializes its native HWND
            def delayed_snap():
                for delay in (0.4, 0.8, 1.5, 2.5):
                    time.sleep(delay)
                    if move_target_window_to_monitor(monitor):
                        break

            threading.Thread(target=delayed_snap, daemon=True).start()
            return True
        except Exception as e:
            print(f"[Display] Error launching target window on monitor {monitor.name}: {e}")
            return False

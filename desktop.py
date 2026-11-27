"""
LidarStage - Standalone Desktop Application Launcher
Runs LidarStage in an independent, dedicated desktop application window
without browser navigation bars, tabs, or bookmarks.
Manages the backend server lifecycle automatically.
"""

import ctypes
import os
import sys
import time

if os.name == "nt":
    try:
        ctypes.windll.winmm.timeBeginPeriod(1)
    except Exception:
        pass
import urllib.request
import subprocess
import threading
from typing import Optional

# Ensure project root is in sys.path
PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from backend.server import LidarStageCore, LidarStageServer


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


def wait_for_server(url: str, timeout_sec: float = 10.0) -> bool:
    """Waits until the backend HTTP server is responding."""
    t0 = time.time()
    while time.time() - t0 < timeout_sec:
        try:
            with urllib.request.urlopen(url, timeout=1.0) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            pass
        time.sleep(0.1)
    return False


def main():
    host = "127.0.0.1"
    port = 8080
    app_url = f"http://{host}:{port}"

    print("=" * 60)
    print("           LIDARSTAGE - DESKTOP APPLICATION           ")
    print("=" * 60)
    print(f"Initializing LidarStage Core Engine...")

    # Initialize Core & Server
    static_dir = os.path.join(PROJECT_ROOT, "frontend", "dist")
    core = LidarStageCore()
    server = LidarStageServer(core, host=host, port=port, static_dir=static_dir)

    # Start backend server in daemon thread
    server_thread = threading.Thread(target=server.run, name="LidarServerThread", daemon=True)
    server_thread.start()

    # Start core processing (auto-detects physical sensor e.g. COM3)
    core.start()
    print(f"Core engine active (Source: {core.active_source.upper()})")

    # Wait for HTTP server readiness
    print(f"Waiting for backend at {app_url}...")
    if not wait_for_server(f"{app_url}/index.html", timeout_sec=8.0):
        print("[Warning] Server readiness check timed out, attempting desktop launch anyway...")

    # Locate desktop runtime
    runtime = find_desktop_runtime()
    if not runtime:
        print("[Error] No desktop app runtime (Edge/Chrome) found on this Windows system.")
        print(f"Please open your browser manually at: {app_url}")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
        return

    # Prepare isolated app profile directory
    app_data_dir = os.path.expandvars(r"%LOCALAPPDATA%\LidarStage\DesktopProfile")
    os.makedirs(app_data_dir, exist_ok=True)

    print(f"Launching Standalone Desktop Window ({os.path.basename(runtime)})...")
    cmd = [
        runtime,
        f"--app={app_url}",
        "--window-size=1440,920",
        "--window-position=80,40",
        f"--user-data-dir={app_data_dir}",
        "--app-id=LidarStageExhibition",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-background-networking",
    ]

    try:
        proc = subprocess.Popen(cmd)
        print("LidarStage Desktop Window is running.")
        print("Press Ctrl+C in this terminal or close the application window to exit.")
        proc.wait()
    except KeyboardInterrupt:
        print("\nShutting down LidarStage Desktop...")
    finally:
        print("Stopping hardware transports and background services...")
        core.transport.stop()
        core.replay.stop()
        core.pointer_engine.release_all()
        print("LidarStage cleanly terminated.")


if __name__ == "__main__":
    main()
